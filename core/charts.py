"""Charts drawn from a small JSON description, in the HUD's colours."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

CHART_DIR = Path.home() / ".vortis" / "charts"
BLOCK = re.compile(r"```chart\s*\n(.*?)```", re.DOTALL)
PALETTE = ("#00d4ff", "#ff8a1f", "#3dff9a", "#ff4d6d", "#c08cff", "#ffe066")
BACKGROUND = "#03121a"
GRID = "#0e3442"
TEXT = "#bfefff"


def extract(text: str) -> tuple[str, list[dict]]:
    """The text without chart blocks, and the chart specs that parsed."""
    specs = []
    for raw in BLOCK.findall(text or ""):
        try:
            spec = json.loads(raw)
        except ValueError:
            continue
        if isinstance(spec, dict) and spec.get("series"):
            specs.append(spec)
    return BLOCK.sub("", text or "").strip(), specs


def render(spec: dict, path: Path | None = None) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    path = path or CHART_DIR / f"chart-{int(time.time() * 1000)}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    kind = str(spec.get("type") or "line").lower()
    fig, ax = plt.subplots(figsize=(9, 5.4), dpi=120)
    fig.patch.set_facecolor(BACKGROUND)
    ax.set_facecolor(BACKGROUND)
    for i, series in enumerate(spec.get("series") or []):
        color = PALETTE[i % len(PALETTE)]
        x = series.get("x") or list(range(len(series.get("y") or [])))
        y = series.get("y") or []
        name = series.get("name") or None
        if kind == "bar":
            width = 0.8 / max(1, len(spec["series"]))
            ax.bar([j + i * width for j in range(len(y))], y, width, label=name, color=color)
            ax.set_xticks([j + width * (len(spec["series"]) - 1) / 2 for j in range(len(y))])
            ax.set_xticklabels([str(v) for v in x])
        elif kind == "scatter":
            ax.scatter(x, y, label=name, color=color, s=18)
        else:
            ax.plot(x, y, label=name, color=color, linewidth=2)
    ax.set_title(str(spec.get("title") or ""), color=TEXT, fontsize=14, loc="left")
    ax.set_xlabel(str(spec.get("x_label") or ""), color=TEXT)
    ax.set_ylabel(str(spec.get("y_label") or ""), color=TEXT)
    ax.tick_params(colors=TEXT)
    ax.grid(True, color=GRID, linewidth=0.8)
    for side in ax.spines.values():
        side.set_color(GRID)
    if any(s.get("name") for s in spec.get("series") or []):
        legend = ax.legend(facecolor=BACKGROUND, edgecolor=GRID)
        for t in legend.get_texts():
            t.set_color(TEXT)
    fig.tight_layout()
    fig.savefig(path, facecolor=BACKGROUND)
    plt.close(fig)
    return path
