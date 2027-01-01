"""Backtesting: each tested strategy's growth, falls, years and holdings, against all shares and the Sensex."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import _con, _dates, _index_rows, _moved, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, DOWN, UP, area, bars, heat, money, panel, pct, spark, table  # noqa: F401



@add("backtest", "Backtesting", "a tested strategy: growth of ₹1, how far it fell, year by year, against all shares and the Sensex;  ws backtest momentum")
def backtest(text, w, h):
    from ... import app
    from ...research import strategies
    r = strategies.results(app.data())
    if not r:
        raise app.Stop("No strategy has been tested yet. Open 31, HedgeDelta Research, and run the strategies.")
    key = text.strip().lower() or max(r, key=lambda k: r[k].get("sharpe") or 0)
    if key not in r:
        raise app.Stop(f"No strategy '{key}'. Tested: {', '.join(r)}")
    s = r[key]
    line = s.get("line") or []
    if period()[1] < 10 ** 5:
        line = line[-max(4, period()[1] // 5):]
    base = line[0] if line else None
    left = w * 3 // 5
    curve = panel(f"{key}, growth of ₹1 · {period()[0]}", area([x[1] / base[1] for x in line], left - 4, max(6, (h - 2) * 5 // 11 - 4), (line[0][0], line[-1][0]) if line else None),
                  f"strategy {(line[-1][1] / base[1] - 1) * 100:+.1f}%  all shares {(line[-1][2] / base[2] - 1) * 100:+.1f}%  sensex {(line[-1][3] / base[3] - 1) * 100:+.1f}%" if line else "", lit=True)
    peak, dd = 0.0, []
    for x in line:
        peak = max(peak, x[1])
        dd.append((x[1] / peak - 1) * 100)
    draw = panel("How far below its top, %", area(dd, left - 4, max(4, (h - 2) * 3 // 11 - 4), (line[0][0], line[-1][0]) if line else None), f"worst {min(dd):.1f}%" if dd else "")
    f = lambda v: f"{v * 100:+.1f}%" if isinstance(v, (int, float)) else "–"  # noqa: E731
    facts = [("A year", f(s.get("year"))), ("In all", f(s.get("total"))), ("A year, all shares", f(s.get("all"))), ("A year, Sensex", f(s.get("sensex"))),
             ("Sharpe", f"{s.get('sharpe', 0):.2f}"), ("Worst fall", f(s.get("fall"))), ("Swings a year", f(s.get("swing"))), ("Years it beat all shares", f"{(s.get('better') or 0) * 100:.0f}%"),
             ("Rank match (IC)", f"{s.get('ic', 0):.3f}")]
    stats = panel("Record", Group(*[Text.assemble((f"{k:<26}", DIM), (v, f"bold {CHALK}")) for k, v in facts]), "costs counted; not advice")
    yrs = panel("Year by year", table(["Year", "Strategy", "All shares", "Sensex"], [[str(y["year"]), pct(y["mine"] * 100, 1), pct(y["all"] * 100, 1), pct(y["sensex"] * 100, 1)] for y in s.get("years", [])]))
    every = panel("Every strategy, Sharpe", bars(sorted([(k, v.get("sharpe") or 0) for k, v in r.items()], key=lambda x: -x[1]), w - left - 6, lambda v: f"{v:.2f}"), "ws backtest NAME")
    now = panel("What it would hold now", table(["Share", "Score"], [[t, money(v, 2)] for t, v in (s.get("now") or [])[:12]]))
    return [(5, [(3, curve), (2, stats)]), (3, [(3, draw), (2, every)]), (3, [(3, yrs), (2, now)])], f"backtest  ·  {key}", str((strategies.tested_on(app.data()) or {}).get("at", ""))
