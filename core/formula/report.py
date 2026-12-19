from __future__ import annotations

import textwrap
import time
from pathlib import Path

from core.formula import calc as calclib, limits as limitlib, parts, setup as setups
from core.formula.calc_base import NOT_RELIABLE, Result, fmt, geometry_origin, origin_of

PAGE_W, PAGE_H, MARGIN = 595.0, 842.0, 40.0


def folder_for(home: Path | None = None) -> Path:
    return Path(home or setups.HOME) / "reports"


def result_blocks(res: Result) -> list:
    blocks = [("h1", res.title), ("p", f"Datum: {time.strftime('%Y-%m-%d %H:%M')}")]
    if not res.reliable:
        blocks.append(("alert", f"{NOT_RELIABLE.upper()}: " + "; ".join(res.reasons) + "."))
    blocks += [("h2", "Formula"), ("p", res.formula), ("p", f"Izvor (na nivou poglavlja): {res.reference}"),
               ("h2", "Ulazi"),
               ("table", ["Ulaz", "Vrednost", "Jedinica", "Poreklo", "Tipičan opseg"],
                [[v.name, fmt(v.value), v.unit, v.origin,
                  f"{v.typ[0]:g} do {v.typ[1]:g} ({v.typ_src})" if v.typ else "—"] for v in res.inputs]),
               ("h2", "Rezultati"),
               ("table", ["Veličina", "Vrednost", "Jedinica", "Tipičan opseg i izvor", "Status"],
                [[o.name, fmt(o.value, o.digits), o.unit, o.range_text, o.status] for o in res.outputs]),
               ("h2", "Samoprovera"),
               ("p", "Status: " + ("pouzdan" if res.reliable else NOT_RELIABLE))]
    blocks += [("p", ("[OK] " if ok else "[GREŠKA] ") + label) for label, ok in res.checks]
    if res.findings:
        blocks += [("h2", "Granice koje setup ne ispunjava")] + [("p", f) for f in res.findings]
    if res.warnings:
        blocks += [("h2", "Upozorenja")] + [("p", w) for w in res.warnings]
    if res.notes:
        blocks += [("h2", "Napomene")] + [("p", n) for n in res.notes]
    e = res.explanation
    blocks += [("h2", "Objašnjenje"), ("p", f"Šta je: {e['what']}"), ("p", f"Zašto je važno: {e['why']}"),
               ("p", f"Ako poraste: {e['up']}"), ("p", f"Ako opadne: {e['down']}")]
    return blocks


def sheet_rows(setup: dict, home: Path | None = None) -> list:
    lim = limitlib.load(home)
    runs = {c.id: c.run(setup, None, lim) for c in calclib.REGISTRY.values()}
    rows = []

    def put(section, label, value, unit, origin):
        rows.append((section, label, fmt(value), unit, origin))

    def derived(res):
        return "izračunato iz pretpostavki" if any(v.origin == "pretpostavka" for v in res.inputs) else "izračunato iz setupa"

    v = setup["vehicle"]
    for key, label, unit in (("mass", "Masa sa vozačem", "kg"), ("front_weight", "Udeo težine napred", ""), ("cg_height", "Visina težišta", "mm"),
                             ("wheelbase", "Međuosovinsko rastojanje", "mm"), ("spring_front", "Opruga napred", "N/mm"),
                             ("spring_rear", "Opruga pozadi", "N/mm"), ("arb_front", "Stabilizator napred", "N·m/deg"),
                             ("arb_rear", "Stabilizator pozadi", "N·m/deg"), ("tire_stiffness", "Vertikalna krutost gume", "N/mm")):
        put("Vozilo i ovešenje", label, v[key], unit, origin_of(setup, ("vehicle", key)))
    sp, dm, ro, ge, ac, rk, st = (runs[k] for k in ("opruge", "amortizeri", "stabilizator", "geometrija", "ackermann", "letva", "podesavanje"))
    put("Vozilo i ovešenje", "Neoslonjena masa po točku", sp.inputs[7].value, "kg", sp.inputs[7].origin)
    for key, label, unit, res in (("f_f", "Frekvencija ovešenja napred", "Hz", sp), ("f_r", "Frekvencija ovešenja pozadi", "Hz", sp),
                                  ("grad", "Gradijent valjanja", "deg/g", ro), ("share", "Udeo krutosti valjanja napred", "", ro),
                                  ("c_damp_f", "Amortizer napred za ζ 0.65", "N·s/m", dm), ("c_damp_r", "Amortizer pozadi za ζ 0.65", "N·s/m", dm)):
        put("Izračunato ovešenje", label, res.value(key), unit, derived(res))
    for a, w in (("f", "napred"), ("r", "pozadi")):
        for key, label, unit in (("camber", "Camber", "deg"), ("toe", "Trap", "deg")):
            put("Geometrija " + w, label, st.value(f"{key}_{a}"), unit, geometry_origin(setup, "front" if a == "f" else "rear"))
        for key, label, unit in (("caster", "Caster", "deg"), ("kp", "Kingpin", "deg"), ("scrub", "Scrub radius", "mm"), ("trail", "Mehanički trail", "mm"),
                                 ("rc", "Centar valjanja", "mm"), ("mr", "Motion ratio", ""), ("cg", "Camber gain", "deg/mm"), ("bs", "Bump steer", "deg/mm")):
            put("Geometrija " + w, label, ge.value(f"{key}_{a}"), unit, derived(ge))
    s = setup["steering"]
    for key, label, unit in (("rack_per_rev", "Hod letve po krugu", "mm/krug"), ("rack_travel", "Hod letve u jednu stranu", "mm"),
                             ("wheel_radius", "Poluprečnik volana", "mm")):
        put("Upravljanje", label, s[key], unit, origin_of(setup, ("steering", key)))
    put("Upravljanje", "Odnos upravljanja", rk.value("ratio"), ":1", derived(rk))
    put("Upravljanje", "Krugova od kraja do kraja", rk.value("lock_turns"), "", derived(rk))
    put("Upravljanje", "Ackermann iz geometrije", ac.value("pct"), "%", derived(ac))
    return rows


def sheet_blocks(setup: dict, home: Path | None = None) -> list:
    rows = sheet_rows(setup, home)
    blocks = [("h1", f"Setup sheet: {setup.get('name', 'setup')}"), ("p", f"Datum: {time.strftime('%Y-%m-%d %H:%M')}")]
    for section in dict.fromkeys(r[0] for r in rows):
        blocks += [("h2", section), ("table", ["Podešavanje", "Vrednost", "Jedinica", "Poreklo"], [list(r[1:]) for r in rows if r[0] == section])]
    failed = calclib.failed_limits(setup, home)
    blocks.append(("h2", "Granice koje setup ne ispunjava"))
    blocks += [("p", f) for f in failed] or [("p", "Nijedna.")]
    return blocks


def to_markdown(blocks: list) -> str:
    out = []
    for kind, *rest in blocks:
        if kind == "h1":
            out.append(f"# {rest[0]}\n")
        elif kind == "h2":
            out.append(f"\n## {rest[0]}\n")
        elif kind == "alert":
            out.append(f"> **{rest[0]}**\n")
        elif kind == "p":
            out.append(rest[0] + "\n")
        else:
            head, rows = rest
            out.append("| " + " | ".join(head) + " |")
            out.append("|" + "---|" * len(head))
            out += ["| " + " | ".join(str(c).replace("|", "/") for c in r) + " |" for r in rows]
            out.append("")
    return "\n".join(out) + "\n"


def _layout(blocks: list, size: float) -> list:
    pages, ops, y = [], [], MARGIN
    wide = PAGE_W - 2 * MARGIN

    def line(x, text, sz, weight="normal", color="black"):
        nonlocal ops, y
        if y + sz * 1.4 > PAGE_H - MARGIN:
            pages.append(ops)
            ops, y = [], MARGIN
        ops.append((x, y, text, sz, weight, color))

    def room(sz, count):
        nonlocal ops, y
        if y + sz * 1.4 * count > PAGE_H - MARGIN:
            pages.append(ops)
            ops, y = [], MARGIN

    for kind, *rest in blocks:
        if kind in ("h1", "h2"):
            sz = size + (5 if kind == "h1" else 2)
            room(sz, 3)
            y += sz * 0.6
            for part in textwrap.wrap(rest[0], int(wide / (sz * 0.58))) or [""]:
                line(MARGIN, part, sz, "bold")
                y += sz * 1.4
        elif kind in ("p", "alert"):
            color = "#b00020" if kind == "alert" else "black"
            for part in textwrap.wrap(rest[0], int(wide / (size * 0.56))) or [""]:
                line(MARGIN, part, size, "bold" if kind == "alert" else "normal", color)
                y += size * 1.4
            y += size * 0.3
        else:
            head, rows = rest
            weights = [3.0] + [1.2] * (len(head) - 1) if len(head) == 4 else [2.6, 1.0, 0.9, 1.6, 2.4][:len(head)]
            widths = [wide * w / sum(weights) for w in weights]
            xs = [MARGIN + sum(widths[:i]) for i in range(len(head))]
            for row, bold in [(head, "bold")] + [(r, "normal") for r in rows]:
                cells = [textwrap.wrap(str(c), max(4, int(w / (size * 0.56) - 1))) or [""] for c, w in zip(row, widths)]
                room(size, max(len(c) for c in cells))
                top = y
                for x, parts in zip(xs, cells):
                    for k, part in enumerate(parts):
                        ops.append((x, top + k * size * 1.35, part, size, bold, "black"))
                y = top + max(len(c) for c in cells) * size * 1.35 + size * 0.25
            y += size * 0.5
    pages.append(ops)
    return pages


def to_pdf(blocks: list, path: Path, one_page: bool = False) -> int:
    import matplotlib
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure

    size = 8.5
    pages = _layout(blocks, size)
    while one_page and len(pages) > 1 and size > 4.5:
        size -= 0.5
        pages = _layout(blocks, size)
    with matplotlib.rc_context({"pdf.fonttype": 42, "font.family": "DejaVu Sans"}):
        with PdfPages(str(path)) as pdf:
            for ops in pages:
                fig = Figure(figsize=(PAGE_W / 72, PAGE_H / 72))
                for x, y, text, sz, weight, color in ops:
                    fig.text(x / PAGE_W, 1 - y / PAGE_H, text, fontsize=sz, fontweight=weight, color=color, va="top", ha="left")
                pdf.savefig(fig)
    return len(pages)


def _paths(folder: Path, stem: str) -> tuple[Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    base, n = f"{stem}_{time.strftime('%Y%m%d_%H%M%S')}", 0
    while (folder / f"{base}{'' if not n else '_' + str(n)}.md").exists():
        n += 1
    name = base + ("" if not n else f"_{n}")
    return folder / f"{name}.md", folder / f"{name}.pdf"


def export(res: Result, home: Path | None = None) -> dict:
    blocks = result_blocks(res)
    md, pdf = _paths(folder_for(home), res.id)
    md.write_text(to_markdown(blocks), encoding="utf-8")
    pages = to_pdf(blocks, pdf)
    return {"md": md, "pdf": pdf, "pages": pages}


def design_data(setup: dict, home: Path | None = None) -> dict:
    """Every calculation on the setup, the inputs that are still assumptions, and the limits it misses."""
    lim = limitlib.load(home)
    runs = [c.run(setup, None, lim) for c in calclib.REGISTRY.values()]
    assumed: dict = {}
    for res in runs:
        for v in res.inputs:
            if v.origin == "pretpostavka" and v.value is not None:
                assumed.setdefault((v.name, fmt(v.value), v.unit), []).append(res.title)
    return {"runs": runs, "assumed": assumed, "failed": calclib.failed_limits(setup, home)}


def design_blocks(setup: dict, home: Path | None = None) -> list:
    d = design_data(setup, home)
    bad = [r for r in d["runs"] if not r.reliable]
    blocks = [("h1", f"Design izveštaj: {setup.get('name', 'setup')}"), ("p", f"Datum: {time.strftime('%Y-%m-%d %H:%M')}"),
              ("p", "Sve vrednosti su izračunate iz setupa. Izveštaj ne sadrži merenja na vozilu ni proveru čvrstoće.")]
    if bad:
        blocks.append(("alert", "REZULTAT NIJE POUZDAN: " + "; ".join(f"{r.title} ({', '.join(r.reasons)})" for r in bad) + "."))
    blocks.append(("h2", "Granice koje setup ne ispunjava"))
    blocks += [("p", f) for f in d["failed"]] or [("p", "Nijedna.")]
    blocks.append(("h2", "Ulazi koji su još pretpostavke"))
    if d["assumed"]:
        blocks.append(("table", ["Ulaz", "Vrednost", "Jedinica", "Koristi se u"],
                       [[name, value, unit, ", ".join(dict.fromkeys(used))] for (name, value, unit), used in d["assumed"].items()]))
    else:
        blocks.append(("p", "Nijedan."))
    for r in d["runs"]:
        passed = sum(1 for _, ok in r.checks if ok)
        blocks += [("h2", r.title), ("p", f"{r.explanation['what']} {r.explanation['why']}"), ("p", f"Formula: {r.formula}"),
                   ("p", f"Izvor (na nivou poglavlja): {r.reference}"),
                   ("table", ["Veličina", "Vrednost", "Jedinica", "Tipičan opseg i izvor", "Status"],
                    [[o.name, fmt(o.value, o.digits), o.unit, o.range_text, o.status] for o in r.outputs]),
                   ("p", f"Samoprovera: {passed} od {len(r.checks)} provera je prošlo.")]
        blocks += [("p", "Napomena: " + n) for n in (*r.warnings, *r.notes)]
    blocks += [("h2", "Delovi i dužine iz tačaka"),
               ("table", ["Deo", "Osovina", "Komada", "Dužina [mm]", "Između"],
                [[p["name"], p["axle"], str(p["qty"]), f"{p['length']:.2f}", p["between"]] for p in parts.bill(setup)])]
    return blocks


def export_design(setup: dict, home: Path | None = None) -> dict:
    blocks = design_blocks(setup, home)
    md, pdf = _paths(folder_for(home), "design-" + setups.slug(setup.get("name", "setup")))
    md.write_text(to_markdown(blocks), encoding="utf-8")
    pages = to_pdf(blocks, pdf)
    return {"md": md, "pdf": pdf, "pages": pages}


def export_sheet(setup: dict, home: Path | None = None) -> dict:
    blocks = sheet_blocks(setup, home)
    md, pdf = _paths(folder_for(home), "setup-sheet-" + setups.slug(setup.get("name", "setup")))
    md.write_text(to_markdown(blocks), encoding="utf-8")
    pages = to_pdf(blocks, pdf, one_page=True)
    return {"md": md, "pdf": pdf, "pages": pages}
