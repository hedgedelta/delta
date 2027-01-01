"""What the workspaces read, shared by the screens."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from . import period
from .widgets import CHALK, COPPER, DIM, panel

MAJOR = ["Nifty 50", "Nifty Next 50", "Nifty Bank", "Nifty Financial Services", "Nifty IT", "Nifty Midcap 100", "Nifty Smallcap 100", "Nifty 500", "India VIX"]
SECTORS = ["Nifty Auto", "Nifty Bank", "Nifty Private Bank", "Nifty PSU Bank", "Nifty Financial Services", "Nifty IT", "Nifty FMCG", "Nifty Pharma",
           "Nifty Healthcare Index", "Nifty Metal", "Nifty Energy", "Nifty Oil & Gas", "Nifty Realty", "Nifty Media", "Nifty Consumer Durables",
           "Nifty Infrastructure", "Nifty Commodities", "Nifty Services Sector", "Nifty CPSE", "Nifty PSE"]
SHORT = {"Nifty Financial Services": "Fin Services", "Nifty Healthcare Index": "Healthcare", "Nifty Consumer Durables": "Cons Durables",
         "Nifty Services Sector": "Services", "Nifty Infrastructure": "Infra", "Nifty Private Bank": "Pvt Bank"}


def _dates(rows):
    """The first and last date under a chart."""
    return (f"{rows[0][0]:%d %b %Y}", f"{rows[-1][0]:%d %b %Y}") if rows else None


def _moved(rows, i: int = 1) -> str:
    """The change over the period shown, and the last value: the note on a chart's panel."""
    if len(rows) < 2 or not rows[0][i]:
        return ""
    return f"{(rows[-1][i] / rows[0][i] - 1) * 100:+.1f}% in {period()[0]}  ·  {rows[-1][i]:,.2f}   zoom: + − or wheel"


def _con():
    from .. import app
    app.need_db()
    return app.connect()


def _short(n: str) -> str:
    return SHORT.get(n, n.replace("Nifty ", ""))


def _index_rows(con, names: list[str]):
    """Last close, 1 day, 1 month and 1 year change, and 60 closes for a spark line, of each index."""
    q = con.execute("""WITH x AS (SELECT index_name, date, close, row_number() OVER (PARTITION BY index_name ORDER BY date DESC) AS n
                                  FROM index_prices WHERE index_name IN (SELECT unnest(?)) AND date >= current_date - 400 AND close > 0)
                       SELECT index_name, max(date) FILTER (n = 1), max(close) FILTER (n = 1), max(close) FILTER (n = 2), max(close) FILTER (n = 22),
                              max(close) FILTER (n = 250), list(close ORDER BY date) FILTER (n <= 60), max(date) FILTER (n = 1)
                       FROM x GROUP BY index_name""", [names]).fetchall()
    got = {r[0]: r for r in q}
    out = []
    for n in names:
        if n in got:
            _, d, c, c1, c22, c250, last60, _ = got[n]
            ch = lambda a: (c / a - 1) * 100 if a else None  # noqa: E731
            out.append((n, d, c, ch(c1), ch(c22), ch(c250), last60))
    return out


def _movers(con, day, n: int = 8):
    rows = con.execute("""SELECT ticker, close, (close / nullif(prev_close, 0) - 1) * 100 AS ch, turnover FROM daily_prices
                          WHERE exchange = 'NSE' AND series = 'EQ' AND date = ? AND turnover > 5e7 AND prev_close > 0""", [day]).fetchall()
    rows = [r for r in rows if r[2] is not None]
    up = sorted(rows, key=lambda r: -r[2])[:n]
    down = sorted(rows, key=lambda r: r[2])[:n]
    active = sorted(rows, key=lambda r: -r[3])[:n]
    adv = sum(r[2] > 0 for r in rows)
    dec = sum(r[2] < 0 for r in rows)
    return up, down, active, adv, dec, len(rows)


def _news(limit: int = 12, ticker: str | None = None):
    import duckdb

    from .. import app
    f = app.data() / "news.duckdb"
    if not f.exists():
        return []
    try:
        with duckdb.connect(str(f), read_only=True) as c:
            if ticker:
                return c.execute("""SELECT n.published_at, n.source, n.title FROM news n JOIN news_companies k USING (news_id) WHERE k.ticker = ?
                                    ORDER BY n.published_at DESC LIMIT ?""", [ticker, limit]).fetchall()
            return c.execute("SELECT published_at, source, title FROM news WHERE published_at <= now()::TIMESTAMP ORDER BY published_at DESC LIMIT ?", [limit]).fetchall()
    except Exception:
        return []


def _news_panel(items, width, title="News", note="7 news, 21 feed"):
    lines = [Text.assemble((f"{d:%d %b %H:%M} " if d else "", DIM), (f"{(s or '')[:12]:<12} ", COPPER), (t[: max(10, width - 32)], CHALK)) for d, s, t in items]
    return panel(title, Group(*lines) if lines else Text("no news kept yet; 21 starts the feed", DIM), note)



def _has(con, table_name, col):
    return bool(con.execute("SELECT 1 FROM information_schema.columns WHERE table_name = ? AND column_name = ?", [table_name, col]).fetchone())


