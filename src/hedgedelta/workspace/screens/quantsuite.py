"""Quant Suite: the calculators, worked in plain Python on delta's own data: a DCF, an option priced, the costs of a trade."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import _con, _dates, _index_rows, _moved, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, DOWN, UP, area, bars, heat, money, panel, pct, spark, table  # noqa: F401



@add("quantsuite", "Quant Suite", "the calculators on delta's data: a company's DCF, the nearest Nifty option priced with its Greeks, and the costs of a trade;  ws quantsuite TCS")
def quantsuite(text, w, h):
    import math

    from ... import app, optdesk, valuation
    from ...ats import strategy_backtest as sb
    t_ = text.strip() or "TCS"
    with _con() as con:
        t, name = app.resolve(con, t_)
        try:
            v = valuation.from_db(con, t)
        except app.Stop as e:
            v, why = None, str(e)
        d = con.execute("SELECT max(date) FROM options WHERE symbol = 'NIFTY'").fetchone()[0]
        ex = con.execute("SELECT min(expiry) FROM options WHERE symbol = 'NIFTY' AND date = ? AND expiry > ?", [d, d]).fetchone()[0] if d else None
        spot = con.execute("SELECT close FROM index_prices WHERE index_name = 'Nifty 50' AND date <= ? ORDER BY date DESC LIMIT 1", [d]).fetchone() if d else None
        opts = con.execute("SELECT strike, kind, coalesce(nullif(close, 0), settle) FROM options WHERE symbol = 'NIFTY' AND date = ? AND expiry = ?", [d, ex]).fetchall() if ex else []
        fut = con.execute("SELECT coalesce(nullif(close, 0), settle) FROM futures WHERE symbol = 'NIFTY' AND date = ? AND expiry = ?", [d, ex]).fetchone() if ex else None
    # a DCF, worked in valuation.py, every step shown
    if v:
        a = v.assumptions
        dl = [("Free cash flow, last year", f"₹{money(v.fcf0 / 1e7, 0).plain} cr"), ("Growth, then after", f"{a.get('growth', 0) * 100:.1f}%, then {a.get('terminal_growth', 0) * 100:.1f}%"),
              ("Discount rate (WACC)", f"{v.wacc * 100:.2f}%"), ("Years projected", str(len(v.flows))), ("Value of the business", f"₹{money(v.enterprise / 1e7, 0).plain} cr"),
              ("Value of the shares", f"₹{money(v.equity / 1e7, 0).plain} cr"), ("A share, worked out", f"₹{money(v.per_share).plain}" if v.per_share else "–"),
              ("A share, last close", f"₹{money(v.price).plain}" if v.price else "–"),
              ("Difference", f"{(v.per_share / v.price - 1) * 100:+.1f}%" if v.per_share and v.price else "–")]
        dcf = Group(*[Text.assemble((f"{k:<26}", DIM), (val, f"bold {CHALK}")) for k, val in dl], Text(""), Text("value TCS --growth 10 changes an assumption. Not advice.", DIM))
    else:
        dcf = Text(why, "#d8c39a")
    p1 = panel(f"DCF · {t}", dcf, f"as of {v.as_of:%d %b %Y}" if v else "value")
    # the option at the money, Black-76
    if spot and opts and ex:
        s = spot[0]
        k = min({o[0] for o in opts}, key=lambda x: abs(x - s))
        tt = max((ex - d).days, 0.5) / 365
        c0 = next((o[2] for o in opts if o[0] == k and o[1] == "CE"), None)
        p0 = next((o[2] for o in opts if o[0] == k and o[1] == "PE"), None)
        # the forward the two prices agree on (put-call parity), so the call and the put give one volatility
        f = k + (c0 - p0) * math.exp(optdesk.R * tt) if c0 and p0 else fut[0] if fut and fut[0] else s * math.exp(optdesk.R * tt)
        rows = []
        for kind in ("CE", "PE"):
            px = next((o[2] for o in opts if o[0] == k and o[1] == kind), None)
            iv = optdesk.implied(px, f, k, tt, kind) if px else None
            g = optdesk.greeks(f, k, tt, iv, kind) if iv else {}
            rows.append([("Call" if kind == "CE" else "Put"), money(px), Text(f"{iv * 100:.1f}%" if iv else "–", CHALK), money(optdesk.price(f, k, tt, iv, kind)) if iv else Text("–"),
                         money(g.get("delta"), 3), money(g.get("gamma"), 5), money(g.get("theta"), 2), money(g.get("vega"), 2)])
        opt = Group(Text.assemble(("Nifty ", DIM), (f"{s:,.2f}", f"bold {CHALK}"), ("   strike ", DIM), (f"{k:,.0f}", f"bold {COPPER}"), ("   forward ", DIM), (f"{f:,.2f}", CHALK), ("   expiry ", DIM), (f"{ex:%d %b %Y}", CHALK), (f"   {tt * 365:.0f} days", DIM)),
                    Text(""), table(["", "Price", "Implied vol", "Black-76", "Delta", "Gamma", "Theta ₹/day", "Vega"], rows))
    else:
        opt = Text("No Nifty options in the database.", DIM)
    p2 = panel("Option at the money, Black-76", opt, f"prices of {d:%d %b %Y}" if d else "12 options")
    # what a round trip costs, from the rates file
    r = sb.rates()
    cost_rows = []
    for seg in r["segments"]:
        c = sb.charges(seg, 100000, 100000, 20.0 if seg != "delivery" else 0.0, r)
        cost_rows.append([seg, money(c["STT"]), money(c["Exchange"]), money(c["Stamp duty"]), money(c["GST"]), money(c["Brokerage"]), money(c["Total"]), money(c["Total"] / 2000, 3)])
    p3 = panel("A ₹1 lakh buy and sell: what it costs, ₹", table(["Kind", "STT", "Exchange", "Stamp", "GST", "Brokerage", "Total", "% of it"], cost_rows), "47 cost sim, " + str(r.get("version", "")))
    return [(1, [(1, p1), (1, p2)]), (1, [(1, p3)])], f"quant suite  ·  {t}", f"{d:%d %b %Y}" if d else ""
