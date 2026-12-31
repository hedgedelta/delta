"""Makes the next screen quick: when a company is opened, fetch what its screens will ask for, in the background. Also what `delta cache` shows and clears.

What is fetched goes where a screen would put it itself, data/live, and is asked again only when it is as old as a screen would allow."""
from __future__ import annotations

import os
import shutil
import sys
import threading
from datetime import date, timedelta
from pathlib import Path

from . import system

MOST = 500e6  # bytes; above this everything fetched live is thrown away and starts anew
KINDS = ("financials", "filings", "deals", "news")  # what Profile needs, and with it Deals, Filings and News
KEEP = ("lock", "warm.lock", "warm.txt")


def folder(root: Path) -> Path:
    return Path(root) / "live"


def size(root: Path) -> int:
    return sum(f.stat().st_size for f in folder(root).rglob("*") if f.is_file())


def clear(root: Path) -> int:
    """Remove what was fetched live and can be fetched again. The bytes it took."""
    home = folder(root)
    if not home.exists():
        return 0
    (home / "_cache").mkdir(exist_ok=True)
    with (home / "_cache" / "lock").open("w") as lock:  # not while something is being fetched
        system.lock(lock, wait=True)
        had = size(root)
        for p in [*home.iterdir(), *(home / "_cache").iterdir()]:
            if p.name == "_cache" or p.parent.name == "_cache" and p.name in KEEP:
                continue
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
        (Path(root) / "_cache" / "status_counts.json").unlink(missing_ok=True)
    return had


def company(root: Path, ticker: str) -> None:
    """Start it for this company; returns at once."""
    cache = folder(root) / "_cache"
    try:
        cache.mkdir(parents=True, exist_ok=True)
        (cache / "warm.txt").write_text(ticker)
        system.helper(system.python("-m", "hedgedelta.warm", ticker, str(root)), system.HERE)
    except OSError:
        return  # only a help
    threading.Thread(target=_quote, args=(ticker, root), daemon=True).start()


def _quote(ticker: str, root: Path) -> None:
    try:
        from . import live_quote

        live_quote.get_live_quote(ticker, root)  # opens the connections to both exchanges, which takes longer than the question
    except Exception:  # noqa: BLE001 - the screen asks again and says what is wrong
        pass


def main(ticker: str, root: Path) -> None:
    from . import app

    app.PROJECT = Path(root).parent
    cache = folder(root) / "_cache"
    if hasattr(os, "nice"):
        os.nice(10)
    with (cache / "warm.lock").open("a") as lock:
        system.lock(lock, wait=True)
        if size(root) > MOST:
            clear(root)
        for kind in KINDS:
            if (cache / "warm.txt").read_text() != ticker:
                return  # another company is open by now
            app.live_data([kind], ticker, date.today() - timedelta(days=30))


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
