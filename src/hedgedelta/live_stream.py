"""Prices as they happen: a source pushes ticks, which are kept in data/ticks.duckdb.

A source (class Source) turns what it receives into Tick. Yahoo Finance is the one there is: it needs no key. Yahoo's service is unofficial and for personal
use; it sends at most about one price a second, and may lag behind the exchange: `live delay-check TCS` measures it. A broker's feed
(Angel One, Upstox, Zerodha, Dhan) gives every trade, and would be another Source with the same three methods.

ticks     one row per price received
bars_1s   made from it when asked: open, high, low, close and volume of each second"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import astuple, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import duckdb

from . import system
from .text import IST

log = logging.getLogger("hedgedelta.live_stream")


@dataclass
class Tick:
    ticker: str
    exchange: str
    ts: datetime  # when it was traded, IST
    ltp: float
    ltq: float | None = None
    volume: float | None = None  # of the day
    bid: float | None = None
    ask: float | None = None
    bid_qty: float | None = None
    ask_qty: float | None = None
    source: str = ""
    received_at: datetime | None = None  # when it got here, IST


class Source:
    name = ""

    def __init__(self, companies: list[dict], on_tick: Callable[[Tick], None]):
        self.companies, self.on_tick, self.state = companies, on_tick, "connecting"

    def start(self) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError


# --------------------------------------------------------------------------- Yahoo Finance
def now() -> datetime:
    return datetime.now(IST).replace(tzinfo=None)


def yahoo_symbols(co: dict) -> dict[str, tuple[str, str]]:
    """{Yahoo's symbol: (ticker, exchange)}. BSE shares are known by their short name, not by their number."""
    if co.get("yahoo"):  # an index: its own symbol
        return {co["yahoo"]: (co["ticker"], "NSE")}
    out = {}
    if co.get("nse"):
        out[f"{co['nse']}.NS"] = co["ticker"], "NSE"
    if co.get("bse") and (s := co.get("bse_symbol") or co.get("nse")):
        out[f"{s.strip().rstrip('*').replace(' ', '')}.BO"] = co["ticker"], "BSE"
    return out


def from_yahoo(m: dict, symbols: dict[str, tuple[str, str]], at: datetime | None = None) -> Tick | None:
    """One message of Yahoo as a Tick, None if it is about something else. Numbers come as single precision: 2540.1001 is 2540.10."""
    who, f = symbols.get(m.get("id")), lambda k: float(m[k]) if m.get(k) not in (None, "", "0", 0) else None
    if not who or not f("price") or not m.get("time"):
        return None
    r = lambda v: None if v is None else round(v, 2)  # noqa: E731
    ts = datetime.fromtimestamp(int(m["time"]) / 1000, timezone.utc).astimezone(IST).replace(tzinfo=None)
    return Tick(*who, ts, r(f("price")), f("last_size"), f("day_volume"), r(f("bid")), r(f("ask")), f("bid_size"), f("ask_size"), "yahoo", at or now())


class Yahoo(Source):
    name = "Live feed"
    QUIET = 8  # seconds without a push before asking by itself

    def __init__(self, companies, on_tick):
        super().__init__(companies, on_tick)
        self.symbols = {s: w for co in companies for s, w in yahoo_symbols(co).items()}
        self._end, self._ws, self._last, self._seen = threading.Event(), None, 0.0, {}

    def start(self):
        import warnings

        warnings.filterwarnings("ignore", category=DeprecationWarning)
        logging.getLogger("yfinance").setLevel(logging.CRITICAL)
        for f in (self._listen, self._ask, self._renew):
            threading.Thread(target=f, daemon=True).start()

    def stop(self):
        self._end.set()
        try:
            self._ws and self._ws.close()
        except Exception:  # noqa: BLE001
            pass

    def _got(self, m: dict) -> None:
        if t := from_yahoo(m, self.symbols):
            self._last = time.time()
            self.state = "streaming"
            self._pass(t)

    def _pass(self, t: Tick) -> None:
        if self._seen.get(t.exchange) != (t.ts, t.ltp, t.volume):
            self._seen[t.exchange] = t.ts, t.ltp, t.volume
            self.on_tick(t)

    def _listen(self):
        import yfinance

        wait = 1
        while not self._end.is_set():
            started = time.time()
            try:
                with yfinance.WebSocket(verbose=False) as self._ws:
                    self._ws.subscribe(list(self.symbols))
                    self._ws.listen(self._got)  # ends when the connection breaks
            except Exception as e:  # noqa: BLE001 - try again, later each time
                log.info("%s: %s", type(e).__name__, e)
            wait = 1 if time.time() - started > 60 else min(wait * 2, 60)
            self._end.wait(wait)

    def _renew(self):
        while not self._end.wait(15):  # Yahoo forgets who has not said for a while what they want
            try:
                self._ws and self._ws.subscribe(list(self.symbols))
            except Exception:  # noqa: BLE001 - _listen connects again
                pass

    def _ask(self):
        """While nothing is pushed: ask for the latest price, every 2 seconds, less often when Yahoo refuses."""
        import yfinance

        wait = 2
        while not self._end.wait(wait):
            if time.time() - self._last < self.QUIET:
                wait = 2
                continue
            try:
                for s in self.symbols:
                    if t := self.latest(yfinance, s):
                        self._pass(t)
                        if self.state != "streaming" or time.time() - self._last > 60:
                            self.state = "asking every 2 seconds"
                wait = 2
            except Exception as e:  # noqa: BLE001
                log.info("%s: %s", type(e).__name__, e)
                wait = min(wait * 2, 60)
                self.state = f"the feed does not answer, next try in {wait} s"

    def latest(self, yfinance, symbol: str) -> Tick | None:
        t = yfinance.Ticker(symbol)
        t.history(period="1d", interval="1m")
        m = t.get_history_metadata()
        at = m.get("regularMarketTime")
        if not at or not m.get("regularMarketPrice"):
            return None
        at = at.timestamp() if hasattr(at, "timestamp") else float(at)
        return from_yahoo({"id": symbol, "price": m["regularMarketPrice"], "time": at * 1000, "day_volume": m.get("regularMarketVolume")}, self.symbols)


SOURCES = {"yahoo": Yahoo}


# --------------------------------------------------------------------------- keeping them
def path(root: Path) -> Path:
    return Path(root) / "ticks.duckdb"


@contextmanager
def table(root: Path):
    deadline = time.time() + 10
    while True:
        try:
            con = duckdb.connect(str(path(root)))
            break
        except duckdb.IOException as e:
            if not system.in_use(e) or time.time() > deadline:
                raise
            time.sleep(0.05)
    try:
        con.execute("""CREATE TABLE IF NOT EXISTS ticks (ticker VARCHAR, exchange VARCHAR, ts TIMESTAMP_NS, ltp DOUBLE, ltq DOUBLE, volume DOUBLE, bid DOUBLE, ask DOUBLE, bid_qty DOUBLE, ask_qty DOUBLE,
            source VARCHAR, received_at TIMESTAMP_NS, PRIMARY KEY (ticker, exchange, source, ts, ltp))""")
        yield con
    finally:
        con.close()


def store(root: Path, ticks: list[Tick]) -> None:
    """Each one once. ts and received_at are IST."""
    if ticks:
        with table(root) as con:
            con.execute("BEGIN")
            con.executemany(f"INSERT INTO ticks VALUES ({', '.join('?' * 12)}) ON CONFLICT DO NOTHING", [astuple(t) for t in ticks])
            con.execute("COMMIT")


TABLES = {
    "ticks": "SELECT * FROM {db}ticks",
    "bars_1s": """WITH s AS (SELECT ticker, exchange, source, time_bucket(INTERVAL 1 SECOND, ts::TIMESTAMP) AS second, arg_min(ltp, ts) AS open, max(ltp) AS high, min(ltp) AS low, arg_max(ltp, ts) AS close,
            max(volume) AS day_volume, count(*) AS ticks FROM {db}ticks GROUP BY ALL),
        v AS (SELECT *, day_volume - lag(day_volume) OVER (PARTITION BY ticker, exchange, source, second::DATE ORDER BY second) AS more FROM s)
        SELECT ticker, exchange, second, open, high, low, close, if(more < 0, 0, more) AS volume, ticks, source FROM v"""}


def measured(times: list[datetime]) -> float | None:
    """The middle number of seconds between two prices."""
    gaps = sorted((b - a) / timedelta(seconds=1) for a, b in zip(times, times[1:]))
    return gaps[len(gaps) // 2] if gaps else None
