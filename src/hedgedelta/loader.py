"""Puts what has been downloaded into the database, in the background: `python -m hedgedelta.loader`.

A new database is built beside the one in use and takes its place when it is complete, so every window goes on working meanwhile."""
from __future__ import annotations

import logging
import sys
import time

from . import app, system


def start() -> None:
    (app.PROJECT / "logs").mkdir(exist_ok=True)
    system.background(system.python("-m", "hedgedelta.loader"), system.HERE, app.PROJECT / "logs" / "loader.log")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    system.stay_awake()
    begun = time.time()
    try:
        added = app.load_files(rebuild=True)
    except app.Stop as e:
        logging.info("%s", e)
        return 0
    logging.info("loaded in %.0f s: %s", time.time() - begun, "the database stayed in use" if added is None else f"{sum(added.values()):,} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
