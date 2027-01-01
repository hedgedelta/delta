"""Node Editor: the predictor drawn as boxes and wires: each input, its weight, the score, the picks."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import _con, _dates, _index_rows, _moved, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, DOWN, UP, area, bars, heat, money, panel, pct, spark, table  # noqa: F401



def _box(title: str, lines: list[str], width: int, style: str) -> list[Text]:
    top = Text("┌" + "─" * (width - 2) + "┐", style)
    out = [top, Text.assemble(("│", style), (f" {title[: width - 4]:<{width - 3}}", f"bold {COPPER}"), ("│", style))]
    for ln in lines:
        out.append(Text.assemble(("│", style), (f" {ln[: width - 4]:<{width - 3}}", CHALK), ("│", style)))
    out.append(Text("└" + "─" * (width - 2) + "┘", style))
    return out


@add("nodes", "Node Editor", "the predictor as boxes and wires: inputs, their weights, the score and the picks", every=None)
def nodes(text, w, h):
    from ... import app
    from ...research import machine
    r = machine.result(app.data())
    if not r:
        raise app.Stop("The predictor has not run yet. Open 31, HedgeDelta Research, and start it in the Lab.")
    ins = sorted([i for i in r.get("inputs", []) if i.get("used")], key=lambda i: -abs(i.get("weight") or 0))[: max(4, (h - 6) // 4)]
    bw = max(24, w // 4)
    total = sum(abs(i.get("weight") or 0) for i in ins) or 1
    col1: list[Text] = []
    for i in ins:
        wt = i.get("weight") or 0
        col1 += _box(i["key"], [f"{i.get('text', '')[: bw - 4]}", f"weight {wt:+.3f}  ({abs(wt) / total * 100:.0f}%)"], bw, "#8a6f45")
    mid_h = len(col1)
    score = _box("score", [f"{len(ins)} inputs, weighted", "ranked across shares", f"every {r.get('every')} days", f"cost {r.get('cost', 0) * 100:.2f}% a trade"], bw, COPPER)
    picks = _box("picks", [f"top {r.get('places')} of {r.get('top')}"] + [p["ticker"] for p in r.get("picks", [])[:max(3, mid_h // 2 - 4)]], bw, UP)
    gap = max(8, (w - 3 * bw - 8) // 2)

    def col(block, height):
        pad = (height - len(block)) // 2
        return [Text(" " * bw)] * pad + block + [Text(" " * bw)] * (height - pad - len(block))

    height = max(mid_h, len(score), len(picks))
    a, b, c = col(col1, height), col(score, height), col(picks, height)
    mid = height // 2
    off = (height - len(col1)) // 2
    ends = [off + 5 * k + 2 for k in range(len(ins))]  # the middle line of each input box
    top, bottom, half = min(ends), max(ends), gap // 2
    lines = []
    for y in range(height):
        row = Text()
        row.append_text(a[y])
        if y in ends or y == mid:
            into = "─" * half if y in ends else " " * half
            bus = {(True, True): "┼", (True, False): "┐" if y == top else "┘" if y == bottom else "┤"}.get((y in ends, y == mid)) or ("├" if top < y < bottom else "─")
            if y == mid and y in ends:
                bus = "┼" if top < y < bottom else ("┬" if y == top else "┴")
            out = "─" * (gap - half - 2) + "▶" if y == mid else ""
            row.append(into + bus, "#8a6f45")
            row.append(out + " " * (gap - half - 1 - len(out)), COPPER)
        else:
            row.append(" " * half + ("│" if top < y < bottom else " ") + " " * (gap - half - 1), "#8a6f45")
        row.append_text(b[y])
        row.append(("─" * (gap - 1) + "▶") if y == mid else " " * gap, COPPER)
        row.append_text(c[y])
        lines.append(row)
    rec = r.get("test") or {}
    note = Text.assemble(("Its record: ", DIM), (f"{(rec.get('year') or 0) * 100:+.1f}% a year", f"bold {CHALK}"), (f" against {(rec.get('all') or 0) * 100:+.1f}% for all shares; Sharpe {rec.get('sharpe', 0):.2f}.", DIM),
                         ("   Change the inputs in the Lab of 31 or write your own in ws code.", DIM))
    return [(1, [(1, panel("Predictor, as boxes and wires", Group(*lines, Text(""), note), "31 research, not advice"))])], "node editor", str(r.get("at", ""))
