"""The screen `Live stock price`: NSE and BSE side by side, and below it the price second by second."""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from datetime import datetime, timedelta

from rich.console import Group
from rich.live import Live
from rich.table import Table
from rich.text import Text

from . import app, feeds, live_quote, live_stream
from .text import num

UP, DOWN = app.GAIN, app.LOSS
EVERY = 5  # seconds between two looks at the websites of the exchanges
BOTH = ("NSE", "BSE")


def colour(x: float | None) -> str:
    return "" if not x else UP if x > 0 else DOWN


def signed(x: float | None, places: int = 2) -> str:
    return "–" if x is None else ("+" if x > 0 else "") + num(x, places)


def panel(q: dict, last: dict) -> Table:
    """`last`: the newest tick of each exchange, newer than the website."""
    t = app.framed(3)
    for name in ("", *BOTH):
        t.add_column(name, justify="right" if name else "left", min_width=20 if name else 16)
    two = lambda a, b, f=lambda v: num(v, 2): "–" if a is None and b is None else f"{f(a) if a is not None else '–'} / {f(b) if b is not None else '–'}"  # noqa: E731
    offer = lambda v: f"{num(v[0], 2)} × {num(v[1] or 0)}"  # noqa: E731
    money, count = (lambda v: "–" if v is None else num(v, 2)), (lambda v: "–" if v is None else num(round(v)))
    now = {}
    for x in BOTH:
        now[x] = dict(q[x] or {})
        if x in last and now[x].get("prev_close"):
            now[x]["last"] = last[x].ltp
            now[x]["change"] = last[x].ltp - now[x]["prev_close"]
            now[x]["change_pct"] = 100 * now[x]["change"] / now[x]["prev_close"]
            now[x]["volume"] = max(last[x].volume or 0, now[x].get("volume") or 0) or None
        elif x in last:
            now[x]["last"] = last[x].ltp

    def row(name, cell, style=lambda v: ""):
        t.add_row(name, *(Text(cell(now[x]), style(now[x])) if now[x] else Text("–", "dim") for x in BOTH))

    row("Last price ₹", lambda v: money(v.get("last")), lambda v: f"bold {colour(v.get('change'))}".strip())
    row("Change", lambda v: f"{signed(v.get('change'))} ({signed(v.get('change_pct'))}%)", lambda v: colour(v.get("change")))
    row("Open", lambda v: money(v.get("open")))
    row("High / low", lambda v: two(v.get("high"), v.get("low")))
    row("Previous close", lambda v: money(v.get("prev_close")))
    row("Average price", lambda v: money(v.get("vwap")))
    row("Volume", lambda v: count(v.get("volume")))
    row("Value ₹ crore", lambda v: money(v["value"] / 1e7 if v.get("value") else None))
    row("52-week range", lambda v: two(v.get("high_52"), v.get("low_52")))
    row("Price limits", lambda v: two(v.get("upper"), v.get("lower")))
    if any(v.get("bid") or v.get("ask") for v in now.values()):
        row("Best buyer", lambda v: offer((v["bid"], v.get("bid_qty"))) if v.get("bid") else "–")
        row("Best seller", lambda v: offer((v["ask"], v.get("ask_qty"))) if v.get("ask") else "–")
    row("Exchange time", lambda v: f"{v['updated']:%d %b %H:%M:%S}" if v.get("updated") else "–")
    return t


def seconds(rows) -> Table:
    """One line per second, the newest first."""
    t = app.framed(3)
    for name, right in (("Second (IST)", 0), ("NSE ₹", 1), ("", 0), ("BSE ₹", 1), ("", 0)):
        t.add_column(name, justify="right" if right else "left")
    for at, prices in rows:
        cells = []
        for p, step, fresh in prices:
            cells += [Text("–" if p is None else num(p, 2), colour(step) if fresh else "dim"), Text(signed(step) if step else "" if fresh else "no new price", colour(step) if step else "dim")]
        t.add_row(f"{at:%H:%M:%S}", *cells)
    return t


def top(q: dict, word: str, style: str) -> Text:
    return Text.assemble((f"{q['name']} ({q['ticker']})", "bold"), "   ", (word, style))


def closed(q: dict) -> Group:
    days = [q[x]["updated"] for x in BOTH if q[x] and q[x]["updated"]]
    said = [Text(x, "dim") for x in q["errors"].values()]
    return Group(Text(), top(q, f"Market closed. Last close {max(days):%d %b %Y}" if days else "Market closed", "#d8c39a"), Text(), panel(q, {}), *said, Text(),
                 Text("Trading is from 09:15 to 15:30 IST on weekdays. Open this then, and the price comes second by second.", "dim"))


def company(words: list[str]) -> tuple[str, dict]:
    app.need_db()
    if not words:
        raise app.Stop("Say which company, for example: live TCS")
    with app.connect() as con:
        t = app.resolve(con, " ".join(words))[0]
    return t, live_quote.company(app.data(), t)


def quote(a) -> None:
    """Once: `quote TCS`."""
    t, co = company(a.ticker)
    with app.loading():
        q = live_quote.get_live_quote(t, app.data(), co)
    if a.json:
        print(json.dumps(q, default=str, indent=2))
        return
    if not q["NSE"] and not q["BSE"]:
        raise app.Stop(" ".join(q["errors"].values()) + ".")
    if q["market"] == "closed":
        app.out.print(closed(q))
        return
    app.out.print(Group(Text(), top(q, f"Market {q['market']}", UP), Text(), panel(q, {}), *(Text(x, "dim") for x in q["errors"].values()), Text(f"Asked {q['fetched_at']:%H:%M:%S} IST. Second by second: live {t}", "dim")))


class Watching:
    """What one live screen knows: the newest ticks, the website's answer, and the last seconds."""

    def __init__(self, t: str, co: dict, source=live_stream.Yahoo):
        self.t, self.co, self.lock, self.last, self.new, self.times = t, co, threading.Lock(), {}, [], {x: deque(maxlen=60) for x in BOTH}
        self.end, self.rows, self.before, self.told = threading.Event(), deque(maxlen=200), {}, ""
        self.q = live_quote.get_live_quote(t, app.data(), co)
        self.source = source([co], self.tick)

    def tick(self, x: live_stream.Tick) -> None:
        with self.lock:
            old = self.last.get(x.exchange)
            if old and x.ts < old.ts:
                return
            self.last[x.exchange] = x
            self.new.append(x)
            self.times[x.exchange].append(x.ts)

    def start(self) -> None:
        self.source.start()
        threading.Thread(target=self.look, daemon=True).start()

    def look(self) -> None:
        wait = EVERY
        while not self.end.wait(wait):
            try:
                self.q = live_quote.get_live_quote(self.t, app.data(), self.co)
                wait = min(wait * 2, 60) if not self.q["NSE"] and not self.q["BSE"] else 60 if self.q["market"] == "closed" else EVERY
            except Exception:  # noqa: BLE001 - the old answer stays on the screen
                wait = min(wait * 2, 60)

    def second(self, at: datetime) -> None:
        """Add the line of this second, and keep the ticks."""
        with self.lock:
            new, self.new, last = self.new, [], dict(self.last)
        line = []
        for x in BOTH:
            price = last[x].ltp if x in last else (self.q[x] or {}).get("last")
            old = self.before.get(x)
            line.append((price, round(price - old, 2) if price is not None and old is not None else None, any(n.exchange == x for n in new) or price != old))
            self.before[x] = price
        self.rows.appendleft((at, line))
        self.keep(new)

    def keep(self, new: list) -> None:
        try:
            live_stream.store(app.data(), new)
            self.told = ""
        except Exception as e:  # noqa: BLE001 - another window writes: next second
            self.told = f"Not saved at the moment ({type(e).__name__})"
            with self.lock:
                self.new = new[-5000:] + self.new

    def screen(self) -> Group:
        lag = [f"{x} traded {t.ts:%H:%M:%S}, here {max((t.received_at - t.ts).total_seconds(), 0):.0f} s later" + (f", every {gap:.0f} s" if (gap := live_stream.measured(list(self.times[x]))) else "")
               for x, t in self.last.items() if t.received_at]
        room = max(app.out.height - 31, 4)
        return Group(Text(), top(self.q, f"Market {self.q['market']}", UP if self.q["market"] == "open" else "#d8c39a"), Text(f"Updated {datetime.now(live_quote.IST):%H:%M:%S} IST. q and Enter, or Ctrl+C, goes back.", "dim"), Text(),
                     panel(self.q, self.last), Text(), seconds(list(self.rows)[:room]), Text(),
                     Text(f"{self.source.name}: {self.source.state}. " + ("; ".join(lag) or "No price pushed yet, so this is what the exchanges' websites show, every 5 seconds") + ".", "dim"),
                     *([Text(self.told, "#d8c39a")] if self.told else []))

    def stop(self) -> None:
        self.end.set()
        self.source.stop()
        with self.lock:
            new, self.new = self.new, []
        self.keep(new)


def live(a) -> None:
    words = list(a.ticker)
    if words[:1] == ["delay-check"]:
        return delay_check(words[1:], a.seconds)
    t, co = company(words)
    with app.loading():
        w = Watching(t, co)
    if not w.q["NSE"] and not w.q["BSE"]:
        raise app.Stop(" ".join(w.q["errors"].values()) + ".")
    if w.q["market"] == "closed":
        app.out.print(closed(w.q))
        return
    w.start()
    try:
        with Live(w.screen(), console=app.out, auto_refresh=False, vertical_overflow="crop") as shown:
            while not feeds.stopped(1 - time.time() % 1):
                w.second(datetime.now(live_quote.IST).replace(tzinfo=None, microsecond=0))
                shown.update(w.screen(), refresh=True)
                if w.q["market"] == "closed":
                    break
    except KeyboardInterrupt:
        app.out.print()
    finally:
        w.stop()
    n = sum(len(x) for x in w.times.values())
    app.out.print(Text("The prices of each second are in the tables ticks and bars_1s." if n else "No prices were pushed, so nothing was saved.", "dim"))


# --------------------------------------------------------------------------- how late is the stream?
def delay_check(words: list[str], for_: int) -> None:
    """Yahoo next to the website of NSE, for a minute."""
    t, co = company(words)
    w = Watching(t, co)
    if w.q["market"] == "closed":
        import yfinance

        app.out.print(Text("\nThe market is closed, so only the last prices can be compared. Run this again while it is open.", "#d8c39a"))
        table = app.table("Exchange", "Website", "Live feed", "Feed time")
        for s, (_, x) in w.source.symbols.items():
            k = w.source.latest(yfinance, s)
            table.add_row(x, num(w.q[x]["last"], 2) if w.q[x] else "–", num(k.ltp, 2) if k else "–", f"{k.ts:%d %b %H:%M:%S}" if k else "–")
        app.out.print(table)
        return
    got = []
    w.source.on_tick = lambda k: (got.append(k), w.tick(k))
    w.source.start()
    seen, end = [], time.time() + for_
    try:
        with app.loading():
            while time.time() < end:
                q = live_quote.get_live_quote(t, app.data(), co)
                seen.append((datetime.now(live_quote.IST).replace(tzinfo=None), q["NSE"]))
                time.sleep(4)
    finally:
        w.stop()
    app.out.print(report(t, [k for k in got if k.exchange == "NSE"], [(at, x) for at, x in seen if x]))


def report(t: str, ticks: list, seen: list[tuple]) -> Group:
    mid = lambda v: sorted(v)[len(v) // 2] if v else None  # noqa: E731
    sec = lambda v: "–" if v is None else f"{v:.1f} s"  # noqa: E731
    late = mid([(k.received_at - k.ts) / timedelta(seconds=1) for k in ticks])
    web = mid([(at - x["updated"]) / timedelta(seconds=1) for at, x in seen if x["updated"]])
    apart = []
    for at, x in seen:
        before = [k for k in ticks if k.received_at <= at]
        if before and x["last"]:
            apart.append(abs(before[-1].ltp - x["last"]))
    table = app.table("", "Live feed", "NSE website")
    table.add_row("Prices received", num(len(ticks)), num(len(seen)))
    table.add_row("Behind the trade", sec(late), sec(web))
    table.add_row("Time between prices", sec(live_stream.measured([k.received_at for k in ticks])), "4 s, as asked")
    table.add_row("Price apart", f"₹{num(mid(apart), 2)} in the middle, ₹{num(max(apart), 2)} at most" if apart else "–", "")
    return Group(Text(f"\nDelay check: {t} on NSE", "bold"), table, *([] if ticks else [Text("The live feed pushed nothing for this share in this time.", "#d8c39a")]))
