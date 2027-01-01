"""What delta is doing in the background now, said in the terminal.

Nik, 30 Dec 2026: "If something is downloading in background can I atleast get a prompt like this in the terminal". So when a name is not
found while the database is being rebuilt or data is coming in, the terminal says why and how far it is, and the key bar under each answer
shows the work while it runs. Only cheap looks: file sizes and whether a lock is held, kept for a few seconds.
"""
from __future__ import annotations

import time
from pathlib import Path

_kept: list = [0.0, []]


def _gb(n: int) -> str:
    return f"{n / 1e9:.1f} GB"


_seen: dict[str, list] = {}  # a piece of work: [(time, amount done), ...] over the last minutes, for its speed


def left(what: str, have: float, want: float, each: float | None = None) -> str:
    """A bar and the time left, from how fast it went over the last few minutes: ▰▰▰▰▰▰▱▱▱▱ 61% · about 4 min left."""
    pct = max(0.0, min(0.99, have / want)) if want else 0.0
    bar = "▰" * round(pct * 10) + "▱" * (10 - round(pct * 10))
    s = _seen.setdefault(what, [])
    t = time.time()
    if not s or s[-1][1] != have:
        s.append((t, have))
    while len(s) > 2 and t - s[0][0] > 300:  # the last five minutes
        s.pop(0)
    eta, secs = "", None
    if len(s) >= 2 and s[-1][1] > s[0][1] and s[-1][0] > s[0][0]:
        rate = (s[-1][1] - s[0][1]) / (s[-1][0] - s[0][0])
        secs = max(0.0, want - have) / rate
    elif each:  # no progress seen yet: the time one step has taken so far, or is expected to take
        secs = max(0.0, want - have) * each
    if s and have < want and t - s[-1][0] > 180:  # nothing more for a while: an old speed would promise an end that is not coming
        secs, eta = None, f" · busy, no change for {round((t - s[-1][0]) / 60)} min"
    if secs is not None:
        eta = " · under a minute left" if secs < 60 else f" · about {round(secs / 60)} min left" if secs < 5400 else f" · about {secs / 3600:.1f} h left"
    # No time left: the speed of a download or a rebuild changes too much for a guess to be right (Nik, 31 Dec 2026).
    if have <= 0:  # nothing done yet: a turning circle, not an empty bar at 0%
        return "◐◓◑◒"[int(t) % 4] + " starting"
    return f"{bar} {round(pct * 100)}%"


def now() -> list[str]:
    """One short line for each piece of work running now; [] when none."""
    if time.time() - _kept[0] < 2:
        return _kept[1]
    from . import app, system

    root = app.data()
    lines = []
    building, db = root / "market.building", root / "market.duckdb"
    try:
        compact = root / "market.compact"
        if compact.exists() and building.exists() and compact.stat().st_mtime >= building.stat().st_mtime and time.time() - compact.stat().st_mtime < 600:
            have = compact.stat().st_size
            want = max(db.stat().st_size if db.exists() else have, 1)
            lines.append(f"Rebuilding the database, last step: packing it {left('pack', have, want)} ({_gb(have)} of about {_gb(want)})")
        elif building.exists() and time.time() - building.stat().st_mtime < 600:  # a building copy left from a stop is not work
            # the copy being built is loose and grows past the finished, packed database: measured against the size the last build reached
            # (kept by db.py when a build ends), or against the packed one plus a quarter until a build has been measured
            have = building.stat().st_size
            last = root / "_cache" / "last_build_size"
            want = int(last.read_text()) if last.exists() else int((db.stat().st_size if db.exists() else 0) * 1.25) or 1
            lines.append(f"Rebuilding the database {left('build', have, want)} ({_gb(have)} written of about {_gb(want)}); "
                         "new companies show in search when it ends")
        elif (root / "market.compact").exists() and time.time() - (root / "market.compact").stat().st_mtime < 600:
            lines.append("Rebuilding the database 99%: packing it")
    except OSError:
        pass
    try:
        if app.download_pids():
            lines.append("Downloading everything (the full download; downloads shows each part)")
    except Exception:  # noqa: BLE001 - a look that fails says nothing
        pass
    cache = root / "_cache"
    try:
        if system.held(cache / "extra.lock"):
            import json

            st = json.loads((cache / "extra_state.json").read_text()) if (cache / "extra_state.json").exists() else {}
            from .extra import TASKS
            what = {x[1]: x[2] for x in TASKS}.get(st.get("task") or "") or st.get("now") or "more data"  # the task's own name, not the step it is on
            task = (st.get("tasks") or {}).get(st.get("task") or "", {})
            far = f" {left(what, task['done'], task['total'], task.get('secs'))} ({task['done']} of {task['total']})" if task.get("total") and task["done"] < task["total"] else ""
            lines.append(f"{what if what.split()[0] in ('Loading', 'Waiting', 'Catching') else 'Downloading ' + (what if what[1:2].isupper() else what[:1].lower() + what[1:])}{far}")
        if system.held(cache / "bse.lock"):
            lines.append("Downloading from BSE")
    except Exception:  # noqa: BLE001
        pass
    _kept[:] = [time.time(), lines]
    return lines


def bar_note() -> str:
    """For the key bar: the first piece of work, short, with its percentage: ⟳ Rebuilding the database 89%."""
    import re

    lines = now()
    if not lines:
        return ""
    m = re.match(r"(.*?\d+%(?: · [^(;]*?left)?)", lines[0])
    first = m[1] if m else lines[0].split(" (")[0].split(";")[0]
    return f"⟳ {first}" + (f" +{len(lines) - 1} more" if len(lines) > 1 else "")


def filed_on_disk(text: str) -> list[dict]:
    """Offer documents of a company whose name matches, from the downloaded files: for while they are not in the database yet."""
    import re

    import pandas as pd

    from . import app

    words = [w for w in re.split(r"\W+", text.lower()) if w and w not in ("limited", "ltd", "the")]
    files = sorted((app.data() / "ipo_filings").glob("*.parquet"))
    if not words or not files:
        return []
    try:
        df = pd.concat((pd.read_parquet(f, columns=["filed", "company", "title", "document", "page"]) for f in files), ignore_index=True)
    except Exception:  # noqa: BLE001
        return []
    low = df["company"].str.lower()
    hit = df[[all(w in n for w in words) for n in low]].sort_values("filed", ascending=False)
    return hit.to_dict("records")


def not_found(text: str) -> str:
    """Why a name was not found, when background work may be the reason; '' when there is nothing to add."""
    parts = []
    filed = filed_on_disk(text)
    if filed:
        f = filed[0]
        docs = "; ".join(f"{x['document'].lower()} prospectus {pd_day(x['filed'])}" for x in filed[:3])
        parts.append(f"{f['company']} has applied to list: {docs} (from SEBI). It is downloaded, but not in the database yet.")
    work = now()
    if work:
        parts.append("In the background now:" + "".join(f"\n    · {w}" for w in work))
    return "\n  ".join(parts)


def pd_day(s) -> str:
    from datetime import date

    try:
        return date.fromisoformat(str(s)[:10]).strftime("%d %b %Y")
    except ValueError:
        return str(s)


def live(state, bar) -> None:
    """While delta waits at its prompt, keep the key bar just above it current: the percentage moves as the work goes on, and the note goes when
    the work ends. The window's title says the same. Redrawn only when it changed, and only when the bar is the line right above the prompt."""
    import sys
    import threading

    if not sys.stdout.isatty():
        return

    def run():
        title = None
        while True:
            time.sleep(2)
            try:
                note = bar_note()
                t = f"delta · {note}" if note else "delta"
                if t != title:
                    sys.stdout.write(f"\033]0;{t}\007")  # the window or tab title
                    title = t
                if state.at_prompt and getattr(state, "bar_above", None) is not None:
                    text = bar()
                    if text != state.bar_above:
                        # save the cursor (and colour), go to the line above, write it again, come back: what is being typed stays as it is
                        sys.stdout.write(f"\0337\033[1A\r\033[2K\033[2m{text}\033[0m\0338")
                        state.bar_above = text
                sys.stdout.flush()
            except Exception:  # noqa: BLE001 - a live line must never break the prompt
                pass

    threading.Thread(target=run, daemon=True, name="background note").start()
