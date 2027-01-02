from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from core.files import atomic_write

STATE = Path.home() / ".vortis" / "project.json"
BACKUPS = Path.home() / ".vortis" / "project_backups"
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "env", "dist", "build", ".idea",
             ".vs", ".vscode", "bin", "obj", ".mypy_cache", ".pytest_cache", "site-packages", ".next"}
CODE = {".py", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".cs", ".java", ".go", ".rs", ".cpp", ".c", ".h",
        ".html", ".css", ".gd", ".lua", ".kt", ".swift", ".dart", ".ipynb"}
CONFIG = {".json", ".yaml", ".yml", ".toml", ".ini", ".cfg"}
SECRET = re.compile(r"key|secret|token|password|passwd|credential|auth", re.I)
MAX_FILES = 4000
MAX_PARAMS = 400


@dataclass
class Param:
    n: int
    file: str
    line: int
    name: str
    value: object
    kind: str
    col: int = 0
    end_col: int = 0
    path: tuple = ()

    def label(self) -> str:
        return f"{self.n}. {self.name} = {self.value!r} ({self.file}:{self.line})"


def roots() -> list[Path]:
    home = Path.home()
    from core.user_dirs import folder
    found = [home / "workplace", home / "source" / "repos", folder("documents"), folder("desktop"),
             home / "projects", home / "dev", home / "code"]
    extra = os.environ.get("VORTIS_PROJECT_ROOTS", "")
    found += [Path(p).expanduser() for p in extra.split(os.pathsep) if p.strip()]
    return [p for p in found if p.is_dir()]


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def find(name: str, search: list[Path] | None = None) -> Path:
    raw = str(name or "").strip().strip('"')
    if not raw:
        last = last_project()
        if last:
            return last
        raise FileNotFoundError("which project?")
    p = Path(raw).expanduser()
    if p.is_dir():
        return p.resolve()
    want = _norm(raw)
    best, score = None, 0
    for root in search if search is not None else roots():
        try:
            level1 = [d for d in root.iterdir() if d.is_dir() and d.name not in SKIP_DIRS]
        except OSError:
            continue
        cands = list(level1)
        for d in level1:
            try:
                cands += [x for x in d.iterdir() if x.is_dir() and x.name not in SKIP_DIRS]
            except OSError:
                continue
        for d in cands:
            n = _norm(d.name)
            if not n:
                continue
            s = 100 if n == want else 60 if want in n else 40 if n in want and len(n) >= 4 else 0
            if not s:
                words = [w for w in re.split(r"\W+", raw.lower()) if len(w) >= 3]
                s = 10 * sum(1 for w in words if w in d.name.lower())
            if s > score or (s == score and best is not None and len(str(d)) < len(str(best))):
                best, score = d, s
    if not best or score < 20:
        raise FileNotFoundError(f"no project folder matches '{raw}'")
    return best.resolve()


def remember(folder: Path) -> None:
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        data = {}
        if STATE.exists():
            data = json.loads(STATE.read_text(encoding="utf-8"))
        recent = [str(folder)] + [x for x in data.get("recent", []) if x != str(folder)]
        atomic_write(STATE, json.dumps({"last": str(folder), "recent": recent[:10]}, indent=1))
    except Exception:
        pass


def last_project() -> Path | None:
    try:
        p = Path(json.loads(STATE.read_text(encoding="utf-8")).get("last") or "")
        return p if str(p) not in ("", ".") and p.is_dir() else None
    except Exception:
        return None


def recent() -> list[str]:
    try:
        return list(json.loads(STATE.read_text(encoding="utf-8")).get("recent") or [])
    except Exception:
        return []


def walk(folder: Path):
    n = 0
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for f in files:
            n += 1
            if n > MAX_FILES:
                return
            yield Path(root) / f


def overview(folder: Path) -> dict:
    files = []
    for p in walk(folder):
        if p.suffix.lower() in CODE | CONFIG or p.name.lower() in ("readme.md", "requirements.txt", "package.json"):
            try:
                files.append((p, p.stat().st_size))
            except OSError:
                continue
    rel = lambda p: str(p.relative_to(folder)).replace("\\", "/")
    names = {rel(p) for p, _ in files}
    entry = [n for n in sorted(names) if Path(n).name.lower() in
             ("main.py", "app.py", "run.py", "train.py", "server.py", "index.js", "index.ts", "main.ts",
              "program.cs", "main.go", "main.rs", "index.html", "manage.py", "__main__.py")]
    readme = ""
    for p, _ in files:
        if p.name.lower() == "readme.md" and p.parent == folder:
            readme = p.read_text(encoding="utf-8", errors="replace")[:1500]
    langs: dict[str, int] = {}
    for p, size in files:
        if p.suffix.lower() in CODE:
            langs[p.suffix.lower()] = langs.get(p.suffix.lower(), 0) + 1
    biggest = sorted((x for x in files if x[0].suffix.lower() in CODE), key=lambda x: -x[1])[:15]
    return {"folder": str(folder), "name": folder.name, "files": len(files), "languages": langs,
            "entry": entry[:8], "readme": readme, "biggest": [(rel(p), s) for p, s in biggest]}


def _const(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float, str, bool)) and node.value is not None:
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant) \
            and isinstance(node.operand.value, (int, float)):
        return -node.operand.value
    return None


def _py_params(path: Path, rel: str) -> list[Param]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, ValueError):
        return []
    out = []
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        value = getattr(node, "value", None)
        if len(targets) != 1 or not isinstance(targets[0], ast.Name) or value is None:
            continue
        name = targets[0].id
        v = _const(value)
        if v is None or not re.fullmatch(r"[A-Z][A-Z0-9_]*", name) or SECRET.search(name):
            continue
        if isinstance(v, str) and len(v) > 80:
            continue
        if value.lineno != value.end_lineno:
            continue
        out.append(Param(0, rel, value.lineno, name, v, "python", value.col_offset, value.end_col_offset))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "add_argument":
            flag = next((_const(a) for a in node.args if isinstance(_const(a), str)), None)
            for kw in node.keywords:
                v = _const(kw.value) if kw.arg == "default" else None
                if flag and v is not None and kw.value.lineno == kw.value.end_lineno and not SECRET.search(flag):
                    out.append(Param(0, rel, kw.value.lineno, flag, v, "argparse", kw.value.col_offset,
                                     kw.value.end_col_offset))
    return out


JS_CONST = re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Z][A-Z0-9_]*)\s*=\s*(-?\d+(?:\.\d+)?|true|false)\s*;?\s*$")


def _js_params(path: Path, rel: str) -> list[Param]:
    out = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for i, ln in enumerate(lines, 1):
        m = JS_CONST.match(ln)
        if m and not SECRET.search(m.group(1)):
            raw = m.group(2)
            v = raw == "true" if raw in ("true", "false") else (float(raw) if "." in raw else int(raw))
            out.append(Param(0, rel, i, m.group(1), v, "js", m.start(2), m.end(2)))
    return out


def _json_params(path: Path, rel: str) -> list[Param]:
    if path.stat().st_size > 200_000 or path.name.lower() in ("package-lock.json", "tsconfig.json"):
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    out = []

    def visit(obj, trail):
        if len(out) > 80 or len(trail) > 4:
            return
        if isinstance(obj, dict):
            for k, v in obj.items():
                if SECRET.search(str(k)):
                    continue
                if isinstance(v, (int, float, bool)) and not isinstance(v, str):
                    out.append(Param(0, rel, 0, ".".join(map(str, trail + [k])), v, "json", path=tuple(trail + [k])))
                elif isinstance(v, (dict, list)):
                    visit(v, trail + [k])
        elif isinstance(obj, list):
            for i, v in enumerate(obj[:20]):
                if isinstance(v, dict):
                    visit(v, trail + [i])

    visit(data, [])
    return out


def params(folder: Path) -> list[Param]:
    found: list[Param] = []
    for p in walk(folder):
        rel = str(p.relative_to(folder)).replace("\\", "/")
        ext = p.suffix.lower()
        try:
            if ext == ".py":
                found += _py_params(p, rel)
            elif ext in (".js", ".ts", ".mjs", ".jsx", ".tsx"):
                found += _js_params(p, rel)
            elif ext == ".json":
                found += _json_params(p, rel)
        except OSError:
            continue
        if len(found) >= MAX_PARAMS:
            break
    for i, prm in enumerate(found[:MAX_PARAMS], 1):
        prm.n = i
    return found[:MAX_PARAMS]


def pick(found: list[Param], which: str) -> Param:
    w = str(which or "").strip()
    if w.isdigit():
        for p in found:
            if p.n == int(w):
                return p
        raise KeyError(f"no parameter number {w}")
    exact = [p for p in found if p.name.lower() == w.lower() or p.name.lower().lstrip("-") == w.lower().lstrip("-")]
    if len(exact) == 1:
        return exact[0]
    near = exact or [p for p in found if w.lower().replace(" ", "_") in p.name.lower()]
    if len(near) == 1:
        return near[0]
    if not near:
        raise KeyError(f"no parameter called {w}")
    raise KeyError("several match: " + "; ".join(p.label() for p in near[:6]))


def coerce(old, raw):
    if isinstance(old, bool):
        s = str(raw).strip().lower()
        if s in ("true", "1", "yes", "on", "da"):
            return True
        if s in ("false", "0", "no", "off", "ne"):
            return False
        raise ValueError("this setting is true or false")
    if isinstance(old, int) and not isinstance(old, bool):
        f = float(str(raw).replace(",", "."))
        return int(f) if f.is_integer() else f
    if isinstance(old, float):
        return float(str(raw).replace(",", "."))
    return str(raw)


def _literal(value, kind: str) -> str:
    if isinstance(value, bool):
        return ("True" if value else "False") if kind in ("python", "argparse") else ("true" if value else "false")
    if isinstance(value, str):
        return repr(value) if kind in ("python", "argparse") else json.dumps(value)
    return repr(value)


def backup(folder: Path, rel: str) -> Path:
    src = folder / rel
    dst = BACKUPS / time.strftime("%Y%m%d-%H%M%S") / folder.name / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return dst


def set_param(folder: Path, prm: Param, raw) -> tuple[object, str]:
    path = folder / prm.file
    original = path.read_text(encoding="utf-8")
    new_value = coerce(prm.value, raw)
    if prm.kind == "json":
        data = json.loads(original)
        node = data
        for k in prm.path[:-1]:
            node = node[k]
        node[prm.path[-1]] = new_value
        indent = 2 if re.search(r"\n  \S", original) else 4 if re.search(r"\n    \S", original) else None
        updated = json.dumps(data, indent=indent, ensure_ascii=False) + ("\n" if original.endswith("\n") else "")
    else:
        lines = original.splitlines(keepends=True)
        ln = lines[prm.line - 1]
        raw_line = ln.encode("utf-8")
        start, end = prm.col, prm.end_col
        if prm.kind in ("python", "argparse"):
            lit = _literal(new_value, prm.kind).encode("utf-8")
            ln = (raw_line[:start] + lit + raw_line[end:]).decode("utf-8")
        else:
            ln = ln[:start] + _literal(new_value, prm.kind) + ln[end:]
        lines[prm.line - 1] = ln
        updated = "".join(lines)
        if prm.kind in ("python", "argparse"):
            ast.parse(updated)
    saved = backup(folder, prm.file)
    path.write_text(updated, encoding="utf-8")

    def undo() -> str:
        path.write_text(original, encoding="utf-8")
        return f"{prm.file} restored."

    try:
        from core import undo as undo_stack

        undo_stack.push_undo(f"set {prm.name} to {new_value!r} in {prm.file}", undo)
    except Exception:
        pass
    return new_value, str(saved)


def context(folder: Path, question: str = "", budget: int = 14_000) -> str:
    ov = overview(folder)
    parts = [f"Project {ov['name']} at {ov['folder']}: {ov['files']} files, languages "
             + ", ".join(f"{k}:{v}" for k, v in sorted(ov["languages"].items(), key=lambda kv: -kv[1])),
             "Entry points: " + (", ".join(ov["entry"]) or "none found")]
    if ov["readme"]:
        parts.append("README:\n" + ov["readme"])
    prm = params(folder)
    if prm:
        parts.append("Tunable parameters:\n" + "\n".join(p.label() for p in prm[:60]))
    words = [w for w in re.split(r"\W+", question.lower()) if len(w) > 3]
    ranked = []
    for rel, size in ov["biggest"]:
        score = sum(3 for w in words if w in rel.lower()) + (5 if rel in ov["entry"] else 0)
        ranked.append((score, rel))
    for _, rel in sorted(ranked, key=lambda x: -x[0])[:6]:
        if sum(len(p) for p in parts) > budget:
            break
        try:
            text = (folder / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        room = max(0, budget - sum(len(p) for p in parts))
        parts.append(f"--- {rel} ---\n{text[:min(room, 4000)]}")
    return "\n\n".join(parts)[:budget]


def open_in_editor(folder: Path, file: str = "", line: int = 0) -> str:
    target = folder / file if file else folder
    code = shutil.which("code") or shutil.which("code.cmd")
    if code:
        args = [code, str(folder)]
        if file:
            args += ["-g", f"{target}:{line or 1}"]
        try:
            subprocess.Popen(args, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return "VS Code"
        except OSError:
            pass
    from core.export import open_file

    return "the default app" if open_file(target) else ""
