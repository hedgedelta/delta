"""Transport (32): ports and ships, flights, trucks and buses, in a tab of its own.

The screens are the DeltaFutures program, a fast one in Rust. The program and its settings are in tools/transport, what it
keeps for later is in data/transport. README.md there names every source and what its licence allows.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import app, system

MODES = ("sea", "air", "road")


def program() -> Path:
    folder = app.PROJECT / "tools" / "transport"
    for name in ("deltafutures.exe", "deltafutures"):
        if (folder / name).is_file():
            return folder / name
    raise app.Stop(f"The transport program is missing: {folder / 'deltafutures.exe'}. Copy it there from the DeltaFutures folder.")


def command(text: str, screen: bool = True) -> list[str]:
    """`air mumbai` is a search for flights; without sea, air or road in front it is one for ports. Plain lines if there is no screen."""
    words = re.sub(r"[^\w .,'&()-]", " ", text).split()  # a ; would start another command in Windows Terminal
    words = [w for w in words if not w.startswith("-")]
    mode = words.pop(0).lower() if words and words[0].lower() in MODES else "sea"
    keep = app.data() / "transport"
    keep.mkdir(parents=True, exist_ok=True)
    start = [str(program()), "--cache", str(keep)]
    from . import auth

    if email := auth.email_of():  # the person's own, so Transport does not ask for one
        start += ["--contact", email]
    if screen:
        return [*start, mode, *words]
    if not words:
        raise app.Stop("Say what to look for, for example: delta transport air mumbai")
    return [*start, "show", "--on", mode, *words]


def tab(text: str = "") -> bool:
    """Open it in a new tab, beside delta. False where this window has to do."""
    if not system.WINDOWS:
        return False
    run, folder = command(text), str(program().parent)
    wt = shutil.which("wt")
    if not wt:
        subprocess.Popen(run, cwd=folder, creationflags=subprocess.CREATE_NEW_CONSOLE)
        return True
    look = os.environ.get("WT_PROFILE_ID", "")  # the colours of this window
    subprocess.Popen([wt, "-w", "0", "new-tab", *(["-p", look] if re.fullmatch(r"\{[\w-]+\}", look) else []), "--title", "Transport", "--suppressApplicationTitle", "-d", folder, *run],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def main(a) -> int:
    """`delta transport ...` typed outside delta: that window is its own already."""
    args = command(" ".join(a.words), sys.stdin.isatty() and sys.stdout.isatty())
    sys.stdout.flush()
    try:
        return subprocess.run(args, cwd=program().parent).returncode
    except OSError as e:
        raise app.Stop(f"The transport program did not start: {e.strerror or e}") from None
