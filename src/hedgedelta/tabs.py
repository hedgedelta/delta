"""delta in several tabs: opening one, and one login for all of them.

The login is asked for once. The other windows of the same person on this computer use it while at least one window that is logged in
stays open; it ends when the last one is closed, or with `logout`. Each window keeps a small file locked, and the system lets go of
the lock when the window closes, however that happens. The files are in the home folder, not in data/: they are nobody else's."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from . import app, auth, system

_window = None  # the locked file of this window
_token: str | None = None  # which login this window belongs to


def folder() -> Path:
    p = Path.home() / ".delta" / hashlib.sha256(str(app.data()).lower().encode()).hexdigest()[:12]
    p.mkdir(parents=True, exist_ok=True, mode=0o700)
    return p


def there() -> bool:
    """Only for a person at a window: commands from a file or a pipe log in by themselves."""
    if sys.stdin is None or not sys.stdin.isatty():
        return False
    if system.WINDOWS:  # there the empty device NUL counts as a terminal too
        import ctypes
        import msvcrt

        return bool(ctypes.windll.kernel32.GetConsoleMode(ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdin.fileno())), ctypes.byref(ctypes.c_ulong())))
    return True


@contextmanager
def _guard():
    with (folder() / "guard").open("w") as f:
        system.lock(f, wait=True)
        yield


def _read() -> dict | None:
    try:
        return json.loads((folder() / "login.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _others() -> bool:
    """Is another window open that is logged in? Files of closed windows are removed."""
    found = False
    for p in folder().glob("window-*"):
        if _window and p.name == Path(_window.name).name:
            continue
        if system.held(p):
            found = True
        else:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
    return found


def _mark(name: str) -> tuple[str, str] | None:
    """(role, a mark that changes with the password)"""
    with auth.table() as con:
        row = con.execute("SELECT role, user_pass FROM users WHERE user_id = ?", [name]).fetchone()
    return (row[0], hashlib.sha256(row[1].encode()).hexdigest()) if row else None


def _hold(token: str) -> None:
    global _window, _token
    _token = token
    if not _window:
        _window = (folder() / f"window-{os.getpid()}-{secrets.token_hex(4)}").open("w")
        system.lock(_window)


def keep() -> None:
    """After a login with the password, or a new password: let the other windows of this person use it."""
    if not there() or not auth.user:
        return
    with _guard():
        now = _read()
        same = now and now["user"] == auth.user and (_token == now["token"] or not _token and _others())
        token = now["token"] if same else secrets.token_hex(16)
        p = folder() / "login.json"
        p.write_text(json.dumps({"token": token, "user": auth.user, "mark": _mark(auth.user)[1]}), encoding="utf-8")
        if not system.WINDOWS:
            p.chmod(0o600)
        _hold(token)


def join() -> bool:
    """Use the login of another open window. False if there is none, or the password has changed since."""
    if not there():
        return False
    with _guard():
        now = _read()
        if not now:
            return False
        if not _others():
            (folder() / "login.json").unlink(missing_ok=True)
            return False
        who = _mark(now["user"])
        if not who or who[1] != now["mark"]:
            return False
        auth.user, auth.role = now["user"], who[0]
        _hold(now["token"])
    auth.look_up_tier()
    return True


def ended() -> bool:
    """Did another window log out?"""
    if not _token or not _window:
        return False
    now = _read()
    return now is None or now["token"] != _token


def leave(everywhere: bool = False) -> None:
    """This window closes or logs out; `everywhere`: the others have to log in again too."""
    global _window, _token
    if not _window:
        return
    with _guard():
        now = _read()
        if now and now["token"] == _token and (everywhere or not _others()):
            (folder() / "login.json").unlink(missing_ok=True)
        _window.close()
        Path(_window.name).unlink(missing_ok=True)
        _window = _token = None


# --------------------------------------------------------------------------- a new tab
def new(line: str, company: tuple[str, str] | None, papers: str | bool, title: str | None = None) -> None:
    """Open a tab of its own with delta in it: at this company, and with this line typed. `title`: the tab's name."""
    key = secrets.token_hex(8)
    (folder() / f"tab-{key}").write_text(json.dumps({"line": line, "company": company, "papers": papers}), encoding="utf-8")  # so nothing that was typed becomes part of a command line
    title = re.sub(r"[^\w .:-]", "", (title or f"delta {(company or ['', ''])[0]} {line}").replace("&", "AND" if title and title.isupper() else "and"))[:40].strip()
    root = app.PROJECT
    if system.WINDOWS:
        run = ["cmd.exe", "/c", str(root / "delta.bat"), "--tab", key]
        wt = shutil.which("wt")
        if wt:  # in the window used last, which is this one, with its look
            look = os.environ.get("WT_PROFILE_ID", "")
            subprocess.Popen([wt, "-w", "0", "new-tab", *(["-p", look] if re.fullmatch(r"\{[\w-]+\}", look) else []), "--title", title, "--suppressApplicationTitle", "-d", str(root), *run],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen(run, cwd=root, creationflags=subprocess.CREATE_NEW_CONSOLE)
    elif sys.platform == "darwin":
        import shlex

        script = f"cd {shlex.quote(str(root))} && PYTHONPATH={shlex.quote(str(system.HERE))} {shlex.quote(sys.executable)} -P -m hedgedelta.app --tab {key}"
        subprocess.run(["osascript", "-e", "on run argv", "-e", 'tell application "Terminal" to do script (item 1 of argv)', "-e", "end run", script], capture_output=True)
    else:
        raise app.Stop("Open another terminal window and type delta there. The login is shared.")


def at(company: tuple[str, str] | None, papers: str | bool) -> None:
    """Remember where this window is: the terminal itself opens the tab with Ctrl+N, and knows nothing of what delta shows."""
    if _window:
        try:
            (folder() / "place").write_text(json.dumps({"line": "", "company": company, "papers": papers}), encoding="utf-8")
        except OSError:
            pass


def wanted(key: str) -> dict:
    """What the new tab should show. `here`: the company in the window that was used last."""
    if key == "here":
        try:
            got = json.loads((folder() / "place").read_text(encoding="utf-8"))
            return got if got["company"] and _others() else {}
        except (OSError, ValueError, KeyError):
            return {}
    if not re.fullmatch(r"[0-9a-f]{16}", key):
        return {}
    p = folder() / f"tab-{key}"
    try:
        got = json.loads(p.read_text(encoding="utf-8"))
        p.unlink()
        return got
    except (OSError, ValueError):
        return {}
