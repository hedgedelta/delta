"""HFT terminal: NSE's live order book for one share, second by second, with short-term strategies from the papers trading it with dummy money.

What it is, plainly:
- The book: NSE's five best bids and offers, asked about once a second (the website gives no more), and the trades between two looks
  worked out from the traded volume. Each look is kept in data/hft.duckdb, so a session can be replayed later, look by look.
- The strategies: the short-term ideas the downloaded papers study most (market making, order-book imbalance, microprice, momentum,
  mean reversion, VWAP), each a plain rule. Beside each, how many papers in delta's library study it.
- The paper fills, honestly: an order reaches the exchange only after the delay the last look took (latency); a market order that
  finds the price gone is refused; a resting order waits behind the quantity that was at its price when it arrived (queue position),
  and is filled only by trades at its price after those, or when the price goes through it. Each trade pays costs (default 0.03% a side).
- Dummy money only. Nothing is ever sent to a broker or an exchange. Real high-frequency trading needs a seat next to the exchange,
  every order and trade, and fees far below these: from a home connection it is research, not a way to earn. Not investment advice.
"""
from __future__ import annotations

import json
import math
import re
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from rich.console import Group
from rich.live import Live
from rich.table import Table
from rich.text import Text

from . import app, system
from .text import num

UP, DOWN, GOLD = app.GAIN, app.LOSS, app.LIME
TICK = 0.05  # NSE's price step for most shares
EVERY = 1.0  # seconds between two looks
CASH = 10_00_000.0  # dummy money to start with
COST = 0.0003  # a side: STT, exchange, SEBI, stamp duty and GST of an intraday trade, about
MOST = 0.25  # of the money at most in one share


@dataclass
class Book:
    at: datetime
    bids: list[tuple[float, int]]
    asks: list[tuple[float, int]]
    last: float
    volume: int  # traded today, total
    vwap: float | None = None
    latency: float = 0.0  # seconds the look took

    @property
    def bid(self):
        return self.bids[0][0] if self.bids else None

    @property
    def ask(self):
        return self.asks[0][0] if self.asks else None

    @property
    def mid(self):
        return (self.bid + self.ask) / 2 if self.bid and self.ask else self.last

    def depth(self, side: str, n: int = 5) -> int:
        return sum(q for _, q in (self.bids if side == "bid" else self.asks)[:n])


def from_nse(d: dict, latency: float) -> Book:
    b, t, m = d.get("orderBook") or {}, d.get("tradeInfo") or {}, d.get("metaData") or {}
    side = lambda k: [(float(b[f"{k}Price{i}"]), int(b[f"{k}Quantity{i}"] or 0)) for i in range(1, 6) if b.get(f"{k}Price{i}")]  # noqa: E731
    return Book(datetime.now(), side("buy"), side("sell"), float(b.get("lastPrice") or t.get("lastPrice") or m.get("closePrice") or 0),
                int(t.get("totalTradedVolume") or 0), float(m.get("averagePrice") or 0) or None, latency)


# ---------------------------------------------------------------- strategies
# key: (name, what it does, how the papers name it)
STRATEGIES = {
    "making": ("Market making", "Quotes a bid and an offer around a fair price that leans away from what it holds (Avellaneda and Stoikov)", r"market[- ]mak|avellaneda|inventory risk|liquidity provi"),
    "imbalance": ("Order-book imbalance", "Buys when the bids outweigh the offers in the five best levels, sells when the offers do", r"order (?:book |flow )?imbalance|limit order book|queue imbalance"),
    "micro": ("Microprice", "Trades towards the microprice: the mid weighed by the quantities at the best bid and offer", r"micro[- ]?price|mid[- ]price|fair price"),
    "momentum": ("Short-term momentum", "Follows the price when a fast average crosses a slow one", r"intraday momentum|time[- ]series momentum|short[- ]term momentum|trend[- ]following"),
    "reversion": ("Mean reversion", "Sells when the price is far above its recent average, buys far below (Ornstein-Uhlenbeck)", r"mean[- ]reversion|ornstein|short[- ]term reversal|pairs trading|statistical arbitrage"),
    "vwap": ("VWAP reversion", "Buys below the day's average traded price, sells above it", r"\bvwap\b|volume[- ]weighted"),
}


def papers(root: Path) -> dict[str, dict]:
    """How many downloaded papers study each strategy, and the newest few titles."""
    out = {k: {"papers": 0, "titles": []} for k in STRATEGIES}
    try:
        allp = json.loads((Path(root) / "research" / "papers" / "papers.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    rx = {k: re.compile(v[2], re.I) for k, v in STRATEGIES.items()}
    for p in allp:
        text = f"{p.get('title', '')} {p.get('summary', '')}"
        for k, r in rx.items():
            if r.search(text):
                out[k]["papers"] += 1
                if len(out[k]["titles"]) < 3:
                    out[k]["titles"].append(p.get("title", ""))
    return out


class Rule:
    """What one strategy wants, given the looks so far: ('buy'|'sell', 'market'|'limit', price or None), or quotes for market making."""

    def __init__(self, key: str):
        self.key, self.mids = key, deque(maxlen=300)

    def want(self, b: Book, held: int, size: int) -> list[tuple[str, str, float | None]]:
        self.mids.append(b.mid)
        m = list(self.mids)
        if not b.bid or not b.ask:
            return []
        if self.key == "making":
            if len(m) < 20:
                return []
            sigma = max(_sd([math.log(y / x) for x, y in zip(m, m[1:]) if x and y]) * b.mid, TICK)
            gamma, k = 0.1, 1.5
            fair = b.mid - held / max(size, 1) * gamma * sigma * sigma * 30  # leans away from what it holds
            half = max(gamma * sigma * sigma * 30 / 2 + math.log(1 + gamma / k) / gamma * TICK, TICK)
            bid, ask = _tick(min(fair - half, b.bid), "down"), _tick(max(fair + half, b.ask), "up")
            return ([("buy", "limit", bid)] if held < 3 * size else []) + ([("sell", "limit", ask)] if held > -3 * size else [])
        if self.key == "imbalance":
            bq, aq = b.depth("bid"), b.depth("ask")
            i = (bq - aq) / (bq + aq) if bq + aq else 0
            return [("buy", "market", None)] if i > 0.35 and held <= 0 else [("sell", "market", None)] if i < -0.35 and held >= 0 else []
        if self.key == "micro":
            bq, aq = b.bids[0][1], b.asks[0][1]
            micro = (b.ask * bq + b.bid * aq) / (bq + aq) if bq + aq else b.mid
            edge = (micro - b.mid) / TICK
            return [("buy", "market", None)] if edge > 0.3 and held <= 0 else [("sell", "market", None)] if edge < -0.3 and held >= 0 else []
        if self.key == "momentum":
            if len(m) < 60:
                return []
            fast, slow = _ema(m, 10), _ema(m, 50)
            return [("buy", "market", None)] if fast > slow + TICK and held <= 0 else [("sell", "market", None)] if fast < slow - TICK and held >= 0 else []
        if self.key == "reversion":
            if len(m) < 60:
                return []
            w = m[-60:]
            mean, sd = sum(w) / len(w), max(_sd(w), TICK / 2)
            z = (b.mid - mean) / sd
            if abs(z) < 0.3 and held:
                return [("sell" if held > 0 else "buy", "market", None)]
            return [("sell", "limit", b.ask)] if z > 2 and held >= 0 else [("buy", "limit", b.bid)] if z < -2 and held <= 0 else []
        if self.key == "vwap" and b.vwap:
            d = (b.mid - b.vwap) / b.vwap
            if abs(d) < 0.0005 and held:
                return [("sell" if held > 0 else "buy", "market", None)]
            return [("sell", "limit", b.ask)] if d > 0.004 and held >= 0 else [("buy", "limit", b.bid)] if d < -0.004 and held <= 0 else []
        return []


def _sd(x: list[float]) -> float:
    if len(x) < 2:
        return 0.0
    m = sum(x) / len(x)
    return math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1))


def _ema(x: list[float], n: int) -> float:
    a, e = 2 / (n + 1), x[0]
    for v in x[1:]:
        e = a * v + (1 - a) * e
    return e


def _tick(p: float, way: str) -> float:
    k = p / TICK
    return round((math.floor(k + 1e-9) if way == "down" else math.ceil(k - 1e-9)) * TICK, 2)


# ---------------------------------------------------------------- the paper exchange
@dataclass
class Order:
    side: str
    kind: str
    price: float | None
    qty: int
    sent: datetime
    ahead: int = 0  # quantity in front of it at its price
    live: bool = False


@dataclass
class Account:
    cash: float = CASH
    held: int = 0
    paid: float = 0.0  # costs
    fills: deque = field(default_factory=lambda: deque(maxlen=200))
    refused: int = 0
    sent: int = 0
    turnover: float = 0.0

    def worth(self, mid: float) -> float:
        return self.cash + self.held * mid


class Paper:
    """Fills a strategy's orders against the looks, with latency and queue position."""

    def __init__(self, rule: Rule, cost: float = COST):
        self.rule, self.cost, self.acct, self.orders, self.prev = rule, cost, Account(), [], None
        self.start_worth = CASH

    def size(self, b: Book) -> int:
        return max(1, int(CASH * MOST / 4 / max(b.mid, 1)))

    def fill(self, o: Order, price: float, qty: int, at: datetime) -> None:
        sign = 1 if o.side == "buy" else -1
        value = price * qty
        fee = value * self.cost
        self.acct.cash -= sign * value + fee
        self.acct.held += sign * qty
        self.acct.paid += fee
        self.acct.turnover += value
        self.acct.fills.appendleft((at, o.side, qty, price, o.kind))
        o.qty -= qty

    def step(self, b: Book) -> None:
        """One new look: the orders sent before it arrive now (they were late by the latency), resting ones meet the trades since."""
        prev, self.prev = self.prev, b
        traded = max(b.volume - prev.volume, 0) if prev else 0
        for o in list(self.orders):
            if not o.live:  # arrives now, at the book of this look
                o.live = True
                if o.kind == "market":
                    price = b.ask if o.side == "buy" else b.bid
                    if price is None:
                        self.orders.remove(o)
                        self.acct.refused += 1
                        continue
                    have = b.asks[0][1] if o.side == "buy" else b.bids[0][1]
                    self.fill(o, price, min(o.qty, have), b.at)
                    if o.qty:
                        self.acct.refused += 1  # the rest found no one: it is refused, as an IOC order
                    self.orders.remove(o)
                    continue
                crosses = (o.side == "buy" and b.ask is not None and o.price >= b.ask) or (o.side == "sell" and b.bid is not None and o.price <= b.bid)
                if crosses:  # the price came to it while it travelled: it trades at once, at its own price
                    self.fill(o, o.price, o.qty, b.at)
                    self.orders.remove(o)
                    continue
                book = b.bids if o.side == "buy" else b.asks
                o.ahead = next((q for p, q in book if abs(p - o.price) < 1e-6), 0)  # joins at the back of its price
                continue
            # resting: trades at its price eat the queue in front of it first; a price through it fills it
            through = (o.side == "buy" and b.last < o.price - 1e-6) or (o.side == "sell" and b.last > o.price + 1e-6)
            at_it = abs(b.last - o.price) < 1e-6
            if through:
                self.fill(o, o.price, o.qty, b.at)
            elif at_it and traded:
                left = traded - o.ahead
                o.ahead = max(o.ahead - traded, 0)
                if left > 0:
                    self.fill(o, o.price, min(o.qty, left), b.at)
            if o.qty <= 0:
                self.orders.remove(o)
        # the strategy decides on this look; its orders reach the exchange at the next one
        size = self.size(b)
        wants = self.rule.want(b, self.acct.held, size)
        if self.rule.key == "making":  # quotes are replaced each look
            self.orders = [o for o in self.orders if o.kind != "limit" or any(w[0] == o.side and abs((w[2] or 0) - o.price) < 1e-6 for w in wants)]
        for side, kind, price in wants:
            if any(o.side == side and o.kind == kind and (price is None or abs(o.price - price) < 1e-6) for o in self.orders):
                continue
            q = size
            if kind == "market" and self.acct.held and (self.acct.held > 0) == (side == "sell"):
                q = abs(self.acct.held)  # closing
            if side == "buy" and (self.acct.held + q) * b.mid > CASH * MOST:
                continue
            if side == "sell" and (q - self.acct.held) * b.mid > CASH * MOST:
                continue
            self.orders.append(Order(side, kind, price, q, b.at))
            self.acct.sent += 1


# ---------------------------------------------------------------- the record
def store(root: Path):
    import duckdb

    con = duckdb.connect(str(Path(root) / "hft.duckdb"))
    con.execute("""CREATE TABLE IF NOT EXISTS book (seen_at TIMESTAMP, ticker VARCHAR, last DOUBLE, volume BIGINT, vwap DOUBLE, latency_ms INTEGER,
        bids VARCHAR, asks VARCHAR)""")
    return con


def keep(con, t: str, b: Book) -> None:
    con.execute("INSERT INTO book VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [b.at, t, b.last, b.volume, b.vwap, round(b.latency * 1000), json.dumps(b.bids), json.dumps(b.asks)])


def sessions(root: Path, t: str) -> list[tuple[str, int]]:
    p = Path(root) / "hft.duckdb"
    if not p.exists():
        return []
    import duckdb

    con = duckdb.connect(str(p), read_only=True)
    try:
        return [(str(d), n) for d, n in con.execute("SELECT CAST(seen_at AS DATE), count(*) FROM book WHERE ticker = ? GROUP BY 1 ORDER BY 1 DESC", [t]).fetchall()]
    finally:
        con.close()


def recorded(root: Path, t: str, day: str) -> list[Book]:
    import duckdb

    con = duckdb.connect(str(Path(root) / "hft.duckdb"), read_only=True)
    try:
        rows = con.execute("SELECT seen_at, last, volume, vwap, latency_ms, bids, asks FROM book WHERE ticker = ? AND CAST(seen_at AS DATE) = ? ORDER BY seen_at", [t, day]).fetchall()
    finally:
        con.close()
    return [Book(a, [tuple(x) for x in json.loads(bi)], [tuple(x) for x in json.loads(ak)], l, v, w, (ms or 0) / 1000) for a, l, v, w, ms, bi, ak in rows]


# ---------------------------------------------------------------- the screen
class Terminal:
    def __init__(self, t: str, name: str, root: Path, strategy: str = "making"):
        self.t, self.name, self.root = t, name, root
        self.found = papers(root)
        self.keys = list(STRATEGIES)
        self.choose(strategy)
        self.tape: deque = deque(maxlen=400)
        self.book: Book | None = None
        self.speed, self.note, self.mode = 1, "", "live"

    def choose(self, key: str) -> None:
        self.key = key
        self.paper = Paper(Rule(key))
        if getattr(self, "book", None):
            self.paper.acct.cash = CASH

    def look(self, b: Book) -> None:
        old = self.book
        self.book = b
        if old and b.volume > old.volume:
            self.tape.appendleft((b.at, b.last, b.volume - old.volume, "buy" if b.last >= (old.ask or b.last) else "sell" if b.last <= (old.bid or b.last) else ""))
        self.paper.step(b)

    def ladder(self) -> Table:
        t = Table(box=None, padding=(0, 1), header_style=f"bold {GOLD}", expand=False)
        for c, j, w in (("Bid qty", "right", 8), ("", "right", 10), ("Bid", "right", 9), ("Ask", "right", 9), ("", "left", 10), ("Ask qty", "right", 8)):
            t.add_column(c, justify=j, no_wrap=True, min_width=w)
        b = self.book
        mine = {(o.side, o.price) for o in self.paper.orders if o.kind == "limit"}
        if not b:
            return t
        top = max([q for _, q in b.bids + b.asks] or [1])
        for i in range(5):
            bp, bq = b.bids[i] if i < len(b.bids) else (None, 0)
            ap, aq = b.asks[i] if i < len(b.asks) else (None, 0)
            bar = lambda q, s: Text("█" * max(1 if q else 0, round(10 * q / top)), s)  # noqa: E731
            t.add_row(num(bq) if bq else "", bar(bq, "#2f9e68"), Text(num(bp, 2) if bp else "–", UP + (" reverse" if ("buy", bp) in mine else "")),
                      Text(num(ap, 2) if ap else "–", DOWN + (" reverse" if ("sell", ap) in mine else "")), bar(aq, "#c24b49"), num(aq) if aq else "")
        return t

    def tapes(self, n: int) -> Table:
        t = Table(box=None, padding=(0, 1), header_style=f"bold {GOLD}")
        for c in ("Time", "Price", "Qty", ""):
            t.add_column(c, justify="right" if c in ("Price", "Qty") else "left", no_wrap=True)
        for at, p, q, side in list(self.tape)[:n]:
            t.add_row(f"{at:%H:%M:%S}", Text(num(p, 2), UP if side == "buy" else DOWN if side == "sell" else ""), num(q), Text("▲" if side == "buy" else "▼" if side == "sell" else "·", UP if side == "buy" else DOWN if side == "sell" else "dim"))
        return t

    def account(self, n: int) -> Group:
        a, b = self.paper.acct, self.book
        mid = b.mid if b else 0
        w = a.worth(mid)
        rt = (mid * COST * 2 / TICK) if mid else 0
        t = Table(box=None, padding=(0, 1), show_header=False)
        t.add_column(style="dim")
        t.add_column(justify="right")
        for k, v in (("Profit (dummy money)", Text(("+" if w >= CASH else "") + num(w - CASH, 2), UP if w > CASH else DOWN if w < CASH else "")),
                     ("Holding", f"{num(a.held)} shares"), ("Costs paid", num(a.paid, 2)), ("Traded", num(a.turnover, 0)),
                     ("Orders sent / refused", f"{num(a.sent)} / {num(a.refused)}"), ("Open orders", str(len(self.paper.orders))),
                     ("A round trip costs", f"{rt:.1f} ticks" if rt else "–")):
            t.add_row(k, v)
        f = Table(box=None, padding=(0, 1), header_style=f"bold {GOLD}")
        for c in ("Time", "Side", "Qty", "Price"):
            f.add_column(c, justify="right" if c in ("Qty", "Price") else "left", no_wrap=True)
        for at, side, q, p, kind in list(a.fills)[:n]:
            f.add_row(f"{at:%H:%M:%S}", Text(side, UP if side == "buy" else DOWN), num(q), num(p, 2))
        return Group(t, Text(), Text("Fills", f"bold {GOLD}"), f)

    def strategies(self) -> Table:
        t = Table(box=None, padding=(0, 1), header_style=f"bold {GOLD}", expand=True)
        t.add_column("Key", no_wrap=True)
        t.add_column("Strategy", no_wrap=True)
        t.add_column("Papers", justify="right", no_wrap=True)
        t.add_column("What it does", ratio=1)
        for i, k in enumerate(self.keys, 1):
            name, what, _ = STRATEGIES[k]
            on = k == self.key
            t.add_row(Text(str(i), f"bold {GOLD}"), Text(("▶ " if on else "  ") + name, f"bold {GOLD}" if on else ""), num(self.found[k]["papers"]), Text(what, "" if on else "dim"))
        return t

    def screen(self) -> Group:
        b = self.book
        room = max(app.out.height - 30, 5)
        if b:
            spread = (b.ask - b.bid) if b.bid and b.ask else None
            head = Text.assemble((f" {self.t} ", f"bold black on {GOLD}"), "  ", (self.name, "bold"), "   ", (num(b.last, 2), "bold"),
                                 f"   spread {num(spread, 2)} ({spread / TICK:.0f} ticks)" if spread else "   spread –",
                                 f"   imbalance {((b.depth('bid') - b.depth('ask')) / max(b.depth('bid') + b.depth('ask'), 1)):+.2f}",
                                 f"   VWAP {num(b.vwap, 2)}" if b.vwap else "", f"   latency {b.latency * 1000:.0f} ms", f"   {b.at:%H:%M:%S}")
        else:
            head = Text(f" {self.t}  waiting for the first look…", f"bold {GOLD}")
        grid = Table.grid(padding=(0, 4), expand=True)
        grid.add_column(min_width=62)
        grid.add_column(min_width=34)
        grid.add_column(ratio=1)
        grid.add_row(Group(Text("Order book, 5 best levels", f"bold {GOLD}"), self.ladder()), Group(Text("Trades between looks", f"bold {GOLD}"), self.tapes(room)),
                     Group(Text(f"{STRATEGIES[self.key][0]}, dummy money", f"bold {GOLD}"), self.account(max(room - 9, 3))))
        mode = "LIVE" if self.mode == "live" else f"REPLAY {self.speed}×"
        return Group(Text(), head, Text(f" {mode} · {self.note}" if self.note else f" {mode}", "dim"), Text(), grid, Text(), self.strategies(),
                     Text(" 1 to 6 changes the strategy (and starts its money again) · r starts again" + (" · + and - change the speed" if self.mode != "live" else "") + " · q goes back", "dim"),
                     Text(" Dummy money: nothing goes to a broker. NSE shows the book about once a second, so this is a research tool, not real HFT. Not investment advice.", "dim"))

    def key_pressed(self) -> str | None:
        if not system.WINDOWS:
            import select
            import sys

            if select.select([sys.stdin], [], [], 0)[0]:
                return sys.stdin.read(1)
            return None
        import msvcrt

        if msvcrt.kbhit():
            return msvcrt.getwch()
        return None

    def handle(self, ch: str | None) -> bool:
        """False to end."""
        if not ch:
            return True
        ch = ch.lower()
        if ch in ("q", "\x1b", "b"):
            return False
        if ch.isdigit() and 1 <= int(ch) <= len(self.keys):
            self.choose(self.keys[int(ch) - 1])
            self.note = f"Now {STRATEGIES[self.key][0]}, with fresh dummy money"
        elif ch == "r":
            self.choose(self.key)
            self.note = "Started again"
        elif ch in "+=":
            self.speed = min(self.speed * 2, 64)
        elif ch == "-":
            self.speed = max(self.speed // 2, 1)
        return True


def company(words: list[str]) -> tuple[str, str, dict]:
    from . import live_quote

    t = (" ".join(words) or "RELIANCE").upper()
    found = app.query(app.data() / "market.duckdb", "SELECT ticker FROM companies WHERE ticker = ? OR nse_symbol = ? OR upper(company_name) LIKE ? ORDER BY ticker = ? DESC LIMIT 1", [t, t, f"%{t}%", t])[1]
    if not found:
        raise app.Stop(f"No company called {t}.")
    co = live_quote.company(app.data(), found[0][0])
    if not co.get("nse"):
        raise app.Stop(f"{found[0][0]} is not listed on NSE, and the terminal needs NSE's order book.")
    return found[0][0], co["name"], co


def _feed_worker(root: str, symbol: str, series: str, q, stop) -> None:
    """The depth feed, in a process of its own: it asks NSE for the book every EVERY seconds and hands each look over.
    The window only draws, so a slow query or a busy screen never holds up the book, and the feed writes its own log,
    data/logs/hft-feed.log. This is the boundary where a compiled, co-located feed would plug in later: the same queue
    of looks, from another program."""
    import logging

    from . import live_quote

    logs = Path(root) / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=logs / "hft-feed.log", level=logging.INFO, format="%(asctime)s %(message)s")
    log = logging.getLogger("hft-feed")
    log.info("start %s %s", symbol, series)
    c = live_quote.clients(Path(root))
    while not stop.is_set():
        began = time.time()
        try:
            d = c.nse.quote(symbol, series=series)
            q.put(from_nse(d, time.time() - began))
        except Exception as e:  # noqa: BLE001 - the next look tries again
            log.info("no answer: %s", type(e).__name__)
            q.put(f"NSE did not answer ({type(e).__name__}); trying again")
        stop.wait(max(EVERY - (time.time() - began), 0.2))
    log.info("stop %s", symbol)


class Feed:
    """The feed process, seen from the window."""

    def __init__(self, root: Path, symbol: str, series: str):
        self.args, self.proc = (str(root), symbol, series), None

    def start(self) -> bool:
        import multiprocessing as mp

        try:
            ctx = mp.get_context("spawn")
            self.q, self.halt = ctx.Queue(), ctx.Event()
            self.proc = ctx.Process(target=_feed_worker, args=(*self.args, self.q, self.halt), daemon=True, name="hft-feed")
            self.proc.start()
            return True
        except Exception:  # noqa: BLE001 - then a thread of this window does it
            self.proc = None
            return False

    def take(self) -> list:
        out = []
        if self.proc is None:
            return out
        import queue

        while True:
            try:
                out.append(self.q.get_nowait())
            except queue.Empty:
                return out
            except Exception:  # noqa: BLE001
                return out

    def stop(self) -> None:
        if self.proc is not None:
            self.halt.set()
            self.proc.join(3)
            if self.proc.is_alive():
                self.proc.terminate()


def run(a) -> None:
    from . import live_quote

    words = list(a.ticker or [])
    try:  # a portfolio's name: one of its shares
        from . import portfolio
        mine = {k.lower(): v for k, v in portfolio.shares_of().items()}
    except Exception:
        mine = {}
    if words and (shares := mine.get(" ".join(words).lower())):
        app.out.print(Text("  " + "  ".join(f"{i} {t}" for i, t in enumerate(shares, 1)), "dim"))
        pick = "1"
        if sys.stdin.isatty():
            from . import shell
            pick = shell.ask("Which share", "1").strip()
        words = [shares[int(pick) - 1] if pick.isdigit() and 0 < int(pick) <= len(shares) else pick]
    replay = getattr(a, "replay", None)
    t, name, co = company(words)
    root = app.data()
    term = Terminal(t, name, root, a.strategy or "making")
    if replay is None:
        state = live_quote.market(root)
        if state not in ("open", "pre-open", "closing"):
            have = sessions(root, t)
            app.out.print(Text(f"The market is {state}. The terminal trades NSE's live book while it is open (9:15 to 15:30 IST, Monday to Friday) and keeps each look.", "#d8c39a"))
            if not have:
                app.out.print(Text(f"Nothing of {t} is kept yet to replay. Open it again while the market is open; afterwards: hft {t} --replay", "dim"))
                return
            app.out.print(Text(f"Kept to replay: " + ", ".join(f"{d} ({num(n)} looks)" for d, n in have[:5]) + f". Replaying {have[0][0]}.", "dim"))
            replay = have[0][0]
    if replay is not None:
        day = replay or (sessions(root, t) or [(None, 0)])[0][0]
        looks = recorded(root, t, day) if day else []
        if not looks:
            raise app.Stop(f"Nothing of {t} was kept on {day}.")
        term.mode, term.note = "replay", f"{day}, {num(len(looks))} looks"
        i = 0
        with Live(term.screen(), console=app.out, auto_refresh=False, vertical_overflow="crop", screen=False) as shown:
            while i < len(looks):
                for _ in range(term.speed):
                    if i < len(looks):
                        term.look(looks[i])
                        i += 1
                shown.update(term.screen(), refresh=True)
                end = time.time() + EVERY / 2
                go_on = True
                while time.time() < end and go_on:
                    go_on = term.handle(term.key_pressed())
                    time.sleep(0.03)
                if not go_on:
                    break
        return summary(term)
    con = store(root)
    stop = threading.Event()
    got: deque = deque()
    feed = Feed(root, co["nse"], co.get("series_now") or "EQ")

    def ask():  # only when the feed process could not start: the same looks, from a thread of this window
        c = live_quote.clients(root)
        while not stop.is_set():
            began = time.time()
            try:
                d = c.nse.quote(co["nse"], series=co.get("series_now") or "EQ")
                got.append(from_nse(d, time.time() - began))
            except Exception as e:  # noqa: BLE001 - the next look tries again
                term.note = f"NSE did not answer ({type(e).__name__}); trying again"
            stop.wait(max(EVERY - (time.time() - began), 0.2))

    if not feed.start():
        threading.Thread(target=ask, daemon=True).start()
    try:
        with Live(term.screen(), console=app.out, auto_refresh=False, vertical_overflow="crop") as shown:
            go_on = True
            while go_on:
                for x in feed.take():
                    if isinstance(x, Book):
                        got.append(x)
                    else:
                        term.note = x
                while got:
                    b = got.popleft()
                    term.look(b)
                    try:
                        keep(con, t, b)
                    except Exception:  # noqa: BLE001 - another window writes: this look is not kept
                        pass
                shown.update(term.screen(), refresh=True)
                end = time.time() + 0.25
                while time.time() < end and go_on:
                    go_on = term.handle(term.key_pressed())
                    time.sleep(0.03)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        feed.stop()
        con.close()
    summary(term)


def summary(term: Terminal) -> None:
    a, b = term.paper.acct, term.book
    if not b:
        return
    w = a.worth(b.mid)
    app.out.print()
    app.out.print(Text.assemble((f"{STRATEGIES[term.key][0]}: ", "bold"), (("+" if w >= CASH else "") + num(w - CASH, 2), UP if w > CASH else DOWN if w < CASH else ""),
                                f" of dummy money, {num(len(a.fills))} fills, {num(a.paid, 2)} in costs. Each look is kept in data/hft.duckdb: hft {term.t} --replay"))
