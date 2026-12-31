"""The price of one company right now, from the websites of NSE and BSE.

    from hedgedelta.live_quote import get_live_quote
    get_live_quote("TCS")   ->   {"ticker", "name", "market", "NSE": {...} or None, "BSE": {...} or None, "errors": {...}}

Asking again within 3 seconds gives the same answer. The websites show a price every few seconds, not every trade: for each second see live_stream."""
from __future__ import annotations

import atexit
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from .text import IST

KEEP = 3  # seconds an answer counts as new
FIELDS = ("last", "change", "change_pct", "open", "high", "low", "prev_close", "vwap", "volume", "value", "high_52", "low_52", "upper", "lower", "bid", "bid_qty", "ask", "ask_qty", "updated")
_said, _clients = {}, None
_quick: dict[str, tuple] = {}  # share: (when, answer of `quick`)
_making, _asking = threading.Lock(), threading.Lock()  # the sessions; the state of the market
_turn = {"NSE": threading.Lock(), "BSE": threading.Lock()}  # one share at a time at each exchange, so that nobody waits behind a whole row of others
_shares: dict = {}


def one_at_a_time(ticker: str):
    """The lock of one share: whoever asks for the same one waits for that answer, others do not."""
    with _making:
        return _shares.setdefault(ticker, threading.RLock())


def company(root: Path, ticker: str) -> dict:
    """What the sources call it."""
    from . import app

    _, rows = app.query(Path(root) / "market.duckdb", "SELECT ticker, company_name, nse_symbol, bse_code, isin, series FROM companies WHERE ticker = ?", [ticker])
    if not rows:
        raise LookupError(f"{ticker} is not in the database")
    co = dict(zip(("ticker", "name", "nse", "bse", "isin", "series"), rows[0]))
    co["bse_symbol"] = None
    p = Path(root) / "universe" / "companies.parquet"
    if co["bse"] and p.exists():
        import pandas as pd

        u = pd.read_parquet(p, columns=["bse_code", "bse_symbol"])
        u = u[u["bse_code"].astype(str) == str(co["bse"])]["bse_symbol"].dropna()
        co["bse_symbol"] = str(u.iloc[0]).strip() if len(u) else None
    return co


def clients(root: Path):
    """One session per exchange for as long as delta is open."""
    global _clients
    if _clients is None:
        from .clients import Clients

        with _making:
            if _clients is None:
                _clients = Clients(Path(root) / "live" / "_cache")
                atexit.register(_clients.close)
    return _clients


def n(x) -> float | None:
    try:
        v = float(str(x).replace(",", "").replace("+", ""))
        return v if v else None
    except ValueError:
        return None


def moment(s: str, *ways: str) -> datetime | None:
    for w in ways:
        try:
            return datetime.strptime(s, w)
        except (TypeError, ValueError):
            pass
    return None


def _finish(q: dict) -> dict:
    if q.get("last") and q.get("prev_close"):
        q["change"] = round(q["last"] - q["prev_close"], 2)
        q["change_pct"] = round(100 * q["change"] / q["prev_close"], 2)
    return {f: q.get(f) for f in FIELDS}


def nse_quote(c, co: dict) -> dict:
    series = co.get("series_now") or (co["series"] if co["series"] and len(co["series"]) == 2 and not str(co["series"]).isdigit() else "EQ")
    try:
        d = c.nse.quote(co["nse"], series=series)
    except Exception as e:  # noqa: BLE001
        if getattr(getattr(e, "response", None), "status_code", None) != 404:
            raise
        active = [s for s in c.nse.equity_meta_info(co["nse"]).get("activeSeries") or [] if s != series]  # it moved to another series
        if not active:
            raise
        series = active[0]
        d = c.nse.quote(co["nse"], series=series)
    co["series_now"] = series
    m, t, p, b = d.get("metaData") or {}, d.get("tradeInfo") or {}, d.get("priceInfo") or {}, d.get("orderBook") or {}
    low, _, high = str(p.get("priceBand") or "").partition("-")
    return _finish({"last": n(b.get("lastPrice")) or n(t.get("lastPrice")) or n(m.get("closePrice")), "open": n(m.get("open")), "high": n(m.get("dayHigh")), "low": n(m.get("dayLow")), "prev_close": n(m.get("previousClose")),
                    "vwap": n(m.get("averagePrice")), "volume": n(t.get("totalTradedVolume")), "value": n(t.get("totalTradedValue")), "high_52": n(p.get("yearHigh")), "low_52": n(p.get("yearLow")),
                    "upper": n(high), "lower": n(low), "bid": n(b.get("buyPrice1")), "bid_qty": n(b.get("buyQuantity1")), "ask": n(b.get("sellPrice1")), "ask_qty": n(b.get("sellQuantity1")),
                    "updated": moment(d.get("lastUpdateTime"), "%d-%b-%Y %H:%M:%S")})


def bse_quote(c, co: dict, short: bool = False) -> dict:
    """`short`: only the price and the range of the day, which is one question instead of three or four."""
    ask = lambda what, **more: c.bse._BSE__req(f"{c.bse.api_url}/{what}/w", {"scripcode": co["bse"], **more}).json()  # noqa: E731 - the package itself gives only five numbers
    head = ask("getScripHeaderData")["Header"]
    q = {"last": n(head.get("LTP")), "open": n(head.get("Open")), "high": n(head.get("High")), "low": n(head.get("Low")), "prev_close": n(head.get("PrevClose")),
         "updated": moment(head.get("Ason"), "%d %b %y | %H:%M", "%d %b %y | %H:%M:%S")}
    if short:
        return _finish(q)
    try:  # the rest is welcome, not needed
        t = ask("StockTrading", flag="", quotetype="EQ")
        size = {"(Lakh)": 1e5, "(Cr.)": 1e7}
        q["vwap"], q["volume"], q["value"] = n(t.get("WAP")), (n(t.get("TTQ")) or 0) * size.get(t.get("TTQin"), 1) or None, (n(t.get("Turnover")) or 0) * size.get(t.get("Turnoverin"), 1) or None
        up, _, down = str(t.get("CktLimit") or "").partition("/")
        q["upper"], q["lower"] = n(up), n(down)
        if q["upper"] and q["prev_close"] and q["upper"] > 3 * q["prev_close"]:  # BSE writes a fantasy number for shares without an upper limit
            q["upper"] = None
        if time.time() - co.get("year_at", 0) > 600:
            co["year"], co["year_at"] = c.bse.quoteWeeklyHL(co["bse"]), time.time()
        q["high_52"], q["low_52"] = co["year"]["fifty2WeekHigh"], co["year"]["fifty2WeekLow"]
        d = ask("MarketDepth", flag="", quotetype="EQ")
        q["bid"], q["bid_qty"], q["ask"], q["ask_qty"] = (n(d.get(k)) for k in ("BPrice1", "BQty1", "SPrice1", "SQty1"))
    except Exception:  # noqa: BLE001
        pass
    return _finish(q)


def by_clock(now: datetime | None = None) -> str:
    now = now or datetime.now(IST)
    at = (now.hour, now.minute)
    return "closed" if now.weekday() > 4 or not (9, 0) <= at < (15, 40) else "pre-open" if at < (9, 15) else "open" if at < (15, 30) else "closing"


def market(root: Path) -> str:
    """open, pre-open, closing or closed, as NSE says it; holidays count."""
    with _asking:
        old = _said.get("market")
        if old and time.time() - old[0] < 30:
            return old[1]
        guess = by_clock()
        if guess != "closed":  # at night and at weekends nobody needs to be asked
            try:
                s = next(x["marketStatus"].lower().replace("-", "") for x in clients(root).nse.status() if x.get("market") == "Capital Market")
                guess = "open" if s == "open" else "pre-open" if "pre" in s else "closing" if guess == "closing" and s != "closed" else "closed"
            except Exception:  # noqa: BLE001 - then the clock has to do
                pass
        _said["market"] = time.time(), guess
        return guess


def get_live_quote(ticker: str, root: Path | None = None, co: dict | None = None) -> dict:
    """Price, change, range, volume, limits and best offers on both exchanges. An exchange that does not answer is None, and `errors` says why."""
    from . import app

    root = Path(root or app.data())
    with one_at_a_time(ticker):
        old = _said.get(ticker)
        if old and time.time() - old[0] < KEEP:
            return old[1]
        co = co or (old and old[2]) or company(root, ticker)
        out = {"ticker": co["ticker"], "name": co["name"], "market": market(root), "NSE": None, "BSE": None, "errors": {}}
        c = clients(root)

        def one(x, key, ask):
            if not co[key]:
                out["errors"][x] = f"not listed on {x}"
                return
            try:
                with _turn[x]:
                    out[x] = ask(c, co)
            except Exception as e:  # noqa: BLE001 - one exchange failing must not hide the other
                code = getattr(getattr(e, "response", None), "status_code", None)
                out["errors"][x] = f"{x} did not answer ({f'error {code}' if code else type(e).__name__})"

        both = [threading.Thread(target=one, args=a) for a in (("NSE", "nse", nse_quote), ("BSE", "bse", bse_quote))]  # at the same time
        for t in both:
            t.start()
        for t in both:
            t.join()
        out["fetched_at"] = datetime.now(IST).replace(tzinfo=None)
        _said[ticker] = time.time(), out, co
        return out


def quick(ticker: str, root: Path, co: dict | None = None, wait: float = 7, patience: float = 1.5) -> dict | None:
    """The price alone, as fast as it can be had: from NSE, and from BSE when NSE does not have the share, fails, or takes longer than `patience`. None after `wait` seconds."""
    import queue

    end = time.time() + wait
    lock = one_at_a_time(ticker)
    if not lock.acquire(timeout=wait):
        return None
    try:
        old = _quick.get(ticker)
        if old and time.time() - old[0] < KEEP:
            return old[1]
        co = co or company(root, ticker)
        c, said = clients(root), queue.Queue()

        def one(x, ask):
            try:
                with _turn[x]:
                    q = ask(c, co)
                said.put({**q, "exchange": x} if q.get("last") else None)
            except Exception:  # noqa: BLE001 - the other exchange may have it
                said.put(None)

        ways = [w for w in (("NSE", "nse", nse_quote), ("BSE", "bse", lambda c, co: bse_quote(c, co, True))) if co[w[1]]]
        open_ = 0
        while time.time() < end and (ways or open_):
            if ways:
                x, _, ask = ways.pop(0)
                threading.Thread(target=one, args=(x, ask), daemon=True).start()
                open_ += 1
            try:
                q = said.get(timeout=max(min(patience if ways else wait, end - time.time()), 0.01))
            except queue.Empty:
                continue
            open_ -= 1
            if q:
                _quick[ticker] = time.time(), q
                return q
        return None
    finally:
        lock.release()
