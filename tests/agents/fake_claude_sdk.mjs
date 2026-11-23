import { writeFileSync } from "node:fs";

async function rpc(server, body) {
  const res = await fetch(server.url, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...server.headers },
    body: JSON.stringify(body),
  });
  return res.status === 202 ? null : res.json();
}

const sessions = [];

export function query({ prompt, options }) {
  const record = { options, env: Object.keys(process.env), prompts: [], models: [], efforts: [] };
  sessions.push(record);
  const save = () => {
    if (process.env.FAKE_SDK_RECORD) writeFileSync(process.env.FAKE_SDK_RECORD, JSON.stringify(sessions));
  };
  let model = options.model;

  async function* run() {
    let turn = 0;
    for await (const message of prompt) {
      turn += 1;
      record.prompts.push(message.message.content);
      record.models.push(model);
      save();
      if (process.env.FAKE_SDK_FAIL) throw new Error(process.env.FAKE_SDK_FAIL);
      yield { type: "system", subtype: "init", model, session_id: "s1" };
      const server = options.mcpServers?.vortis;
      if (server && turn === 1) {
        await rpc(server, { jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-06-18" } });
        await rpc(server, { jsonrpc: "2.0", method: "notifications/initialized" });
        const call = await rpc(server, {
          jsonrpc: "2.0",
          id: 2,
          method: "tools/call",
          params: { name: "echo", arguments: { text: "hi" } },
        });
        yield {
          type: "assistant",
          parent_tool_use_id: null,
          message: { content: [{ type: "tool_use", id: "t1", name: "mcp__vortis__echo", input: { text: "hi" } }] },
        };
        yield {
          type: "user",
          parent_tool_use_id: null,
          message: { content: [{ type: "tool_result", tool_use_id: "t1", content: call.result.content, is_error: call.result.isError }] },
        };
      }
      const text = turn === 1 ? "Gotovo." : `Odgovor ${turn}.`;
      yield { type: "stream_event", parent_tool_use_id: null, event: { type: "content_block_start" } };
      for (const chunk of [text.slice(0, 3), text.slice(3)]) {
        yield { type: "stream_event", parent_tool_use_id: null, event: { type: "content_block_delta", delta: { type: "text_delta", text: chunk } } };
      }
      yield { type: "assistant", parent_tool_use_id: null, message: { content: [{ type: "text", text }] } };
      yield {
        type: "result",
        subtype: "success",
        is_error: false,
        result: text,
        num_turns: 2,
        duration_ms: 5,
        usage: { input_tokens: 10, output_tokens: 4 },
      };
    }
  }

  const iterator = run();
  iterator.setModel = async (next) => {
    model = next;
  };
  iterator.applyFlagSettings = async (settings) => {
    record.efforts.push(settings.effortLevel);
    save();
  };
  iterator.interrupt = async () => {};
  return iterator;
}
