"""Equity Screener: every NSE share by size, value, quality and trend."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import *  # noqa: F403  the shared readers: _con, _index_rows, _movers, _news ...
from ..data import _con, _dates, _has, _index_rows, _moved, _movers, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, area, bars, heat, money, panel, pct, spark, table  # noqa: F401


FIELDS = {"cap": "market cap, ₹ cr", "pe": "price to last 4 quarters' profit", "pb": "price to book", "roe": "return on equity, %",
          "margin": "net margin, %", "growth": "revenue, last 4 quarters against the 4 before, %", "r1m": "change in a month, %",
          "r1y": "change in a year, %", "traded": "traded a day, ₹ cr, average of a month", "price": "last close, ₹"}


def _screen_words(text: str):
    import re
    rules, sort, desc = [], "cap", True
    for w in text.lower().replace(",", " ").split():
        if m := re.fullmatch(r"([a-z0-9]+)(<=|>=|<|>|=)(-?[\d.]+)", w):
            if m[1] not in FIELDS:
                from ... import app
                raise app.Stop(f"No field '{m[1]}'. Fields: {', '.join(FIELDS)}")
            rules.append((m[1], m[2], float(m[3])))
        elif w.startswith("sort"):
            pass
        elif w.lstrip("-") in FIELDS:
            sort, desc = w.lstrip("-"), not w.startswith("-")
    return rules, sort, desc


@add("screener", "Equity Screener", "every NSE share by size, value, quality and trend;  ws screener pe<20 roe>15 cap>5000 roe")
def screener(text, w, h):
    rules, sort, desc = _screen_words(text or "")
    with _con() as con:
        day = con.execute("SELECT max(date) FROM daily_prices WHERE exchange = 'NSE'").fetchone()[0]
        df = con.execute("""
            WITH p AS (SELECT ticker, arg_max(close, date) AS price, max(date) AS last,
                              arg_min(close, date) FILTER (date >= ? - 31) AS m1, arg_min(close, date) FILTER (date >= ? - 366) AS y1,
                              avg(turnover) FILTER (date >= ? - 31) / 1e7 AS traded
                       FROM daily_prices WHERE exchange = 'NSE' AND series = 'EQ' AND date >= ? - 366 AND close > 0 GROUP BY ticker HAVING max(date) = ?),
                 q AS (SELECT ticker, period_end, revenue, net_profit, row_number() OVER (PARTITION BY ticker ORDER BY period_end DESC) AS n
                       FROM (SELECT * FROM financial_statements WHERE months = 3 QUALIFY row_number() OVER (PARTITION BY ticker, period_end ORDER BY nature = 'Consolidated' DESC) = 1)),
                 f AS (SELECT ticker, sum(net_profit) FILTER (n <= 4) AS profit, sum(revenue) FILTER (n <= 4) AS rev, sum(revenue) FILTER (n BETWEEN 5 AND 8) AS rev_before,
                              count(*) FILTER (n <= 4) AS got FROM q WHERE n <= 8 GROUP BY ticker),
                 e AS (SELECT ticker, arg_max(total_equity, period_end) FILTER (total_equity > 0) AS equity,
                              arg_max(paid_up_equity, period_end) FILTER (paid_up_equity > 0) AS paid FROM financial_statements GROUP BY ticker)
            SELECT p.ticker, c.company_name AS name, p.price, p.price * e.paid / nullif(c.face_value, 0) / 1e7 AS cap, p.traded,
                   (p.price / p.m1 - 1) * 100 AS r1m, (p.price / p.y1 - 1) * 100 AS r1y,
                   CASE WHEN f.got = 4 THEN f.profit END AS profit, CASE WHEN f.got = 4 THEN f.rev END AS rev, f.rev_before, e.equity
            FROM p JOIN companies c USING (ticker) LEFT JOIN f USING (ticker) LEFT JOIN e USING (ticker)""", [day] * 5).df()
    cr = df["cap"] * 1e7
    df["pe"] = (cr / df["profit"]).where(df["profit"] > 0)
    df["pb"] = (cr / df["equity"]).where(df["equity"] > 0)
    df["roe"] = (df["profit"] / df["equity"] * 100).where(df["equity"] > 0)
    df["margin"] = (df["profit"] / df["rev"] * 100).where(df["rev"] > 0)
    df["growth"] = ((df["rev"] / df["rev_before"] - 1) * 100).where(df["rev_before"] > 0)
    ops = {"<": lambda a, b: a < b, ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b, "=": lambda a, b: a == b}
    for f_, op, v in rules:
        df = df[ops[op](df[f_], v)]
    df = df.sort_values(sort, ascending=not desc, na_position="last")
    shown = df.head(max(10, h - 8))
    cols = ["ticker", "name", "price", "cap", "pe", "pb", "roe", "margin", "growth", "r1m", "r1y", "traded"]
    heads = ["Share", "Company", "Price", "Cap ₹ cr", "P/E", "P/B", "ROE %", "Margin %", "Growth %", "1m", "1y", "₹ cr a day"]
    rows = []
    for r in shown[cols].itertuples(index=False):
        rows.append([r.ticker, (r.name or "")[:26], money(r.price), money(r.cap, 0), money(r.pe, 1), money(r.pb, 1), money(r.roe, 1), money(r.margin, 1),
                     pct(r.growth, 1), pct(r.r1m, 1), pct(r.r1y, 1), money(r.traded, 1)])
    side = w // 4
    said = Group(Text(f"{len(df):,} shares match" + (f" of {len(df) if not rules else ''}" if False else ""), f"bold {COPPER}"),
                 Text("sorted by " + FIELDS[sort] + (", highest first" if desc else ", lowest first"), DIM), Text(""),
                 *([Text("rules", COPPER)] + [Text(f"  {a} {o} {v:g}", CHALK) for a, o, v in rules] if rules else [Text("no rules: every share", DIM)]), Text(""),
                 Text("Fields", COPPER), *[Text.assemble((f"  {k:<7}", f"bold {CHALK}"), (v, DIM)) for k, v in FIELDS.items()], Text(""),
                 Text("Type rules like pe<20 roe>15 cap>5000, and a field to sort by, -pe for lowest first.", DIM),
                 Text("Figures are worked out from filings and prices in the database.", DIM))
    out = [(1, [(3, panel("Screener", table(heads, rows, right=set(range(2, 12))), "17 Run SQL for anything else")), (1, panel("How", said))])]
    return out, f"screener  ·  {len(df):,} shares", f"{day:%d %b %Y}"
