"""Equity Trading: a share's price and day, the order ticket as it stands, and the paper book. delta sends no real orders."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import _con, _dates, _index_rows, _moved, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, DOWN, UP, area, bars, heat, money, panel, pct, spark, table  # noqa: F401



@add("trading", "Equity Trading", "a share's price and day, the order ticket and why it would be refused, price bands, and the paper book;  ws trading TCS")
def trading(text, w, h):
    from ... import app, ats, paper
    t_ = text.strip() or "RELIANCE"
    with _con() as con:
        t, name = app.resolve(con, t_)
        px = con.execute("SELECT date, open, high, low, close, prev_close, volume, turnover, trades, deliv_qty FROM daily_prices WHERE ticker = ? AND exchange = 'NSE' AND close > 0 ORDER BY date DESC LIMIT ?",
                         [t, max(period()[1], 2)]).fetchall()[::-1]
        lim = con.execute("SELECT item, value, as_of FROM trading_limits WHERE ticker = ? QUALIFY row_number() OVER (PARTITION BY item ORDER BY as_of DESC) = 1 ORDER BY item LIMIT 12", [t]).fetchall()
    if not px:
        raise app.Stop(f"No NSE prices of {t} in the database.")
    d = px[-1]
    left = w * 3 // 5
    chart = panel(f"{t} · {period()[0]}", area([r[4] for r in px], left - 4, max(6, (h - 2) // 2 - 4), _dates(px)), _moved(px, 4), lit=True)
    ch = (d[4] / d[5] - 1) * 100 if d[5] else None
    day = [("Date", f"{d[0]:%d %b %Y}"), ("Open", money(d[1]).plain), ("High", money(d[2]).plain), ("Low", money(d[3]).plain), ("Close", money(d[4]).plain),
           ("Change", f"{ch:+.2f}%" if ch is not None else "–"), ("Volume", money(d[6], 0).plain), ("Traded ₹ cr", money((d[7] or 0) / 1e7, 1).plain),
           ("Trades", money(d[8], 0).plain), ("Delivered %", f"{d[9] / d[6] * 100:.1f}%" if d[9] and d[6] else "–")]
    dayp = panel("The day", Group(*[Text.assemble((f"{k:<14}", DIM), (v, f"bold {CHALK}")) for k, v in day]), "4 prices")
    ok, why = ats.may_send()
    ticket = Group(Text.assemble(("Buy or sell ", DIM), (t, f"bold {COPPER}"), ("   at market or a limit", DIM)), Text(""),
                   Text.assemble(("State  ", DIM), (ats.indicator(), CHALK)),
                   Text(why or "Ready.", "bold " + (UP if ok else "#d8c39a")), Text(""),
                   Text("delta sends no real orders: 39 is where a ticket goes once an OMS, limits (50) and Algo-ID (54) are set.", DIM))
    tk = panel("Order ticket", ticket, "39 order ticket")
    bands = panel("Price bands and limits", table(["Item", "Value", "As of"], [[i, (v or "")[:20] if isinstance(v, str) else money(v), f"{a:%d %b}" if a else ""] for i, v, a in lim], right=set()) if lim else Text("none kept for it", DIM), "43")
    try:
        open_ = paper.trades(open_only=True)
    except Exception:  # noqa: BLE001  no accounts store here
        open_ = []
    book = panel("Paper book, dummy money", table(["#", "Trade", "Symbol", "Expiry", "Lots", "Premium ₹"], [[str(x["id"]), x["name"][:20], x["symbol"], f"{x['expiry']:%d %b}", str(x["lots"]), money(x["premium"], 0)] for x in open_]) if open_ else Text("no open paper trades: optdesk paper opens one", DIM), "48 paper")
    return [(5, [(3, chart), (2, dayp)]), (5, [(2, tk), (1, bands), (2, book)])], f"trading  ·  {t}  ·  {name}", f"{d[0]:%d %b %Y}"
