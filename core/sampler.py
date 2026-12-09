import collections
import os
import sys
import threading
import time
import traceback


def start(seconds=20, delay=45):
    def run():
        time.sleep(delay)
        names = {t.ident: t.name for t in threading.enumerate()}
        leaf = collections.Counter()
        stack = collections.Counter()
        total = 0
        end = time.time() + seconds
        while time.time() < end:
            for tid, frame in sys._current_frames().items():
                if tid == threading.get_ident():
                    continue
                f = frame
                chain = []
                while f and len(chain) < 6:
                    chain.append(f"{os.path.basename(f.f_code.co_filename)}:{f.f_code.co_name}:{f.f_lineno}")
                    f = f.f_back
                if chain and any(k in chain[0] for k in ("wait", "sleep", "select", "acquire", "recv", "accept", "read", "get")):
                    continue
                leaf[(names.get(tid, str(tid)), chain[0])] += 1
                stack[(names.get(tid, str(tid)), " < ".join(chain[:4]))] += 1
            total += 1
            time.sleep(0.01)
        with open(os.path.expanduser("~/.vortis/profile.txt"), "w", encoding="utf-8") as fh:
            fh.write(f"samples={total}\n")
            for t in threading.enumerate():
                fh.write(f"native {t.native_id} {t.name}\n")
            for (n, c), v in leaf.most_common(25):
                fh.write(f"{v:5d} {n} {c}\n")
            fh.write("--\n")
            for (n, c), v in stack.most_common(15):
                fh.write(f"{v:5d} {n} {c}\n")

    threading.Thread(target=run, daemon=True, name="sampler").start()
