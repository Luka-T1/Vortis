import asyncio
from types import SimpleNamespace

from providers.base import FunctionCall
from providers.engine_pipeline import _MAX_TOOL_ROUNDS, PipelineEngine

CONFIG = SimpleNamespace(system_instruction="", tools=[{"function_declarations": [
    {"name": "look", "description": "Looks.", "parameters": {"type": "OBJECT", "properties": {}}}]}])


class Model:
    caps = {"tools": True, "tool_format": "openai", "vision": True}
    model = "fake"

    def __init__(self, reply, pause=0.0):
        self.reply, self.pause, self.seen, self.tools = reply, pause, [], []

    async def chat(self, messages, tools=None, **kw):
        self.seen.append([dict(m) for m in messages])
        self.tools.append(bool(tools))
        for event in self.reply(len(self.seen)):
            await asyncio.sleep(self.pause)
            yield event


def call(n=1):
    return {"tool_calls": [FunctionCall(f"c{n}", "look", {"n": n})]}


def answer(n=1):
    return [SimpleNamespace(id=f"c{n}", name="look", response={"result": "seen"})]


def user(text):
    return {"role": "user", "parts": [{"text": text}]}


def roles(messages):
    return [m["role"] for m in messages]


def play(model, scene):
    out = []

    async def go():
        engine = PipelineEngine(model, config=CONFIG, log=lambda m: None)

        async def listen():
            async for msg in engine.receive():
                if msg.tool_call:
                    out.append(msg.tool_call.function_calls[0].id)
                sc = msg.server_content
                if sc and sc.output_transcription:
                    out.append(sc.output_transcription.text)
                if sc and sc.turn_complete:
                    out.append("END")

        async def until(ready, limit=5.0):
            end = asyncio.get_running_loop().time() + limit
            while not ready() and asyncio.get_running_loop().time() < end:
                await asyncio.sleep(0.01)
            assert ready(), out

        ears = asyncio.create_task(listen())
        await scene(engine, out, until)
        await asyncio.sleep(0.15)
        await engine.close()
        ears.cancel()
        return engine

    return asyncio.run(go()), out


def test_model_that_never_stops_calling_tools_is_ended():
    model = Model(lambda n: [call(n)])

    async def scene(engine, out, until):
        await engine.send_client_content(turns=user("go"))
        for n in range(1, _MAX_TOOL_ROUNDS + 1):
            await until(lambda: f"c{n}" in out)
            await engine.send_tool_response(function_responses=answer(n))
        await until(lambda: "END" in out)

    _, out = play(model, scene)
    assert model.tools == [True] * (_MAX_TOOL_ROUNDS + 1) + [False]
    assert out[-2].startswith("I could not finish") and out.count("END") == 1


def test_message_during_a_tool_waits_for_its_result():
    model = Model(lambda n: [call()] if n == 1 else [{"text": "Done."}])

    async def scene(engine, out, until):
        await engine.send_client_content(turns=user("first"))
        await until(lambda: "c1" in out)
        await engine.send_client_content(turns=user("second"))
        await asyncio.sleep(0.05)
        await engine.send_tool_response(function_responses=answer())
        await until(lambda: "END" in out)

    _, out = play(model, scene)
    assert [roles(m) for m in model.seen] == [["user"], ["user", "assistant", "tool", "user"]]
    assert model.seen[1][-1]["content"] == "second"
    assert out == ["c1", "Done.", "END"]


def test_picture_after_a_tool_gets_one_answer():
    model = Model(lambda n: [call()] if n == 1 else [{"text": f"Answer {n}."}])

    async def scene(engine, out, until):
        await engine.send_client_content(turns=user("what is on screen"))
        await until(lambda: "c1" in out)
        await engine.send_tool_response(function_responses=answer())
        await engine.send_client_content(turns=user("picture"))
        await until(lambda: "END" in out)

    _, out = play(model, scene)
    assert out == ["c1", "Answer 2.", "END"]
    assert model.seen[1][-1]["content"] == "picture"


def test_message_sent_during_an_answer_is_still_answered():
    model = Model(lambda n: [{"text": f"Answer {n}."}], pause=0.05)

    async def scene(engine, out, until):
        await engine.send_client_content(turns=user("one"))
        await asyncio.sleep(0.02)
        await engine.send_client_content(turns=user("two"))
        await until(lambda: out.count("END") == 2)

    _, out = play(model, scene)
    assert out == ["Answer 1.", "END", "Answer 2.", "END"]


def test_cut_answer_ends_its_turn_and_stays_in_the_conversation():
    model = Model(lambda n: [{"text": "The first sentence is here. "}] + [{"text": "More. "}] * 50, pause=0.03)

    async def scene(engine, out, until):
        await engine.send_client_content(turns=user("one"))
        await until(lambda: out)
        engine.interrupt()
        engine.interrupt()
        await until(lambda: "END" in out)

    engine, out = play(model, scene)
    assert out.count("END") == 1 and len(model.seen) == 1
    assert roles(engine._history) == ["user", "assistant"]
    assert engine._history[1]["content"].startswith("The first sentence is here.")


def test_message_waiting_behind_a_cut_answer_is_answered_once():
    model = Model(lambda n: [{"text": "The first sentence is here. "}] + [{"text": "More. "}] * 50 if n == 1
                  else [{"text": "Second."}], pause=0.03)

    async def scene(engine, out, until):
        await engine.send_client_content(turns=user("one"))
        await until(lambda: out)
        await engine.send_client_content(turns=user("two"))
        engine.interrupt()
        await until(lambda: out.count("END") == 2)

    _, out = play(model, scene)
    assert out[-3:] == ["END", "Second.", "END"] and len(model.seen) == 2
    assert roles(model.seen[1]) == ["user", "assistant", "user"]
