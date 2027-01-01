"""AI Chat: a question in plain words, answered from delta's own data by the local reader of 31, with the evidence it used."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import _con, _dates, _index_rows, _moved, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, DOWN, UP, area, bars, heat, money, panel, pct, spark, table  # noqa: F401


_ASKED: dict = {}


@add("chat", "AI Chat", "ask about the data in plain words, answered from delta's own filings, deals, prices and news;  ws chat who buys TCS", every=None)
def chat(text, w, h):
    import time

    from ... import app
    from ...research import ask
    from .relations import graph
    q = text.strip()
    if not q:
        raise app.Stop("Type a question after ws chat, for example: ws chat who are the biggest buyers of TCS")
    if q not in _ASKED:
        g = graph()
        steps: list = []
        t0 = time.time()
        r = ask.answer(g, ask.Texts(g), q, steps.append)
        _ASKED[q] = (r, [s["step"] for s in steps if "step" in s], time.time() - t0)
    r, steps, took = _ASKED[q]
    ans = Group(Text(q, f"bold {COPPER}"), Text(""), Text(r.get("text") or "No answer: the data says nothing on it.", CHALK), Text(""),
                Text(f"read by {r.get('model') or 'no model'} in {took:.0f} s, from the evidence on the right; the numbers in [ ] name it", DIM))
    ev = r.get("evidence") or []
    evp = panel("Evidence", Group(*[Text.assemble((f"[{e.get('n')}] ", COPPER), (f"{e.get('group', '')}: ", DIM), ((e.get("text") or "")[: w // 2], CHALK)) for e in ev[:max(6, h - 12)]]) if ev else Text("none", DIM), "31 research")
    st = panel("How it got there", Group(*[Text.assemble(("• ", COPPER), (s, CHALK)) for s in steps]))
    return [(1, [(3, Group(panel("Answer", ans, "research, not advice"), st)), (2, evp)])], "ai chat", ""
