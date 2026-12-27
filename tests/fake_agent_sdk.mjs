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
  if (options.resume === "gone") throw new Error("No conversation found with session ID: gone");
  const session_id = options.resume || `kept-${sessions.length + 1}`;
  const record = { options: { ...options, mcpServers: Object.keys(options.mcpServers || {}) }, prompts: [], models: [], tools: [] };
  sessions.push(record);
  const save = () => {
    if (process.env.FAKE_SDK_RECORD) writeFileSync(process.env.FAKE_SDK_RECORD, JSON.stringify(sessions));
  };
  let model = options.model;
  const delta = (text) => ({ type: "stream_event", parent_tool_use_id: null, event: { type: "content_block_delta", delta: { type: "text_delta", text } } });
  const start = { type: "stream_event", parent_tool_use_id: null, event: { type: "content_block_start" } };

  async function* run() {
    for await (const message of prompt) {
      const text = message.message.content;
      record.prompts.push(text);
      record.models.push(model);
      save();
      const server = options.mcpServers.mark;
      if (text.includes("open")) {
        await rpc(server, { jsonrpc: "2.0", id: 1, method: "initialize", params: {} });
        const listed = await rpc(server, { jsonrpc: "2.0", id: 2, method: "tools/list" });
        record.tools = listed.result.tools.map((t) => t.name);
        save();
        yield start;
        yield delta("Opening. ");
        const call = await rpc(server, { jsonrpc: "2.0", id: 3, method: "tools/call", params: { name: "open_app", arguments: { app_name: "Notepad" } } });
        const got = call.result.content[0].text;
        yield start;
        yield delta(`Result: ${got}.`);
        yield { type: "result", subtype: "success", is_error: false, session_id, result: "" };
      } else {
        yield start;
        yield delta("Hello, ");
        yield delta("there.");
        yield { type: "result", subtype: "success", is_error: false, session_id, result: "" };
      }
    }
  }
  const it = run();
  it.setModel = async (m) => { model = m; };
  it.applyFlagSettings = async () => {};
  it.interrupt = async () => {};
  return it;
}
