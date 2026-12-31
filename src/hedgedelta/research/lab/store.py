"""All days of all shares, worked out once for each state of the market data and kept on the disk, so that a test need not ask the database.

One file for each figure, one line for each share and day, in the order of the days: a test reads only the figures, years and shares it wants.
Made by a program of its own behind the page (python -m hedgedelta.research.lab.store DATA). Until it is ready, and whenever the market data is newer, `data.load` does the work."""
from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import time
from datetime import date
from pathlib import Path

from ... import system
from .. import build, ram
from . import data

log = logging.getLogger("hedgedelta.research")
FORM = 1  # to be raised when the files or their meaning change
DAILY = ("market", "breadth")  # one figure a day, the same for all shares
LEFT_ALONE = 20  # seconds since the last change of the market data
_open: dict[Path, tuple] = {}
_begun: dict[Path, float] = {}


def folder(root: Path) -> Path:
    return Path(root) / "lab" / "_days"


def state(root: Path) -> str:
    return f"{ram.stamp(root)}-{FORM}"


def make(root: Path) -> bool:
    """Write the files for the market data as it is now."""
    import numpy as np

    root, home = Path(root), folder(root)
    home.mkdir(parents=True, exist_ok=True)
    with (home / "lock").open("a+") as lock:
        if not system.lock(lock):
            return False  # somebody else is making them
        at = state(root)
        if (home / at / "about.json").exists():
            return True
        new, began = home / "new", time.time()
        shutil.rmtree(new, ignore_errors=True)
        new.mkdir()
        con = build.market(root, 60)
        try:
            names = np.array([t for t, in con.execute("SELECT DISTINCT ticker FROM returns ORDER BY ticker").fetchall()], str)
            a, b = con.execute("SELECT min(date), max(date) FROM returns").fetchone()
            bench = con.execute("SELECT date, max(close) AS close FROM bse_index_prices WHERE index_name = ? GROUP BY date ORDER BY date", [data.BENCH]).df()
        finally:
            con.close()
        dense = [f for f in data.FIELDS if f not in DAILY + data.EVENTS]
        files = {f: (new / f"{f}.bin").open("wb") for f in (*dense, "share", "place")}
        days, counts, daily, events, before = [], [], {f: [] for f in DAILY}, {f: ([], []) for f in data.EVENTS}, 0
        try:
            for y in range(a.year, b.year + 1):  # a year at a time, which needs little memory
                try:
                    x, _ = data.load(root, list(data.FIELDS), f"{y}-01-01", str(min(date(y, 12, 31), b)), warm=0, everything=True)
                except ValueError:  # no prices in that year
                    continue
                d, first, many = np.unique(x["date"].to_numpy("datetime64[D]"), return_index=True, return_counts=True)
                days.append(d)
                counts.append(many)
                np.searchsorted(names, x["ticker"].to_numpy(str)).astype("<i2").tofile(files["share"])
                x["pick"].to_numpy().clip(0, 32767).astype("<i2").tofile(files["place"])
                for f in dense:
                    x[f].to_numpy("<f8", na_value=np.nan).tofile(files[f])
                for f in DAILY:
                    daily[f].append(x[f].to_numpy("<f8", na_value=np.nan)[first])
                for f in data.EVENTS:
                    v = x[f].to_numpy("<f8", na_value=0.0)
                    r = np.flatnonzero(v)
                    events[f][0].append(r + before)
                    events[f][1].append(v[r])
                before += len(x)
        finally:
            for f in files.values():
                f.close()
        if not days:
            return False
        np.save(new / "names.npy", names)
        np.save(new / "days.npy", np.concatenate(days))
        np.save(new / "starts.npy", np.concatenate([[0], np.cumsum(np.concatenate(counts))]))
        np.save(new / "bench_days.npy", bench["date"].to_numpy("datetime64[D]"))
        np.save(new / "bench.npy", bench["close"].to_numpy("float64"))
        for f in DAILY:
            np.save(new / f"{f}.npy", np.concatenate(daily[f]))
        for f in data.EVENTS:
            np.save(new / f"{f}_at.npy", np.concatenate(events[f][0]))
            np.save(new / f"{f}.npy", np.concatenate(events[f][1]))
        if state(root) != at:  # changed meanwhile
            shutil.rmtree(new, ignore_errors=True)
            return False
        (new / "about.json").write_text(json.dumps({"rows": before}), encoding="utf-8")
        os.replace(new, home / at)
        for p in home.iterdir():  # the ones before; one that is still being read goes the next time
            if p.is_dir() and p.name != at:
                shutil.rmtree(p, ignore_errors=True)
        log.info("the days for the Lab are ready after %.0f s", time.time() - began)
        return True


def ready(root: Path) -> dict | None:
    """The files, if they belong to the market data as it is now."""
    import numpy as np

    root = Path(root)
    p = folder(root) / state(root)
    if (had := _open.get(root)) and had[0] == p:
        return had[1]
    _open.pop(root, None)
    try:
        rows = json.loads((p / "about.json").read_text(encoding="utf-8"))["rows"]
        out = {f.stem: np.load(f) for f in p.glob("*.npy")}
        out |= {f.stem: np.memmap(f, "<i2" if f.stem in ("share", "place") else "<f8", "r", shape=(rows,)) for f in p.glob("*.bin")}
    except (OSError, ValueError, KeyError):
        return None
    _open[root] = (p, out)
    return out


def soon(root: Path) -> None:
    """Have the files made behind the page, if they are missing and the market data was left alone for a while."""
    at = ram.stamp(root)
    if at and time.time() - at / 1e9 > LEFT_ALONE and time.time() - _begun.get(Path(root), 0) > 180 and not (folder(root) / state(root) / "about.json").exists():
        _begun[Path(root)] = time.time()
        system.helper(system.python("-m", "hedgedelta.research.lab.store", str(root)), system.HERE)


def load(root: Path, fields: list[str], start: str, end: str, top: int = 200, tickers: list[str] | None = None, warm: int = 260) -> data.Days | None:
    """What `data.load` gives, from the files. None if they are not there."""
    import numpy as np

    x = ready(root)
    if x is None:
        return None
    days, starts, names = x["days"], x["starts"], x["names"]
    a, z = int(np.searchsorted(days, np.datetime64(start))), int(np.searchsorted(days, np.datetime64(end), "right"))
    if a >= len(days):
        raise ValueError("There are no prices from that day on")
    first = max(a - warm, 0)
    lo, mid, hi = int(starts[first]), int(starts[a]), int(starts[max(z, a)])
    share = np.asarray(x["share"][lo:hi])
    if tickers:
        want = np.isin(names, tickers)
        pick = want[share]
    else:
        pick = np.asarray(x["place"][lo:hi]) <= top
    used = np.zeros(len(names), bool)
    used[share[mid - lo:][pick[mid - lo:]]] = True
    many = int(used.sum())
    if not many:
        raise ValueError("None of these shares has prices in that time")
    if many > data.MOST:
        raise ValueError(f"That needs {many:,} different shares over the years, more than {data.MOST:,}. Choose fewer shares a day or a shorter time.")
    rows = np.flatnonzero(used[share])
    day = np.repeat(np.arange(first, max(z, a)), np.diff(starts[first:max(z, a) + 1]))[rows]
    fields = [f for f in data.FIELDS if f in fields]
    values = np.empty((len(rows), len(fields)))
    for i, f in enumerate(fields):
        if f in DAILY:
            values[:, i] = x[f][day]
        elif f in data.EVENTS:
            at = x[f"{f}_at"]
            k = slice(*np.searchsorted(at, (lo, hi)))
            whole = np.zeros(hi - lo)
            whole[at[k] - lo] = x[f][k]
            values[:, i] = whole[rows]
        else:
            values[:, i] = x[f][lo:hi][rows]
    there, d = np.unique(day, return_inverse=True)
    s = (np.cumsum(used) - 1)[share[rows]]
    b = slice(int(np.searchsorted(x["bench_days"], days[first])), int(np.searchsorted(x["bench_days"], np.datetime64(end), "right")))
    return data.Days.of(names[used], s, days[there], d, pick[rows], fields, values, x["bench_days"][b], x["bench"][b], start)


if __name__ == "__main__":
    system.behind()
    make(Path(sys.argv[1]))
