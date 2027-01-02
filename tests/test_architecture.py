import ast
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ("core", "providers", "memory")
UPPER = ("actions", "plugins", "gui", "dashboard", "main", "ui")
HARNESS = {("core.evalset.cases", "actions.file_controller"), ("core.evalset.tool_choice", "main"),
           ("providers._tests", "ui")}
MAX_CYCLE = 4
MAX_REACH = 0.075


def _modules() -> dict[str, Path]:
    files = [ROOT / "main.py", ROOT / "ui.py"]
    for top in CORE + ("actions", "plugins", "gui", "dashboard"):
        files += (ROOT / top).rglob("*.py")
    out = {}
    for path in files:
        if path.is_file():
            name = ".".join(path.relative_to(ROOT).with_suffix("").parts)
            out[name.removesuffix(".__init__")] = path
    return out


@lru_cache
def graph() -> dict[str, set[str]]:
    modules = _modules()

    def known(name: str) -> str:
        while name and name not in modules:
            name = name.rpartition(".")[0]
        return name

    edges = {}
    for name, path in modules.items():
        found = edges[name] = set()
        package = name if path.name == "__init__.py" else name.rpartition(".")[0]
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if isinstance(node, ast.Import):
                found.update(known(a.name) for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    parts = package.split(".")
                    parts = parts[:len(parts) - node.level + 1]
                    base = ".".join(parts + ([base] if base else []))
                found.update(known(f"{base}.{a.name}") for a in node.names)
        found -= {"", name}
    return edges


def reach(edges, start) -> set[str]:
    seen, todo = {start}, [start]
    while todo:
        for nxt in edges[todo.pop()]:
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return seen


def test_core_does_not_import_the_layers_above_it():
    bad = {(a, b) for a, targets in graph().items() if a.split(".")[0] in CORE
           for b in targets if b.split(".")[0] in UPPER}
    assert bad <= HARNESS, sorted(bad - HARNESS)


def test_modules_do_not_grow_together_again():
    edges = graph()
    reached = {name: reach(edges, name) for name in edges}
    cycle = max(({b for b in reached[a] if a in reached[b]} for a in edges), key=len)
    assert len(cycle) <= MAX_CYCLE, sorted(cycle)
    share = sum(map(len, reached.values())) / len(edges) ** 2
    assert share <= MAX_REACH, f"{share:.4f}"
