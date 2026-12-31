"""What is shown while somebody waits: "Loading 2 of 5: filings (year 3 of 26)", never the name of a source.

Whatever fetches or counts says here how far it is. If nobody is waiting, as in the downloads in the background, nothing happens."""
from __future__ import annotations

import threading

_show = None  # the function that changes the words on the screen
_step = _part = ""
_mine = threading.local()  # the step of this thread: two exchanges can be asked at the same time


def text() -> str:
    if _step:
        return f"Loading {_step}" + (f"  ({_part})" if _part else "")
    return f"Loading {_part}" if _part else "Loading…"


def begin(show) -> bool:
    """False if something is shown already: what is inside that only adds to it."""
    global _show, _step, _part
    if _show:
        return False
    _show, _step, _part = show, "", ""
    return True


def end() -> None:
    global _show, _step, _part
    _show, _step, _part = None, "", ""


def step(i: int, n: int, what: str) -> None:
    """The i-th of n things is being fetched now."""
    global _step, _part
    if _show:
        _step, _part = f"{i:,} of {n:,}: {what}", ""
        _mine.step = _show, _step
        _show(text())


def part(i: int, n: int, what: str) -> None:
    """Inside the present step: the i-th of n pages, years or files."""
    global _step, _part
    if _show and n > 1:
        if getattr(_mine, "step", (None,))[0] == _show:
            _step = _mine.step[1]
        _part = f"{what} {i:,} of {n:,}"
        _show(text())
