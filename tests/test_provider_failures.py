import asyncio
import contextlib
import json
import sys
import threading
import time
from types import ModuleType, SimpleNamespace

import pytest

from providers.llm_openai import OpenAICompatLLM


def model(**cfg):
    return OpenAICompatLLM({"base_url": "http://127.0.0.1:9/v1", "model": "llava", **cfg})


def failing(llm, error):
    def complete(*a, **k):
        raise error

    llm.complete = complete
    return llm


@pytest.mark.parametrize("error", [ConnectionError("All connection attempts failed"), TimeoutError("timed out"),
                                   RuntimeError("503 loading model"), RuntimeError("401 bad key")])
def test_a_passing_failure_is_not_saved_as_blindness(error):
    saved = []
    llm = failing(model(), error)
    with pytest.raises(type(error)):
        llm.ensure_vision_known(saved.append)
    assert saved == [] and llm.caps["vision"] is False

    llm.complete = lambda *a, **k: ("ok", [])
    assert llm.ensure_vision_known(saved.append) is True
    assert saved == [{"vision": "1", "vision_model": "llava"}]


@pytest.mark.parametrize("error", ["400 invalid content type", "500 image input is not supported",
                                   "404 No endpoints found that support image input"])
def test_a_refused_picture_is_saved_as_text_only(error):
    saved = []
    assert failing(model(), RuntimeError(error)).ensure_vision_known(saved.append) is False
    assert saved == [{"vision": "", "vision_model": "llava"}]


def test_probe_still_passes_when_only_the_picture_check_fails():
    llm = model()
    replies = [("ok", [])]

    def complete(*a, **k):
        if replies:
            return replies.pop()
        raise TimeoutError("timed out")

    llm.complete = complete
    ok, said = llm.probe()
    assert ok and "text only" not in said and not llm._vision_known


def stream(*frames):
    llm = model()

    @contextlib.asynccontextmanager
    async def opened(cl, body):
        async def lines():
            for f in frames:
                yield f

        yield SimpleNamespace(aiter_lines=lines)

    llm._open_stream = opened

    async def read():
        got = []
        async for event in llm.chat([{"role": "user", "content": "hi"}]):
            got.append(event)
        return got

    return asyncio.run(read())


TEXT = "data: " + json.dumps({"error": None, "choices": [{"delta": {"content": "Hi"}}]})


def test_error_frame_inside_a_stream_is_raised():
    with pytest.raises(RuntimeError, match="server overloaded"):
        stream(TEXT, "data: " + json.dumps({"error": {"message": "server overloaded"}}), "data: [DONE]")


def test_odd_frames_do_not_end_the_answer():
    assert stream(TEXT, "data: not json", "data: []", TEXT, "data: [DONE]") == [{"text": "Hi"}] * 2


def test_two_downloads_of_one_voice_do_not_break_each_other(tmp_path, monkeypatch):
    from providers import tts_piper

    fetched = []

    def download_voice(voice, folder):
        fetched.append(voice)
        for ext in (".onnx", ".onnx.json"):
            with open(folder / (voice + ext), "wb") as f:
                for _ in range(5):
                    f.write(b"x" * 100)
                    f.flush()
                    time.sleep(0.03)

    package, module = ModuleType("piper"), ModuleType("piper.download_voices")
    module.download_voice = download_voice
    monkeypatch.setitem(sys.modules, "piper", package)
    monkeypatch.setitem(sys.modules, "piper.download_voices", module)
    monkeypatch.setattr(tts_piper, "_VOICE_DIR", tmp_path)
    results = []

    def fetch():
        try:
            results.append(tts_piper.download("sr_RS-test").stat().st_size)
        except Exception as e:
            results.append(e)

    first, second = threading.Thread(target=fetch), threading.Thread(target=fetch)
    first.start()
    time.sleep(0.1)
    second.start()
    first.join(20)
    second.join(20)
    assert results == [500, 500] and fetched == ["sr_RS-test"]


def test_silence_at_warmup_does_not_choose_the_language():
    from providers.stt_whisper import WhisperSTT

    heard = [([], "en", 0.9), ([SimpleNamespace(text="Koliko je sati")], "sr", 0.5)]

    class Whisper:
        def transcribe(self, *a, **k):
            words, code, sure = heard.pop(0)
            return words, SimpleNamespace(language=code, language_probability=sure)

    stt = WhisperSTT({})
    stt._model = Whisper()

    async def go():
        await stt.warmup()
        assert len(heard) == 1 and not stt.detected_language
        await stt.transcribe(b"\1\0" * 16000)

    asyncio.run(go())
    assert stt.detected_language == "sr"
