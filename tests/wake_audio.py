from __future__ import annotations

import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

RATE = 16000

POSITIVE = ["Hey Jarvis", "Hey Jarvis.", "Hey, Jarvis!", "hey jarvis"]
NEGATIVE = [
    "Hey Travis", "Hey there", "Service", "Harvest", "Hey Charles",
    "Jar of beans", "Have a nice day", "Thank you very much", "Hey, what is the weather today",
    "The startup company is growing", "Hey Siri",
    "Hey Google", "Mars is far", "Hello everyone and welcome back",
    "Hey Jared", "Davis", "Garbage", "Jarred peppers", "I heard the service was great",
]
MENTIONS = ["Okay Jarvis", "Jarvis startup", "Jarvis is a character in a movie"]
VOICES = ["Microsoft David Desktop", "Microsoft Zira Desktop"]
RATES = [-3, 0, 3]


def sapi_available() -> bool:
    if sys.platform != "win32":
        return False
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        "Add-Type -AssemblyName System.Speech; "
                        "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices().Count"],
                       capture_output=True, text=True)
    return r.returncode == 0 and r.stdout.strip().isdigit() and int(r.stdout.strip()) > 0


def synthesize(items: list[tuple[str, str, int, Path]]) -> None:
    lines = ["Add-Type -AssemblyName System.Speech",
             "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer",
             "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, "
             "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, "
             "[System.Speech.AudioFormat.AudioChannel]::Mono)"]
    for text, voice, rate, path in items:
        t = text.replace("'", "''")
        lines += [f"try {{ $s.SelectVoice('{voice}') }} catch {{}}",
                  f"$s.Rate = {rate}",
                  f"$s.SetOutputToWaveFile('{path}', $f)",
                  f"$s.Speak('{t}')",
                  "$s.SetOutputToNull()"]
    script = items[0][3].parent / "make.ps1"
    script.write_text("\n".join(lines), encoding="utf-8")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                   check=True, capture_output=True)


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def build(folder: Path) -> dict[str, list[np.ndarray]]:
    folder.mkdir(parents=True, exist_ok=True)
    items, labels = [], []
    for kind, texts in (("pos", POSITIVE), ("neg", NEGATIVE)):
        for i, text in enumerate(texts):
            for voice in VOICES:
                for rate in RATES:
                    p = folder / f"{kind}_{i}_{voice.split()[1]}_{rate}.wav"
                    items.append((text, voice, rate, p))
                    labels.append(kind)
    synthesize(items)
    out: dict[str, list[np.ndarray]] = {"pos": [], "neg": []}
    for (text, voice, rate, p), kind in zip(items, labels):
        if p.exists():
            out[kind].append(read_wav(p))
    return out


def noise(n: int, level: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.standard_normal(n) * level


def place(clip: np.ndarray, lead: float = 1.0, tail: float = 1.5, gain: float = 1.0,
          floor: float = 0.0, seed: int = 0) -> np.ndarray:
    pre = np.zeros(int(lead * RATE))
    post = np.zeros(int(tail * RATE))
    audio = np.concatenate([pre, clip.astype(np.float64) * gain, post])
    if floor:
        audio = audio + noise(audio.size, floor, seed)
    return np.clip(audio, -32768, 32767).astype(np.int16)
