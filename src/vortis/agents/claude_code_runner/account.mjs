import { createInterface } from "node:readline";
import { query } from "@anthropic-ai/claude-agent-sdk";

const PREFIX = "VX ";
const TOOL_PREFIX = "mcp__vortis__";
const WEB_TOOLS = ["WebSearch", "WebFetch"];
const AUTH_HINTS = ["/login", "not logged in", "invalid api key", "authentication", "oauth", "401"];

function emit(event) {
  process.stdout.write(`${PREFIX}${JSON.stringify(event)}\n`);
}

function text(content) {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) {
    return content
      .map((part) => (part && part.type === "text" ? part.text : JSON.stringify(part ?? "")))
      .join("\n");
  }
  return JSON.stringify(content ?? "");
}

function toolName(name) {
  return name.startsWith(TOOL_PREFIX) ? name.slice(TOOL_PREFIX.length) : name;
}

function channel() {
  const buffer = [];
  let wake = null;
  let closed = false;
  return {
    push(item) {
      buffer.push(item);
      wake?.();
      wake = null;
    },
    close() {
      closed = true;
      wake?.();
      wake = null;
    },
    async *[Symbol.asyncIterator]() {
      for (;;) {
        if (buffer.length) {
          yield buffer.shift();
          continue;
        }
        if (closed) return;
        await new Promise((resolve) => {
          wake = resolve;
        });
      }
    },
  };
}

function buildOptions(config) {
  const web = config.web !== false;
  const options = {
    maxTurns: config.max_turns || 20,
    settingSources: [],
    tools: web ? WEB_TOOLS : [],
    allowedTools: web ? ["mcp__vortis", ...WEB_TOOLS] : ["mcp__vortis"],
    permissionMode: "dontAsk",
    includePartialMessages: true,
  };
  if (config.model) options.model = config.model;
  if (config.effort) options.effort = config.effort;
  if (config.system_prompt) options.systemPrompt = config.system_prompt;
  if (config.mcp?.url) {
    options.mcpServers = {
      vortis: {
        type: "http",
        url: config.mcp.url,
        headers: { Authorization: `Bearer ${config.mcp.token}` },
      },
    };
  }
  return options;
}

let session = null;

function closeSession() {
  if (!session) return;
  session.input.close();
  session.query.interrupt?.().catch(() => {});
  session = null;
}

function openSession(key, config) {
  closeSession();
  const input = channel();
  const q = query({ prompt: input, options: buildOptions(config) });
  session = { key, input, query: q, iterator: q[Symbol.asyncIterator](), model: config.model || "", effort: config.effort || "" };
  return session;
}

async function runTurn(request) {
  const current = session && session.key === request.session ? session : openSession(request.session, request.config ?? {});
  if (request.model && request.model !== current.model) {
    await current.query.setModel(request.model);
    current.model = request.model;
  }
  if (request.effort && request.effort !== current.effort) {
    await current.query.applyFlagSettings({ effortLevel: request.effort });
    current.effort = request.effort;
  }
  current.input.push({
    type: "user",
    message: { role: "user", content: request.prompt },
    parent_tool_use_id: null,
  });

  const id = request.id;
  const parts = [];
  let streamed = "";
  let fresh = false;
  const toolResults = [];
  const pending = new Map();
  const metadata = { model: current.model };

  for (;;) {
    const { value: message, done } = await current.iterator.next();
    if (done) throw new Error("Claude session ended unexpectedly");
    if (message.type === "system" && message.subtype === "init") {
      metadata.model = message.model;
      metadata.session_id = message.session_id;
    } else if (message.type === "stream_event" && message.parent_tool_use_id === null) {
      const event = message.event;
      if (event.type === "content_block_start") {
        fresh = true;
      } else if (event.type === "content_block_delta" && event.delta?.type === "text_delta" && event.delta.text) {
        const chunk = fresh && streamed ? `\n\n${event.delta.text}` : event.delta.text;
        fresh = false;
        streamed += chunk;
        emit({ id, event: "delta", text: chunk });
      }
    } else if (message.type === "assistant" && message.parent_tool_use_id === null) {
      for (const block of message.message?.content ?? []) {
        if (block.type === "text" && block.text) {
          parts.push(block.text);
        } else if (block.type === "tool_use") {
          pending.set(block.id, toolResults.length);
          toolResults.push({ tool_name: toolName(block.name), content: "", success: true });
          emit({ id, event: "tool", name: toolName(block.name) });
        }
      }
    } else if (message.type === "user") {
      const blocks = Array.isArray(message.message?.content) ? message.message.content : [];
      for (const block of blocks) {
        if (block.type !== "tool_result") continue;
        const index = pending.get(block.tool_use_id);
        if (index === undefined) continue;
        toolResults[index].content = text(block.content);
        toolResults[index].success = !block.is_error;
      }
    } else if (message.type === "result") {
      metadata.turns = message.num_turns;
      metadata.duration_ms = message.duration_ms;
      if (message.usage) {
        metadata.prompt_tokens = message.usage.input_tokens ?? 0;
        metadata.completion_tokens = message.usage.output_tokens ?? 0;
        metadata.total_tokens = metadata.prompt_tokens + metadata.completion_tokens;
      }
      if (message.is_error || message.subtype !== "success") {
        const detail = message.subtype === "success" ? message.result : (message.errors ?? []).join("\n");
        throw new Error(detail || message.subtype || "Claude request failed");
      }
      const content = parts.join("\n\n") || message.result || "";
      emit({ id, event: "done", content, tool_results: toolResults, metadata });
      return;
    }
  }
}

let chain = Promise.resolve();

function handle(line) {
  let request;
  try {
    request = JSON.parse(line);
  } catch {
    return;
  }
  if (request.type === "close") {
    closeSession();
    return;
  }
  chain = chain.then(() =>
    runTurn(request).catch((error) => {
      const detail = error instanceof Error ? error.message : String(error);
      const lower = detail.toLowerCase();
      closeSession();
      emit({
        id: request.id,
        event: "error",
        content: detail,
        metadata: { error: true, auth_error: AUTH_HINTS.some((hint) => lower.includes(hint)) },
      });
    }),
  );
}

delete process.env.ANTHROPIC_API_KEY;
delete process.env.ANTHROPIC_AUTH_TOKEN;

const lines = createInterface({ input: process.stdin });
lines.on("line", handle);
lines.on("close", () => {
  chain.finally(() => {
    closeSession();
    process.exit(0);
  });
});
emit({ event: "ready" });
