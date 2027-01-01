"""Keys and the mouse wheel, read without waiting for Enter, on Windows and on Mac and Linux.

The terminal is asked to report the mouse (xterm's SGR mode, which Windows Terminal, macOS Terminal and iTerm all speak),
so a turn of the wheel arrives as a short escape sequence; arrow keys too. get() turns them into names:
'up', 'down', 'left', 'right', 'tab', 'shift-tab', 'esc', 'wheel-up', 'wheel-down', or the character typed.
With `motion` (the candle chart) the mouse is reported as it moves too: 'move:X:Y' and a left click 'click:X:Y', X and Y counted
from 1 at the top left. On Windows the console is read record by record, so the old console window gives the mouse as well.
"""
from __future__ import annotations

import os
import re
import sys
import time

MOUSE_ON, MOUSE_OFF = "\x1b[?1000h\x1b[?1006h", "\x1b[?1000l\x1b[?1006l"
MOTION_ON, MOTION_OFF = "\x1b[?1003h", "\x1b[?1003l"  # every move of the mouse, not only clicks
WIN = os.name == "nt"
SEQ = {"[A": "up", "[B": "down", "[C": "right", "[D": "left", "[Z": "shift-tab", "OA": "up", "OB": "down", "OC": "right", "OD": "left"}
LEGACY = {"H": "up", "P": "down", "M": "right", "K": "left"}  # Windows' own codes after \xe0


def parse(buf: str, motion: bool = False) -> tuple[list[str], str]:
    """Names of the keys in buf, and what is left over (a sequence not yet complete)."""
    out = []
    i = 0
    while i < len(buf):
        c = buf[i]
        if c in ("\xe0", "\x00"):
            if i + 1 >= len(buf):
                break
            out.append(LEGACY.get(buf[i + 1], ""))
            i += 2
        elif c == "\x1b":
            rest = buf[i + 1:]
            if not rest:
                out.append("esc")
                i += 1
                continue
            if m := re.match(r"\[<(\d+);(\d+);(\d+)([Mm])", rest):
                b = int(m[1])
                if b & 64:
                    out.append("wheel-down" if b & 1 else "wheel-up")
                elif motion and b & 32:
                    out.append(f"move:{m[2]}:{m[3]}")
                elif motion and m[4] == "M" and b & 3 == 0:
                    out.append(f"click:{m[2]}:{m[3]}")
                i += 1 + m.end()
            elif rest[:2] in SEQ:
                out.append(SEQ[rest[:2]])
                i += 3
            elif rest.startswith("[<") or rest in ("[", "O"):
                break  # the rest of it has not come yet
            else:
                out.append("esc")
                i += 1
        elif c == "\t":
            out.append("tab")
            i += 1
        elif c == "\x03":
            raise KeyboardInterrupt
        else:
            out.append(c)
            i += 1
    return [k for k in out if k], buf[i:]


class Reader:
    def __init__(self, motion: bool = False):
        self.buf, self.old, self.mode, self.queue, self.motion, self.native = "", None, None, [], motion, False

    def __enter__(self):
        if WIN:
            self._win_vt(True)
        else:
            import termios
            import tty

            self.fd = sys.stdin.fileno()
            self.old = termios.tcgetattr(self.fd)
            tty.setcbreak(self.fd)
        sys.stdout.write(MOUSE_ON + (MOTION_ON if self.motion else ""))
        sys.stdout.flush()
        return self

    def __exit__(self, *a):
        sys.stdout.write((MOTION_OFF if self.motion else "") + MOUSE_OFF)
        sys.stdout.flush()
        if WIN:
            self._win_vt(False)
        elif self.old is not None:
            import termios

            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)

    def _win_vt(self, on: bool) -> None:
        """Windows: let the console pass the mouse and arrow keys as escape sequences, and keep quick-edit from eating clicks."""
        try:
            import ctypes

            k = ctypes.windll.kernel32
            h = k.GetStdHandle(-10)
            if on:
                m = ctypes.c_uint32()
                k.GetConsoleMode(h, ctypes.byref(m))
                self.mode = m.value
                k.SetConsoleMode(h, (m.value | 0x0200 | 0x0080 | 0x0010) & ~0x0040)  # virtual terminal input, the mouse, extended flags; no quick edit
                self.native = True
            elif self.mode is not None:
                k.SetConsoleMode(h, self.mode)
        except Exception:  # noqa: BLE001  without it, keys still work the old way
            pass

    def _read(self) -> str:
        if WIN and self.native:
            try:
                return _console_read()
            except Exception:  # noqa: BLE001  read the old way
                self.native = False
        if WIN:
            import msvcrt

            got = ""
            while msvcrt.kbhit():
                got += msvcrt.getwch()
            return got
        import select

        got = ""
        while select.select([sys.stdin], [], [], 0)[0]:
            got += os.read(self.fd, 64).decode(errors="ignore")
        return got

    def get(self, wait: float = 0.1) -> str | None:
        """The next key, or None after `wait` seconds of nothing."""
        end = time.time() + wait
        while not self.queue:
            self.buf += self._read()
            keys, self.buf = parse(self.buf, self.motion)
            self.queue += keys
            if self.queue or time.time() >= end:
                break
            time.sleep(0.02)
        return self.queue.pop(0) if self.queue else None


ARROWS = {0x26: "\x1b[A", 0x28: "\x1b[B", 0x27: "\x1b[C", 0x25: "\x1b[D"}
_last_button = [0]


def _console_read() -> str:
    """Windows: every waiting console record as text. Keys as their characters, arrows and the mouse as the escape sequences
    a terminal would send, so parse() reads both alike. Windows Terminal sends the mouse as text already; the old console
    window sends it as records of its own, which are turned into the same sequences here."""
    import ctypes
    from ctypes import wintypes

    class KEY(ctypes.Structure):
        _fields_ = [("down", wintypes.BOOL), ("repeat", wintypes.WORD), ("vk", wintypes.WORD), ("scan", wintypes.WORD), ("ch", wintypes.WCHAR), ("state", wintypes.DWORD)]

    class MOUSE(ctypes.Structure):
        _fields_ = [("x", wintypes.SHORT), ("y", wintypes.SHORT), ("buttons", wintypes.DWORD), ("state", wintypes.DWORD), ("flags", wintypes.DWORD)]

    class EVENT(ctypes.Union):
        _fields_ = [("key", KEY), ("mouse", MOUSE)]

    class RECORD(ctypes.Structure):
        _fields_ = [("kind", wintypes.WORD), ("event", EVENT)]

    class SMALL_RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.SHORT), ("top", wintypes.SHORT), ("right", wintypes.SHORT), ("bottom", wintypes.SHORT)]

    class INFO(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("cursor", wintypes.DWORD), ("attr", wintypes.WORD), ("window", SMALL_RECT), ("most", wintypes.DWORD)]

    k = ctypes.windll.kernel32
    h = k.GetStdHandle(-10)
    n = wintypes.DWORD()
    if not k.GetNumberOfConsoleInputEvents(h, ctypes.byref(n)) or not n.value:
        return ""
    recs = (RECORD * n.value)()
    got = wintypes.DWORD()
    if not k.ReadConsoleInputW(h, recs, n.value, ctypes.byref(got)):
        raise OSError("ReadConsoleInputW")
    top = 0
    info = INFO()
    if k.GetConsoleScreenBufferInfo(k.GetStdHandle(-11), ctypes.byref(info)):
        top = info.window.top
    out = []
    for r in recs[:got.value]:
        if r.kind == 1 and r.event.key.down:  # a key
            e = r.event.key
            if e.ch and e.ch != "\x00":
                out.append(e.ch * max(e.repeat, 1))
            elif e.vk in ARROWS:
                out.append(ARROWS[e.vk] * max(e.repeat, 1))
        elif r.kind == 2:  # the mouse, in the old console window
            e = r.event.mouse
            x, y = e.x + 1, e.y - top + 1
            if e.flags & 4:  # the wheel: the high word says which way
                delta = ctypes.c_short(e.buttons >> 16).value
                out.append(f"\x1b[<{64 if delta > 0 else 65};{x};{y}M")
            elif e.flags & 1:
                out.append(f"\x1b[<35;{x};{y}M")
            elif e.flags == 0 and e.buttons & 1 and not _last_button[0] & 1:
                out.append(f"\x1b[<0;{x};{y}M")
            if not e.flags & 4:
                _last_button[0] = e.buttons
    return "".join(out)
