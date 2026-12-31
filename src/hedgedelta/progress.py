"""What is being downloaded right now, with === bars and percentages: `delta downloads`, number 24."""
from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta

from rich.console import Group
from rich.text import Text

from . import app, system
from .clients import business_days

WIDE, EVERY = 30, 2  # the width of a bar, and the seconds between two looks
UNIT = {"prices": "days", "actions": "periods", "deals": "periods"}  # the others go by company


def bar(done: int, total: int, style: str = app.LIME) -> Text:
    """[============>                 ]  43.2%"""
    share = min(done / total, 1) if total else 0
    full = int(share * WIDE)
    inside = "=" * full + (">" if 0 < share < 1 else "")[: WIDE - full]
    shown = min(int(share * 1000) / 10, 99.9 if done < total else 100.0)  # never 100% before the end
    return Text.assemble("[", (f"{inside:<{WIDE}}", style), "]", (f" {shown:5.1f}%", "bold"))


def line(name: str, done: int, total: int, unit: str = "", style: str = app.LIME) -> Text:
    return Text.assemble(f"{name[:34]:<35}", bar(done, total, style), (f"   {app.num(done)} of {app.num(total)} {unit}".rstrip(), "dim"))


def prices(text: str) -> tuple[list[tuple[str, int, int]], str, float | None]:
    """The days saved of each exchange, counted in the folder: right after a restart too, and without a bar in the log."""
    m = app._last(r"##### (\S+) \S+ START prices --from (\S+)", text)
    if not m:
        return [], "", None
    end, start = (date.fromisoformat(x) for x in m.groups())
    want, rows, newest = {f"{d:%Y%m%d}" for d in business_days(start, end)}, [], []
    for x in ("NSE", "BSE"):
        have, folder = set(), app.data() / "prices" / x.lower()
        for year in folder.iterdir() if folder.exists() else ():
            if year.is_dir():
                with os.scandir(year) as files:
                    for f in files:
                        if f.name.endswith(".parquet"):
                            have.add(f.name[:8])
                            newest.append((f.stat().st_mtime, x, f.name[:8]))
        shut = app.data() / "_cache" / f"no_bhavcopy_{x}.txt"  # holidays need no file
        rows.append((x, len(want & (have | set(shut.read_text().split() if shut.exists() else ()))), len(want)))
    newest = sorted(newest)[-100:]
    if not newest:
        return rows, "", None
    at, x, day = newest[-1]
    took = at - newest[0][0]
    left = sum(total - done for _, done, total in rows) * took / (len(newest) - 1) if took > 0 else None
    return rows, f"Last saved: {x} prices of {datetime.strptime(day, '%Y%m%d'):%d %b %Y}, at {datetime.fromtimestamp(at):%H:%M:%S}", left


def full(now: datetime) -> list[Text]:
    """The full download: the step under way, and every step."""
    head, text = Text("Full download", "bold"), app.read_log()
    if not text:
        return [head, Text("Not started. Number 18 starts it.", "dim")]
    s, on = app.parse_log(text), bool(app.download_pids())
    if s["finished"] and not on:
        bad = [app.STEP_NAMES[k] for k, v in s["steps"].items() if v == "failed"]
        return [head, Text("Finished." + (f" These steps ended with an error: {', '.join(bad)}." if bad else ""), "red" if bad else "green")]
    style, step, parts = app.LIME if on else "red", s["current"], [head]
    from . import patience

    if on and (w := patience.waiting(app.data() / "_cache", "NSE")):
        parts.append(Text("  " + patience.says(w, "NSE"), "#d8c39a"))
    if step:
        parts.append(Text(f"{'Downloading now' if on else 'Stopped in'}: {app.STEP_NAMES[step].lower()} (step {app.STEPS.index(step) + 1} of {len(app.STEPS)})", f"bold {style}"))
        rows, said, left = prices(text) if step == "prices" else ([], "", None)
        if not rows and (b := s["bar"]):
            rows, left = [(b["name"], b["done"], b["total"])], b["left"]
        parts += [line(f"  {name}", done, total, UNIT.get(step, "companies"), style) for name, done, total in rows]
        if not rows:
            parts.append(Text("  This step has not said yet how far it is." if on else "  Not known how far it was.", "dim"))
        if said:
            parts.append(Text("  " + said, "dim"))
        if on and left:
            parts.append(Text(f"  About {app.duration(left)} left for this step at the present speed ({now + timedelta(seconds=left):%a %H:%M})", "dim"))
    elif on:
        parts.append(Text("Going on to the next step ...", style))
    if not on:
        parts.append(Text("Not running. Number 18 continues it where it stopped.", "red"))
    parts.append(Text())
    marks = {"done": ("done", "green"), "running": ("now" if on else "stopped", style), "failed": ("ended with an error", "red"), "waiting": ("waiting", "dim")}
    for i, k in enumerate(app.STEPS, 1):
        word, how = marks[s["steps"][k]]
        parts.append(Text.assemble((f"  {i}. {app.STEP_NAMES[k]:<28}", "" if word != "waiting" else "dim"), (word, how)))
    return parts


def packs() -> list[Text]:
    """The extra packs, only while they are being fetched."""
    import json

    from . import extra
    from .storage import Store

    p = app.data() / "_cache" / "extra_state.json"
    try:
        s = json.loads(p.read_text()) if p.exists() else {}
    except ValueError:  # being written at this moment
        return []
    if not s or s.get("finished") or not extra.busy(Store(app.data())):
        return []
    parts = [Text(), Text("Extra packs", "bold")]
    if s.get("paused"):
        parts.append(Text(f"Paused: {s['paused']}", "#d8c39a"))
    for _, name, label, *_ in extra.TASKS:
        x = s.get("tasks", {}).get(name)
        if x and label == s.get("now"):
            parts.append(line(f"  {label}", x["done"], x["total"]))
    return parts


def bse() -> list[Text]:
    """What is fetched from BSE next to the full download."""
    from . import bse_now
    from .storage import Store

    if not (app.data() / "_cache" / "bse_state.json").exists():
        return []
    store = Store(app.data())
    s, on = bse_now.state(store), bse_now.busy(store)
    if not s or s.get("finished") and not on:
        return []
    parts, names = [Text(), Text("BSE data", "bold")], bse_now.plan()
    if s.get("paused"):
        parts.append(Text(f"  Paused: {s['paused']}", "#d8c39a"))
    from . import patience

    if on and (w := patience.waiting(app.data() / "_cache", "BSE")):
        parts.append(Text("  " + patience.says(w, "BSE"), "#d8c39a"))
    if not on:
        parts.append(Text("  Not running. download bse  continues it where it stopped.", "red"))
    for name, label in names:
        x = s.get("tasks", {}).get(name)
        if x and x["done"] >= x["total"]:
            parts.append(Text.assemble(f"  {label:<36}", ("done", "green")))
        elif x:
            parts.append(line(f"  {label}", x["done"], x["total"], style=app.LIME if on else "red"))
        else:
            parts.append(Text.assemble((f"  {label:<36}", "dim"), ("waiting", "dim")))
    return parts


def screen(live: bool = False) -> Group:
    now = datetime.now()
    top = [Text(f"{now:%H:%M:%S}   Updates by itself. q and Enter, or Ctrl+C, goes back; the download carries on.", "dim"), Text()] if live else []
    update = [Text(), Text("An update is running too.", app.LIME)] if system.held(app.data() / "_cache" / "update.lock") else []
    return Group(*top, *full(now), *bse(), *packs(), *update)


def show(a) -> None:
    import sys

    if not app.out.is_terminal or not sys.stdin.isatty() or a.once or not (app.download_pids() or packs() or bse()):
        app.out.print(screen())
        return
    from rich.live import Live

    from . import feeds

    try:
        with Live(screen(True), console=app.out, auto_refresh=False, vertical_overflow="crop") as shown:
            while not feeds.stopped(EVERY):
                shown.update(screen(True), refresh=True)
    except KeyboardInterrupt:
        app.out.print()
