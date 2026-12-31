"""Transport (32): one line under Options, a tab of its own, only for root."""
import subprocess
from types import SimpleNamespace

import pytest

from hedgedelta import app, auth, info, shell, system, transport


@pytest.fixture
def installed(tmp_path, monkeypatch):
    folder = tmp_path / "tools" / "transport"
    folder.mkdir(parents=True)
    (folder / "deltafutures.exe").write_bytes(b"")
    monkeypatch.setattr(app, "PROJECT", tmp_path)
    monkeypatch.setattr(auth, "role", "root")
    monkeypatch.setattr(shell.State, "ticker", None)
    monkeypatch.setattr(shell.State, "papers", False)
    return folder / "deltafutures.exe"


def test_one_line_right_under_options(installed):
    import inspect

    assert 12 in dict(shell.GROUPS)["Market data"] and shell.everything()[32][:2] == ("transport", "Transport")  # also under Options (12)
    assert '("Transportation", "ships, flights and roads"' in inspect.getsource(shell.m_options)
    assert "transport" in info.EXAMPLES and "transport" in info.NOTES


@pytest.mark.parametrize("line, asked", [("32", ""), ("32 air mumbai", "air mumbai"), ("transport", ""), ("transport road mumbai to delhi", "road mumbai to delhi")])
def test_opens_a_tab_and_stays_at_the_prompt(installed, monkeypatch, line, asked):
    seen = []
    monkeypatch.setattr(transport, "tab", lambda text: seen.append(text) or True)
    assert shell.typed(line) is None and seen == [asked]


def test_without_tabs_it_runs_here(installed, monkeypatch):
    monkeypatch.setattr(transport, "tab", lambda text: False)
    assert shell.typed("32 air mumbai") == ["transport", "air", "mumbai"]


def test_for_everyone(monkeypatch):
    monkeypatch.setattr(auth, "role", "user")
    monkeypatch.setattr(shell.State, "ticker", None)
    assert 32 in shell.everything() and auth.allowed("transport")


def test_command(installed):
    start = [str(installed), "--cache", str(app.data() / "transport")]
    assert transport.command("") == [*start, "sea"]
    assert transport.command("oil india") == [*start, "sea", "oil", "india"]
    assert transport.command("Road mumbai to delhi") == [*start, "road", "mumbai", "to", "delhi"]
    assert transport.command("air mumbai ; calc --x") == [*start, "air", "mumbai", "calc"]  # nothing typed becomes a command
    assert transport.command("air mumbai", screen=False) == [*start, "show", "--on", "air", "mumbai"]
    with pytest.raises(app.Stop, match="Say what to look for"):
        transport.command("", screen=False)


def test_new_tab_in_windows_terminal(installed, monkeypatch):
    seen = []
    monkeypatch.setattr(system, "WINDOWS", True)
    monkeypatch.setattr(transport.shutil, "which", lambda name: "wt.exe")
    monkeypatch.setenv("WT_PROFILE_ID", "{574e775e-4f2a-5b96-ac1e-a2962a402336}")
    monkeypatch.setattr(subprocess, "Popen", lambda args, **k: seen.append(args))
    assert transport.tab("air mumbai")
    assert seen[0][:6] == ["wt.exe", "-w", "0", "new-tab", "-p", "{574e775e-4f2a-5b96-ac1e-a2962a402336}"]
    assert seen[0][-3:] == [str(app.data() / "transport"), "air", "mumbai"]


def test_typed_outside_delta(installed, monkeypatch):
    seen = {}
    monkeypatch.setattr(subprocess, "run", lambda args, cwd: seen.update(args=args, cwd=cwd) or SimpleNamespace(returncode=0))
    assert transport.main(SimpleNamespace(words=["air", "mumbai"])) == 0
    assert seen["cwd"] == installed.parent and seen["args"][-2:] == ["air", "mumbai"]


def test_missing_program(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "PROJECT", tmp_path)
    with pytest.raises(app.Stop, match="transport program is missing"):
        transport.program()


@pytest.mark.parametrize("width", [80, 100, 120, 150, 200])
def test_nothing_else_in_the_menu_moves(installed, monkeypatch, width):
    """Every other option stays in its column; the new line only comes in between."""
    monkeypatch.setattr(shell.tiers, "mine", lambda: "root")
    monkeypatch.setattr(shell.lists, "header", lambda: "")
    monkeypatch.setattr(app.out, "_width", width)
    monkeypatch.setattr(app.out, "_height", 60)

    def columns_of():
        lines = [x.plain for x in shell.menu_parts()]
        return {name: line.index(name) for _, name, *_ in (x["root"] for n, x in shell.MENU.items() if "root" in x and n != 32) for line in lines if name in line}

    now = columns_of()
    monkeypatch.setattr(shell, "GROUPS", [(t, tuple(n for n in ns if n != 32)) for t, ns in shell.GROUPS])
    assert now == columns_of()
