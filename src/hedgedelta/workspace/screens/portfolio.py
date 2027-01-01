"""Portfolio: your saved portfolio, what it is worth now, how it got there, and where the money sits."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import _con, _dates, _index_rows, _moved, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, DOWN, UP, area, bars, heat, money, panel, pct, spark, table  # noqa: F401



@add("portfolio", "Portfolio", "a saved portfolio: value now, profit and loss, the value over time, by sector and by share;  ws portfolio NAME")
def portfolio(text, w, h):
    from datetime import date

    from ... import app
    from ... import portfolio as pf
    have = pf.saved()
    if not have:
        raise app.Stop("You have no saved portfolio yet. Make one with 36, or: portfolio create")
    name = text.strip() or have[0][0]
    p = pf.load(name)
    if not p["holdings"]:
        raise app.Stop(f"The portfolio {p['name']} holds nothing yet. Add to it with: portfolio edit {p['name']}")
    with _con() as con:
        rows = []
        for x in p["holdings"]:
            now = pf.close_on(con, x["ticker"])  # the last close: no call to the exchanges every 30 seconds
            price = now[1] if now else None
            cost = x["shares"] * x["price"]
            value = x["shares"] * price if price else None
            rows.append({**x, "now": price, "cost": cost, "value": value})
        tickers = [r["ticker"] for r in rows if not pf.is_fund(r["ticker"])]
        sectors = dict(con.execute("SELECT ticker, coalesce(sector, 'Other') FROM companies WHERE ticker IN (SELECT unnest(?))", [tickers]).fetchall())
        start = min(r["bought_on"] for r in rows)
        hist = con.execute("""SELECT date, ticker, close FROM daily_prices WHERE ticker IN (SELECT unnest(?)) AND date >= ? AND close > 0
                              AND exchange = 'NSE' ORDER BY date""", [tickers, start]).fetchall()
    # the value each day of the shares held by then, at that day's close (funds left out of the curve)
    by_day: dict = {}
    last: dict = {}
    for d, t, c in hist:
        last[t] = c
        by_day[d] = sum(r["shares"] * last[r["ticker"]] for r in rows if r["ticker"] in last and r["bought_on"] <= d)
    curve = sorted(by_day.items())[-period()[1]:]
    cost = sum(r["cost"] for r in rows)
    value = sum(r["value"] or r["cost"] for r in rows)
    gain = value - cost
    left = w * 3 // 5
    facts = [("Portfolio", p["name"]), ("Put in", f"₹{money(cost, 0).plain}"), ("Worth now", f"₹{money(value, 0).plain}"),
             ("Profit or loss", f"₹{money(gain, 0).plain}  ({gain / cost * 100:+.2f}%)" if cost else "–"), ("Since", f"{start:%d %b %Y}"),
             ("Holdings", str(len(rows))), ("Cash not invested", f"₹{money((p['amount'] or cost) - cost, 0).plain}" if p.get("amount") else "–")]
    summary = panel("Summary", Group(*[Text.assemble((f"{k:<20}", DIM), (v, f"bold {UP if k == 'Profit or loss' and gain >= 0 else DOWN if k == 'Profit or loss' else CHALK}")) for k, v in facts]), "36 portfolio")
    chart = panel(f"Value of the shares held · {period()[0]}", area([v for _, v in curve], left - 4, max(6, (h - 2) // 2 - 4), _dates(curve)), _moved(curve), lit=True)
    hold = panel("Holdings", table(["Share", "Shares", "Bought at", "Now", "Value ₹", "P&L %", "Weight %"],
                 [[r["ticker"], money(r["shares"], 0), money(r["price"]), money(r["now"]), money(r["value"], 0),
                   pct((r["now"] / r["price"] - 1) * 100 if r["now"] and r["price"] else None), money((r["value"] or r["cost"]) / value * 100 if value else None, 1)]
                  for r in sorted(rows, key=lambda r: -(r["value"] or r["cost"]))]), "prices: last close")
    sec: dict = {}
    for r in rows:
        k = "Mutual funds" if pf.is_fund(r["ticker"]) else sectors.get(r["ticker"], "Other")
        sec[k] = sec.get(k, 0) + (r["value"] or r["cost"])
    alloc = panel("Where the money sits, %", bars(sorted([(k, v / value * 100) for k, v in sec.items()], key=lambda x: -x[1]), w - left - 6, lambda v: f"{v:.1f}%"))
    others = panel("Your portfolios", table(["Name", "Amount ₹"], [[n, money(a, 0)] for n, a, *_ in have]), "ws portfolio NAME")
    return [(5, [(3, chart), (2, summary)]), (5, [(3, hold), (2, Group(alloc, others))])], f"portfolio  ·  {p['name']}", f"{date.today():%d %b %Y}"
