import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import sounddevice as sd

from core.wake_word import CHUNK, SAMPLE_RATE, Spotter


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--device", default=None)
    args = ap.parse_args()
    sp = Spotter()
    hits = []
    peak = 0.0
    start = time.monotonic()
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=CHUNK,
                        device=args.device) as stream:
        print(f"listening {args.seconds:.0f}s on {stream.device}", flush=True)
        while time.monotonic() - start < args.seconds:
            data, _ = stream.read(CHUNK)
            if sp.process(np.asarray(data[:, 0])):
                t = time.monotonic() - start
                hits.append(round(t, 1))
                print(f"{t:6.1f}s HEY JARVIS (score {sp.peak:.2f})", flush=True)
            peak = max(peak, sp.last_score)
    print(f"done: {len(hits)} detections at {hits}, highest frame score {peak:.2f}")


if __name__ == "__main__":
    main()
