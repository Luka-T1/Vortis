"""Tests for the Piper text-to-speech backend."""

from __future__ import annotations

import io
import sys
import types
import wave

import pytest

from vortis.speech._tts_discovery import TTS_BACKEND_ORDER, default_voice_for
from vortis.speech.piper_tts import DEFAULT_VOICE, PiperTTSBackend


class FakeVoice:
    loads: list[str] = []

    @classmethod
    def load(cls, model):
        cls.loads.append(str(model))
        return cls()

    def synthesize_wav(self, text, wav, syn_config=None):
        self.config = syn_config
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(22050)
        wav.writeframes(b"\x00\x00" * 22050)


@pytest.fixture
def fake_piper(monkeypatch):
    downloads: list[str] = []
    piper = types.ModuleType("piper")
    piper.PiperVoice = FakeVoice
    piper.SynthesisConfig = lambda **kw: types.SimpleNamespace(**kw)
    download = types.ModuleType("piper.download_voices")

    def download_voice(name, directory):
        downloads.append(name)
        (directory / f"{name}.onnx").write_bytes(b"model")
        (directory / f"{name}.onnx.json").write_text("{}")

    download.download_voice = download_voice
    monkeypatch.setitem(sys.modules, "piper", piper)
    monkeypatch.setitem(sys.modules, "piper.download_voices", download)
    FakeVoice.loads = []
    return downloads


def test_serbian_voice_is_the_default():
    assert TTS_BACKEND_ORDER[0] == "piper"
    assert (
        default_voice_for("piper") == DEFAULT_VOICE == "sr_RS-serbski_institut-medium"
    )


def test_downloads_once_and_returns_wav(tmp_path, fake_piper):
    backend = PiperTTSBackend(directory=tmp_path)
    assert backend.health()
    first = backend.synthesize(
        "Zdravo, ja sam Jarvis.", voice_id="bm_george", speed=1.25
    )
    backend.synthesize("Opet.")

    assert fake_piper == [DEFAULT_VOICE]
    assert len(FakeVoice.loads) == 1
    assert first.format == "wav"
    assert first.voice_id == DEFAULT_VOICE
    assert first.sample_rate == 22050
    assert first.duration_seconds == pytest.approx(1.0)
    with wave.open(io.BytesIO(first.audio), "rb") as wav:
        assert wav.getnframes() == 22050
    assert backend.available_voices() == [DEFAULT_VOICE]


def test_unhealthy_without_package(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "piper", None)
    assert PiperTTSBackend(directory=tmp_path).health() is False
