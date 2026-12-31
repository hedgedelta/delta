"""The full download for Windows: the same steps and the same log as run_full.sh, which needs a Mac or Linux. `python -m hedgedelta.full`

Safe to run again: files already saved are skipped."""
from __future__ import annotations

import os
import subprocess
from datetime import datetime

from . import system
from .update import PROJECT

STEPS = [["universe"], ["prices", "--from", "2015-01-01"], ["actions", "--from", "2015-01-01"], ["deals", "--from", "2015-01-01"], ["financials", "--from", "2018-01-01"],
         ["filings", "--from", "2018-01-01"]]


def main(only: list[str] | None = None) -> int:
    """All steps, or only those named: the ones that failed the last time, then the database takes in what they saved."""
    for d in (PROJECT / "logs", PROJECT / "data" / "_cache"):
        d.mkdir(parents=True, exist_ok=True)
    with (PROJECT / "data" / "_cache" / "full.lock").open("a") as busy, (PROJECT / "logs" / "full_run.log").open("a", encoding="utf-8") as log:
        if not system.lock(busy):
            print("The full download is already running.")
            return 1
        system.stay_awake()
        (PROJECT / "logs" / "full_run.pid").write_text(f"{os.getpid()}\n")

        def say(text):
            log.write(f"##### {datetime.now():%Y-%m-%d %H:%M:%S} {text}\n")
            log.flush()

        for step in [s for s in STEPS if not only or s[0] in only]:
            say("START " + " ".join(step))
            r = subprocess.run(system.python("-m", "hedgedelta", *step, "--out", str(PROJECT / "data")), cwd=PROJECT, env=system.environment(), stdout=log, stderr=log, stdin=subprocess.DEVNULL)
            say(f"END {step[0]} exit={r.returncode}")
        if only:
            log.write("Loading what was saved into the database\n")
            log.flush()
            subprocess.run(system.python("-m", "hedgedelta", "db", "--out", str(PROJECT / "data")), cwd=PROJECT, env=system.environment(), stdout=log, stderr=log, stdin=subprocess.DEVNULL)
        say("ALL STEPS FINISHED")
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
