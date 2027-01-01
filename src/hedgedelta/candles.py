"""Live market: one share's candle chart in the terminal, built from the live prices as they come, second by second.

    candles TCS              1-minute candles, live while the market is open
    candles TCS --every 5m   5 or 15 minutes a candle

The chart starts with the last five sessions, a price a minute, then every price pushed by the live feed (the same as 22) moves
the last candle, or starts a new one when its time is over. Each price is kept in data/ticks.duckdb, as 22 keeps them, so the day
can be read again with SQL (tables ticks and bars_1s).

    candles TCS --vs nifty   with a line to compare: an index (nifty, bank, it, midcap 100), another share, or portfolio NAME

On the chart: the 20 and 50 candle averages, Bollinger bands (20, 2) and MACD (12, 26, 9) under the volume; m, a and d turn them off
and on. c changes the compare line: none, the indices, then each of your portfolios. It starts at the first candle's price, so above
the candles it did better over what is on the screen. A portfolio is its shares as held today, valued each day.

The mouse wheel zooms in and out on the candles under the pointer; point at a candle for all its numbers, click to keep it, ← → to move.
Zoom with + and −: 1-minute candles of today, out to 5-minute, 15-minute and hourly candles of five days, then
daily candles of 3 months and a year and weekly candles of five years (those from the database). q or Esc goes back.

What it is, plainly: the feed sends about one price a second and may lag the exchange by some seconds (`live delay-check TCS`
measures it). The candles are as good as those prices; a broker's feed would give every trade. Not investment advice.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

from rich.console import Group
from rich.live import Live
from rich.text import Text

from . import app, live_quote, live_stream

UP, DOWN = "#4fd18b", "#ff6b68"  # the green and red of hedgedelta.io
EVERY = {"1m": 1, "5m": 5, "15m": 15}
# zoom levels: (what the title says, minutes a candle or "D"/"W", how far back: "today", "5d" or trading days)
ZOOMS = [("1-minute candles · latest sessions", 1, "fit"), ("5-minute candles · latest sessions", 5, "fit"), ("15-minute candles · 5 days", 15, "5d"),
         ("hourly candles · 5 days", 60, "5d"), ("daily candles · 3 months", "D", 63), ("daily candles · 1 year", "D", 250),
         ("weekly candles · 5 years", "W", 1250)]


@dataclass
class Candle:
    at: datetime  # the minute it starts, IST without a zone
    o: float
    h: float
    l: float  # noqa: E741
    c: float
    v: float = 0.0

    def add(self, price: float, volume: float = 0.0) -> None:
        self.h, self.l, self.c = max(self.h, price), min(self.l, price), price
        self.v += volume


def bucket(at: datetime, minutes: int) -> datetime:
    at = at.replace(second=0, microsecond=0)
    return at - timedelta(minutes=(at.hour * 60 + at.minute - 555) % minutes)  # from 9:15, as the exchanges count


def history(symbol: str, minutes: int) -> list[Candle]:
    """The last five sessions' 1-minute prices, as candles of `minutes`."""
    import yfinance

    df = yfinance.Ticker(symbol).history(period="5d", interval="1m")
    if df is None or df.empty:
        return []
    df.index = df.index.tz_convert("Asia/Kolkata").tz_localize(None)
    out: list[Candle] = []
    for at, r in df.iterrows():
        b = bucket(at.to_pydatetime(), minutes)
        if out and out[-1].at == b:
            out[-1].h, out[-1].l, out[-1].c = max(out[-1].h, r.High), min(out[-1].l, r.Low), r.Close
            out[-1].v += float(r.Volume or 0)
        else:
            out.append(Candle(b, float(r.Open), float(r.High), float(r.Low), float(r.Close), float(r.Volume or 0)))
    return out


MA1, MA2, BAND, VS, SIG = "#e0b46a", "#f4a7c0", "#4f8f86", "#ffffff", "#b79cff"  # copper, pink, a quiet teal, white for the compare line, lilac
# the indices with prices a minute on the live feed; the others draw from the database's daily closes
INDEX_YAHOO = {"Nifty 50": "^NSEI", "Nifty Bank": "^NSEBANK", "Nifty IT": "^CNXIT", "Nifty Midcap 100": "NIFTY_MIDCAP_100.NS", "India VIX": "^INDIAVIX",
               "Sensex": "^BSESN", "Nifty Auto": "^CNXAUTO", "Nifty FMCG": "^CNXFMCG", "Nifty Pharma": "^CNXPHARMA", "Nifty Metal": "^CNXMETAL",
               "Nifty Realty": "^CNXREALTY", "Nifty Energy": "^CNXENERGY", "Nifty Media": "^CNXMEDIA", "Nifty PSU Bank": "^CNXPSUBANK",
               "Nifty Infrastructure": "^CNXINFRA", "Nifty Next 50": "^NSMIDCP", "Nifty 100": "^CNX100", "Nifty 200": "^CNX200", "Nifty 500": "^CRSLDX",
               "Nifty Financial Services": "NIFTY_FIN_SERVICE.NS", "Nifty Midcap 50": "^NSEMDCP50", "Nifty Smallcap 100": "^CNXSC",
               "Nifty Private Bank": "NIFTY_PVT_BANK.NS", "Nifty PSE": "^CNXPSE", "Nifty Commodities": "^CNXCMDT", "Nifty India Consumption": "^CNXCONSUM",
               "Nifty Services Sector": "^CNXSERVICE", "Nifty MNC": "^CNXMNC", "Nifty Oil & Gas": "NIFTY_OIL_AND_GAS.NS",
               "Nifty Healthcare Index": "NIFTY_HEALTHCARE.NS", "Nifty Consumer Durables": "NIFTY_CONSR_DURBL.NS"}
INDEX_SAID = {"nifty": "Nifty 50", "banknifty": "Nifty Bank", "bank": "Nifty Bank", "finnifty": "Nifty Financial Services", "vix": "India VIX",
              "midcap": "Nifty Midcap 100", "smallcap": "Nifty Smallcap 100", "next50": "Nifty Next 50", "niftynext50": "Nifty Next 50", "bse": "Sensex"}


def _squash(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


def index_named(text: str, loose: bool = False) -> str | None:
    """The index these words name: nifty 50, NIFTYIT, bank nifty, sensex, nifty auto. `loose`: also "it" or "auto" alone, as nifty it."""
    s = _squash(text)
    if not s:
        return None
    names = set(INDEX_YAHOO)
    try:
        with app.connect() as con:
            names |= {r[0] for r in con.execute("SELECT DISTINCT index_name FROM index_prices WHERE date > current_date - 30").fetchall()}
            names |= {r[0] for r in con.execute("SELECT DISTINCT index_name FROM bse_index_prices WHERE date > current_date - 30").fetchall()}
    except Exception:  # noqa: BLE001  no database: the live ones
        pass
    by = {_squash(n): n for n in names}
    if s in INDEX_SAID:
        return INDEX_SAID[s]
    if s in by:
        return by[s]
    if loose and "nifty" + s in by:
        return by["nifty" + s]
    return None


def index_company(name: str) -> dict:
    """An index, in the shape the chart takes a company: its name, and its symbol on the live feed where it has one."""
    return {"ticker": name, "name": name, "index": True, "yahoo": INDEX_YAHOO.get(name)}


def sma(xs: list[float], n: int) -> list[float | None]:
    out, s = [], 0.0
    for i, x in enumerate(xs):
        s += x - (xs[i - n] if i >= n else 0)
        out.append(s / n if i >= n - 1 else None)
    return out


def ema(xs: list[float], n: int) -> list[float | None]:
    out, e, k = [], None, 2 / (n + 1)
    for x in xs:
        e = x if e is None else e + k * (x - e)
        out.append(e)
    return out


def bands(xs: list[float], n: int = 20, k: float = 2.0) -> tuple[list, list]:
    """Bollinger bands: the 20-candle average, two standard deviations above and below."""
    up, lo = [], []
    for i in range(len(xs)):
        if i < n - 1:
            up.append(None)
            lo.append(None)
            continue
        w = xs[i - n + 1:i + 1]
        m = sum(w) / n
        sd = (sum((v - m) ** 2 for v in w) / n) ** 0.5
        up.append(m + k * sd)
        lo.append(m - k * sd)
    return up, lo


def macd(xs: list[float]) -> tuple[list, list, list]:
    """MACD(12, 26, 9): the fast average less the slow, its own 9-candle average, and the gap between the two."""
    line = [a - b for a, b in zip(ema(xs, 12), ema(xs, 26))]
    sig = ema(line, 9)
    return line, sig, [a - b for a, b in zip(line, sig)]


class Compare:
    """A second line on the chart: an index, another share or one of your portfolios, started at the same price as the first candle shown,
    so the two can be read against each other: above the candles, it did better over what is on the screen."""

    def __init__(self, spec: str):
        self.spec = spec.strip()
        self.name, self.daily, self.symbol, self.minutes = self.spec, {}, None, []
        low = self.spec.lower()
        from . import indices
        if low.startswith("portfolio"):
            self._portfolio(self.spec[9:].strip())
        elif own := indices.find_mine(self.spec):
            self.name = own["name"]
            with app.connect() as con:
                self.daily = dict(indices.levels(con, own)[0])
        elif (ix := next((k for k in INDEX_YAHOO if k.lower() == low or k.lower().replace("nifty ", "") == low or (low == "nifty" and k == "Nifty 50")), None)):
            self.name, self.symbol = ix, INDEX_YAHOO[ix]
            with app.connect() as con:
                self.daily = dict(con.execute("SELECT date, close FROM index_prices WHERE index_name = ? AND close > 0 ORDER BY date", [ix]).fetchall())
        else:
            with app.connect() as con:
                tk, name = app.resolve(con, self.spec)
                self.daily = dict(con.execute("""SELECT date, close FROM daily_prices WHERE ticker = ? AND close > 0
                    AND exchange = coalesce((SELECT 'NSE' FROM daily_prices WHERE ticker = ? AND exchange = 'NSE' LIMIT 1), exchange) ORDER BY date""", [tk, tk]).fetchall())
            self.name = tk
            self.symbol = next(iter(live_stream.yahoo_symbols(live_quote.company(app.data(), tk))), None)
        if self.symbol:
            try:
                self.minutes = history(self.symbol, 1)
            except Exception:  # noqa: BLE001  no minutes: the line shows on the daily zooms only
                self.minutes = []

    def _portfolio(self, name: str) -> None:
        from . import portfolio as pf
        have = pf.saved()
        if not have:
            raise app.Stop("You have no saved portfolio yet: 36 makes one.")
        name = next((n for n, *_ in have if n.lower() == name.lower()), have[0][0]) if name else have[0][0]
        p = pf.load(name)
        self.name = f"portfolio {p['name']}"
        hold = [h for h in p["holdings"] if not pf.is_fund(h["ticker"])]
        with app.connect() as con:
            rows = con.execute("""SELECT date, ticker, close FROM daily_prices WHERE ticker IN (SELECT unnest(?)) AND exchange = 'NSE' AND close > 0
                                  AND date >= current_date - 2000 ORDER BY date""", [[h["ticker"] for h in hold]]).fetchall()
        last: dict = {}
        for d, tk, c in rows:  # the value of the shares as held today, each day: how the portfolio itself moved
            last[tk] = c
            if len(last) == len(hold):
                self.daily[d] = sum(h["shares"] * last[h["ticker"]] for h in hold)

    def along(self, candles: list[Candle], intraday: bool) -> list[float | None]:
        """Its value at each candle: the last known at or before it."""
        if intraday:
            pts = [(c.at, c.c) for c in self.minutes]
        else:
            pts = sorted((datetime.combine(d, datetime.min.time()), v) for d, v in self.daily.items())
        out, j, v = [], 0, None
        for c in candles:
            end = c.at + (timedelta(days=1) if not intraday else timedelta(minutes=1))
            while j < len(pts) and pts[j][0] < end:
                v = pts[j][1]
                j += 1
            out.append(v)
        return out


def visible(candles: list[Candle], width: int) -> tuple[list[Candle], int]:
    """The candles that fit, and the space between them: one column each, with a space, or without when more fit that way."""
    room = max(width - 14, 2)
    if len(candles) <= room // 2:
        return candles, 1
    return candles[-room:], 0


AXIS = 13  # the price scale on the right
HOVER = "on #3d3426"  # the column under the mouse


def layout(span: int, width: int) -> tuple[int, int]:
    """(body width, gap) of each candle for `span` candles in `width` columns: wider candles the fewer there are."""
    room = max(width - AXIS - 1, 2)
    per = room // max(span, 1)
    if per >= 5:
        return 3, 2
    if per >= 4:
        return 3, 1
    if per >= 3:
        return 2, 1
    if per >= 2:
        return 1, 1
    return 1, 0


def chart(candles: list[Candle], width: int, height: int, fmt: str = "%H:%M", lines_: list | None = None, osc: tuple | None = None,
          s: int | None = None, e: int | None = None, hover: int | None = None) -> list[Text]:
    """Candles in text: a body █ and a wick │, green up and red down, the price on the right, times under it.
    The last price is marked on the scale with ◀, in the colour of its candle.
    `lines_`: [(values, mark, colour)], one value a candle (all the candles): averages, bands, a compare line, drawn where no candle is.
    `osc`: MACD (line, signal, histogram), in rows of its own under the volume. `s`, `e`: the candles shown, candles[s:e]
    (all that fit, one column each, when not given). `hover`: the index of the candle under the mouse, lit as a column."""
    axis = AXIS
    if s is None or e is None:
        shown, gap = visible(candles, width)
        e, s = len(candles), len(candles) - len(shown)
        bw = 1
    else:
        bw, gap = layout(e - s, width)
    shown = candles[s:e]
    if not shown:
        return [Text("No prices at this zoom yet: − or the wheel goes out to the daily candles.", "#d8c39a")]
    n = len(shown)
    col = bw + gap
    fit = max((width - axis - 1) // col, n)
    over = [(vals[s:e], mark, style) for vals, mark, style in (lines_ or []) if vals]
    osc_rows = 4 if osc and height >= 22 else 0
    vol_rows = 3 if height >= 14 else 0
    rows = max(height - vol_rows - 2 - (osc_rows + 1 if osc_rows else 0), 4)
    hi, lo = max(c.h for c in shown), min(c.l for c in shown)
    for vals, _, _ in over:
        got = [v for v in vals if v is not None]
        if got:
            hi, lo = max(hi, max(got)), min(lo, min(got))
    if hi == lo:
        hi, lo = hi + 0.5, lo - 0.5
    step = (hi - lo) / rows
    h_i = hover - s if hover is not None and s <= hover < e else None
    mid = bw // 2

    def cell(line: Text, i: int, ch: str, style: str, wide: bool) -> None:
        """One candle's columns: `ch` across the body's width (wide) or in the middle of it, then the gap."""
        lit = f" {HOVER}" if i == h_i else ""
        if wide:
            line.append(ch * bw, style + lit)
        else:
            line.append(" " * mid, lit.strip())
            line.append(ch, style + lit)
            line.append(" " * (bw - mid - 1), lit.strip())
        if gap:
            line.append(" " * gap, lit.strip() if i == h_i and gap else "")

    lines = []
    for y in range(rows):
        top = hi - y * step
        bottom = top - step
        line = Text()
        for i, c in enumerate(shown):
            style = UP if c.c >= c.o else DOWN
            body_hi, body_lo = max(c.o, c.c), min(c.o, c.c)
            mark = next(((m, st) for vals, m, st in over if vals[i] is not None and bottom < vals[i] <= top), None)
            if body_hi >= bottom and body_lo <= top:
                cell(line, i, "█", style, True)
            elif c.h >= bottom and c.l <= top:
                cell(line, i, "│", style, False)
            elif mark:
                cell(line, i, mark[0], mark[1], False)
            else:
                cell(line, i, " ", "", False)
        line.append(" " * max(0, (fit - n) * col))
        now = shown[-1]
        if h_i is not None and bottom < shown[h_i].c <= top:
            line.append(f" ◆{shown[h_i].c:>{axis - 2},.2f}", f"bold #f0e2c0 {HOVER}")
        elif bottom < now.c <= top or (y == rows - 1 and now.c <= top):
            line.append(f" ◀{now.c:>{axis - 2},.2f}", "bold " + (UP if now.c >= now.o else DOWN))
        elif y % 3 == 0 or y == rows - 1:
            line.append(f" {top:>{axis - 1},.2f}", "#f0e2c0")
        lines.append(line)
    if vol_rows:
        most = max(c.v for c in shown) or 1
        marks = " ▁▂▃▄▅▆▇█"
        for k in range(vol_rows, 0, -1):
            line = Text()
            for i, c in enumerate(shown):
                level = c.v / most * vol_rows - (k - 1)
                cell(line, i, marks[max(0, min(8, round(level * 8)))] if level > 0 else " ", (UP if c.c >= c.o else DOWN), True)
            if k == vol_rows:
                line.append(" " * max(0, (fit - n) * col) + "  volume", "#b8a888")
            lines.append(line)
    if osc_rows:
        m_line, m_sig, m_hist = (x[s:e] for x in osc)
        at = h_i if h_i is not None else n - 1
        top_ = max((abs(v) for v in m_hist + m_line + m_sig if v is not None), default=0) or 1
        half = osc_rows // 2
        num = lambda v, f: f"{v:{f}}" if v is not None else "–"  # noqa: E731
        lab = Text.assemble(("MACD(12,26,9) ", "#b8a888"), (num(m_line[at], ",.2f"), f"bold {MA2}"), ("  signal ", "#b8a888"), (num(m_sig[at], ",.2f"), f"bold {SIG}"),
                            ("  histogram ", "#b8a888"), (num(m_hist[at], "+,.2f"), f"bold {UP if (m_hist[at] or 0) >= 0 else DOWN}"))
        lines.append(lab)
        for r in range(osc_rows):  # rows above the middle for a histogram above nought, below it for one under
            line = Text()
            level_top = (half - r) / half * top_
            level_bot = (half - r - 1) / half * top_
            for i in range(n):
                h, a, sg = m_hist[i], m_line[i], m_sig[i]
                ch, st, wide = " ", "", False
                if h is not None and h > 0 and r < half and h > level_bot:  # rising from nought: eighths of a row
                    f = min(1.0, (h - level_bot) / (level_top - level_bot))
                    ch, st, wide = " ▁▂▃▄▅▆▇█"[max(1, round(f * 8))], UP, True
                elif h is not None and h < 0 and r >= half and h < level_top:  # hanging below nought
                    f = min(1.0, (level_top - h) / (level_top - level_bot))
                    ch, st, wide = ("█" if f >= 0.75 else "▀" if f >= 0.375 else "▔"), DOWN, True
                elif a is not None and level_bot < a <= level_top:
                    ch, st = "•", MA2
                elif sg is not None and level_bot < sg <= level_top:
                    ch, st = "·", SIG
                cell(line, i, ch, st, wide)
            lines.append(line)
    times = [" "] * (n * col)
    every = max(16 // col, 1)  # a time every 16 columns
    keep_off = None
    if h_i is not None:  # no other time where the hovered one is written
        w_ = len(f"{shown[h_i].at:{fmt}}")
        a_ = max(0, min(h_i * col, len(times) - w_))
        keep_off = (a_ - 1, a_ + w_ + 1)
    for i in range(0, n, every):
        label = f"{shown[i].at:{fmt}}"
        if i * col + len(label) > len(times):
            break
        if keep_off and i * col < keep_off[1] and i * col + len(label) > keep_off[0]:
            continue
        for j, ch in enumerate(label):
            times[i * col + j] = ch
    tl = Text("".join(times), "#f0e2c0")
    if h_i is not None:  # the hovered candle's own time under it, in its own colour
        label = f"{shown[h_i].at:{fmt}}"
        at = max(0, min(h_i * col, len(times) - len(label)))
        tl = Text("".join(times[:at]), "#f0e2c0")
        tl.append(label, f"bold #1b1712 on #e0b46a")
        tl.append("".join(times[at + len(label):]), "#f0e2c0")
    lines.append(tl)
    return lines


class Watching:
    """The candles of one share, moved by each live price."""

    def __init__(self, t: str, co: dict, minutes: int):
        self.t, self.co, self.minutes = t, co, minutes
        self.lock, self.new, self.ticks, self.told = threading.Lock(), [], 0, ""
        self.symbol = next(iter(live_stream.yahoo_symbols(co)), None)
        if not self.symbol and not co.get("index"):
            raise app.Stop(f"{t} has no live price to draw.")
        try:
            self.candles = history(self.symbol, 1) if self.symbol else []  # a minute each, five days; the zoom regroups them
        except Exception:  # noqa: BLE001  the feed does not answer: the daily history still draws
            self.candles = []
        self.zoom = {1: 0, 5: 1, 15: 2}.get(minutes, 0)
        self.daily = _daily(t, co)
        if not self.candles and self.daily:
            self.zoom = 5  # no minute prices to be had: a year of days, today's candle made from the live prices as they come
            self.told = "No minute prices of this one before today: its daily history, with today from the live prices."
        self.last_volume, self.last_price, self.moved = None, None, 0.0
        self.show_ma, self.show_bands, self.show_macd = True, True, True
        # the window of candles: how many (None: as many as fit, each with a space), how far back from the newest, the one under the mouse
        self.span, self.back, self.hover, self.pinned, self.geo = None, 0, None, False, None
        self.vs: Compare | None = None
        self.choices = ["", "Nifty 50", "Nifty Bank", "Nifty IT", "Nifty Midcap 100"]
        try:
            from . import portfolio as pf
            self.choices += [f"portfolio {n}" for n, *_ in pf.saved()]
        except Exception:  # noqa: BLE001  no accounts here: indices only
            pass
        try:
            from . import indices
            self.choices += [f"my {d['name']}" for d in indices.mine()]
        except Exception:  # noqa: BLE001
            pass
        self.told_vs = ""
        self.source = live_stream.Yahoo([co], self.tick)

    def compare(self, spec: str) -> None:
        """Set the line to compare with, or none with an empty spec."""
        self.told_vs = ""
        if not spec:
            self.vs = None
            return
        try:
            self.vs = Compare(spec)
        except app.Stop as e:
            self.vs, self.told_vs = None, str(e)

    def next_compare(self) -> None:
        now = self.vs.spec if self.vs else ""
        i = next((k for k, c in enumerate(self.choices) if c.lower() == now.lower()), -1)
        self.compare(self.choices[(i + 1) % len(self.choices)])

    def tick(self, x: live_stream.Tick) -> None:
        if x.exchange != "NSE" and any(s.endswith(".NS") for s in live_stream.yahoo_symbols(self.co)):
            return  # one exchange's prices, NSE where it trades
        at = x.ts.astimezone(live_quote.IST).replace(tzinfo=None) if x.ts.tzinfo else x.ts
        b = bucket(at, 1)
        vol = 0.0
        if x.volume is not None:
            vol = max(x.volume - self.last_volume, 0) if self.last_volume is not None else 0.0
            self.last_volume = x.volume
        with self.lock:
            if self.candles and self.candles[-1].at == b:
                self.candles[-1].add(x.ltp, vol)
            elif not self.candles or b > self.candles[-1].at:
                self.candles.append(Candle(b, x.ltp, x.ltp, x.ltp, x.ltp, vol))
            self.new.append(x)
            self.ticks += 1
            if self.last_price is not None and x.ltp != self.last_price:
                self.moved = (time.time(), 1 if x.ltp > self.last_price else -1)
            self.last_price = x.ltp

    def keep(self) -> None:
        with self.lock:
            new, self.new = self.new, []
        if not new:
            return
        try:
            live_stream.store(app.data(), new)
            self.told = ""
        except Exception as e:  # noqa: BLE001 - another window writes: next time
            self.told = f"Not saved at the moment ({type(e).__name__})"
            with self.lock:
                self.new = new[-5000:] + self.new

    def view(self) -> tuple[list[Candle], str]:
        """The candles of the zoom level, and how their times are written."""
        name, every, back = ZOOMS[self.zoom]
        with self.lock:
            m1 = list(self.candles)
        if every in ("D", "W"):
            days = list(self.daily)
            if m1 and (not days or m1[-1].at.date() > days[-1].at.date()):  # today, from the minutes, until the database has it
                today = [c for c in m1 if c.at.date() == m1[-1].at.date()]
                days.append(Candle(datetime.combine(today[0].at.date(), datetime.min.time()), today[0].o, max(c.h for c in today), min(c.l for c in today), today[-1].c, sum(c.v for c in today)))
            days = days[-back:]
            if every == "W":
                weeks: list[Candle] = []
                for c in days:
                    wk = c.at - timedelta(days=c.at.weekday())
                    if weeks and weeks[-1].at == wk:
                        weeks[-1].h, weeks[-1].l, weeks[-1].c, weeks[-1].v = max(weeks[-1].h, c.h), min(weeks[-1].l, c.l), c.c, weeks[-1].v + c.v
                    else:
                        weeks.append(Candle(wk, c.o, c.h, c.l, c.c, c.v))
                return weeks, "%b %y"
            return days, "%d %b"
        if back == "today" and m1:
            m1 = [c for c in m1 if c.at.date() == m1[-1].at.date()]
        # "fit": the latest minutes back into the sessions before, as many as the window holds, so today runs on from its history
        out: list[Candle] = []
        for c in m1:
            b = bucket(c.at, every)  # from 9:15, hours too: 9:15, 10:15 ...
            if out and out[-1].at == b:
                out[-1].h, out[-1].l, out[-1].c, out[-1].v = max(out[-1].h, c.h), min(out[-1].l, c.l), c.c, out[-1].v + c.v
            else:
                out.append(Candle(b, c.o, c.h, c.l, c.c, c.v))
        one_day = bool(out) and out[0].at.date() == out[-1].at.date()
        return out, ("%H:%M" if one_day else "%a %H:%M")

    def room(self) -> int:
        return max(app.out.width - 4 - AXIS - 1, 10)

    def window(self, n: int) -> tuple[int, int]:
        """candles[s:e] shown of n: `span` of them, `back` from the newest."""
        span = min(self.span or self.room() // 2, n, self.room())
        self.back = max(0, min(self.back, n - span))
        e = n - self.back
        return max(0, e - span), e

    def wheel(self, zoom_in: bool) -> None:
        """The wheel: fewer candles, wider, or more; past the ends, the next zoom level."""
        full, _ = self.view()
        s, e = self.window(len(full))
        span = e - s
        if zoom_in:
            if span <= 8 and self.zoom > 0:
                self.set_zoom(self.zoom - 1)
                return
            new = max(8, int(span / 1.3))
        else:
            if span >= min(len(full), self.room()) and self.zoom < len(ZOOMS) - 1:
                self.set_zoom(self.zoom + 1)
                return
            new = min(self.room(), int(span * 1.3) + 1)
        if self.hover is not None and s <= self.hover < e:  # keep the candle under the mouse where it is
            frac = (self.hover - s) / max(span, 1)
            ns = int(round(self.hover - frac * new))
            self.back = max(0, len(full) - (ns + new))
        self.span = new

    def set_zoom(self, z: int) -> None:
        self.zoom, self.span, self.back, self.hover, self.pinned = max(0, min(len(ZOOMS) - 1, z)), None, 0, None, False

    def pan(self, by: int) -> None:
        self.back = max(0, self.back + by)

    def at_mouse(self, x: int, y: int) -> int | None:
        """The candle under the mouse, from where the chart was last drawn: None off the candles."""
        if not self.geo:
            return None
        s, e, col, top, bottom = self.geo
        i = (x - 1 - 2) // col  # a column of border and one of padding to the left
        if not top <= y - 1 <= bottom or x - 1 - 2 < 0 or i >= e - s:
            return None
        return s + i

    def mouse(self, k: str) -> bool:
        """'move:X:Y' or 'click:X:Y'. True if the screen changes."""
        kind, x, y = k.split(":")
        i = self.at_mouse(int(x), int(y))
        if kind == "click":
            if i is None or (self.pinned and i == self.hover):
                self.pinned = False
            else:
                self.hover, self.pinned = i, True
            return True
        if self.pinned or i == self.hover:
            return False
        self.hover = i
        return True

    def step(self, by: int) -> None:
        """← →: the candle picked moves by one, the window with it at the ends."""
        full, _ = self.view()
        s, e = self.window(len(full))
        h = (self.hover if self.hover is not None and s <= self.hover < e else e - 1 + (1 if by < 0 else 0)) + by
        h = max(0, min(len(full) - 1, h))
        if h < s:
            self.back += s - h
        elif h >= e:
            self.back = max(0, self.back - (h - e + 1))
        self.hover, self.pinned = h, True

    def details(self, full: list[Candle], i: int, fmt_: str, extra: dict) -> Text:
        """Everything about one candle, for the line over the chart."""
        c = full[i]
        prev = full[i - 1].c if i > 0 else c.o
        ch = c.c - prev
        daily = ZOOMS[self.zoom][1] in ("D", "W")
        when = f"{c.at:%a %d %b %Y}" if daily else f"{c.at:%a %d %b %Y  %H:%M}"
        t = Text.assemble((f" {when} ", "bold #1b1712 on #e0b46a"), ("  O ", "#b8a888"), (f"{c.o:,.2f}", "bold #f0e2c0"), ("  H ", "#b8a888"), (f"{c.h:,.2f}", f"bold {UP}"),
                          ("  L ", "#b8a888"), (f"{c.l:,.2f}", f"bold {DOWN}"), ("  C ", "#b8a888"), (f"{c.c:,.2f}", "bold #f0e2c0"),
                          ("   change ", "#b8a888"), (f"{ch:+,.2f} ({ch / prev * 100 if prev else 0:+.2f}%)", f"bold {UP if ch >= 0 else DOWN}"),
                          ("   range ", "#b8a888"), (f"{c.h - c.l:,.2f} ({(c.h - c.l) / c.l * 100 if c.l else 0:.2f}%)", "#f0e2c0"),
                          ("   volume ", "#b8a888"), (f"{c.v:,.0f}" if c.v else "–", "#f0e2c0"))
        more = Text()
        for name, (vals, style) in extra.items():
            v = vals[i] if vals and i < len(vals) else None
            if v is not None:
                more.append(f"{name} ", "#b8a888")
                more.append(f"{v:,.2f}   ", style)
        if more.plain:
            t.append("\n ")
            t.append_text(more)
        return t

    def screen(self, market: str, interactive: bool = False):
        from rich import box
        from rich.panel import Panel

        full0, fmt = self.view()
        s0, e0 = self.window(len(full0))
        candles = full0[s0:e0]
        last = candles[-1] if candles else None
        first = candles[0] if candles else None
        name = ZOOMS[self.zoom][0]
        head = Text.assemble((self.t if self.co.get("index") else f"{self.co.get('name') or self.t} ({self.t})", f"bold {app.LIME}"), (f"   market {market}", "#b8a888"))
        if last and first:
            move = last.c - first.o
            head.append(f"   {last.c:,.2f}  ", "bold")
            head.append(f"{move:+,.2f} ({move / first.o * 100:+.2f}%) since {first.at:{fmt}}", UP if move >= 0 else DOWN)
        sub_ = Text(f"Last candle {last.at:{fmt}}   O {last.o:,.2f}   H {last.h:,.2f}   L {last.l:,.2f}   C {last.c:,.2f}", "#b8a888") if last else Text("")
        height = max(app.out.height - 9, 10)
        # the outline: green or red for three seconds after the price moves up or down, copper otherwise
        edge = app.LIME
        if self.moved and time.time() - self.moved[0] < 3:
            edge = UP if self.moved[1] > 0 else DOWN
        full = full0  # every candle of the zoom, so the averages are whole from the first one shown
        closes = [c.c for c in full]
        over, legend, extra = [], Text(), {}
        if self.show_bands and len(closes) >= 20:
            up_, lo_ = bands(closes)
            over += [(up_, "·", BAND), (lo_, "·", BAND)]
            extra |= {"Bollinger upper": (up_, BAND), "lower": (lo_, BAND)}
            legend.append_text(Text.assemble(("● ", BAND), ("Bollinger 20, 2   ", "#f0e2c0")))
        if self.show_ma:
            a20, a50 = sma(closes, 20), sma(closes, 50)
            extra |= {"average 20": (a20, MA1), "average 50": (a50, MA2)}
            over += [(a20, "•", MA1), (a50, "•", MA2)]
            legend.append_text(Text.assemble(("● ", MA1), ("average 20   ", "#f0e2c0"), ("● ", MA2), ("average 50   ", "#f0e2c0")))
        if self.vs and full:
            vals = self.vs.along(full, ZOOMS[self.zoom][1] not in ("D", "W"))
            base_i = next((i for i in range(s0, e0) if vals[i]), None)
            if base_i is not None:  # started at the first shown candle's price, so both begin together
                k = full[base_i].c / vals[base_i]
                vals = [v * k if v else None for v in vals]
                over.insert(0, (vals, "●", f"bold {VS}"))
                extra[f"vs {self.vs.name}"] = (vals, f"bold {VS}")
                mine = (full[-1].c / full[base_i].c - 1) * 100
                theirs = (vals[-1] / vals[base_i] - 1) * 100 if vals[-1] else None
                legend.append_text(Text.assemble(("● ", VS), (f"vs {self.vs.name}  ", "bold #f0e2c0"),
                                                 (f"{theirs:+.2f}%" if theirs is not None else "–", UP if (theirs or 0) >= 0 else DOWN), ("  against ", "#b8a888"),
                                                 (f"{mine:+.2f}%", UP if mine >= 0 else DOWN), ("  this index   " if self.co.get("index") else "  this share   ", "#b8a888")))
            else:
                legend.append(f"vs {self.vs.name}: no prices for these candles   ", "#d8c39a")
        elif self.told_vs:
            legend.append(self.told_vs + "   ", "#d8c39a")
        osc = macd(closes) if self.show_macd and len(closes) >= 35 else None
        hov = self.hover if self.hover is not None and s0 <= self.hover < e0 else None
        if hov is None and not self.pinned:
            self.hover = None
        if hov is not None or (interactive and last):  # over the chart: the candle under the mouse, or the newest
            sub_ = self.details(full, hov if hov is not None else e0 - 1, fmt, extra)
            if hov is None:
                sub_.append("   point at a candle for its details", "#b8a888")
            elif self.pinned:
                sub_.append("   picked: click again or ← → to move", "#b8a888")
        h_chart = height - (1 if legend.plain else 0) - (1 if "\n" in sub_.plain else 0)
        drawn = chart(full, app.out.width - 4, h_chart, fmt, over, osc, s0, e0, hov)
        bw, gap = layout(e0 - s0, app.out.width - 4)
        top_row = 1 + (sub_.plain.count("\n") + 1) + 1 + (1 if legend.plain else 0)  # head, the details, the frame's top, the legend
        self.geo = (s0, e0, bw + gap, top_row, top_row + len(drawn) - 1)
        body = Group(*([legend] if legend.plain else []), *drawn)
        keys_ = "   wheel or + −: zoom   ← →: move   [ ]: scroll   c: compare   m a d: lines   q: back" if interactive else ""
        framed = Panel(body, title=Text(f" {name.upper()} ", f"bold {app.LIME}"), title_align="left", subtitle=Text(f" {e0 - s0} candles · zoom {self.zoom + 1} of {len(ZOOMS)}{keys_} ", "#b8a888"),
                       subtitle_align="right", box=box.HEAVY, border_style=edge, padding=(0, 1))
        foot = f"{self.source.name}: {self.source.state}. {self.ticks} live prices this time, kept in ticks and bars_1s."
        return Group(head, sub_, framed, Text(foot, "#b8a888"), *([Text(self.told, "#d8c39a")] if self.told else []))


def _daily(t: str, co: dict | None = None) -> list[Candle]:
    """Five years of daily candles of the share from the database, NSE where it trades; of an index, from its own table,
    or from the live feed's daily prices where the database has none (Sensex)."""
    if co and co.get("mine"):
        from . import indices
        with app.connect() as con:
            s, _ = indices.levels(con, co["mine"])
        return [Candle(datetime.combine(d, datetime.min.time()), v, v, v, v, 0.0) for d, v in s[-1300:]]
    if co and co.get("index"):
        try:
            with app.connect() as con:
                rows = con.execute("""SELECT date, open, high, low, close, volume FROM index_prices WHERE index_name = ? AND close > 0
                                      ORDER BY date DESC LIMIT 1300""", [t]).fetchall()[::-1]
                if not rows:  # one of BSE's
                    rows = con.execute("""SELECT date, any_value(open), any_value(high), any_value(low), any_value(close), 0 FROM bse_index_prices
                                          WHERE index_name = ? AND close > 0 GROUP BY date ORDER BY date DESC LIMIT 1300""", [t]).fetchall()[::-1]
        except Exception:  # noqa: BLE001
            rows = []
        if not rows and co.get("yahoo"):
            try:
                import yfinance
                df = yfinance.Ticker(co["yahoo"]).history(period="5y", interval="1d")
                rows = [(i.date(), r.Open, r.High, r.Low, r.Close, r.Volume) for i, r in df.iterrows()]
            except Exception:  # noqa: BLE001
                rows = []
        return [Candle(datetime.combine(d, datetime.min.time()), o or c, h or c, lo or c, c, float(v or 0)) for d, o, h, lo, c, v in rows]
    try:
        with app.connect() as con:
            rows = con.execute("""SELECT date, open, high, low, close, volume FROM daily_prices WHERE ticker = ? AND close > 0
                                  AND exchange = coalesce((SELECT 'NSE' FROM daily_prices WHERE ticker = ? AND exchange = 'NSE' LIMIT 1), exchange)
                                  ORDER BY date DESC LIMIT 1300""", [t, t]).fetchall()[::-1]
    except Exception:  # noqa: BLE001  no database: the zoom stays on the minutes
        return []
    return [Candle(datetime.combine(d, datetime.min.time()), o or c, h or c, lo or c, c, float(v or 0)) for d, o, h, lo, c, v in rows]


def show(a) -> None:
    import sys

    from .live_screen import company
    from .workspace import keys

    minutes = EVERY.get(a.every, 1)
    said = " ".join(a.ticker)
    from . import indices
    if own := indices.find_mine(said):
        t, co = own["name"], {"ticker": own["name"], "name": f"{own['name']} (your index)", "index": True, "mine": own}
    elif ix := index_named(said):
        t, co = ix, index_company(ix)
    else:
        try:
            t, co = company(list(a.ticker))
        except app.Stop:
            if not (ix := index_named(said, loose=True)):
                raise
            t, co = ix, index_company(ix)
    with app.loading():
        w = Watching(t, co, minutes)
        market = live_quote.market(app.data())
        if getattr(a, "vs", None):
            w.compare(" ".join(a.vs))
            if w.vs and w.vs.spec.lower().startswith("portfolio"):
                w.zoom = 5  # a portfolio has a value a day: a year of daily candles
    if not app.out.is_terminal or not sys.stdin.isatty():
        app.out.print(w.screen(market))
        return
    started = market != "closed"
    if started:
        w.source.start()
    else:
        w.source.state = "the market is closed, this is the last session; it moves by itself from 9:15 IST"
    try:
        with keys.Reader(motion=True) as rd, Live(w.screen(market, True), console=app.out, screen=True, auto_refresh=False) as shown:
            n, tick = 0, time.time()
            while True:
                k = rd.get(0.1)
                again = False
                while k and k.startswith("move:") and rd.queue and rd.queue[0].startswith("move:"):  # only the last of many moves
                    k = rd.get(0)
                if k in ("q", "Q", "esc", "b"):
                    break
                if k in ("c", "C"):
                    w.next_compare()
                    again = True
                elif k == "m":
                    w.show_ma, again = not w.show_ma, True
                elif k == "a":
                    w.show_bands, again = not w.show_bands, True
                elif k == "d":
                    w.show_macd, again = not w.show_macd, True
                elif k and (k.startswith("move:") or k.startswith("click:")):
                    again = w.mouse(k)
                elif k == "wheel-up":
                    w.wheel(True)
                    again = True
                elif k == "wheel-down":
                    w.wheel(False)
                    again = True
                elif k in ("+", "=", "up"):
                    w.set_zoom(w.zoom - 1)
                    again = True
                elif k in ("-", "_", "down"):
                    w.set_zoom(w.zoom + 1)
                    again = True
                elif k in ("left", "right"):
                    w.step(-1 if k == "left" else 1)
                    again = True
                elif k in ("[", "]"):
                    full, _ = w.view()
                    s_, e_ = w.window(len(full))
                    w.pan(max(1, (e_ - s_) // 3) * (1 if k == "[" else -1))
                    again = True
                if time.time() - tick >= 1:
                    tick, n, again = time.time(), n + 1, True
                    if n % 5 == 0:
                        w.keep()
                    if n % 60 == 0:
                        was, market = market, live_quote.market(app.data())
                        if was == "closed" and market != "closed" and not started:
                            w.source.start()
                            started = True
                if again:
                    shown.update(w.screen(market, True), refresh=True)
    except KeyboardInterrupt:
        pass
    finally:
        if started:
            w.source.stop()
        w.keep()
