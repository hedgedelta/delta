"""Which shares in a portfolio moved, and when: the gain or loss of each holding in each second, minute, hour, day, week, month or year.

Nik, 30 Dec 2026: "I cant see which stock is moving up and down. which company and when with date and time based on secondly, minute,
hourly, daily, weekly."

Days, weeks, months and years come from the end-of-day prices in delta's database (adjusted for splits and bonuses), over five years,
as if the same shares had been held all along; the days before they were bought are marked as a look back. Minutes and hours come
from NSE's chart of the trading day, a price a minute. Seconds are recorded here, from NSE's live quote, while the page asks for them
in market hours: NSE keeps no record of each second to fetch afterwards.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

STEPS = ("second", "minute", "hour", "day", "week", "month", "year")
MOST = {"second": 300, "minute": 400, "hour": 60, "day": 260, "week": 260, "month": 60, "year": 6}


def _key(d: date, step: str) -> str:
    if step == "day":
        return str(d)
    if step == "week":
        return str(d - timedelta(days=d.weekday()))  # the Monday
    if step == "month":
        return f"{d.year}-{d.month:02d}"
    return str(d.year)


def _periods(points: list[tuple], step: str, first_key: str | None, label) -> list[dict]:
    """points: (moment, {ticker: worth}) in order. Each period: the change of each holding's worth from the end of the one before."""
    ends: dict[str, tuple] = {}
    for when, worth in points:
        ends[label(when)] = (when, worth)
    keys = list(ends)
    out = []
    for i, k in enumerate(keys[1:], 1):
        (_, before), (when, now) = ends[keys[i - 1]], ends[k]
        firms = []
        for t, v in now.items():
            b = before.get(t)
            if b is not None and v is not None:
                firms.append({"ticker": t, "rupees": v - b, "pct": v / b - 1 if b else None, "worth": v})
        firms.sort(key=lambda x: -x["rupees"])
        total_b, total_n = sum(before.get(f["ticker"], 0) for f in firms), sum(f["worth"] for f in firms)
        out.append({"when": k, "at": str(when), "rupees": total_n - total_b, "pct": total_n / total_b - 1 if total_b else None, "worth": total_n,
                    "firms": firms, "before": first_key is not None and k < first_key})
    if step in ("second", "minute"):  # NSE repeats the last price after the close: moments when nothing moved say nothing
        out = [x for x in out if any(f["rupees"] for f in x["firms"])]
    return out[-MOST[step]:]


def daily(hold: list[dict], data: dict, first: date, step: str) -> list[dict]:
    """Days, weeks, months or years from the end-of-day prices: each holding worth what was paid times its change since the day bought."""
    base = {}
    for h in hold:
        s = data.get(h["ticker"]) or []
        before = [x for x in s if x[0] <= h["bought_on"]]
        base[h["ticker"]] = (before[-1] if before else s[0])[2] if s else None
    days = sorted({d for s in data.values() for d, *_ in s})
    idx, last, points = {t: 0 for t in data}, {}, []
    for d in days:
        worth = {}
        for h in hold:
            t, s = h["ticker"], data.get(h["ticker"]) or []
            while idx[t] < len(s) and s[idx[t]][0] <= d:
                last[t] = s[idx[t]][2]
                idx[t] += 1
            worth[t] = h["shares"] * h["price"] * last[t] / base[t] if t in last and base[t] else None
        points.append((d, worth))
    return _periods(points, step, _key(first, step), lambda d: _key(d, step))


# ---------------------------------------------------------------- the trading day, a price a minute, from NSE
_charts: dict[str, tuple[float, list]] = {}
_chart_lock = threading.Lock()


def chart(root: Path, ticker: str) -> list[tuple[datetime, float]]:
    """NSE's prices of the latest trading day for a share, a minute apart, at India's time. Kept for a minute."""
    from .. import live_quote

    with _chart_lock:
        kept = _charts.get(ticker)
        if kept and time.time() - kept[0] < 60:
            return kept[1]
    co = live_quote.company(root, ticker)
    if not co["nse"]:
        return []
    c = live_quote.clients(root)
    series = co.get("series") if co.get("series") and len(str(co["series"])) == 2 and not str(co["series"]).isdigit() else "EQ"
    with live_quote._turn["NSE"]:
        r = c.nse._transport.request(c.nse.next_api_quote_url, params={"functionName": "getSymbolChartData", "symbol": f"{co['nse']}{series}N", "days": "1D"})
    pts = []
    for row in (r.json() or {}).get("grapthData") or []:  # (the misspelling is NSE's)
        try:
            pts.append((datetime.fromtimestamp(row[0] / 1000, timezone.utc).replace(tzinfo=None), float(row[1])))  # India's clock, written as UTC
        except (TypeError, ValueError, IndexError):
            continue
    with _chart_lock:
        _charts[ticker] = (time.time(), pts)
    return pts


def intraday(root: Path, hold: list[dict], step: str) -> tuple[list[dict], dict]:
    """Minutes or hours of the latest trading day: each holding's gain or loss on the shares held."""
    lines, wrong = {}, {}
    for h in hold:
        try:
            lines[h["ticker"]] = chart(root, h["ticker"])
        except Exception as e:  # noqa: BLE001 - one share that NSE does not answer for should not hide the rest
            wrong[h["ticker"]] = f"NSE did not answer ({type(e).__name__})"
    moments = sorted({m for pts in lines.values() for m, _ in pts})
    idx, last, points = {t: 0 for t in lines}, {}, []
    shares = {h["ticker"]: h["shares"] for h in hold}
    for m in moments:
        worth = {}
        for t, pts in lines.items():
            while idx[t] < len(pts) and pts[idx[t]][0] <= m:
                last[t] = pts[idx[t]][1]
                idx[t] += 1
            worth[t] = shares[t] * last[t] if t in last else None
        points.append((m, worth))
    lab = (lambda m: m.strftime("%Y-%m-%d %H:%M")) if step == "minute" else (lambda m: m.strftime("%Y-%m-%d %H:00"))
    return _periods(points, step, None, lab), wrong


# ---------------------------------------------------------------- seconds, recorded here while asked for
class Seconds:
    """Looks at NSE's live quote of each holding about once a second while the page asks (it stops a minute after the last ask)."""

    def __init__(self, root: Path):
        self.root, self.lock = Path(root), threading.Lock()
        self.wanted: dict[str, tuple[float, dict]] = {}  # ticker: (last asked, holding)
        self.ticks: dict[str, deque] = {}
        self.companies: dict[str, dict] = {}
        self.thread = None
        self.note = ""

    def ask(self, hold: list[dict]) -> None:
        with self.lock:
            for h in hold:
                self.wanted[h["ticker"]] = (time.time(), h)
                self.ticks.setdefault(h["ticker"], deque(maxlen=3 * 3600))
            if not self.thread or not self.thread.is_alive():
                self.thread = threading.Thread(target=self.run, daemon=True, name="seconds")
                self.thread.start()

    def run(self) -> None:
        from .. import live_quote

        while True:
            with self.lock:
                now = time.time()
                for t in [t for t, (at, _) in self.wanted.items() if now - at > 60]:
                    del self.wanted[t]
                todo = list(self.wanted)
            if not todo:
                return
            state = live_quote.market(self.root)
            if state not in ("open", "pre-open", "closing"):
                self.note = f"The market is {state}: seconds are recorded while it is open, 9:15 to 15:30 IST, Monday to Friday."
                time.sleep(15)
                continue
            self.note = ""
            gap = max(1.0, 1.0 * len(todo) / 4)  # NSE is asked at most about four times a second in all
            for t in todo:
                started = time.time()
                try:
                    co = self.companies.get(t) or self.companies.setdefault(t, live_quote.company(self.root, t))
                    with live_quote._turn["NSE"]:
                        q = live_quote.nse_quote(live_quote.clients(self.root), co)
                    if q.get("last"):
                        self.ticks[t].append((datetime.now(live_quote.IST).replace(tzinfo=None), float(q["last"])))
                except Exception:  # noqa: BLE001 - a missed look is just a gap
                    pass
                time.sleep(max(0.0, gap / len(todo) - (time.time() - started)))

    def periods(self, hold: list[dict]) -> list[dict]:
        shares = {h["ticker"]: h["shares"] for h in hold}
        with self.lock:
            lines = {t: list(self.ticks.get(t, ())) for t in shares}
        moments = sorted({m.replace(microsecond=0) for pts in lines.values() for m, _ in pts})
        idx, last, points = {t: 0 for t in lines}, {}, []
        for m in moments:
            worth = {}
            for t, pts in lines.items():
                while idx[t] < len(pts) and pts[idx[t]][0].replace(microsecond=0) <= m:
                    last[t] = pts[idx[t]][1]
                    idx[t] += 1
                worth[t] = shares[t] * last[t] if t in last else None
            points.append((m, worth))
        return _periods(points, "second", None, lambda m: m.strftime("%Y-%m-%d %H:%M:%S"))


_seconds: dict[str, Seconds] = {}


def seconds(root: Path) -> Seconds:
    k = str(root)
    if k not in _seconds:
        _seconds[k] = Seconds(root)
    return _seconds[k]
