from __future__ import annotations

import textwrap
import time
from pathlib import Path

from core.charts import BACKGROUND, GRID, PALETTE, TEXT

IMAGE_DIR = Path.home() / ".vortis" / "images"
MAX_NODES = 12


def _clean(nodes, edges) -> tuple[list[str], list[tuple[int, int, str]]]:
    names: list[str] = []
    for n in nodes or []:
        label = " ".join(str(n.get("label") if isinstance(n, dict) else n).split())[:80]
        if label and label not in names:
            names.append(label)
    names = names[:MAX_NODES]
    out = []
    for e in edges or []:
        if isinstance(e, dict):
            a, b, lab = e.get("from"), e.get("to"), e.get("label", "")
        elif isinstance(e, (list, tuple)) and len(e) >= 2:
            a, b, lab = e[0], e[1], e[2] if len(e) > 2 else ""
        else:
            continue
        a, b = " ".join(str(a).split()), " ".join(str(b).split())
        if a in names and b in names and a != b:
            out.append((names.index(a), names.index(b), " ".join(str(lab or "").split())[:40]))
    if not names:
        raise ValueError("the diagram has no boxes")
    return names, out


def layout(n: int, edges: list[tuple[int, int, str]]) -> list[tuple[float, float]]:
    level = [0] * n
    for _ in range(n):
        changed = False
        for a, b, _l in edges:
            if level[b] < level[a] + 1 and level[a] + 1 < n:
                level[b] = level[a] + 1
                changed = True
        if not changed:
            break
    cols: dict[int, list[int]] = {}
    for i, lv in enumerate(level):
        cols.setdefault(lv, []).append(i)
    ncols = max(cols) + 1
    pos = [(0.0, 0.0)] * n
    for lv, members in cols.items():
        x = (lv + 0.5) / ncols
        for k, i in enumerate(members):
            pos[i] = (x, 1 - (k + 0.5) / len(members))
    return pos


def _draw(ax, names, edges, pos, shown: int, title: str) -> None:
    from matplotlib.patches import FancyBboxPatch

    ax.clear()
    ax.set_facecolor(BACKGROUND)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title(title, color=TEXT, loc="left", fontsize=13)
    w = min(0.2, 0.68 / max(1, len({round(p[0], 3) for p in pos})))
    h = min(0.16, 0.8 / max(1, max(sum(1 for p in pos if round(p[0], 3) == round(q[0], 3)) for q in pos)))
    def edge(p, q):
        dx, dy = q[0] - p[0], q[1] - p[1]
        t = min((w / 2 + 0.01) / abs(dx) if dx else 9, (h / 2 + 0.01) / abs(dy) if dy else 9)
        return p[0] + dx * t, p[1] + dy * t

    for a, b, lab in edges:
        if a >= shown or b >= shown:
            continue
        start, end = edge(pos[a], pos[b]), edge(pos[b], pos[a])
        ax.annotate("", xy=end, xytext=start,
                    arrowprops={"arrowstyle": "-|>", "color": PALETTE[1] if lab else "#6fb6cc", "lw": 1.8})
        if lab:
            ax.text((start[0] + end[0]) / 2, (start[1] + end[1]) / 2 + 0.025, lab, color=PALETTE[1],
                    fontsize=8, ha="center", bbox={"facecolor": BACKGROUND, "edgecolor": "none", "pad": 1})
    for i, name in enumerate(names[:shown]):
        x, y = pos[i]
        color = PALETTE[i % len(PALETTE)]
        ax.add_patch(FancyBboxPatch((x - w / 2, y - h / 2), w, h, boxstyle="round,pad=0.01",
                                    facecolor=BACKGROUND, edgecolor=color, linewidth=2))
        ax.text(x, y, "\n".join(textwrap.wrap(name, 14, break_long_words=False)[:4]), color=TEXT, fontsize=9, ha="center", va="center")


def render(nodes, edges=None, title: str = "", animate: bool = True) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from PIL import Image

    names, links = _clean(nodes, edges)
    pos = layout(len(names), links)
    fig, ax = plt.subplots(figsize=(8, 4.8), dpi=90)
    fig.patch.set_facecolor(BACKGROUND)
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = int(time.time() * 1000)
    try:
        if not animate or len(names) < 2:
            _draw(ax, names, links, pos, len(names), title)
            path = IMAGE_DIR / f"diagram-{stamp}.png"
            fig.savefig(path, facecolor=BACKGROUND)
            return path
        frames = []
        for shown in range(1, len(names) + 1):
            _draw(ax, names, links, pos, shown, title)
            fig.canvas.draw()
            frames.append(Image.fromarray(np.asarray(fig.canvas.buffer_rgba())).convert("P", palette=Image.ADAPTIVE))
        path = IMAGE_DIR / f"diagram-{stamp}.gif"
        durations = [1300] * (len(frames) - 1) + [6000]
        frames[0].save(path, save_all=True, append_images=frames[1:], duration=durations, loop=0)
        return path
    finally:
        plt.close(fig)
