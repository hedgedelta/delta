"""The figures a predictor can use, as they were known on each evening."""
from __future__ import annotations

import struct
from datetime import date
from pathlib import Path

from .. import build

# name: (group, what it is, always there)
FIELDS = {
    "open": ("Price", "First price of the day, adjusted for splits and bonuses", True), "high": ("Price", "Highest price", True), "low": ("Price", "Lowest price", True), "close": ("Price", "Last price", True),
    "volume": ("Trading", "Shares traded, adjusted", False), "turnover": ("Trading", "Value traded, in rupees", False), "delivery": ("Trading", "Share of the volume that was delivered, 0 to 1 (NSE)", False),
    "market": ("Market", "BSE Sensex, the same for all shares", False), "breadth": ("Market", "Share of all stocks that rose that day, 0 to 1", False),
    "pe": ("Company", "Price against the profit of the last four quarters; complete only from 2026 on", False), "pb": ("Company", "Price against own capital; from 2021 on", False), "roe": ("Company", "Profit of four quarters against own capital; complete only from 2026 on", False), "profit_growth": ("Company", "Net profit of the quarter against a year before, 0.2 is +20%; mostly from 2026 on", False), "sales_growth": ("Company", "Sales of the quarter against a year before; mostly from 2026 on", False), "margin": ("Company", "Net profit against sales, four quarters; complete only from 2026 on", False),
    "deals": ("Money", "Block and bulk deals, bought less sold, in rupees", False), "insiders": ("Money", "Disclosed insider trades, bought less sold, in rupees, ten days late because they are filed late", False),
    "filings": ("Events", "Filings with BSE that day", False), "dividend": ("Events", "1 on the day a share trades without its dividend, bonus or split", False),
}
ALWAYS = [k for k, v in FIELDS.items() if v[2]]
MOST = 1000  # shares in one test
BENCH = "BSE SENSEX"
BACK = 400  # calendar days before the first one, from which the size of a share and the days it traded are counted
EVENTS = ("deals", "insiders", "filings", "dividend")


def span(root: Path) -> dict:
    con = build.market(root, 10)
    try:
        a, b = con.execute("SELECT min(date), max(date) FROM returns").fetchone()
        return {"first": str(a), "last": str(b), "shares": con.execute("SELECT count(DISTINCT ticker) FROM returns").fetchone()[0]}
    finally:
        con.close()


def load(root: Path, fields: list[str], start: str, end: str, top: int = 200, tickers: list[str] | None = None, warm: int = 260, told=lambda t: None, everything: bool = False):
    """One line for each share and day. `pick`: the share could be chosen that evening: it was among the `top` most traded then, not now.

    `everything`: all shares, and in `pick` the place by turnover that evening; `store` keeps that."""
    con = build.market(root, 10)
    try:
        start, end = date.fromisoformat(start), date.fromisoformat(end)
        told("Choosing the shares of each day")
        con.execute("CREATE TEMP TABLE cal AS SELECT date, row_number() OVER (ORDER BY date) AS k FROM (SELECT date FROM returns GROUP BY date HAVING count(*) > (SELECT count(*) / count(DISTINCT date) / 5 FROM returns))")
        first = con.execute("SELECT min(date) FROM cal WHERE k >= (SELECT min(k) FROM cal WHERE date >= ?) - ?", [start, warm]).fetchone()[0]
        if first is None:
            raise ValueError("There are no prices from that day on")
        con.execute("CREATE TEMP TABLE shares AS SELECT ticker FROM companies WHERE security_type = 'Equity' AND coalesce(instrument_type, 'Equity') = 'Equity'")
        con.execute(f"""CREATE TEMP TABLE base AS SELECT ticker, date, adj_close AS close, avg(turnover) OVER (PARTITION BY ticker ORDER BY date ROWS 62 PRECEDING) AS size, count(*) OVER (PARTITION BY ticker ORDER BY date) AS n, turnover
            FROM returns JOIN cal USING (date) WHERE adj_close > 0 AND date <= ? AND date >= CAST(? AS DATE) - {BACK} AND ticker IN (SELECT ticker FROM shares)""", [end, first])
        if tickers:
            con.execute("CREATE TEMP TABLE want AS SELECT unnest(?) AS ticker", [tickers])
            con.execute("CREATE TEMP TABLE picked AS SELECT ticker, date, TRUE AS pick FROM base WHERE ticker IN (SELECT ticker FROM want)")
        elif everything:
            con.execute("CREATE TEMP TABLE picked AS SELECT ticker, date, CASE WHEN n >= 20 THEN row_number() OVER (PARTITION BY date ORDER BY size DESC, ticker) ELSE 32767 END AS pick FROM base")
        else:
            con.execute(f"CREATE TEMP TABLE picked AS SELECT ticker, date, row_number() OVER (PARTITION BY date ORDER BY size DESC, ticker) <= {int(top)} AND n >= 20 AS pick FROM base")
        con.execute("CREATE TEMP TABLE used AS SELECT ticker FROM picked WHERE CAST(pick AS BOOLEAN) AND date >= ? GROUP BY ticker", [start])
        many = con.execute("SELECT count(*) FROM used").fetchone()[0]
        if not many:
            raise ValueError("None of these shares has prices in that time")
        if many > MOST and not everything:
            raise ValueError(f"That needs {many:,} different shares over the years, more than {MOST:,}. Choose fewer shares a day or a shorter time.")
        told(f"Reading prices of {many:,} shares")
        con.execute("""CREATE TEMP TABLE x AS WITH d AS (SELECT ticker, date, open, high, low, close, adj_factor, adj_volume, deliv_pct, exchange FROM daily_prices_adjusted WHERE date BETWEEN ? AND ? AND ticker IN (SELECT ticker FROM used) AND close > 0
                QUALIFY row_number() OVER (PARTITION BY ticker, date ORDER BY exchange = 'NSE' DESC, volume DESC) = 1)
            SELECT b.ticker, b.date, b.close, b.turnover, d.adj_volume AS volume, d.deliv_pct / 100 AS delivery, d.close AS raw, p.pick,
                coalesce(CASE WHEN d.open > 0 THEN d.open / d.close END, 1) * b.close AS open, coalesce(CASE WHEN d.high > 0 THEN greatest(d.high / d.close, 1) END, 1) * b.close AS high, coalesce(CASE WHEN d.low > 0 THEN least(d.low / d.close, 1) END, 1) * b.close AS low
            FROM base b JOIN picked p USING (ticker, date) LEFT JOIN d USING (ticker, date) WHERE b.date >= ? AND b.ticker IN (SELECT ticker FROM used)""", [first, end, first])
        extra, join = [], ""
        want = set(fields)
        if want & {"market", "breadth"}:
            con.execute("CREATE TEMP TABLE m AS SELECT c.date, i.close AS market, r.breadth FROM cal c LEFT JOIN (SELECT date, max(close) AS close FROM bse_index_prices WHERE index_name = ? GROUP BY date) i USING (date) LEFT JOIN (SELECT date, avg(CAST(ret > 0 AS INTEGER)) AS breadth FROM returns GROUP BY date) r USING (date)", [BENCH])
            join += " LEFT JOIN m USING (date)"
        if want & {"pe", "pb", "roe", "profit_growth", "sales_growth", "margin"}:
            told("Matching each day with the results known by then")
            con.execute("""CREATE TEMP TABLE f AS WITH q AS (SELECT ticker, period_end, known_from, revenue, net_profit, total_equity, CASE WHEN abs(eps_basic) > 0.05 AND net_profit / eps_basic > 0 THEN net_profit / eps_basic END AS shares FROM fundamentals WHERE months = 3 AND known_from IS NOT NULL AND ticker IN (SELECT ticker FROM used)
                    QUALIFY row_number() OVER (PARTITION BY ticker, period_end ORDER BY nature = 'Consolidated' DESC, known_from) = 1)
                SELECT ticker, CAST(max(known_from) OVER w AS DATE) AS known, CASE WHEN count(net_profit) OVER w = 4 AND date_diff('day', lag(period_end, 3) OVER o, period_end) < 290 THEN sum(net_profit) OVER w END AS year, CASE WHEN count(revenue) OVER w = 4 THEN sum(revenue) OVER w END AS sales, last_value(total_equity IGNORE NULLS) OVER w AS own, last_value(shares IGNORE NULLS) OVER w AS shares,
                    CASE WHEN date_diff('day', lag(period_end, 4) OVER o, period_end) < 380 AND lag(net_profit, 4) OVER o > 0 THEN net_profit / lag(net_profit, 4) OVER o - 1 END AS profit_growth, CASE WHEN date_diff('day', lag(period_end, 4) OVER o, period_end) < 380 AND lag(revenue, 4) OVER o > 0 THEN revenue / lag(revenue, 4) OVER o - 1 END AS sales_growth
                FROM q WINDOW o AS (PARTITION BY ticker ORDER BY period_end), w AS (PARTITION BY ticker ORDER BY period_end ROWS 3 PRECEDING)""")
            con.execute("""CREATE TEMP TABLE fx AS SELECT x.ticker, x.date, CASE WHEN year > 0 THEN x.raw * shares / year END AS pe, CASE WHEN own > 0 THEN x.raw * shares / own END AS pb, CASE WHEN own > 0 THEN year / own END AS roe, profit_growth, sales_growth, CASE WHEN sales > 0 THEN year / sales END AS margin FROM x ASOF JOIN f ON x.ticker = f.ticker AND x.date > f.known""")
            join += " LEFT JOIN fx USING (ticker, date)"
        # what happened between two trading days counts on the next one, never earlier
        late = lambda name, sql: con.execute(f"CREATE TEMP TABLE e_{name} AS SELECT x.ticker, x.date, sum(s.v) AS {name} FROM ({sql}) s ASOF JOIN (SELECT ticker, date FROM base) x ON s.ticker = x.ticker AND s.d <= x.date WHERE s.d >= DATE '{first}' - {BACK} GROUP BY ALL")  # noqa: E731
        for name, sql in (("deals", "SELECT ticker, deal_date AS d, CASE side WHEN 'BUY' THEN 1 WHEN 'SELL' THEN -1 ELSE 0 END * quantity * price AS v FROM deals WHERE deal_date IS NOT NULL"),
                          ("insiders", "SELECT ticker, traded_from + 10 AS d, CASE side WHEN 'Buy' THEN 1 WHEN 'Sell' THEN -1 ELSE 0 END * value AS v FROM insider_trades WHERE traded_from IS NOT NULL AND value < 1e11 AND coalesce(mode, '') NOT ILIKE '%esop%' AND coalesce(mode, '') NOT ILIKE '%gift%' AND coalesce(mode, '') NOT ILIKE '%inter%se%'"),
                          ("filings", "SELECT ticker, CAST(filed_at AS DATE) + CASE WHEN CAST(filed_at AS TIME) > TIME '15:30:00' THEN 1 ELSE 0 END AS d, 1 AS v FROM bse_filings WHERE filed_at IS NOT NULL"),
                          ("dividend", "SELECT DISTINCT ticker, ex_date AS d, 1 AS v FROM corporate_actions WHERE ex_date IS NOT NULL")):
            if name in want:
                late(name, sql)
                join += f" LEFT JOIN e_{name} USING (ticker, date)"
                extra.append(name)
        cols = [f"coalesce({c}, 0) AS {c}" if c in extra else f"{c}" for c in FIELDS if c in want or c in ALWAYS]
        told("Putting the days together")
        out = con.execute(f"SELECT x.ticker, x.date, x.pick, {', '.join('x.' + c if c in ('open', 'high', 'low', 'close', 'volume', 'turnover', 'delivery') else c for c in cols)} FROM x{join} ORDER BY x.date, x.ticker").df()
        bench = con.execute("SELECT date, max(close) AS close FROM bse_index_prices WHERE index_name = ? AND date BETWEEN ? AND ? GROUP BY date ORDER BY date", [BENCH, first, end]).df()
        return out, bench
    finally:
        con.close()


class Days:
    """The same as tables of days and shares."""

    def __init__(self, x, bench, start: str):
        import numpy as np

        names, s = np.unique(x["ticker"].to_numpy(str), return_inverse=True)
        days, d = np.unique(x["date"].to_numpy("datetime64[D]"), return_inverse=True)
        fields = [c for c in FIELDS if c in x]
        self.fill(names, s, days, d, x["pick"].to_numpy(bool), fields, x[fields].to_numpy("float64"), bench["date"].to_numpy("datetime64[D]"), bench["close"].to_numpy("float64"), start)

    @classmethod
    def of(cls, *a) -> "Days":
        x = cls.__new__(cls)
        x.fill(*a)
        return x

    def fill(self, names, s, days, d, pick, fields, values, bench_days, bench, start: str) -> None:
        """One line for each share and day, in the order of the days."""
        import numpy as np

        self.names, self.s, self.days, self.d, self.fields, self.values = names, s, days, d, fields, values
        shape = len(days), len(names)
        self.row = np.full(shape, -1, "int64")
        self.row[d, s] = np.arange(len(s))
        self.pick = np.zeros(shape, bool)
        self.pick[d, s] = pick
        self.open, self.close = (np.full(shape, np.nan) for _ in range(2))
        self.open[d, s], self.close[d, s] = values[:, fields.index("open")], values[:, fields.index("close")]
        self.first = int(np.searchsorted(days, np.datetime64(start)))
        self.bench = np.full(len(days), np.nan)
        if len(bench):
            at = np.searchsorted(bench_days, days, "right") - 1
            self.bench = np.where(at >= 0, bench[at.clip(0)], np.nan)

    def write(self, path: Path, ask) -> int:
        """Day after day; `ask`: the days on which the predictor is asked. How many questions there are.

        A head of five numbers and the names; then for each day its date, whether to ask, how many shares, and for each share its number, whether to ask, and its figures."""
        import numpy as np

        asked = np.zeros(len(self.days), bool)
        asked[list(ask)] = True
        a = np.empty(len(self.s), np.dtype([("s", "<i4"), ("ask", "<i4"), ("v", "<f8", (len(self.fields),))]))
        a["s"], a["v"], a["ask"] = self.s, self.values, self.pick[self.d, self.s] & asked[self.d]
        ends = np.searchsorted(self.d, np.arange(len(self.days) + 1))
        dates = [int(str(x).replace("-", "")) for x in self.days]
        raw, size = memoryview(a.view("u1")), a.itemsize
        with path.open("wb", buffering=1 << 20) as f:
            f.write(struct.pack("<5i", 0x44454C54, len(self.names), len(self.days), len(self.fields), int(np.bincount(self.s, minlength=len(self.names)).max())))
            for n in self.names:
                f.write(str(n).encode()[:31].ljust(32, b"\0"))
            for k, day in enumerate(dates):
                f.write(struct.pack("<3i", day, int(asked[k]), int(ends[k + 1] - ends[k])))
                f.write(raw[ends[k] * size:ends[k + 1] * size])
        return int(a["ask"].sum())
