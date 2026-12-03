from __future__ import annotations

import math
import re
import subprocess
import time
import webbrowser
from pathlib import Path
from urllib.parse import quote

from core import safe_expr
from core.charts import BACKGROUND, GRID, PALETTE, TEXT, render

IMAGE_DIR = Path.home() / ".vortis" / "images"
AGENT = "Vortis/1.0 (local voice assistant)"
OPENVERSE = "https://api.openverse.org/v1/images/"
MAX_POINTS = 600


def _range(a, b) -> tuple[float, float]:
    lo, hi = float(a if a is not None else -10), float(b if b is not None else 10)
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
        raise ValueError("the range must go from a smaller to a larger number")
    return lo, hi


def function_spec(expressions: str, x_from=None, x_to=None, title: str = "", points: int = 300) -> dict:
    lo, hi = _range(x_from, x_to)
    n = max(20, min(MAX_POINTS, int(points or 300)))
    xs = [lo + (hi - lo) * i / (n - 1) for i in range(n)]
    series = []
    for text in _parts(expressions)[:5]:
        f = safe_expr.compile_expr(text, ("x",))
        ys = []
        for x in xs:
            try:
                ys.append(round(f(x=x), 6))
            except (ValueError, ZeroDivisionError, OverflowError):
                ys.append(float("nan"))
        series.append({"name": text.strip(), "x": [round(x, 6) for x in xs], "y": ys})
    if not series:
        raise ValueError("no formula given")
    return {"type": "line", "title": title or "y = " + series[0]["name"], "x_label": "x", "series": series}


def _parts(expressions: str) -> list[str]:
    out = []
    for p in re.split(r"[;|]", safe_expr.normalize(expressions or "")):
        p = p.strip()
        m = re.match(r"^(?:y|f\(x\))\s*=(.+)$", p)
        if m and not re.search(r"\by\b", m.group(1)):
            p = m.group(1).strip()
        if p:
            out.append(p)
    return out[:6]


def is_surface(expressions: str) -> bool:
    return any("=" in p or re.search(r"\by\b", p) for p in _parts(expressions))


def contour_groups(expressions: str) -> list[tuple[str, list[float]]]:
    groups: dict[str, list[float]] = {}
    for part in _parts(expressions):
        lhs, _, rhs = part.partition("=")
        lhs = lhs.strip()
        if lhs.lower().startswith(("z", "f(x,y)", "f(x, y)")) and rhs and re.search(r"\b[xy]\b", rhs):
            lhs, rhs = rhs, ""
        safe_expr.compile_expr(lhs, ("x", "y"))
        levels = groups.setdefault(lhs, [])
        if rhs.strip():
            levels.append(safe_expr.compile_expr(rhs, ())())
    if not groups:
        raise ValueError("no formula given")
    return list(groups.items())


def plot_contour(expressions: str, x_from=None, x_to=None, title: str = "") -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    lo, hi = _range(x_from, x_to)
    groups = contour_groups(expressions)
    xs = np.linspace(lo, hi, 161)
    gx, gy = np.meshgrid(xs, xs)
    fig, ax = plt.subplots(figsize=(6.4, 5.6), dpi=90)
    fig.patch.set_facecolor(BACKGROUND)
    ax.set_facecolor(BACKGROUND)
    for spine in ax.spines.values():
        spine.set_color(GRID)
    ax.grid(True, color=GRID, linewidth=0.5)
    ax.tick_params(colors=TEXT)
    ax.set_xlabel("x", color=TEXT)
    ax.set_ylabel("y", color=TEXT)
    for i, (expr, levels) in enumerate(groups):
        f = safe_expr.compile_expr(expr, ("x", "y"))
        z = np.full(gx.shape, np.nan)
        for idx in np.ndindex(gx.shape):
            try:
                z[idx] = f(x=float(gx[idx]), y=float(gy[idx]))
            except (ValueError, ZeroDivisionError, OverflowError):
                pass
        finite = z[np.isfinite(z)]
        if not finite.size:
            raise ValueError(f"{expr} has no real values between {lo:g} and {hi:g}")
        lv = sorted(set(levels)) or 10
        if len(groups) == 1:
            if not levels:
                ax.contourf(gx, gy, z, levels=24, cmap="viridis", alpha=0.35)
            cs = ax.contour(gx, gy, z, levels=lv, cmap="cool", linewidths=1.6)
        else:
            cs = ax.contour(gx, gy, z, levels=lv, colors=PALETTE[i % len(PALETTE)], linewidths=1.6)
        ax.clabel(cs, inline=True, fontsize=8, fmt="%g", colors=TEXT)
    ax.set_aspect("equal")
    ax.set_title(title or "Level curves of " + groups[0][0], color=TEXT, loc="left")
    fig.tight_layout()
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    path = IMAGE_DIR / f"contour-{int(time.time() * 1000)}.png"
    fig.savefig(path, facecolor=BACKGROUND)
    plt.close(fig)
    return path


def check_function(expressions: str) -> None:
    if is_surface(expressions):
        contour_groups(expressions)
        return
    parts = _parts(expressions)
    if not parts:
        raise ValueError("no formula given")
    for p in parts:
        safe_expr.compile_expr(p, ("x",))


def plot_function(expressions: str, x_from=None, x_to=None, title: str = "") -> Path:
    if is_surface(expressions):
        return plot_contour(expressions, x_from, x_to, title)
    return render(function_spec(expressions, x_from, x_to, title))


def animate_function(expression: str, x_from=None, x_to=None, seconds: float = 4.0,
                     title: str = "", fps: int = 12) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from PIL import Image

    lo, hi = _range(x_from, x_to)
    f = safe_expr.compile_expr(expression, ("x", "t"))
    frames_n = max(8, min(60, int(float(seconds or 4.0) * fps)))
    xs = np.linspace(lo, hi, 240)

    def sample(t):
        out = []
        for x in xs:
            try:
                out.append(f(x=float(x), t=t))
            except (ValueError, ZeroDivisionError, OverflowError):
                out.append(float("nan"))
        return np.array(out)

    times = [2 * math.pi * i / frames_n for i in range(frames_n)]
    data = [sample(t) for t in times]
    finite = np.concatenate([d[np.isfinite(d)] for d in data]) if data else np.array([0.0])
    ymin, ymax = (float(finite.min()), float(finite.max())) if finite.size else (-1.0, 1.0)
    pad = max(1e-6, (ymax - ymin) * 0.1)
    fig, ax = plt.subplots(figsize=(7.2, 4.2), dpi=80)
    fig.patch.set_facecolor(BACKGROUND)
    ax.set_facecolor(BACKGROUND)
    ax.set_xlim(lo, hi)
    ax.set_ylim(ymin - pad, ymax + pad)
    ax.grid(True, color=GRID)
    ax.tick_params(colors=TEXT)
    for side in ax.spines.values():
        side.set_color(GRID)
    ax.set_title(title or expression, color=TEXT, loc="left")
    (line,) = ax.plot(xs, data[0], color=PALETTE[0], linewidth=2.2)
    fig.tight_layout()
    images = []
    for d in data:
        line.set_ydata(d)
        fig.canvas.draw()
        images.append(Image.fromarray(np.asarray(fig.canvas.buffer_rgba())).convert("P", palette=Image.ADAPTIVE))
    plt.close(fig)
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    path = IMAGE_DIR / f"anim-{int(time.time() * 1000)}.gif"
    images[0].save(path, save_all=True, append_images=images[1:], duration=int(1000 / fps), loop=0)
    return path


def find_image(query: str) -> tuple[Path, str]:
    import httpx

    headers = {"User-Agent": AGENT}
    with httpx.Client(timeout=httpx.Timeout(12.0), headers=headers, follow_redirects=True) as cl:
        results = []
        for attempt in range(3):
            r = cl.get(OPENVERSE, params={"q": query, "page_size": 8, "mature": "false"})
            if r.status_code == 200:
                results = r.json().get("results") or []
                break
            time.sleep(1.5 * (attempt + 1))
        for item in results:
            for url in (item.get("url"), item.get("thumbnail")):
                if not url:
                    continue
                try:
                    body = cl.get(url)
                except httpx.HTTPError:
                    continue
                kind = body.headers.get("content-type", "")
                if body.status_code != 200 or len(body.content) < 4000 or not kind.startswith("image/"):
                    continue
                IMAGE_DIR.mkdir(parents=True, exist_ok=True)
                slug = re.sub(r"\W+", "-", query.lower()).strip("-")[:40] or "image"
                ext = ".png" if "png" in kind else ".jpg"
                path = IMAGE_DIR / f"{slug}-{int(time.time())}{ext}"
                path.write_bytes(body.content)
                return path, str(item.get("title") or query)
    raise LookupError(f"no picture found for {query}")


def open_in_paint(path: Path) -> None:
    subprocess.Popen(["mspaint.exe", str(path)])


def open_image_search(query: str) -> None:
    webbrowser.open(f"https://www.bing.com/images/search?q={quote(query)}")
