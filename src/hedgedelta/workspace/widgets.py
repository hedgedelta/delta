"""The pieces a workspace is built from, in delta's colours: panels, area charts, heat grids, bars and small tables.

Only delta's theme is used: copper gold for titles and numbers, chalk for text, green and red for money up or down.
"""
from __future__ import annotations

import math

from rich import box
from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

COPPER, CHALK, DIM = "#e0b46a", "#f0e2c0", "#b8a888"  # DIM: light enough to read on a see-through window
UP, DOWN = "#4fd18b", "#ff6b68"
EDGE = "#8a6f45"  # the panel lines: a dark copper, so the panels sit back and the numbers stand out
EIGHTHS = " ▁▂▃▄▅▆▇█"


FRESH = set()  # titles of the panels whose numbers changed at the last refresh: their outline lights up for a moment


def panel(title: str, body, note: str = "", height: int | None = None, lit: bool = False) -> Panel:
    """A panel as the workspaces draw them: a thin dark-copper line, its title in copper on the line.
    lit: the panel the zoom works on, outlined in copper; a panel whose numbers just changed is outlined in green."""
    edge = UP if title in FRESH else COPPER if lit else EDGE
    return Panel(body, title=Text(f" {title.upper()} ", style=f"bold {COPPER}"), title_align="left",
                 subtitle=Text(f" {note} ", style=DIM) if note else None, subtitle_align="right",
                 box=box.HEAVY if lit else box.SQUARE, border_style=edge, padding=(0, 1), height=height)


def pct(v, places: int = 2) -> Text:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return Text("–", DIM)
    return Text(f"{v:+.{places}f}%", UP if v > 0 else DOWN if v < 0 else CHALK)


def money(v, places: int = 2) -> Text:
    from ..text import num
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return Text("–", DIM)
    return Text(num(v, places), CHALK)


def table(cols: list[str], rows: list[list], right: set[int] | None = None) -> Table:
    """A compact table: copper headings, no lines, numbers to the right."""
    t = Table(box=None, padding=(0, 1), header_style=f"bold {COPPER}", expand=True, show_edge=False, pad_edge=False)
    right = right if right is not None else set(range(1, len(cols)))
    for i, c in enumerate(cols):
        t.add_column(c, justify="right" if i in right else "left", no_wrap=True, overflow="ellipsis")
    for r in rows:
        t.add_row(*[x if isinstance(x, Text) else Text(str(x), CHALK) for x in r])
    return t


def area(values: list[float], width: int, height: int, labels: tuple[str, str] | None = None) -> Group:
    """A filled area chart in blocks (eighths of a row), green when the last value is above the first, red when below.
    The price scale is on the right; dates, when given, under the first and last columns."""
    vals = [v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    width = max(8, width - 10)
    if len(vals) < 2:
        return Group(Text("no prices yet", DIM))
    step = len(vals) / width
    cols = [vals[min(int(i * step), len(vals) - 1)] for i in range(width)]  # fewer values than columns: each is widened to fill the panel
    lo, hi = min(cols), max(cols)
    span = (hi - lo) or 1.0
    colour = UP if vals[-1] >= vals[0] else DOWN
    levels = [round((v - lo) / span * (height * 8 - 1)) + 1 for v in cols]
    lines = []
    for row in range(height - 1, -1, -1):
        t = Text()
        for lv in levels:
            fill = lv - row * 8
            t.append(EIGHTHS[max(0, min(8, fill))], colour)
        mark = hi - (height - 1 - row) / max(height - 1, 1) * span
        if row in (height - 1, 0) or row == height // 2:
            t.append(f" {mark:,.0f}" if hi >= 100 else f" {mark:,.2f}", DIM)
        lines.append(t)
    if labels:
        gap = max(1, len(cols) - len(labels[0]) - len(labels[1]))
        lines.append(Text(labels[0] + " " * gap + labels[1], DIM))
    return Group(*lines)


def spark(values: list[float]) -> Text:
    vals = [v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    if len(vals) < 2:
        return Text("")
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    return Text("".join(EIGHTHS[1 + round((v - lo) / span * 7)] for v in vals), UP if vals[-1] >= vals[0] else DOWN)


def bars(items: list[tuple[str, float]], width: int, fmt=None) -> Group:
    """Horizontal bars, longest = widest; negative values in red."""
    if not items:
        return Group(Text("nothing yet", DIM))
    if fmt is None:
        from ..text import num
        fmt = lambda v: num(v, 0)  # noqa: E731
    name_w = min(max(len(n) for n, _ in items), 18)
    top = max(abs(v) for _, v in items) or 1.0
    room = max(4, width - name_w - 12)
    out = []
    for n, v in items:
        t = Text(f"{n[:name_w]:<{name_w}} ", CHALK)
        t.append("█" * max(1, round(abs(v) / top * room)), UP if v >= 0 else DOWN)
        t.append(f" {fmt(v)}", DIM)
        out.append(t)
    return Group(*out)


def heat(cells: list[tuple[str, float]], width: int, cell: int = 14) -> Group:
    """A heat grid: each cell a name and a change, its background from deep red through graphite to deep green."""
    per = max(1, width // cell)
    rows = []
    for i in range(0, len(cells), per):
        a, b = Text(), Text()
        for name, v in cells[i:i + per]:
            bg = _shade(v)
            a.append(f" {name[:cell - 2]:<{cell - 2}} ", f"{CHALK} on {bg}")
            b.append(f" {('–' if v is None else f'{v:+.2f}%'):<{cell - 2}} ", f"bold {CHALK} on {bg}")
        rows += [a, b]
    return Group(*rows)


def _shade(v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "#1a1c20"
    k = max(-1.0, min(1.0, v / 3))
    if k >= 0:
        return "#%02x%02x%02x" % (int(18 + 10 * k), int(28 + 90 * k), int(24 + 40 * k))
    return "#%02x%02x%02x" % (int(28 - 110 * k), int(24 + 6 * k), int(26 + 4 * k))
