"""Algo Trading: the trading state, the strategies and what each would hold, and the paper trades. Nothing here sends an order."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import _con, _dates, _index_rows, _moved, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, DOWN, UP, area, bars, heat, money, panel, pct, spark, table  # noqa: F401



@add("algo", "Algo Trading", "the trading state and its safety checks, the strategies and today's holdings of each, and the paper trades")
def algo(text, w, h):
    from datetime import date

    from ... import app, ats, paper
    from ...research import strategies
    conf = ats.config()
    ok, why = ats.may_send(conf)
    checks = [("Mode", ats.mode(conf), ats.mode(conf) != "RESEARCH"), ("OMS", ats.oms_state(conf), ats.session()),
              ("Pre-trade limits (50)", "set" if not ats.limits_set(conf) else "missing: " + ", ".join(ats.limits_set(conf)), not ats.limits_set(conf)),
              ("Algo-ID, IP, auth (54)", "set" if not ats.identity_set(conf) else "missing: " + ", ".join(ats.identity_set(conf)), not ats.identity_set(conf)),
              ("Kill switch (55, K)", "ready", True), ("May send an order", "yes" if ok else "no", ok)]
    state = panel("Safety checks", Group(*[Text.assemble(("● " if good else "○ ", UP if good else DOWN), (f"{k:<24}", DIM), (v[:60], CHALK)) for k, v, good in checks],
                                         Text(""), Text(why or "Orders may be sent.", "#d8c39a" if not ok else UP)), "50 to 55")
    r = strategies.results(app.data()) or {}
    strat = panel("Strategies", table(["Strategy", "A year", "Sharpe", "Worst fall", "Holds now"],
                  [[k, pct((v.get("year") or 0) * 100, 1), money(v.get("sharpe"), 2), pct((v.get("fall") or 0) * 100, 1), ", ".join(x[0] for x in (v.get("now") or [])[:4])]
                   for k, v in sorted(r.items(), key=lambda kv: -(kv[1].get("sharpe") or 0))], right={1, 2, 3}), "45 strategy runner, backtested")
    try:
        tr = paper.trades()
    except Exception:  # noqa: BLE001
        tr = []
    done = [x for x in tr if x["closed_at"]]
    result = sum((x["exit_value"] or 0) - x["premium"] - (x["charges"] or 0) for x in done) if done else None
    rows = [[str(x["id"]), x["name"][:18], x["symbol"], f"{x['expiry']:%d %b}", str(x["lots"]), money(x["premium"], 0),
             Text("open", COPPER) if not x["closed_at"] else pct(None) if x["exit_value"] is None else money((x["exit_value"] or 0) - x["premium"] - (x["charges"] or 0), 0)] for x in tr[-max(6, h // 2 - 4):]]
    book = panel("Paper trades, dummy money", table(["#", "Trade", "Symbol", "Expiry", "Lots", "Premium ₹", "Result ₹"], rows) if rows else Text("no paper trades yet: optdesk paper opens one", DIM),
                 f"closed: {len(done)}, result ₹{money(result, 0).plain}" if done else "48 paper")
    running = panel("Running now", Text("No strategy is running: delta runs strategies on paper from 45 and 48, and sends no real orders.", DIM))
    return [(1, [(2, state), (3, strat)]), (1, [(2, running), (3, book)])], "algo trading", f"{date.today():%d %b %Y}"
