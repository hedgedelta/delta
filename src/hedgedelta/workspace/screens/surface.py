"""Surface Analytics: implied volatility by strike and expiry."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import *  # noqa: F403  the shared readers: _con, _index_rows, _movers, _news ...
from ..data import _con, _dates, _has, _index_rows, _moved, _movers, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, area, bars, heat, money, panel, pct, spark, table  # noqa: F401


@add("surface", "Surface Analytics", "implied volatility of an index's or share's options by strike and expiry;  ws surface NIFTY")
def surface(text, w, h):
    import math
    from ... import app, optdesk
    sym = (text.strip() or "NIFTY").upper()
    with _con() as con:
        d = con.execute("SELECT max(date) FROM options WHERE symbol = ?", [sym]).fetchone()[0]
        if not d:
            raise app.Stop(f"No options of {sym} in the database. Try NIFTY, BANKNIFTY or a share's symbol.")
        rows = con.execute("SELECT expiry, strike, kind, coalesce(nullif(close, 0), settle), oi FROM options WHERE symbol = ? AND date = ? AND expiry > ?", [sym, d, d]).fetchall()
        fut = dict(con.execute("SELECT expiry, coalesce(nullif(close, 0), settle) FROM futures WHERE symbol = ? AND date = ?", [sym, d]).fetchall())
        idx = {"NIFTY": "Nifty 50", "BANKNIFTY": "Nifty Bank", "FINNIFTY": "Nifty Financial Services", "MIDCPNIFTY": "Nifty Midcap Select", "NIFTYNXT50": "Nifty Next 50"}.get(sym)
        sp = con.execute("SELECT close FROM index_prices WHERE index_name = ? AND date <= ? ORDER BY date DESC LIMIT 1", [idx, d]).fetchone() if idx else \
            con.execute("SELECT close FROM daily_prices WHERE ticker = ? AND date <= ? AND exchange = 'NSE' ORDER BY date DESC LIMIT 1", [sym, d]).fetchone()
    spot = sp[0] if sp else None
    if not spot:
        raise app.Stop(f"No price of {sym} on {d:%d %b %Y} to work the volatility from.")
    exps = sorted({r[0] for r in rows})[:8]
    iv = {}
    for e, k, kind, p, oi in rows:
        if e not in exps or not p or not oi:
            continue
        if (kind == "CE" and k < spot) or (kind == "PE" and k > spot):
            continue  # the option out of the money says it best
        t = max((e - d).days, 0.5) / 365
        f = fut.get(e) or spot * math.exp(optdesk.R * t)
        v = optdesk.implied(p, f, k, t, kind)
        if v and 0.01 < v < 3:
            iv[(e, k)] = v * 100
    if not iv:
        raise app.Stop("No option prices good enough to work volatility from.")
    strikes = sorted({k for _, k in iv if abs(k / spot - 1) <= 0.08})
    step = max(1, len(strikes) // max(8, h - 14))
    strikes = strikes[::step]
    lo, hi = min(iv.values()), max(iv.values())
    def cell(v):
        if v is None:
            return Text("–", DIM)
        k = (v - lo) / ((hi - lo) or 1)
        return Text(f"{v:5.1f}", f"bold {CHALK} on #%02x%02x%02x" % (int(30 + 150 * k), int(26 + 90 * k), int(20 + 30 * k)))
    tbl = table(["Strike", *[f"{e:%d %b}" for e in exps]],
                [[Text(f"{k:,.0f}", f"bold {COPPER}" if abs(k - spot) == min(abs(x - spot) for x in strikes) else CHALK), *[cell(iv.get((e, k))) for e in exps]] for k in strikes],
                right=set(range(len(exps) + 1)))
    near = exps[0]
    smile = [(f"{k:,.0f}", iv[(near, k)]) for k in strikes if (near, k) in iv]
    atm = []
    for e in exps:
        got = [(abs(k - spot), v) for (ee, k), v in iv.items() if ee == e]
        if got:
            atm.append((f"{e:%d %b %y}", min(got)[1]))
    side = w * 2 // 5
    out = [(1, [(3, panel(f"{sym} implied volatility, % a year", Group(Text.assemble(("Spot ", DIM), (f"{spot:,.2f}", f"bold {CHALK}"), ("   darker = calmer, brighter = more feared", DIM)), Text(""), tbl), "Black-76 on closing prices")),
                (2, Group(panel(f"Smile, {near:%d %b}", bars(smile, side - 4, lambda v: f"{v:.1f}%")), panel("At the money, by expiry", bars(atm, side - 4, lambda v: f"{v:.1f}%"))))])]
    return out, f"surface  ·  {sym}", f"{d:%d %b %Y}"
