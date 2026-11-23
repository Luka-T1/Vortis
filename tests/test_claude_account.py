import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from providers.llm_claude_account import ClaudeAccountLLM, transcript

FAKE = Path(__file__).with_name("fake_agent_sdk.mjs").as_uri()
TOOLS = [{"name": "open_app", "description": "Open an app",
          "input_schema": {"type": "object", "properties": {"app_name": {"type": "string"}}}}]


class ClaudeAccountTest(unittest.TestCase):
    def setUp(self):
        self.record = Path(tempfile.mkdtemp()) / "record.json"
        os.environ["CLAUDE_RUNNER_SDK"] = FAKE
        os.environ["FAKE_SDK_RECORD"] = str(self.record)
        self.llm = ClaudeAccountLLM({})

    def tearDown(self):
        self.llm.close()

    def sessions(self):
        return json.loads(self.record.read_text())

    async def collect(self, messages):
        texts, calls = [], []
        async for ev in self.llm.chat(messages, TOOLS):
            if ev.get("text"):
                texts.append(ev["text"])
            calls.extend(ev.get("tool_calls") or [])
        return "".join(texts), calls

    def test_streams_text_and_keeps_session(self):
        async def go():
            msgs = [{"role": "system", "content": "Ti si Jarvis."},
                    {"role": "user", "content": "zdravo"}]
            text, calls = await self.collect(msgs)
            self.assertEqual(text, "Zdravo, Luka.")
            self.assertEqual(calls, [])
            msgs += [{"role": "assistant", "content": text},
                     {"role": "user", "content": "kako si"}]
            await self.collect(msgs)
        asyncio.run(go())
        sessions = self.sessions()
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["prompts"], ["zdravo", "kako si"])
        self.assertEqual(sessions[0]["options"]["systemPrompt"], "Ti si Jarvis.")
        self.assertEqual(sessions[0]["options"]["permissionMode"], "dontAsk")

    def test_tool_call_round_trip(self):
        async def go():
            msgs = [{"role": "system", "content": "Ti si Jarvis."},
                    {"role": "user", "content": "otvori beležnicu"}]
            text, calls = await self.collect(msgs)
            self.assertEqual(text, "Otvaram. ")
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0].name, "open_app")
            self.assertEqual(calls[0].args, {"app_name": "Notepad"})
            msgs += [{"role": "assistant", "content": None,
                      "tool_calls": [{"id": calls[0].id, "type": "function",
                                      "function": {"name": "open_app", "arguments": "{}"}}]},
                     {"role": "tool", "tool_call_id": calls[0].id, "name": "open_app",
                      "content": "done"}]
            text, calls = await self.collect(msgs)
            self.assertEqual(text, "\n\nRezultat: done.")
            self.assertEqual(calls, [])
        asyncio.run(go())
        self.assertEqual(self.sessions()[0]["tools"], ["open_app"])

    def test_new_session_carries_history(self):
        async def go():
            await self.collect([{"role": "user", "content": "zdravo"}])
            self.llm._session = ""
            await self.collect([{"role": "user", "content": "zdravo"},
                                {"role": "assistant", "content": "Zdravo, Luka."},
                                {"role": "user", "content": "kako si"}])
        asyncio.run(go())
        prompt = self.sessions()[1]["prompts"][0]
        self.assertIn("User: zdravo", prompt)
        self.assertTrue(prompt.endswith("kako si"))

    def test_complete_answers_once(self):
        text, calls = self.llm.complete([{"role": "system", "content": "x"},
                                         {"role": "user", "content": "zdravo"}], timeout=30)
        self.assertEqual(text, "Zdravo, Luka.")
        self.assertEqual(calls, [])

    def test_complete_returns_tool_calls(self):
        tools = [{"type": "function", "function": {"name": "open_app", "description": "d",
                                                    "parameters": {"type": "object", "properties": {}}}}]
        text, calls = self.llm.complete([{"role": "user", "content": "otvori"}], tools, timeout=30)
        self.assertEqual([c.name for c in calls], ["open_app"])
        again, _ = self.llm.complete([{"role": "user", "content": "zdravo"}], timeout=30)
        self.assertEqual(again, "Zdravo, Luka.")

    def test_named_session_stays_warm(self):
        self.llm.prewarm("think", "sys")
        a, _ = self.llm.complete([{"role": "user", "content": "zdravo"}], timeout=30,
                                 session="think", model="sonnet", effort="medium")
        b, _ = self.llm.complete([{"role": "user", "content": "zdravo"}], timeout=30,
                                 session="think", model="opus")
        self.assertEqual((a, b), ("Zdravo, Luka.", "Zdravo, Luka."))
        think = [s for s in self.sessions() if s["options"].get("systemPrompt") == "sys"]
        self.assertEqual(len(think), 1)
        self.assertEqual(think[0]["models"], ["sonnet", "opus"])

    def test_model_routing(self):
        self.assertEqual(self.llm.choose("koliko je sati")[0], "sonnet")
        self.assertEqual(self.llm.choose("izračunaj silu na krilu")[0], "opus")

    def test_transcript(self):
        out = transcript([{"role": "user", "content": [{"type": "text", "text": "a"}]},
                          {"role": "tool", "name": "x", "content": "y"}])
        self.assertIn("User: a", out)
        self.assertIn("[tool x] y", out)


if __name__ == "__main__":
    unittest.main()
