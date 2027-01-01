"""M&A Analytics: stakes, buybacks, share sales."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import *  # noqa: F403  the shared readers: _con, _index_rows, _movers, _news ...
from ..data import _con, _dates, _has, _index_rows, _moved, _movers, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, area, bars, heat, money, panel, pct, spark, table  # noqa: F401


@add("ma", "M&A Analytics", "stakes bought and sold under the takeover rules, buybacks, share sales and placements")
def mna(text, w, h):
    with _con() as con:
        big = con.execute("""SELECT DISTINCT disclosed_on, ticker, holder, side, pct, pct_after FROM takeover_filings
                             WHERE disclosed_on >= (SELECT max(disclosed_on) FROM takeover_filings) - 90 AND pct IS NOT NULL ORDER BY pct DESC LIMIT ?""", [max(8, h // 2 - 4)]).fetchall()
        hc = con.execute("""SELECT DISTINCT event_date, ticker, upper(holder), event, pct, pct_after FROM holding_changes
                            WHERE event_date >= (SELECT max(event_date) FROM holding_changes) - 30 AND pct IS NOT NULL ORDER BY abs(pct) DESC LIMIT ?""", [max(8, h // 2 - 4)]).fetchall()
        bb = con.execute("""SELECT ticker, count(*), max(published_at) FROM buybacks_daily WHERE published_at >= now()::TIMESTAMP - INTERVAL 30 DAY
                            GROUP BY 1 ORDER BY 3 DESC LIMIT ?""", [max(8, h // 2 - 4)]).fetchall()
        od = con.execute("""SELECT filed_at, coalesce(ticker, company), replace(type, 'Public issue: ', '') FROM offer_documents
                            WHERE type LIKE 'Public issue%' OR type LIKE 'Institutional placement%' OR type ILIKE '%open offer%' OR type ILIKE '%takeover%'
                            ORDER BY filed_at DESC LIMIT ?""", [max(8, h // 2 - 4)]).fetchall()
        when = con.execute("SELECT max(disclosed_on) FROM takeover_filings").fetchone()[0]
    side = lambda s: Text(s or "", "#4fd18b" if (s or "").lower().startswith(("acq", "buy", "pur")) else "#ff6b68")  # noqa: E731
    t1 = panel("Biggest stakes moved, 90 days of takeover filings", table(["Date", "Share", "Who", "Side", "%", "Holds %"],
               [[f"{d:%d %b %y}", tk, (hd or "")[:30], side(sd), money(p), money(pa)] for d, tk, hd, sd, p, pa in big], right={4, 5}), f"to {when:%d %b %Y}" if when else "")
    t2 = panel("Holding changes, 30 days", table(["Date", "Share", "Who", "Event", "%", "Holds %"],
               [[f"{d:%d %b %y}" if d else "", tk, (hd or "")[:26], (ev or "")[:14], money(p), money(pa)] for d, tk, hd, ev, p, pa in hc], right={4, 5}), "23 insiders")
    t3 = panel("Buybacks running, 30 days", table(["Share", "Daily reports", "Last"], [[tk, money(n, 0), f"{d:%d %b}"] for tk, n, d in bb]), "")
    t4 = panel("Share sales and placements filed", table(["Filed", "Company", "Document"], [[f"{d:%d %b %y}", (c or "")[:24], (ty or "")[:34]] for d, c, ty in od], right=set()), "33 upcoming")
    return [(1, [(3, t1), (2, t3)]), (1, [(3, t2), (2, t4)])], "m&a", f"{when:%d %b %Y}" if when else ""
