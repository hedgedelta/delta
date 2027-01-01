"""What differs between macOS, Linux and Windows: file locks, background work, opening files, the schedule."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

WINDOWS = os.name == "nt"
HERE = Path(__file__).resolve().parents[1]


def project_folder() -> Path:
    """Where delta keeps its data, logs and saved files. HEDGEDELTA_HOME when set; else the folder of a copy unpacked from the source
    (the one with run_full.sh); else, installed with pip, HedgeDelta in the home folder. `delta paths` shows it."""
    if os.environ.get("HEDGEDELTA_HOME"):
        return Path(os.environ["HEDGEDELTA_HOME"]).expanduser().resolve()
    found = next((p for p in HERE.parents if (p / "run_full.sh").exists()), None)
    if found is None and (HERE.parent / "run_full.sh").exists():
        found = HERE.parent
    return found or Path.home() / "HedgeDelta"

if WINDOWS:
    import msvcrt

    os.system("")  # lets the Command Prompt understand colours
else:
    import fcntl


class Later:
    """A large library that is loaded when something in it is first used, so that delta opens at once."""

    def __init__(self, name: str):
        self.__dict__["_name"] = name

    def __getattr__(self, what: str):
        import importlib

        x = getattr(importlib.import_module(self._name), what)
        self.__dict__[what] = x
        return x

    def __setattr__(self, what: str, x) -> None:
        import importlib

        setattr(importlib.import_module(self._name), what, x)
        self.__dict__[what] = x


# --------------------------------------------------------------------------- locks
def lock(f, wait: bool = False) -> bool:
    """Lock an open file until it is closed. False if another program has it (with `wait`, stay until it is free)."""
    while True:
        try:
            if WINDOWS:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if not wait:
                return False
            time.sleep(0.5)


def held(path: Path) -> bool:
    """True if some program has this file locked right now."""
    if not path.exists():
        return False
    with path.open("a") as f:
        return not lock(f)


def in_use(e: Exception) -> bool:
    """True if a database could not be opened only because another program has it open."""
    text = str(e).lower()
    return "lock" in text or "being used by another process" in text


def replace(new: Path, old: Path, wait: float = 20) -> None:
    """Put `new` in the place of `old`. Windows refuses while anyone is reading the old one, so try for a while."""
    deadline = time.time() + wait
    while True:
        try:
            new.replace(old)
            return
        except PermissionError:
            if not WINDOWS or time.time() > deadline:
                raise
            time.sleep(0.5)


# --------------------------------------------------------------------------- background work
def awake(cmd: list[str]) -> list[str]:
    """The command, run so that the Mac does not fall asleep meanwhile. (On Windows see stay_awake.)"""
    return ["/usr/bin/caffeinate", "-i", *cmd] if Path("/usr/bin/caffeinate").exists() else cmd


def stay_awake() -> None:
    """Keep a Windows PC from sleeping until this program ends."""
    if WINDOWS:
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


def python(*args: str) -> list[str]:
    return [sys.executable, "-X", "utf8", "-P", *args]


def environment() -> dict:
    return {**os.environ, "PYTHONPATH": str(HERE), "PYTHONUTF8": "1"}


def background(cmd: list[str], cwd: Path, log: Path | None = None) -> subprocess.Popen:
    """Start something that goes on after this window is closed."""
    own = {"creationflags": 0x00000200 | 0x08000000} if WINDOWS else {"start_new_session": True}  # own group, a hidden console that its steps share
    with open(os.devnull, "r+") as null, (log.open("a") if log else open(os.devnull, "a")) as out:
        return subprocess.Popen(awake(cmd), cwd=cwd, env=environment(), stdin=null, stdout=out, stderr=out, **own)


def helper(cmd: list[str], cwd: Path) -> subprocess.Popen:
    """Something small beside this window, that nobody waits for and that need not keep the computer awake."""
    own = {"creationflags": 0x00000200 | 0x08000000} if WINDOWS else {"start_new_session": True}
    return subprocess.Popen(cmd, cwd=cwd, env=environment(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **own)


def behind() -> None:
    """Let the programs in use go first: for long work that nobody waits for."""
    try:
        if WINDOWS:
            import ctypes

            k = ctypes.WinDLL("kernel32")
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), 0x4000)
        else:
            os.nice(10)
    except OSError:
        pass  # only a courtesy


def stop(pid: int) -> None:
    """End a program, on Windows with everything it started."""
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        return
    import signal

    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass


def open_file(p: Path) -> None:
    """Open a file in the program that belongs to it, such as Excel."""
    if WINDOWS:
        os.startfile(p)  # type: ignore[attr-defined]
    else:
        subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(p)], capture_output=True)


def power() -> tuple[int | None, bool] | None:
    """(battery in percent, running on it?)"""
    if WINDOWS:
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("line", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte), ("saver", ctypes.c_ubyte), ("left", ctypes.c_ulong), ("full", ctypes.c_ulong)]

        s = Status()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
            return None
        return (s.percent if s.percent <= 100 else None), s.line == 0
    if not shutil.which("pmset"):
        return None
    import re

    text = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout
    pct = re.search(r"(\d+)%", text)
    return (int(pct[1]) if pct else None), "'Battery Power'" in text


# --------------------------------------------------------------------------- the schedule on Windows (Task Scheduler)
TASKS = {  # the same three jobs as schedule.sh sets up on a Mac: arguments, first start, repeated every ... minutes
    "com.imc.update.evening": (["update", "--evening"], "16:15", 60),  # after the market: the day's prices and deals, again each hour till late
    "com.imc.update": (["update"], "19:30", None),
    "com.imc.update.intraday": (["update", "--only", "deals", "--days", "1"], "09:02", 5),  # between two looks for filings: one update at a time
    "com.imc.update.filings": (["update", "--quick"], "09:00", 5),
    "com.imc.listings": (["listings"], "08:00", 30),  # a company new on the exchange: everything of it at once
}


def task_xml(label: str, data: Path) -> str:
    """The description of one job for Windows: weekdays, started later if the PC was off, never two at once."""
    from xml.sax.saxutils import escape

    args, at, every = TASKS[label]
    exe = Path(sys.executable).with_name("pythonw.exe")  # without a window
    line = subprocess.list2cmdline(["-X", "utf8", "-m", "hedgedelta.job", *args, "--out", str(data)])
    again = f"<Repetition><Interval>PT{every}M</Interval><Duration>PT{7 if at >= '16' else 11}H</Duration></Repetition>" if every else ""  # the evening one till 23:15
    days = "".join(f"<{d} />" for d in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday"))
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers><CalendarTrigger>{again}<StartBoundary>2026-01-01T{at}:00</StartBoundary><Enabled>true</Enabled>
    <ScheduleByWeek><DaysOfWeek>{days}</DaysOfWeek><WeeksInterval>1</WeeksInterval></ScheduleByWeek></CalendarTrigger></Triggers>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries><StartWhenAvailable>true</StartWhenAvailable><ExecutionTimeLimit>PT0S</ExecutionTimeLimit></Settings>
  <Actions><Exec><Command>{escape(str(exe))}</Command><Arguments>{escape(line)}</Arguments><WorkingDirectory>{escape(str(HERE))}</WorkingDirectory></Exec></Actions>
</Task>
"""


RESUME = "com.imc.download.resume"


def resume_task(on: bool) -> str:
    """A job that runs when you sign in to Windows and takes up the full download if the PC went off in the middle of it.
    Made when the download starts and kept: with nothing to take up it does nothing. Returns what went wrong."""
    import tempfile
    from xml.sax.saxutils import escape

    if not on:
        r = subprocess.run(["schtasks", "/Delete", "/TN", RESUME, "/F"], capture_output=True, text=True)
        return ""
    exe = Path(sys.executable).with_name("pythonw.exe")
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers><LogonTrigger><Enabled>true</Enabled><UserId>{escape(os.environ.get("USERDOMAIN", "") + "\\" + os.environ.get("USERNAME", ""))}</UserId><Delay>PT1M</Delay></LogonTrigger></Triggers>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries><ExecutionTimeLimit>PT5M</ExecutionTimeLimit></Settings>
  <Actions><Exec><Command>{escape(str(exe))}</Command><Arguments>-X utf8 -m hedgedelta.resume</Arguments><WorkingDirectory>{escape(str(HERE))}</WorkingDirectory></Exec></Actions>
</Task>
"""
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "task.xml"
        p.write_text(xml, encoding="utf-16")
        r = subprocess.run(["schtasks", "/Create", "/TN", RESUME, "/XML", str(p), "/F"], capture_output=True, text=True)
    return (r.stderr.strip() or r.stdout.strip()) if r.returncode else ""


def schedule(on: bool, data: Path) -> str:
    """Switch the jobs on or off in the Windows Task Scheduler. Returns what went wrong."""
    import tempfile

    bad = []
    for label in TASKS:
        if on:
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "task.xml"
                p.write_text(task_xml(label, data), encoding="utf-16")
                r = subprocess.run(["schtasks", "/Create", "/TN", label, "/XML", str(p), "/F"], capture_output=True, text=True)
        else:
            r = subprocess.run(["schtasks", "/Delete", "/TN", label, "/F"], capture_output=True, text=True)
        if r.returncode and on:
            bad.append(r.stderr.strip() or r.stdout.strip())
    return "\n".join(bad)


def task(label: str) -> dict:
    """State of one job in the Windows Task Scheduler."""
    if subprocess.run(["schtasks", "/Query", "/TN", label], capture_output=True).returncode:
        return {"on": False}  # known at once; PowerShell takes seconds to start
    ask = (f"$t = Get-ScheduledTask -TaskName '{label}' -ErrorAction Stop; $i = $t | Get-ScheduledTaskInfo; "
           "@{state = [string]$t.State; code = $i.LastTaskResult; next = if ($i.NextRunTime) { $i.NextRunTime.ToString('s') } } | ConvertTo-Json")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, text=True)
    if r.returncode or not r.stdout.strip():
        return {"on": False}
    t = json.loads(r.stdout)
    never = t["code"] == 267011  # "the task has not yet run"
    return {"on": t["state"] != "Disabled", "running": t["state"] == "Running", "runs": 0 if never else 1, "code": None if never or t["code"] == 267009 else t["code"],
            "next": datetime.fromisoformat(t["next"]) if t.get("next") else None}


def rest_at_prompt(readline) -> None:
    """The line editor for Windows asks again and again whether a key was pressed, which keeps half a processor core busy.
    Let Windows wake it when there is one; ten looks a second in between are for Ctrl+C."""
    con = getattr(getattr(readline, "rl", None), "console", None)
    if not WINDOWS or not hasattr(con, "hin") or getattr(con, "rests", False):
        return
    import ctypes

    wait, get = ctypes.WinDLL("kernel32").WaitForSingleObject, con.get
    wait.argtypes, wait.restype = [ctypes.c_void_p, ctypes.c_ulong], ctypes.c_ulong

    def rested():
        while wait(con.hin, 100) == 0x102:  # nothing yet
            pass
        return get()

    con.get, con.rests = rested, True


def full_screen() -> None:
    """Open delta's window as large as the screen, once, as it starts: maximised, so the title bar keeps its minimise and close
    buttons (F11 in Windows Terminal still gives the whole screen). DELTA_FULLSCREEN=0 leaves the window as it is."""
    if not WINDOWS or os.environ.get("DELTA_FULLSCREEN", "1") == "0" or not sys.stdin.isatty():
        return
    try:
        import ctypes

        u = ctypes.windll.user32
        if os.environ.get("WT_SESSION"):
            hwnd = u.GetForegroundWindow()
            name = ctypes.create_unicode_buffer(64)
            u.GetClassNameW(hwnd, name, 64)
            if name.value != "CASCADIA_HOSTING_WINDOW_CLASS":  # only Windows Terminal's own window, in front
                return
        else:
            hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd and not u.IsZoomed(hwnd):
            u.ShowWindow(hwnd, 3)  # maximised
            time.sleep(0.3)  # the window grows before the first screen is drawn to its size
    except Exception:  # noqa: BLE001  a window that cannot be changed stays as it is
        pass
