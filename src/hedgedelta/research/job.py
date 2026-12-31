"""The slow parts, each in a program of its own: reading board reports, making the graph, training the network. One of each at a time."""
from __future__ import annotations

import json
import logging
import time
from contextlib import contextmanager
from pathlib import Path

from .. import system
from . import build

log = logging.getLogger("hedgedelta.research")


@contextmanager
def alone(root: Path, name: str):
    """True if nobody else does this now."""
    f = (Path(root) / "_cache" / f"research_{name}.lock")
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a") as h:
        yield system.lock(h)


def running(root: Path, name: str) -> bool:
    return system.held(Path(root) / "_cache" / f"research_{name}.lock")


def tell(root: Path, name: str, text: str) -> None:
    p = build.folder(root) / f"{name}.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        p.write_text(json.dumps({"text": text, "at": time.time()}), encoding="utf-8")
    except OSError:  # somebody reads it just now
        pass


def told(root: Path, name: str) -> str | None:
    """What it does now; None if it does not run."""
    if not running(root, name):
        return None
    try:
        return json.loads((build.folder(root) / f"{name}.txt").read_text(encoding="utf-8"))["text"]
    except (OSError, ValueError):
        return "starting"


def make(root: Path) -> None:
    """The graph, then the network on it."""
    with alone(root, "graph") as mine:
        if mine:
            from . import net

            say = lambda t: tell(root, "graph", t)  # noqa: E731
            log.info("%s", build.make(root, say))
            log.info("%s", net.train(root, say))
            forecast(root)


def forecast(root: Path) -> None:
    with alone(root, "forecast") as mine:
        if mine:
            from . import forecast as ahead

            ahead.train(root, lambda t: tell(root, "forecast", t))


def forecast_old(root: Path) -> bool:
    """Is there a newer market database than the one the forecast was made of?"""
    from . import forecast as ahead

    p, m = ahead.path(root), Path(root) / "market.duckdb"
    return build.path(root).exists() and m.exists() and (not p.exists() or m.stat().st_mtime > p.stat().st_mtime)


def train(root: Path) -> None:
    with alone(root, "graph") as mine:
        if mine:
            from . import net

            log.info("%s", net.train(root, lambda t: tell(root, "graph", t)))


def board(root: Path) -> None:
    with alone(root, "board") as mine:
        if mine:
            from . import board as reports

            n = reports.collect(root, told=lambda t: tell(root, "board", t))
            log.info("%d reports", n)
            if n:  # the graph has to learn them too
                start(root, "build")


def old(root: Path) -> bool:
    """Is there no graph, or did the market database change since, more than a day ago?"""
    p, m = build.path(root), Path(root) / "market.duckdb"
    return not p.exists() or m.exists() and m.stat().st_mtime > p.stat().st_mtime and time.time() - p.stat().st_mtime > 86400


def start(root: Path, name: str):
    logs = Path(root).resolve().parent / "logs"
    logs.mkdir(exist_ok=True)
    return system.background(system.python("-m", "hedgedelta.research", name, "--out", str(Path(root).resolve())), Path(root).resolve().parent, logs / "research.log")
