"""Everything that BSE has, fetched next to the full download instead of after it: `python -m hedgedelta.bse_now`.

The full download asks NSE most of the time, so BSE can be asked at the same time. What is done is noted in the same files as the
extra packs and the evening update use, so nothing is fetched twice. Stopped, it goes on where it was."""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import date, datetime

from . import bse_market, db, extra, more, system, update
from .clients import Clients
from .storage import Store

log = logging.getLogger("hedgedelta.bse_now")
EVERY = 900  # seconds between two loads into the database
AT_ONCE = 3  # companies whose results are fetched at the same time; all together keep to the pace of patience.py

# The quick ones first. Lists of the whole market by hedgedelta.more: (kind, what the owner sees)
LISTS = [("takeover_filings", "Takeover filings"), ("holding_changes", "Changes of large holders"), ("pledge_changes", "Pledges made and released"), ("voting_results", "Voting results"),
         ("credit_ratings", "Credit ratings"), ("esg_ratings", "ESG ratings"), ("insider_trades", "Insider trades")]
QUICK = ("bse_notices", "bse_indices", "bse_margin", "bse_short")
SLOW = ("bse_bonds", "bse_delivery", "bse_derivatives", "bse_filings", "bse_results")


def plan() -> list[tuple[str, str]]:
    names = {t[1]: t[2] for t in extra.TASKS}
    return [*((n, names[n]) for n in QUICK), *((k, x) for k, x in LISTS if k in more.KINDS), *((n, names[n]) for n in SLOW)]


def path(store: Store):
    return store.cache / "bse_state.json"


def state(store: Store) -> dict:
    try:
        return json.loads(path(store).read_text())
    except (OSError, ValueError):
        return {}


def busy(store: Store) -> bool:
    return system.held(store.cache / "bse.lock")


def load(store: Store, results: bool = False) -> bool:
    """Into the database, only these tables. False if it stayed in use."""
    def go(d):
        more.load_all(d)
        bse_market.load_all(d)
        if results:
            d._load("financials/xbrl", d.load_facts, only="financials/xbrl/BSE")
            d.build_fast()

    for _ in range(60):
        if db._sync_part(store, "bse_market", go) is not None:
            return True
        time.sleep(5)
    log.warning("the database stayed in use; loaded next time")
    return False


class Run:
    def __init__(self, store: Store):
        self.store, self.state, self.loaded, self.dirty = store, {"started": datetime.now().isoformat(timespec="seconds"), "tasks": {}}, time.time(), False

    def save(self, **k) -> None:
        self.state.update(k, at=datetime.now().isoformat(timespec="seconds"), pid=os.getpid())
        tmp = path(self.store).with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        system.replace(tmp, path(self.store))

    def step(self, name: str, done: int, total: int, results: bool = False) -> None:
        self.state["tasks"][name] = {"done": done, "total": total}
        self.save(now=name)
        if self.dirty and time.time() - self.loaded > EVERY:
            self.load(results)

    def load(self, results: bool = False) -> None:
        self.dirty = not load(self.store, results)
        self.loaded = time.time()


def one_list(c: Clients, run: Run, kind: str) -> None:
    from .clients import chunks

    k, today = more.KINDS[kind], date.today()
    total = max(1, len(list(chunks(k.first, today, k.step))))
    run.step(kind, 0, total)

    def told(i: int) -> None:
        run.dirty = True
        run.step(kind, min(i, total), total)

    more.collect(c, run.store, [kind], today, today, told)
    run.step(kind, total, total)


def several(fn, keys: list[str], most: int):
    """(key, what went wrong or None) as each is done, `most` at the same time. No new one starts while the caller is busy with an answer."""
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

    keys, going = iter(keys), {}
    with ThreadPoolExecutor(most) as pool:
        while True:
            while len(going) < most and (key := next(keys, None)) is not None:
                going[pool.submit(fn, key)] = key
            if not going:
                return
            for job in wait(going, return_when=FIRST_COMPLETED).done:
                yield going.pop(job), job.exception()


def one_task(c: Clients, run: Run, name: str) -> int:
    """How many items failed three times."""
    _, _, label, items, fn, _ = next(t for t in extra.TASKS if t[1] == name)
    q, results = extra.Queue(run.store), name == "bse_results"
    items = items(run.store)
    todo = [k for k in items if f"{name}\t{k}" not in q.done]
    have = len(items) - len(todo)
    run.step(name, have, len(items), results)
    for again in range(3):
        left, row = [], 0
        for key, e in several(lambda key: fn(c, run.store, key) if fn else extra.month(c, run.store, name, key), todo, AT_ONCE if results else 1):
            extra.enough_space(q) if extra.free() < extra.FLOOR else None
            if e and not isinstance(e, extra.NoFile):
                log.warning("%s %s: %s: %s", name, key, type(e).__name__, str(e)[:200])
            if not e or isinstance(e, extra.NoFile):
                q.finish(name, key)
                run.dirty, row, have = True, 0, have + 1
            else:
                left.append(key)
                row += 1
                if row >= 8:  # BSE wants a break
                    run.save(paused="BSE does not answer; trying again in 10 minutes")
                    time.sleep(600)
                    run.save(paused=None)
                    row = 4
            run.step(name, have, len(items), results)
        todo = left
        if not todo:
            break
        time.sleep(30)
    return len(todo)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    store = Store(update.PROJECT / "data")
    lock = (store.cache / "bse.lock").open("a")
    if not system.lock(lock):
        log.info("already running")
        return 0
    if not (store.root / "market.duckdb").exists():
        log.error("no database yet: start the full download first")
        return 1
    system.stay_awake()
    run, c, bad = Run(store), Clients(store.cache / "bse_now", store.cache), []
    try:
        for name, label in plan():
            log.info("%s", label)
            try:
                if name in more.KINDS:
                    one_list(c, run, name)
                elif n := one_task(c, run, name):
                    bad.append(f"{label}: {n} parts")
            except Exception as e:  # noqa: BLE001 - the other lists can still come
                bad.append(f"{label}: {type(e).__name__}")
                log.exception("%s", label)
            if run.dirty:
                run.load(name == "bse_results")
        run.save(now=None, finished=datetime.now().isoformat(timespec="seconds"), failed=bad)
        log.info("finished%s", "; failed: " + "; ".join(bad) if bad else "")
    finally:
        c.close()
    return 0


def start(store: Store) -> bool:
    """In the background, also after this window closes. False if it runs already."""
    if busy(store):
        return False
    (update.PROJECT / "logs").mkdir(exist_ok=True)
    system.background(system.python("-m", "hedgedelta.bse_now"), system.HERE, update.PROJECT / "logs" / "bse_now.log")
    return True


if __name__ == "__main__":
    sys.exit(main())
