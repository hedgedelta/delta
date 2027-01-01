"""Workspaces: whole-screen views made of panels, one per job (markets, a company, the economy...), in delta's theme.

`ws` lists them; `ws markets`, `ws research TCS`, `ws economics us` open one. Each fills the terminal once and returns to
the prompt; the numbered screens stay as they are, and each panel names the number that shows it in full.

A workspace is only what delta's own data can fill. One whose data delta does not have yet says so, and which numbered
screen comes closest, instead of showing anything made up.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from rich import box
from rich.layout import Layout
from rich.text import Text

from .widgets import CHALK, COPPER, DIM


@dataclass
class Space:
    key: str
    title: str
    about: str
    draw: Callable | None = None   # (text, width, height) -> list of rows for the grid; None: not built yet
    near: str = ""                 # the numbered screens that come closest, for one not built yet
    every: int | None = 30         # seconds between fresh reads; None: read once (a question asked, a file shown)


SPACES: list[Space] = []

# The period the charts show, zoomed with + and − or the mouse wheel: (name, trading days)
PERIODS = [("1M", 22), ("3M", 63), ("6M", 126), ("1Y", 250), ("3Y", 750), ("5Y", 1250), ("10Y", 2500), ("Max", 10 ** 6)]
ZOOM = [3]


def period() -> tuple[str, int]:
    return PERIODS[ZOOM[0]]


def zoom(step: int) -> None:
    ZOOM[0] = max(0, min(len(PERIODS) - 1, ZOOM[0] + step))


def add(key, title, about, near="", every: int | None = 30):
    def wrap(fn):
        SPACES.append(Space(key, title, about, fn, near, every))
        return fn
    return wrap


def planned(key, title, about, near):
    SPACES.append(Space(key, title, about, None, near))


def get(key: str) -> Space | None:
    _load()
    key = key.lower()
    return next((s for s in SPACES if s.key == key or s.title.lower() == key), None) or next((s for s in SPACES if s.key.startswith(key)), None)


def _load() -> None:
    from . import spaces  # noqa: F401  registers them


def tabs(current: str, width: int) -> Text:
    """The top line: the workspaces by name, the open one in copper on dark, as a terminal's function bar.
    When they do not all fit, the bar slides so the open one is always on it, with ‹ and › where more are."""
    _load()
    names = [f" {s.title} " for s in SPACES]
    at = next((i for i, s in enumerate(SPACES) if s.key == current), 0)
    room = width - 7 - 4
    first = 0
    while sum(len(n) + 1 for n in names[first:at + 1]) > room and first < at:
        first += 1
    t = Text(" delta ", f"bold #0c0e12 on {COPPER}")
    t.append(" ‹" if first else "  ", COPPER)
    used = 0
    for i in range(first, len(SPACES)):
        if used + len(names[i]) + 1 > room:
            t.append(" ›", COPPER)
            break
        t.append(" ")
        t.append(names[i], f"bold #0c0e12 on {COPPER}" if SPACES[i].key == current else (CHALK if SPACES[i].draw else DIM))
        used += len(names[i]) + 1
    return t


def status(context: str, asof: str, live: bool = False, busy: bool = False) -> Text:
    from ..ats import indicator

    t = Text()
    t.append(f" {context} ", f"bold {COPPER}")
    t.append("  " + indicator() + "  ", DIM)
    t.append(f"data {asof}" if asof else "", DIM)
    t.append(f"  {datetime.now():%d %b %Y %H:%M:%S}", DIM)
    if live:
        t.append("  ·  ", DIM)
        t.append("updating…" if busy else f"zoom {period()[0]}", COPPER)
        t.append("   + − or wheel: zoom   ← →: workspace   r: refresh   q: back", DIM)
    return t


def frame(space: Space, rows: list, context: str, asof: str, width: int, height: int, live: bool = False, busy: bool = False) -> Layout:
    """The whole screen: tabs, the grid of panels (rows of (ratio, [(ratio, panel), ...])), the status line."""
    root = Layout()
    body = Layout(name="body")
    root.split_column(Layout(tabs(space.key, width), size=1), body, Layout(status(context, asof, live, busy), size=1))
    parts = []
    for ratio, cols in rows:
        row = Layout(ratio=ratio)
        row.split_row(*[Layout(p, ratio=r) for r, p in cols])
        parts.append(row)
    body.split_column(*parts)
    return root


def show(text: str = "") -> None:
    """`ws` and `ws NAME ...`: the list, or one workspace drawn to fill the terminal."""
    from .. import app

    _load()
    words = (text or "").split()
    if not words:
        return listing()
    s = get(words[0])
    if s is None:
        app.out.print(Text(f"No workspace '{words[0]}'. Type ws for the list.", "#d8c39a"))
        return
    if s.draw is None:
        app.out.print(Text.assemble((f"{s.title}", f"bold {COPPER}"), (f"  {s.about}", DIM)))
        app.out.print(Text("  Coming soon: delta does not have the data for it yet, and shows nothing made up. " + (f"Closest now: {s.near}." if s.near else ""), "bold #d9534f"))
        return
    if app.out.is_terminal and sys.stdin.isatty() and not os.environ.get("DELTA_WS_ONCE"):
        return run(s, " ".join(words[1:]))
    w, h = app.out.size.width, max(app.out.size.height - 1, 30)
    rows, context, asof = s.draw(" ".join(words[1:]), w, h)
    app.out.print(frame(s, rows, context, asof, w, h), height=h)


EVERY = 30  # seconds between fresh reads of the data


def _fingerprints(rows) -> dict:
    """What each panel shows, as text, by its title without the zoom: to see which changed since the last read."""
    import io

    from rich.console import Console
    from rich.panel import Panel

    c = Console(file=io.StringIO(), width=120, color_system=None)
    got = {}
    for _, cols in rows:
        for _, p in cols:
            for q in ([p] if isinstance(p, Panel) else getattr(p, "renderables", [])):
                if isinstance(q, Panel) and q.title is not None:
                    c.file = io.StringIO()
                    c.print(q.renderable)
                    got[(str(q.title).split(" · ")[0], 0)] = (c.file.getvalue(), q)
    return got


def run(space: Space, text: str) -> None:
    """A workspace as a live screen: it fits the window as it changes size, reads the data again every EVERY seconds
    (outlining in green the panels whose numbers changed), zooms the charts' period with + and − or the mouse wheel,
    and moves between workspaces with the arrow keys. q or Esc goes back to the prompt."""
    import threading
    import time

    from rich.live import Live

    from .. import app
    from . import keys, widgets

    ready = [s for s in SPACES if s.draw]
    state = {"space": space, "text": text, "result": None, "error": None, "busy": False, "want": True, "size": None, "seen": {}, "read_at": 0.0, "lit_until": 0.0}
    lock = threading.Lock()

    def work():
        while not state.get("end"):
            if not state["want"]:
                time.sleep(0.05)
                continue
            state["want"], state["busy"] = False, True
            s, w, h = state["space"], *state["size"]
            try:
                got = s.draw(state["text"] if s is space else "", w, h)
                prints = _fingerprints(got[0])
                changed = {k[0] for k, (txt, _) in prints.items() if k in state["seen"] and state["seen"][k] != txt}
                state["seen"] = {k: txt for k, (txt, _) in prints.items()}
                if changed:
                    widgets.FRESH.clear()
                    widgets.FRESH.update(changed)
                    for k, (_, q) in prints.items():
                        if k[0] in changed:
                            q.border_style = widgets.UP
                    state["lit_until"] = time.time() + 3
                with lock:
                    state["result"], state["error"] = got, None
            except app.Stop as e:
                with lock:
                    state["result"], state["error"] = None, str(e)
            except Exception as e:  # noqa: BLE001  a broken panel must not take the terminal with it
                with lock:
                    state["result"], state["error"] = None, f"{type(e).__name__}: {e}"
            state["busy"], state["read_at"] = False, time.time()

    def screen():
        w, h = app.out.size.width, app.out.size.height
        with lock:
            r, err = state["result"], state["error"]
        s = state["space"]
        if err:
            return frame(s, [(1, [(1, widgets.panel(s.title, Text(err, "#d8c39a")))])], s.title.lower(), "", w, h, True, state["busy"])
        if not r:
            return frame(s, [(1, [(1, widgets.panel(s.title, Text("reading…", DIM)))])], s.title.lower(), "", w, h, True, True)
        if time.time() > state["lit_until"] and widgets.FRESH:
            widgets.FRESH.clear()
            for _, cols in r[0]:
                for _, p in cols:
                    for q in ([p] if hasattr(p, "border_style") else getattr(p, "renderables", [])):
                        if getattr(q, "border_style", None) == widgets.UP:
                            q.border_style = COPPER if q.box is box.HEAVY else widgets.EDGE
        return frame(s, r[0], r[1], r[2], w, h, True, state["busy"])

    state["size"] = (app.out.size.width, app.out.size.height)
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    with keys.Reader() as rd, Live(screen(), console=app.out, screen=True, auto_refresh=False, redirect_stdout=False) as live:
        last = 0.0
        while True:
            k = rd.get(0.1)
            size = (app.out.size.width, app.out.size.height)
            again = False
            if k in ("q", "Q", "esc", "b"):
                break
            if k in ("+", "=", "wheel-up", "up"):
                zoom(-1); again = True
            elif k in ("-", "_", "wheel-down", "down"):
                zoom(1); again = True
            elif k in ("right", "tab", "left", "shift-tab"):
                i = ready.index(state["space"]) if state["space"] in ready else 0
                state["space"] = ready[(i + (1 if k in ("right", "tab") else -1)) % len(ready)]
                state["seen"], state["result"] = {}, None
                again = True
            elif k in ("r", "R"):
                again = True
            elif k and k.isdigit() and k != "0" and int(k) <= len(ready):
                state["space"], state["seen"], state["result"] = ready[int(k) - 1], {}, None
                again = True
            if size != state["size"]:
                state["size"], again = size, True
            if not state["busy"] and state["space"].every and time.time() - state["read_at"] > state["space"].every:
                again = True
            if again:
                state["want"] = True
            if again or time.time() - last > 1:
                live.update(screen(), refresh=True)
                last = time.time()
        state["end"] = True


def listing() -> None:
    from .. import app
    from ..ats import table

    _load()
    app.out.print()
    app.out.print(Text.assemble(("Workspaces", f"bold {COPPER}"), ("   whole-screen views of panels, from delta's own data. ws NAME opens one.", DIM)))
    table(["Name", "Type", "What it shows", "Ready"], [(s.title, f"ws {s.key}", s.about, "yes" if s.draw else f"coming soon; now: {s.near}") for s in SPACES])
