"""Code Editor: your own predictors and the examples, in Python, C, C++ or Rust, with how each one did when the Lab ran it."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import _con, _dates, _index_rows, _moved, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, DOWN, UP, area, bars, heat, money, panel, pct, spark, table  # noqa: F401



def _files():
    """{name: path}: your files in data/lab/files first, then the examples, each language."""
    from ... import app
    from ...research.lab import service
    out = {}
    mine = service.folder(app.data()) / "files"
    if mine.exists():
        for p in sorted(mine.iterdir()):
            if service.NAME.fullmatch(p.name):
                out[p.name] = p
    for p in sorted((service.HERE / "examples").iterdir()):
        out.setdefault(f"example {p.name}", p)
    return out


@add("code", "Code Editor", "your predictors and the examples, in Python, C, C++ or Rust, and how each did in the Lab;  ws code momentum.rs", every=None)
def code(text, w, h):
    from rich.syntax import Syntax

    from ... import app
    from ...research.lab import languages, service
    files = _files()
    want = text.strip().lower()
    pick = next((k for k in files if want and want in k.lower()), None) or next(iter(files))
    src = files[pick].read_text(encoding="utf-8")
    lang = {".py": "python", ".c": "c", ".cpp": "cpp", ".rs": "rust"}[files[pick].suffix]
    left = w * 3 // 5
    ed = panel(pick, Syntax(src, lang, theme="ansi_dark", line_numbers=True, word_wrap=False, background_color="default"), str(files[pick]), lit=True)
    ready = languages.ready(app.data())
    langs = panel("Languages", Group(*[Text.assemble(("● " if ok else "○ ", UP if ok else DOWN), (k, CHALK), ("  ready" if ok else "  no compiler found", DIM)) for k, ok in ready.items()]))
    lst = panel("Files", Group(*[Text(("▸ " if k == pick else "  ") + k, f"bold {COPPER}" if k == pick else CHALK) for k in list(files)[:max(6, h // 2 - 6)]]), "ws code NAME")
    runs = service.runs(app.data())
    rn = panel("Lab runs", table(["When", "Name", "Language", "A year", "All shares", "Sharpe"],
               [[x.get("at", "")[5:], (x.get("name") or "")[:18], x.get("lang", ""), pct((x.get("year") or 0) * 100, 1), pct((x.get("all") or 0) * 100, 1), money(x.get("sharpe"), 2)] for x in runs[:8]], right={3, 4, 5}) if runs else Text("none yet", DIM),
               "31, the Lab, runs a file")
    note = panel("How", Group(Text("Edit the file in your own editor, at the path under it, or in the Lab of 31, which also runs it on the past.", DIM),
                              Text("A predictor gives each share a score each day; the Lab buys the best, pays the costs, and shows how it did.", DIM)))
    return [(1, [(3, ed), (2, Group(lst, langs, rn, note))])], f"code  ·  {pick}", ""
