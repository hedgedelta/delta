"""The part of the market database that the page asks for again and again, held in memory.

A question to it takes a few thousandths of a second, and never waits for another part of delta that is writing the file. When the file has changed,
the copy is made again behind the page; until that is done, the old one answers."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import duckdb

from . import build

log = logging.getLogger("hedgedelta.research")
WANTED = {"companies": "ticker, company_name, nse_symbol, bse_code, isin, series", "returns": "date, ticker, adj_close, ret, gap_days, turnover", "latest": "*", "deals": "ticker, exchange, deal_date, deal_type, client_name, side, quantity, price", "insider_trades": "ticker, person, category, side, quantity, value, traded_from, mode, link",
          "corporate_actions": "ticker, ex_date, subject", "credit_ratings": "ticker, agency, rated_on, rating, outlook, action, link", "bse_index_prices": "index_name, date, close",
          "fundamentals": "ticker, period_end, months, known_from, nature, revenue, net_profit, total_equity, borrowings_current, borrowings_noncurrent, cash"}
_held: dict[Path, tuple] = {}  # folder: (state of the file, connection)
_busy, _lock = set(), threading.Lock()


def stamp(root: Path) -> int | None:
    """The state of the file."""
    try:
        return (Path(root) / "market.duckdb").stat().st_mtime_ns
    except OSError:
        return None


def state(root: Path) -> int | None:
    """The state of what `market` answers from: what was worked out from it holds until this changes."""
    held = _held.get(Path(root))
    return held[0] if held else stamp(root)


def load(root: Path) -> bool:
    """Copy the tables. False if the file is not there or somebody else copies them now."""
    root = Path(root)
    with _lock:
        if root in _busy:
            return False
        _busy.add(root)
    try:
        at, began = stamp(root), time.time()
        if at is None:
            return False
        build.market(root, 60).close()  # waits while the file is being written
        con = duckdb.connect(":memory:")
        con.execute("SET threads = 6")
        con.execute(f"ATTACH '{str(root / 'market.duckdb').replace(chr(39), chr(39) * 2)}' AS disk (READ_ONLY)")
        try:
            for name, columns in WANTED.items():
                con.execute(f"CREATE TABLE {name} AS SELECT {columns} FROM disk.{name}")
        finally:
            con.execute("DETACH disk")
        _held[root] = (at, con)
        log.info("the market data is in memory after %.1f s", time.time() - began)
        return True
    finally:
        with _lock:
            _busy.discard(root)


def _again(root: Path) -> None:
    try:
        load(root)
    except Exception as e:  # noqa: BLE001 - the old copy goes on answering
        log.info("market data in memory: %s", e)


def market(root: Path, wait: float = 120):
    """A connection to the copy, or to the file while there is no copy. Close it after use."""
    root = Path(root)
    held = _held.get(root)
    if held is None:
        return build.market(root, wait)
    return held[1].cursor()


def follow(root: Path) -> None:
    """Make the copy again if the file has changed and was left alone for a while."""
    root, at = Path(root), stamp(root)
    held = _held.get(root)
    if held and at and at != held[0] and time.time() - at / 1e9 > 20:
        _again(root)


def drop(root: Path) -> None:
    _held.pop(Path(root), None)


class Kept:
    """Results that hold as long as the market data does. The oldest go first when there are too many."""

    def __init__(self, most: int = 400):
        self.most, self.of, self.lock = most, {}, threading.Lock()

    def get(self, root: Path, key, work):
        at = state(root)
        with self.lock:
            got = self.of.get((root, key))
        if got and got[0] == at:
            return got[1]
        out = work()
        with self.lock:
            self.of.pop((root, key), None)
            self.of[(root, key)] = (at, out)
            while len(self.of) > self.most:
                self.of.pop(next(iter(self.of)))
        return out


kept = Kept()
