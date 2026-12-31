"""How numbers and times are written everywhere: 86,00,000 and 19 Dec 2026 15:07 IST."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")


# The colours of hedgedelta.io: dark graphite, off-white text, copper the only accent.
GRAPHITE, CHALK, COPPER = "#0c0e12", "#f0e2c0", "#e0b46a"  # see-through dark glass: the window stays transparent, light gold-white text, bronze-gold accent
ACCENT_CODE = "\033[1;38;2;224;180;106m"


def window_colours(on: bool) -> None:
    """Paint the window a dark tint (the terminal keeps it see-through) with light gold text while delta runs, and give the terminal its own colours back after."""
    import os
    import sys

    if not sys.stdout.isatty() or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return
    sys.stdout.write(f"\033]11;{GRAPHITE}\a\033]10;{CHALK}\a\033]12;{COPPER}\a" if on else "\033]111\a\033]110\a\033]112\a")
    sys.stdout.flush()


def num(n, places: int = 0) -> str:
    """Grouped the Indian way: 1,64,39,984."""
    whole, dot, rest = f"{abs(n):.{places}f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    while head:
        tail, head = head[-2:] + "," + tail, head[:-2]
    return ("-" if n < 0 and (whole.strip("0") or rest.strip("0")) else "") + tail + dot + rest


def ask(prompt: str) -> str:
    """input() with the prompt, and what is typed, in the colour of the app. The line editor of a Mac loses colour codes inside a prompt, so they go around it."""
    import os
    import sys

    if not (sys.stdin.isatty() and sys.stdout.isatty()) or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return input(prompt)
    sys.stdout.write(ACCENT_CODE)
    sys.stdout.flush()
    try:
        return input(prompt)
    finally:
        sys.stdout.write("\033[0m")
        sys.stdout.flush()


def stamp(at: datetime | str | float | None = None) -> str:
    """A moment (now, if none is given) in Indian time."""
    if isinstance(at, str):
        at = datetime.fromisoformat(at)
    elif isinstance(at, (int, float)):
        at = datetime.fromtimestamp(at)
    return f"{(at or datetime.now()).astimezone(IST):%d %b %Y %H:%M} IST"
