"""The news watcher: runs all the time in the background and stores what the news feeds bring the moment they show it.

    python -m hedgedelta.watcher --out data      (launchd keeps it running; turn it on and off with `delta news on` and `delta news off`)"""
from __future__ import annotations

import argparse
import logging
import plistlib
import subprocess
import sys
import time
from pathlib import Path

from . import press, system

LABEL = "com.imc.news"
TICK = 10  # seconds between two looks at what is due
log = logging.getLogger("hedgedelta.press")


def sign(root: Path) -> Path:
    """This file is touched at every look around, so that others can see that the watcher lives."""
    return Path(root) / "_cache" / "news_watcher"


def alive(root: Path) -> bool:
    p = sign(root)
    return p.exists() and time.time() - p.stat().st_mtime < 60


def run(root: Path) -> None:
    sign(root).parent.mkdir(parents=True, exist_ok=True)
    with sign(root).with_suffix(".lock").open("w") as f:
        if not system.lock(f):
            log.info("another watcher is running")
            return
        log.info("watching")
        before: list[str] = []
        while True:
            sign(root).touch()
            started = time.time()
            try:
                _, wrong = press.poll(root, told=lambda x, n, s: log.info("%s: %d new, stored %.2f s after the answer", f"{x['source']}, {x['about']}", n, s))
                if wrong and wrong != before:
                    log.warning("; ".join(wrong))
                before = wrong
                press.documents(root)
                due = [x["next_at"] for x in press.sources(root) if x["next_at"]]
                wait = (min(due) - press.utc()).total_seconds() if due else TICK
            except Exception as e:  # noqa: BLE001 - keep watching whatever happens
                log.warning("%s: %s", type(e).__name__, e)
                wait = TICK
            time.sleep(min(max(wait, 1 if time.time() - started < 5 else 0.2), TICK))


# --------------------------------------------------------------------------- turning it on and off (Mac)
def agent() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def switch(on: bool, root: Path) -> str:
    """Start it now and at every login, or end it. Returns what went wrong."""
    import os

    here, project = Path(__file__).resolve().parent.parent, Path(root).resolve().parent
    domain = f"gui/{os.getuid()}"
    _launchctl("bootout", f"{domain}/{LABEL}")
    if not on:
        agent().unlink(missing_ok=True)
        sign(root).unlink(missing_ok=True)
        return ""
    (project / "logs").mkdir(exist_ok=True)
    agent().parent.mkdir(parents=True, exist_ok=True)
    out = str(project / "logs" / "news.log")
    agent().write_bytes(plistlib.dumps({"Label": LABEL, "ProgramArguments": [str(project / ".venv/bin/python"), "-m", "hedgedelta.watcher", "--out", str(Path(root).resolve())], "WorkingDirectory": str(here),
                                        "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30, "StandardOutPath": out, "StandardErrorPath": out}))
    for _ in range(10):  # the old one may take a moment to end
        r = _launchctl("bootstrap", domain, str(agent()))
        if not r.returncode:
            return ""
        time.sleep(0.5)
    return r.stderr.strip() or "launchd did not start it"


if __name__ == "__main__":
    p = argparse.ArgumentParser(prog="hedgedelta.watcher")
    p.add_argument("--out", required=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    run(Path(p.parse_args().out).resolve())
