"""A cache for the research page: what takes long to work out is kept, in memory and on disk, until what it was made from changes.

Nik, 30 Dec 2026: "Papers and strategy is too slow, Store this somewhere in radis cache to improve the speed of this page."
Redis has no build for Windows from its makers, and the page is served by one process on this computer, so the same idea is done here:
each answer is kept under a key with a stamp (the times the files it was made from last changed); while the stamp is the same, the kept
answer is given at once. A copy on disk lets the first look after a restart be quick too.

Nik, 30 Dec 2026: "Profit and loss of your portfolios is so slow. cant you store this in database?" The copy on disk is a database:
data/research/cache.sqlite3, one row an answer (key, stamp, answer, when made). SQLite, as more than one delta window may serve the page
at the same time and SQLite lets several processes read and write one file safely; DuckDB lets only one write.
"""
from __future__ import annotations

import pickle
import sqlite3
import threading
import time
from collections import OrderedDict
from pathlib import Path

MOST = 300  # answers kept in memory
_mem: OrderedDict = OrderedDict()
_lock = threading.Lock()
_busy: dict[str, threading.Lock] = {}


def stamp(*paths: Path) -> tuple:
    """When each of these files or folders last changed (0 for one that is not there)."""
    out = []
    for p in paths:
        try:
            s = Path(p).stat()
            out.append((s.st_mtime_ns, s.st_size))
        except OSError:
            out.append(0)
    return tuple(out)


def _db(root: Path) -> sqlite3.Connection:
    from . import build

    f = build.folder(root) / "cache.sqlite3"
    f.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(f, timeout=10)
    con.execute("PRAGMA journal_mode=WAL")  # readers do not wait for a writer
    con.execute("CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, mark BLOB NOT NULL, value BLOB NOT NULL, made REAL NOT NULL, used REAL NOT NULL)")
    return con


def _read(root: Path, key: str):
    """(stamp, answer) kept in the database, or None."""
    try:
        con = _db(root)
        try:
            r = con.execute("SELECT mark, value FROM answers WHERE key = ?", [key]).fetchone()
            if r:
                con.execute("UPDATE answers SET used = ? WHERE key = ?", [time.time(), key])
                con.commit()
        finally:
            con.close()
        return (pickle.loads(r[0]), pickle.loads(r[1])) if r else None
    except (sqlite3.Error, OSError, ValueError, EOFError, pickle.UnpicklingError, AttributeError, ImportError):
        return None


def _write(root: Path, key: str, mark, value) -> None:
    try:
        con = _db(root)
        try:
            now = time.time()
            con.execute("INSERT OR REPLACE INTO answers VALUES (?, ?, ?, ?, ?)",
                        [key, pickle.dumps(mark, protocol=pickle.HIGHEST_PROTOCOL), pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL), now, now])
            con.commit()
        finally:
            con.close()
    except (sqlite3.Error, OSError, pickle.PicklingError):
        pass


def get(root: Path, key: str, mark, make, disk: bool = True, stale: bool = False, wait: bool = True):
    """The answer kept for key while its mark is the same; else make() it, keep it and give it.

    stale: while a new answer is being made, give the last one at once (said so with "stale" in a dict), so the page never waits on it.
    wait=False: with no answer at all yet, start making it in the background and give None: the page says it is coming and asks again."""
    with _lock:
        hit = _mem.get(key)
        if hit and hit[0] == mark:
            _mem.move_to_end(key)
            return hit[1]
        one = _busy.setdefault(key, threading.Lock())
    old = hit[1] if hit else None
    if old is None and disk and (kept := _read(root, key)):
        kept_mark, old = kept
        if kept_mark == mark:
            _keep(key, mark, old)
            return old
    if (stale and old is not None) or not wait:
        if one.acquire(blocking=False):  # make the new one in the background, once
            def work():
                try:
                    _make(root, key, mark, make, disk)
                finally:
                    one.release()
            threading.Thread(target=work, daemon=True, name=f"cache {key[:30]}").start()
        return old if old is not None and stale else None
    with one:  # two asking at once: the second waits for the first's answer
        with _lock:
            hit = _mem.get(key)
            if hit and hit[0] == mark:
                return hit[1]
        return _make(root, key, mark, make, disk)


def _make(root, key, mark, make, disk):
    value = make()
    _keep(key, mark, value)
    if disk:
        _write(root, key, mark, value)
    return value


def _keep(key, mark, value) -> None:
    with _lock:
        _mem[key] = (mark, value)
        _mem.move_to_end(key)
        while len(_mem) > MOST:
            _mem.popitem(last=False)


def tidy(root: Path, days: int = 14) -> None:
    """Drop answers in the database not used for some days; and the files of the copy on disk from before the database."""
    from . import build

    try:
        con = _db(root)
        try:
            con.execute("DELETE FROM answers WHERE used < ?", [time.time() - days * 86400])
            con.commit()
        finally:
            con.close()
    except sqlite3.Error:
        pass
    d = build.folder(root) / "cache"
    for f in d.glob("*.pkl") if d.exists() else []:
        try:
            f.unlink()
        except OSError:
            pass
