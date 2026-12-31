"""Windows cannot be run here, so these tests put stand-ins in its place: they show that the Windows code paths work as written, not that Windows agrees."""
import subprocess
import sys
import types
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from hedgedelta import system as real


@pytest.fixture
def windows(monkeypatch):
    """hedgedelta.system as Windows would load it."""
    locked = set()

    def locking(fd, mode, n):
        import os

        me = os.fstat(fd).st_ino
        if me in locked:
            raise OSError("permission denied")
        locked.add(me)

    monkeypatch.setitem(sys.modules, "msvcrt", types.SimpleNamespace(LK_NBLCK=2, locking=locking))
    m = types.ModuleType("hedgedelta.system_windows")
    m.__file__ = real.__file__
    src = Path(real.__file__).read_text()
    assert 'WINDOWS = os.name == "nt"' in src
    exec(compile(src.replace('WINDOWS = os.name == "nt"', "WINDOWS = True").replace('os.system("")', "pass"), "system.py", "exec"), m.__dict__)
    return m


def test_locks_and_replacing(windows, tmp_path, monkeypatch):
    p = tmp_path / "x.lock"
    with p.open("a") as a, p.open("a") as b:
        assert windows.lock(a) and not windows.lock(b)
    assert windows.in_use(Exception("IO Error: Cannot open file: The process cannot access the file because it is being used by another process."))
    assert not windows.in_use(Exception("file is not a database"))
    tries, put = [], Path.replace

    def busy(self, to):  # someone reads the database for a moment
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError(13, "used")
        return put(self, to)

    (tmp_path / "new").write_text("new")
    monkeypatch.setattr(Path, "replace", busy)
    windows.replace(tmp_path / "new", tmp_path / "old")
    assert (tmp_path / "old").read_text() == "new" and len(tries) == 3


def test_schedule(windows, tmp_path, monkeypatch):
    ran = []
    monkeypatch.setattr(windows.subprocess, "run", lambda cmd, **k: (ran.append((cmd, Path(cmd[5]).read_text(encoding="utf-16") if "/XML" in cmd else "")), types.SimpleNamespace(returncode=0, stdout="", stderr=""))[1])
    assert windows.schedule(True, Path("C:/Users/A & B/data")) == ""
    assert [c[:4] for c, _ in ran] == [["schtasks", "/Create", "/TN", x] for x in windows.TASKS]
    ns = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
    for (_, xml), (args, at, every) in zip(ran, windows.TASKS.values()):
        root = ET.fromstring(xml.encode("utf-16"))
        assert root.find(f".//{ns}Command").text.endswith("pythonw.exe") and " ".join(args) in root.find(f".//{ns}Arguments").text and "A & B" in root.find(f".//{ns}Arguments").text
        assert at in root.find(f".//{ns}StartBoundary").text and (root.find(f".//{ns}Interval") is not None) == bool(every)
    windows.schedule(False, tmp_path)
    assert ran[-1][0][:2] == ["schtasks", "/Delete"]


def test_task_status(windows, monkeypatch):
    say = lambda text, code=0: monkeypatch.setattr(windows.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=code, stdout=text, stderr=""))  # noqa: E731
    say('{"state": "Ready", "code": 267011, "next": "2026-12-21T09:00:00"}')
    t = windows.task("com.imc.update")
    assert t["on"] and t["code"] is None and t["next"].day == 21
    say("", 1)
    assert windows.task("com.imc.update") == {"on": False}


def test_starts_without_the_parts_only_a_mac_has():
    """Everything loads without fcntl, termios, readline and the like."""
    code = ("import sys, subprocess\nfor m in ('fcntl', 'termios', 'readline', 'resource', 'pwd', 'grp', 'curses'): sys.modules[m] = None\n"
            "import os, types\nos.system = lambda c: 0\nsys.modules['msvcrt'] = types.SimpleNamespace()\n"
            "import builtins, importlib.util as u, pathlib\nimport hedgedelta\n"
            "src = pathlib.Path(hedgedelta.__path__[0], 'system.py').read_text().replace('WINDOWS = os.name == \"nt\"', 'WINDOWS = True')\n"
            "m = types.ModuleType('hedgedelta.system'); m.__file__ = hedgedelta.__path__[0] + '/system.py'; sys.modules['hedgedelta.system'] = m; hedgedelta.system = m\nexec(compile(src, 'system.py', 'exec'), m.__dict__)\n"
            "from hedgedelta import app, shell, auth, files, feeds, live, update, extra, full, admin, cli, markets, sections, tables\nprint(app.main(['--help']) if False else 'loaded')")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(real.__file__).parents[1])
    assert r.stdout.strip() == "loaded", r.stderr


def test_pages_without_less(monkeypatch, capsys):
    import io

    from rich.console import Console
    from rich.text import Text

    from hedgedelta import app

    screen = io.StringIO()
    monkeypatch.setattr(app, "out", Console(file=screen, force_terminal=True, width=40, height=10, highlight=False))
    asked = []
    monkeypatch.setattr("builtins.input", lambda q="": (asked.append(q), "" if len(asked) < 3 else "q")[1])
    app.pages(Text(f"line {i}") for i in range(100))
    text = screen.getvalue()
    assert len(asked) == 3 and "line 23" in text and "line 24" not in text


def test_batch_files():
    root = Path(real.__file__).parents[2]
    if not (root / "delta.bat").exists():
        pytest.skip("only in the folder unpacked from the source, not installed with pip")
    for name in ("delta.bat", "delta-admin.bat", "setup_windows.bat"):
        raw = (root / name).read_bytes()
        assert raw.count(b"\r\n") == raw.count(b"\n") and raw.startswith(b"@echo off")
    assert b"-m hedgedelta.app %*" in (root / "delta.bat").read_bytes()
