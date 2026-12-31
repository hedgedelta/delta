"""python -m hedgedelta.research serve|build|train|board|forecast --out data"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("what", choices=["serve", "build", "train", "board", "forecast"])
    p.add_argument("--out", default="data")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    root = Path(a.out).resolve()
    if a.what == "serve":
        from .server import serve

        return serve(root)
    from .. import system
    from . import job

    system.behind()

    {"build": job.make, "train": job.train, "board": job.board, "forecast": job.forecast}[a.what](root)


if __name__ == "__main__":
    main()
