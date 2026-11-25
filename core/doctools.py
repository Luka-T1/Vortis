"""Spreadsheets and Word documents from a JSON spec, and a quick look inside existing files.

    python -m core.doctools xlsx spec.json out.xlsx
    python -m core.doctools docx spec.json out.docx
    python -m core.doctools inspect file.xlsx|file.docx|file.csv
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def write_xlsx(spec: dict, out) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    for sheet in spec.get("sheets") or [{"name": "Sheet1", "rows": spec.get("rows") or []}]:
        ws = wb.create_sheet(str(sheet.get("name") or "Sheet")[:31])
        rows = [list(r) for r in sheet.get("rows") or []]
        for r in rows:
            ws.append(r)
        if not rows:
            continue
        for cell in ws[1]:
            cell.font = Font(bold=True)
        ws.freeze_panes = "A2"
        width = max(len(r) for r in rows)
        if sheet.get("totals") and len(rows) > 1:
            total = ["Total"] + [None] * (width - 1)
            for c in range(1, width):
                if any(_number(r[c]) for r in rows[1:] if c < len(r)):
                    col = get_column_letter(c + 1)
                    total[c] = f"=SUM({col}2:{col}{len(rows)})"
            ws.append(total)
            for cell in ws[ws.max_row]:
                cell.font = Font(bold=True)
        fmt = sheet.get("number_format")
        for c in range(1, width + 1):
            letter = get_column_letter(c)
            longest = max((len(str(ws.cell(row=i, column=c).value or "")) for i in range(1, ws.max_row + 1)), default=8)
            ws.column_dimensions[letter].width = min(60, max(8, longest + 2))
            if fmt:
                for i in range(2, ws.max_row + 1):
                    cell = ws.cell(row=i, column=c)
                    if _number(cell.value) or str(cell.value or "").startswith("="):
                        cell.number_format = fmt
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out


def write_docx(spec: dict, out) -> Path:
    from docx import Document

    doc = Document()
    if spec.get("title"):
        doc.add_heading(str(spec["title"]), 0)
    for block in spec.get("blocks") or []:
        if "h" in block:
            doc.add_heading(str(block["h"]), int(block.get("level") or 1))
        elif "p" in block:
            doc.add_paragraph(str(block["p"]))
        elif "bullets" in block:
            for item in block["bullets"]:
                doc.add_paragraph(str(item), style="List Bullet")
        elif "numbered" in block:
            for item in block["numbered"]:
                doc.add_paragraph(str(item), style="List Number")
        elif "table" in block:
            rows = [list(r) for r in block["table"] if r]
            if not rows:
                continue
            table = doc.add_table(rows=len(rows), cols=max(len(r) for r in rows))
            table.style = "Table Grid"
            for i, r in enumerate(rows):
                for j, v in enumerate(r):
                    table.cell(i, j).text = "" if v is None else str(v)
                    if i == 0:
                        for run in table.cell(i, j).paragraphs[0].runs:
                            run.bold = True
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    return out


def inspect(path, max_rows: int = 15) -> str:
    path = Path(path)
    ext = path.suffix.lower()
    lines = [str(path)]
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(path, data_only=False, read_only=True)
        for ws in wb.worksheets:
            lines.append(f"## sheet {ws.title} ({ws.max_row} rows x {ws.max_column} cols)")
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i >= max_rows:
                    lines.append("...")
                    break
                lines.append(" | ".join("" if v is None else str(v) for v in row))
    elif ext == ".docx":
        from docx import Document
        doc = Document(path)
        for p in doc.paragraphs:
            if p.text.strip():
                style = p.style.name if p.style is not None else ""
                lines.append(("# " if style.startswith("Heading") or style == "Title" else "") + p.text)
        for n, t in enumerate(doc.tables, 1):
            lines.append(f"## table {n}")
            for row in t.rows[:max_rows]:
                lines.append(" | ".join(c.text for c in row.cells))
    elif ext in (".csv", ".tsv"):
        with path.open(newline="", encoding="utf-8-sig") as f:
            reader = csv.reader(f, delimiter="\t" if ext == ".tsv" else ",")
            for i, row in enumerate(reader):
                if i >= max_rows:
                    lines.append("...")
                    break
                lines.append(" | ".join(row))
    else:
        raise ValueError(f"unsupported file type {ext}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "inspect":
        print(inspect(argv[1]))
        return 0
    if len(argv) >= 3 and argv[0] in ("xlsx", "docx"):
        spec = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        out = (write_xlsx if argv[0] == "xlsx" else write_docx)(spec, argv[2])
        print(f"Wrote {out}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
