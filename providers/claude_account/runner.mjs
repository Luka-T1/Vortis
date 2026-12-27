import { createServer } from "node:http";
import { randomBytes } from "node:crypto";
import { createInterface } from "node:readline";

const sdkPath = process.env.CLAUDE_RUNNER_SDK || "@anthropic-ai/claude-agent-sdk";
const { query } = await import(sdkPath);

const PREFIX = "VX ";
const SERVER = "mark";
const TOOL_PREFIX = `mcp__${SERVER}__`;
const WEB_TOOLS = ["WebSearch", "WebFetch"];
const AUTH_HINTS = ["/login", "not logged in", "invalid api key", "authentication", "oauth", "401"];

function emit(event) {
  process.stdout.write(`${PREFIX}${JSON.stringify(event)}\n`);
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

const token = randomBytes(24).toString("hex");
const waiting = new Map();
let tools = [];
let activeTurn = null;
let callCounter = 0;

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    req.on("error", reject);
  });
}

function reply(res, id, result) {
  res.writeHead(200, { "Content-Type": "application/json" });
  res.end(JSON.stringify({ jsonrpc: "2.0", id, result }));
}

async function rpc(message) {
  if (message.method === "initialize") {
    return {
      protocolVersion: message.params?.protocolVersion || "2025-06-18",
      capabilities: { tools: {} },
      serverInfo: { name: SERVER, version: "1.0.0" },
    };
  }
  if (message.method === "tools/list") {
    return {
      tools: tools.map((t) => ({
        name: t.name,
        description: t.description || "",
        inputSchema: t.input_schema || { type: "object", properties: {} },
      })),
    };
  }
  if (message.method === "tools/call") {
    const callId = `call_${++callCounter}`;
    const turn = activeTurn;
    const result = new Promise((resolve) => waiting.set(callId, resolve));
    emit({ id: turn, event: "call", call_id: callId, name: message.params?.name, args: message.params?.arguments ?? {} });
    const outcome = await result;
    const raw = String(outcome.content ?? "");
    const shot = /^@@image:([\w/+.-]+);([A-Za-z0-9+/=]+)\n?/.exec(raw);
    const content = shot
      ? [{ type: "image", data: shot[2], mimeType: shot[1] }, { type: "text", text: raw.slice(shot[0].length) || "Screenshot" }]
      : [{ type: "text", text: raw }];
    return { content, isError: Boolean(outcome.error) };
  }
  if (message.method === "ping") return {};
  return null;
}

const server = createServer(async (req, res) => {
  if (req.headers.authorization !== `Bearer ${token}`) {
    res.writeHead(401).end();
    return;
  }
  if (req.method !== "POST") {
    res.writeHead(405).end();
    return;
  }
  let message;
  try {
    message = JSON.parse(await readBody(req));
  } catch {
    res.writeHead(400).end();
    return;
  }
  if (message.id === undefined || message.id === null) {
    res.writeHead(202).end();
    return;
  }
  reply(res, message.id, await rpc(message));
});

await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const mcpUrl = `http://127.0.0.1:${server.address().port}/mcp`;

function buildOptions(config) {
  const web = config.web !== false;
  const options = {
    maxTurns: config.max_turns || 20,
    settingSources: [],
    tools: web ? WEB_TOOLS : [],
    allowedTools: web ? [`mcp__${SERVER}`, ...WEB_TOOLS] : [`mcp__${SERVER}`],
    permissionMode: "dontAsk",
    includePartialMessages: true,
    persistSession: Boolean(config.persist),
    strictMcpConfig: true,
    mcpServers: { [SERVER]: { type: "http", url: mcpUrl, headers: { Authorization: `Bearer ${token}` } } },
  };
  if (config.model) options.model = config.model;
  if (config.effort) options.effort = config.effort;
  if (config.system_prompt) options.systemPrompt = config.system_prompt;
  if (config.persist && config.resume) options.resume = config.resume;
  return options;
}

let session = null;

function releaseCalls(reason) {
  for (const [callId, resolve] of waiting) {
    resolve({ content: reason, error: true });
    waiting.delete(callId);
  }
}

function closeSession() {
  releaseCalls("cancelled");
  if (!session) return;
  session.input.close();
  session.query.interrupt?.().catch(() => {});
  session = null;
}

function openSession(key, config) {
  closeSession();
  tools = Array.isArray(config.tools) ? config.tools : [];
  const input = channel();
  const q = query({ prompt: input, options: buildOptions(config) });
  session = { key, input, query: q, iterator: q[Symbol.asyncIterator](), model: config.model || "", effort: config.effort || "" };
  return session;
}

function localName(name) {
  return name.startsWith(TOOL_PREFIX) ? name.slice(TOOL_PREFIX.length) : name;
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
  const id = request.id;
  activeTurn = id;
  current.input.push({ type: "user", message: { role: "user", content: request.prompt }, parent_tool_use_id: null });

  let streamed = "";
  let fresh = false;
  const parts = [];
  for (;;) {
    const { value: message, done } = await current.iterator.next();
    if (done) throw new Error("session ended unexpectedly");
    if (message.type === "stream_event" && message.parent_tool_use_id === null) {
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
        if (block.type === "text" && block.text) parts.push(block.text);
        else if (block.type === "tool_use" && !block.name.startsWith(TOOL_PREFIX)) emit({ id, event: "tool", name: localName(block.name) });
      }
    } else if (message.type === "result") {
      activeTurn = null;
      if (message.is_error || message.subtype !== "success") {
        const detail = message.subtype === "success" ? message.result : (message.errors ?? []).join("\n");
        throw new Error(detail || message.subtype || "request failed");
      }
      emit({
        id,
        event: "done",
        content: parts.join("\n\n") || message.result || "",
        streamed,
        usage: message.usage ?? null,
        turns: message.num_turns ?? 0,
        model: current.model || "",
        session_id: message.session_id || "",
      });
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
  if (request.type === "result") {
    const resolve = waiting.get(request.call_id);
    if (resolve) {
      waiting.delete(request.call_id);
      resolve({ content: request.content, error: request.error });
    }
    return;
  }
  if (request.type === "interrupt") {
    releaseCalls("interrupted by the user");
    session?.query.interrupt?.().catch(() => {});
    return;
  }
  if (request.type === "close") {
    closeSession();
    return;
  }
  if (request.type === "open") {
    chain = chain.then(() => {
      if (!session || session.key !== request.session) openSession(request.session, request.config ?? {});
      emit({ id: request.id, event: "opened" });
    });
    return;
  }
  chain = chain.then(() =>
    runTurn(request).catch((error) => {
      activeTurn = null;
      const detail = error instanceof Error ? error.message : String(error);
      const lower = detail.toLowerCase();
      closeSession();
      emit({ id: request.id, event: "error", content: detail, auth_error: AUTH_HINTS.some((hint) => lower.includes(hint)) });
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
    server.close();
    process.exit(0);
  });
});
emit({ event: "ready" });
