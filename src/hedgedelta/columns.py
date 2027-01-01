"""Menus and lists of commands in as many columns as the window has room for."""
from __future__ import annotations

from rich.cells import cell_len
from rich.text import Text

from . import app

# (heading or "", [(what to type, its name, a few more words shown when there is room)])
Group = tuple[str, list[tuple]]
LEAST, MOST, GAP = 44, 48, 3  # letters: a column with room for the extra words, the widest one, and what is between two
RED = "#d9534f"  # the number of a screen that is not built yet: a muted red, beside the copper
SPACE = 5  # letters between the end of the longest line of a column and the next column
GAPS, ROOM = 4, 7  # the most blank lines between groups of a menu; the lines of the window kept for what is above and below it


def menu(groups: list[Group], cols: int | None = None, added: tuple[str, ...] = (), key: int = 3, like: int = 0, tight: bool = False, colw: int = 0, red: frozenset = frozenset()) -> list[Text]:
    """A menu, the same grid everywhere: columns of 44 to 48 letters with 3 between them, up to 4, so that the extra words fit. Where not even two
    of those fit (below 91 letters) two narrower ones without the extra words, below 60 one. Longer names need fewer columns; nothing is cut off.
    `added`: options that came later. They take a line of their own but do not move the other groups to another column.
    `red`: keys whose number is red: screens not built yet. `key`: the least width of the numbers, and `like`: the groups of the menu above, so that two menus one under the other line up."""
    groups = [g for g in groups if g[1]]
    width = app.out.width
    if cols is None:
        cols = min((width + GAP) // (LEAST + GAP), 4) if width >= 2 * LEAST + GAP else 2 if width >= 60 else 1
    need = max(_need(x) for _, items in groups for x in items)
    room = lambda c: max(min((width - GAP * (c - 1)) // c, MOST), min(need, width))  # noqa: E731
    if len(groups) == 1:  # no headings to keep together: spread the options themselves
        title, items = groups[0]
        cols = min(cols, len(items))
        while cols > 1 and cols * room(cols) + GAP * (cols - 1) > width:
            cols -= 1
        each = -(-len(items) // cols)
        parts = [[("", items[i:i + each])] for i in range(0, len(items), each)]
        return ([Text(title, f"bold {app.LIME}")] if title else []) + _side_by_side(parts, room(cols) + GAP, key=key, red=red)
    # spread over the whole window: as many columns as fit the names with room between them, up to 5, each a fair share of the width
    each = max(need, *(cell_len(g[0]) + 1 for g in groups)) + SPACE
    cols = max(1, min(5, len(groups), width // each))
    if like:  # as many columns as the menu above or below, of the same width, even where this one has fewer groups
        cols = min(like, len(groups))
    parts = split(groups, cols, lambda g: (max(len(g[1]), 6) if g[0] == "Keys" else sum(x[0] not in added for x in g[1])) + 2)
    # up to 4 blank lines between groups, as many as the window's height has room for with the lines above and below the menu
    tall = max(sum(len(g) + 1 for _, g in p) - 1 for p in parts)
    between = max(len(p) - 1 for p in parts)
    gap = 1 if tight or not between else max(1, min(GAPS, (app.out.height - ROOM - tall) // between))  # tight: one line, the menu is tall already
    # `colw`: the width of every column, the same in two menus one under the other; else a fair share of the window
    return _side_by_side(parts, colw or width // max(cols, like), spread=True, gap=gap, key=key, red=red)


def split(groups: list[Group], cols: int, size) -> list[list[Group]]:
    """The groups in their order, over this many columns, so that the longest column is as short as possible."""
    if cols <= 1:
        return [groups]
    best = None
    for i in range(1, len(groups) - cols + 2):
        rest = split(groups[i:], cols - 1, size)
        tall = max(sum(map(size, c)) for c in (groups[:i], *rest))
        if best is None or tall < best[0]:
            best = tall, [groups[:i], *rest]
    return best[1]


def _need(x: tuple) -> int:
    return max(3, cell_len(x[0]) + 1) + 2 + cell_len(x[1])


def _side_by_side(parts: list[list[Group]], room: int, spread: bool = False, gap: int = 1, key: int = 3, red: frozenset = frozenset()) -> list[Text]:
    tall = max(sum(len(g) + 2 for _, g in p) for p in parts)
    sizes = [_sizes(p, key) for p in parts]
    size = max(a for a, _ in sizes), max(b for _, b in sizes)  # the same in every column
    say = room - GAP >= LEAST and all(_wide(p, size) <= room - GAP for p in parts)  # the extra words: everywhere or nowhere
    blocks = [_column(p, say, True, size, gap, red) for p in parts]
    used = max((cell_len(x.plain) for b in blocks for x in b), default=0)
    return _join(blocks, room if spread else min(room, used + SPACE))  # spread: across the window; else as wide as its words and SPACE more


def _sizes(groups: list[Group], key: int = 3) -> tuple[int, int]:
    """The width of the numbers, and of the names."""
    items = [x for _, g in groups for x in g]
    return max([key, *(cell_len(x[0]) + 1 for x in items)]), max(cell_len(x[1]) for x in items)


def _wide(groups: list[Group], size: tuple[int, int]) -> int:
    key, name = size
    return max((key + 2 + name + 2 + cell_len(x[2]) for _, g in groups for x in g if len(x) > 2 and x[2]), default=0)


def _join(blocks: list[list[Text]], room: int) -> list[Text]:
    out = []
    for i in range(max(map(len, blocks))):
        line = Text()
        for k, b in enumerate(blocks):
            if i < len(b):
                line.append(" " * (k * room - cell_len(line.plain)))
                line.append_text(b[i])
        out.append(line)
    return out


def _column(groups: list[Group], say: bool, airy: bool, size: tuple[int, int], gap: int = 1, red: frozenset = frozenset()) -> list[Text]:
    key, name = size
    lines = []
    for title, g in groups:
        if lines and airy:  # blank lines between groups: at least one
            lines.extend(Text() for _ in range(gap))
        if title:
            lines.append(Text(" " + title, f"bold {app.LIME}"))
        for x in g:
            more = " " * (name - cell_len(x[1]) + 2) + x[2] if say and len(x) > 2 and x[2] else ""
            lines.append(Text.assemble((x[0].rjust(key), f"bold {RED if x[0] in red else app.LIME}"), "  " + x[1], (more, "dim")))
    return lines


# --------------------------------------------------------------------------- commands with an explanation
def commands(groups: list[Group]) -> list[Text]:
    """(what to type, what it does), wrapped inside its column. Sentences need room: 2 columns from 116 letters of width, 3 from 230."""
    groups = [g for g in groups if g[1]]
    width = min(app.out.width, 300)
    cols = min(1 if width < 116 else 2 if width < 230 else 3, max(len(groups), 1))
    room = width // cols
    pad = min(max(cell_len(a) for _, g in groups for a, _ in g) + 2, 34 if room >= 80 else 24, room // 2)

    def lines(g: Group) -> list[Text]:
        out = [Text(g[0], f"bold {app.LIME}")] if g[0] else []
        for a, b in g[1]:
            said = list(Text(b).wrap(app.out, max(room - 2 - pad - 2, 20))) or [Text()]
            if cell_len(a) + 2 > pad:
                out += [Text("  ").append_text(t) for t in Text(a, "bold").wrap(app.out, max(room - 4, 20))]
            else:
                out.append(Text.assemble("  ", (a.ljust(pad), "bold"), said.pop(0)))
            out += [Text(" " * (pad + 2)).append_text(t) for t in said]
        return [*out, Text()]

    return _join([[x for g in part for x in lines(g)][:-1] for part in split(groups, cols, lambda g: len(lines(g)))], room)
