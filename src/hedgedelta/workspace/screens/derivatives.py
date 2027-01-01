"""Derivatives: an option chain and open interest by strike."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import *  # noqa: F403  the shared readers: _con, _index_rows, _movers, _news ...
from ..data import _con, _dates, _has, _index_rows, _moved, _movers, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, area, bars, heat, money, panel, pct, spark, table  # noqa: F401


@add("derivatives", "Derivatives", "an index's or share's options: open interest by strike, the chain, put-call ratio;  ws derivatives NIFTY")
def derivatives(text, w, h):
    sym = (text.strip() or "NIFTY").upper()
    with _con() as con:
        d = con.execute("SELECT max(date) FROM options WHERE symbol = ?", [sym]).fetchone()[0]
        if not d:
            from ... import app
            raise app.Stop(f"No options of {sym} in the database. Try NIFTY, BANKNIFTY or a share's symbol.")
        ex = con.execute("SELECT min(expiry) FROM options WHERE symbol = ? AND date = ? AND expiry >= ?", [sym, d, d]).fetchone()[0]
        ch = con.execute("""SELECT strike, max(oi) FILTER (kind = 'CE'), max(oi) FILTER (kind = 'PE'), max(close) FILTER (kind = 'CE'), max(close) FILTER (kind = 'PE'),
                                   max(oi_change) FILTER (kind = 'CE'), max(oi_change) FILTER (kind = 'PE')
                            FROM options WHERE symbol = ? AND date = ? AND expiry = ? GROUP BY strike ORDER BY strike""", [sym, d, ex]).fetchall()
        idx = {"NIFTY": "Nifty 50", "BANKNIFTY": "Nifty Bank", "FINNIFTY": "Nifty Financial Services", "MIDCPNIFTY": "Nifty Midcap Select", "NIFTYNXT50": "Nifty Next 50"}.get(sym)
        spot = con.execute("SELECT close FROM index_prices WHERE index_name = ? AND date <= ? ORDER BY date DESC LIMIT 1", [idx, d]).fetchone() if idx else \
            con.execute("SELECT close FROM daily_prices WHERE ticker = ? AND date <= ? AND exchange = 'NSE' ORDER BY date DESC LIMIT 1", [sym, d]).fetchone()
    s = spot[0] if spot else None
    if s is None:  # no price: where calls and puts cost the same is about where the price is (put-call parity)
        both = [r for r in ch if r[3] and r[4]]
        s = min(both, key=lambda r: abs(r[3] - r[4]))[0] if both else None
    if s:
        ch = sorted(ch, key=lambda r: abs(r[0] - s))[: max(10, h - 10)]
        ch.sort()
    call_oi, put_oi = sum(r[1] or 0 for r in ch), sum(r[2] or 0 for r in ch)
    tbl = table(["Call OI", "Δ OI", "Call", "Strike", "Put", "Δ OI", "Put OI"],
                [[money(a, 0), money(e, 0), money(c), Text(f"{k:,.0f}", f"bold {COPPER}" if s and abs(k - s) == min(abs(x[0] - s) for x in ch) else CHALK), money(p), money(f, 0), money(b, 0)]
                 for k, a, b, c, p, e, f in ch], right=set(range(7)))
    side = w * 2 // 5
    top = max([r[1] or 0 for r in ch] + [r[2] or 0 for r in ch]) or 1
    room = max(4, (side - 14) // 2)
    oi_lines = [Text.assemble((" " * (room - round((a or 0) / top * room)), ""), ("█" * round((a or 0) / top * room), "#ff6b68"), (f" {k:>7,.0f} ", f"bold {COPPER}" if s and k == min(ch, key=lambda r: abs(r[0] - s))[0] else CHALK),
                              ("█" * round((b or 0) / top * room), "#4fd18b")) for k, a, b, *_ in ch]
    oi = Group(Text.assemble(("calls".rjust(room), "#ff6b68"), ("  strike  ", DIM), ("puts", "#4fd18b")), *oi_lines)
    summary = Text.assemble(("Spot ", DIM), (f"{s:,.2f}" if s else "–", f"bold {CHALK}"), ("   Put-call ratio ", DIM), (f"{put_oi / call_oi:.2f}" if call_oi else "–", f"bold {COPPER}"),
                            ("   Expiry ", DIM), (f"{ex:%d %b %Y}", CHALK))
    out = [(1, [(3, panel(f"{sym} option chain", Group(summary, Text(""), tbl), "12 options")), (2, panel("Open interest by strike", oi))])]
    return out, f"derivatives  ·  {sym}", f"{d:%d %b %Y}"
