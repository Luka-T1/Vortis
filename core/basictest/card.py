from __future__ import annotations

import html


def _time(ms) -> str:
    return "-" if ms is None else f"{ms / 1000:.1f} s".replace(".", ",")


def build(text: str, report: dict | None) -> str:
    out = [f"<p>{html.escape(text)}</p>"]
    if not report:
        return out[0]
    out.append("<table style='width:100%;text-align:left'><tr><th>Oblast</th><th>Tačno</th><th>Srednje</th><th>Najduže</th></tr>")
    for row in report["table"]:
        out.append(f"<tr><td>{html.escape(row['group'])}</td><td>{row['ok']} / {row['count']}</td>"
                   f"<td>{_time(row['median_ms'])}</td><td>{_time(row['max_ms'])}</td></tr>")
    out.append("</table>")
    bad = [r for r in report["rows"] if not r["ok"]]
    if bad:
        out.append("<p>Nije prošlo:</p><ul>" + "".join(
            f"<li>{html.escape(r['text'])}: {html.escape(r['verdict'])}, {html.escape(r['why'])}</li>" for r in bad[:20]) + "</ul>")
    out.append("<p>Radnje su samo zabeležene, ništa nije otvoreno, poslato ni upisano.</p>")
    return "".join(out)


def show(text: str, report: dict | None) -> None:
    from gui import web_hud

    web_hud.show_doc("OSNOVNI TEST", tag="TEST", html=build(text, report), text=text, keep=True)
