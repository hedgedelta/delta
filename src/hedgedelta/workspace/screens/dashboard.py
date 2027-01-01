"""Dashboard: the market at a glance."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import *  # noqa: F403  the shared readers: _con, _index_rows, _movers, _news ...
from ..data import _con, _dates, _has, _index_rows, _moved, _movers, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, area, bars, heat, money, panel, pct, spark, table  # noqa: F401


@add("dashboard", "Dashboard", "the market at a glance: Nifty, indices, sectors, movers, deals, news")
def dashboard(text, w, h):
    with _con() as con:
        idx = _index_rows(con, MAJOR)
        sec = _index_rows(con, SECTORS)
        nifty = con.execute("SELECT date, close FROM index_prices WHERE index_name = 'Nifty 50' AND close > 0 ORDER BY date DESC LIMIT ?", [period()[1]]).fetchall()[::-1]
        day = con.execute("SELECT max(date) FROM daily_prices WHERE exchange = 'NSE'").fetchone()[0]
        up, down, active, adv, dec, n = _movers(con, day, 7)
        deals = con.execute("""SELECT ticker, client_name, side, quantity * price / 1e7 AS cr FROM deals WHERE deal_date = (SELECT max(deal_date) FROM deals)
                               ORDER BY cr DESC LIMIT 7""").fetchall()
    left = w * 3 // 5
    chart_h = max(6, (h - 2) * 5 // 16 - 4)
    nf = panel(f"Nifty 50 · {period()[0]}", area([c for _, c in nifty], left - 4, chart_h, _dates(nifty)), _moved(nifty), lit=True)
    it = panel("Indices", table(["Index", "Last", "1d", "1m", "1y", "60 days"],
                                [[_short(n) if n != "Nifty 50" else n, money(c), pct(a), pct(b), pct(y), spark(s[-max(6, left - 66):])] for n, _, c, a, b, y, s in idx]), "4 prices, index")
    ht = panel("Sectors", Group(Text("today", DIM), heat([(_short(n), a) for n, _, _, a, _, _, _ in sec], w - left - 4), Text("one month", DIM),
                                 heat([(_short(n), b) for n, _, _, _, b, _, _ in sec], w - left - 4)), "37 sectors")
    mv = lambda rows: table(["Share", "Close", "Change"], [[t, money(c), pct(ch)] for t, c, ch, _ in rows])  # noqa: E731
    br = Text.assemble((f"{adv} up", "#4fd18b"), ("  ", ""), (f"{dec} down", "#ff6b68"), (f"  of {n} NSE shares trading over ₹5 cr", DIM))
    dl = panel("Big deals, latest day", table(["Share", "Who", "Side", "₹ cr"], [[t, (c or "")[:26], Text(s or "", "#4fd18b" if (s or "").upper().startswith("B") else "#ff6b68"), money(v, 1)] for t, c, s, v in deals], right={3}), "5 deals")
    rows = [(5, [(3, nf), (2, ht)]),
            (4, [(3, it), (2, Group(panel("Gainers", mv(up), f"{day:%d %b}"), ))]),
            (4, [(2, panel("Losers", mv(down))), (2, panel("Most traded", table(["Share", "Close", "₹ cr"], [[t, money(c), money(v / 1e7, 0)] for t, c, _, v in active]), "")), (2, dl)]),
            (3, [(1, _news_panel(_news(8), w))])]
    return rows, "dashboard  ·  " + br.plain, f"{day:%d %b %Y}"
