"""Piper text-to-speech: fast local neural voices, including English and Serbian.

Voices are downloaded once into ``~/.vortis/voices`` and synthesized on the
CPU, so speech keeps working without any account or network connection.
"""

from __future__ import annotations

import io
import re
import threading
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional

from vortis.core.config import get_config_dir
from vortis.core.registry import TTSRegistry
from vortis.speech.tts import TTSBackend, TTSResult

DEFAULT_VOICE = "en_US-lessac-medium"
VOICE_PATTERN = re.compile(
    r"^[a-z]{2,3}_[A-Z]{2}-[A-Za-z0-9_]+-(x_low|low|medium|high)$"
)


def voices_dir() -> Path:
    return get_config_dir() / "voices"


@TTSRegistry.register("piper")
class PiperTTSBackend(TTSBackend):
    """Piper voices running locally on the CPU."""

    backend_id = "piper"

    def __init__(self, *, directory: Optional[Path] = None) -> None:
        self._dir = Path(directory) if directory else voices_dir()
        self._voices: Dict[str, Any] = {}
        self._lock = threading.Lock()

    def health(self) -> bool:
        try:
            import piper  # noqa: F401
        except ImportError:
            return False
        return True

    def available_voices(self) -> List[str]:
        if not self._dir.is_dir():
            return [DEFAULT_VOICE]
        found = sorted(p.stem for p in self._dir.glob("*.onnx"))
        return found or [DEFAULT_VOICE]

    def voice(self, voice_id: str = "") -> Any:
        name = voice_id if VOICE_PATTERN.match(voice_id or "") else DEFAULT_VOICE
        with self._lock:
            loaded = self._voices.get(name)
            if loaded is not None:
                return loaded
            from piper import PiperVoice

            model = self._dir / f"{name}.onnx"
            if not model.exists() or not Path(f"{model}.json").exists():
                from piper.download_voices import download_voice

                self._dir.mkdir(parents=True, exist_ok=True)
                download_voice(name, self._dir)
            loaded = PiperVoice.load(model)
            self._voices[name] = loaded
            return loaded

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str = "",
        speed: float = 1.0,
        output_format: str = "wav",
    ) -> TTSResult:
        from piper import SynthesisConfig

        voice = self.voice(voice_id)
        config = SynthesisConfig(length_scale=1.0 / max(0.5, min(speed or 1.0, 2.0)))
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            voice.synthesize_wav(text, wav, syn_config=config)
        audio = buffer.getvalue()
        with wave.open(io.BytesIO(audio), "rb") as wav:
            rate = wav.getframerate()
            duration = wav.getnframes() / float(rate or 1)
        return TTSResult(
            audio=audio,
            format="wav",
            duration_seconds=duration,
            voice_id=voice_id if VOICE_PATTERN.match(voice_id or "") else DEFAULT_VOICE,
            sample_rate=rate,
        )


__all__ = ["DEFAULT_VOICE", "PiperTTSBackend", "voices_dir"]
