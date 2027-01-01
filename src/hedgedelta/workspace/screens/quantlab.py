"""AI Quant Lab: the predictor's record and picks."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import *  # noqa: F403  the shared readers: _con, _index_rows, _movers, _news ...
from ..data import _con, _dates, _has, _index_rows, _moved, _movers, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, area, bars, heat, money, panel, pct, spark, table  # noqa: F401


@add("quantlab", "AI Quant Lab", "the predictor: its record against the market, year by year, what it leans on and today's picks (research, not advice)")
def quantlab(text, w, h):
    from ... import app
    from ...research import machine
    r = machine.result(app.data())
    if not r:
        raise app.Stop("The predictor has not run yet. Open 31, HedgeDelta Research, and start it in the Lab.")
    t = r.get("test") or {}
    line = t.get("line") or []
    if period()[1] < 10 ** 5:
        line = line[-max(4, period()[1] // 5):]  # a point a week
    left = w * 3 // 5
    curve = panel(f"Its picks, growth of ₹1 · {period()[0]}", area([x[1] / line[0][1] for x in line], left - 4, max(6, (h - 2) // 2 - 4),
                  (line[0][0], line[-1][0]) if line else None),
                  (f"picks {(line[-1][1] / line[0][1] - 1) * 100:+.1f}%  all {(line[-1][2] / line[0][2] - 1) * 100:+.1f}%  sensex {(line[-1][3] / line[0][3] - 1) * 100:+.1f}% in {period()[0]}" if line else ""), lit=True)
    f = lambda v: f"{v * 100:+.1f}%" if isinstance(v, (int, float)) else "–"  # noqa: E731
    facts = [("Tested", f"{r.get('start')} to {r.get('end')}"), ("Months tested", r.get("months")), ("Shares it picks from", f"top {r.get('top')} by trading"),
             ("Holds", f"{r.get('places')}, changed every {r.get('every')} days"), ("Cost a trade", f"{(r.get('cost') or 0) * 100:.2f}%"),
             ("A year, its picks", f(t.get("year"))), ("A year, all shares", f(t.get("all"))), ("A year, Sensex", f(t.get("sensex"))),
             ("Sharpe", f"{t.get('sharpe', 0):.2f}"), ("Worst fall", f(t.get("fall"))), ("Months right", f"{(r.get('hit') or 0) * 100:.0f}%"),
             ("Rank match (IC)", f"{r.get('ic', 0):.3f}"), ("Papers read", f"{r.get('read', 0):,}"), ("Last run", r.get("at"))]
    info = panel("Record", Group(*[Text.assemble((f"{k:<22}", DIM), (str(v), f"bold {CHALK}")) for k, v in facts]), "31 research, not advice")
    yrs = panel("Year by year", table(["Year", "Picks", "All shares", "Sensex", "IC"],
                [[str(y["year"]), pct(y["mine"] * 100, 1), pct(y["all"] * 100, 1), pct(y["sensex"] * 100, 1), money(y["ic"], 3)] for y in t.get("years", [])]))
    ins = sorted([i for i in r.get("inputs", []) if i.get("used")], key=lambda i: -abs(i.get("weight") or 0))
    wt = panel("What it leans on", bars([(i["key"], i.get("weight") or 0) for i in ins[:14]], w // 3 - 4, lambda v: f"{v:.3f}"))
    pk = panel("Today's picks", table(["Share", "Score", "Why"], [[p["ticker"], money(p.get("score"), 2), ", ".join(x["input"] for x in p.get("why", [])[:3])] for p in r.get("picks", [])[:max(8, h // 3)]], right={1}), "not advice")
    return [(5, [(3, curve), (2, info)]), (5, [(1, yrs), (1, wt), (1, pk)])], "ai quant lab", str(r.get("at") or "")
