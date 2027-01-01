"""Several windows of delta: one login, and a tab of its own for any screen."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from hedgedelta import app, auth, shell, system, tabs

WINDOW = """import sys, pathlib
sys.path.insert(0, sys.argv[1])
from hedgedelta import app, auth, tabs
app.PROJECT = pathlib.Path(sys.argv[2])
pathlib.Path.home = classmethod(lambda c: pathlib.Path(sys.argv[2]) / "home")
tabs.there = lambda: True
print(tabs.join(), auth.user, auth.role, flush=True)
for line in sys.stdin:
    print({"ended": tabs.ended, "logout": lambda: tabs.leave(True), "leave": tabs.leave, "join": tabs.join}[line.strip()](), flush=True)
"""


class Window:
    def __init__(self, root):
        self.p = subprocess.Popen([sys.executable, "-c", WINDOW, str(system.HERE), str(root)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.first = self.p.stdout.readline().split()

    def say(self, s):
        self.p.stdin.write(s + "\n")
        self.p.stdin.flush()
        return self.p.stdout.readline().strip()

    def kill(self):
        self.p.kill()
        self.p.wait()


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "PROJECT", tmp_path)
    monkeypatch.setattr(Path, "home", classmethod(lambda c: tmp_path / "home"))
    monkeypatch.setattr(tabs, "there", lambda: True)
    for x in ("_window", "_token"):
        monkeypatch.setattr(tabs, x, None)
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(auth, "user", "boss")
    monkeypatch.setattr(auth, "role", "root")
    with auth.table(create=True):
        pass
    auth.create("boss", "a-test-password", "root")
    yield tmp_path
    tabs.leave()


def test_one_login_for_all_windows(root):
    alone = Window(root)
    assert alone.first == ["False", "None", "None"]  # nobody is logged in
    alone.kill()
    tabs.keep()
    a, b = Window(root), Window(root)
    assert a.first == b.first == ["True", "boss", "root"]
    tabs.leave()  # the first window is closed; the others go on
    c = Window(root)
    assert c.first[0] == "True" and a.say("ended") == "False"
    for w in (a, b, c):  # closed with the X, without a word
        w.kill()
    last = Window(root)
    assert last.first[0] == "False" and not (tabs.folder() / "login.json").exists()
    last.kill()


def test_logout_and_a_new_password_end_it(root):
    tabs.keep()
    a = Window(root)
    auth.store("boss", auth.hashed("another-password"), "test")
    b = Window(root)
    assert b.first[0] == "False"  # the password is not the one that was typed
    tabs.keep()  # what `passwd` does in the window where it was changed
    c = Window(root)
    assert c.first[0] == "True" and a.say("ended") == "False"
    c.say("logout")
    assert tabs.ended() and a.say("ended") == "True" and Window(root).first[0] == "False"
    for w in (a, b, c):
        w.kill()


def test_what_is_kept_has_no_password(root):
    tabs.keep()
    kept = json.loads((tabs.folder() / "login.json").read_text())
    with auth.table() as con:
        stored = con.execute("SELECT user_pass FROM users").fetchone()[0]
    assert set(kept) == {"token", "user", "mark"} and stored not in json.dumps(kept) and "a-test-password" not in json.dumps(kept)


def test_a_new_tab_shows_what_was_asked(root, monkeypatch):
    ran = []
    monkeypatch.setattr(tabs.subprocess, "Popen", lambda cmd, **k: ran.append(cmd))
    monkeypatch.setattr(tabs.subprocess, "run", lambda cmd, **k: ran.append(cmd))
    monkeypatch.setattr(system, "WINDOWS", True)
    monkeypatch.setattr(tabs.shutil, "which", lambda x: "wt.exe")
    tabs.new('5 & calc.exe "; x', ("TCS", "Tata Consultancy"), False)
    cmd = ran[0]
    assert cmd[-2] == "--tab" and len(cmd[-1]) == 16 and not any("&" in x or ";" in x or '"' in x for x in cmd)
    monkeypatch.undo()
    monkeypatch.setattr(app, "PROJECT", root)
    monkeypatch.setattr(Path, "home", classmethod(lambda c: root / "home"))
    assert tabs.wanted(cmd[-1]) == {"line": '5 & calc.exe "; x', "company": ["TCS", "Tata Consultancy"], "papers": False}
    assert tabs.wanted(cmd[-1]) == {} and tabs.wanted("../../x") == {}


def test_ctrl_n_of_the_terminal_opens_the_same_company(root):
    tabs.keep()
    tabs.at(("TCS", "Tata Consultancy"), "bse")
    assert tabs.wanted("here") == {}  # no other window is open
    tabs.keep()
    other = Window(root)
    assert tabs.wanted("here")["company"] == ["TCS", "Tata Consultancy"]
    tabs.at(None, False)
    assert tabs.wanted("here") == {}
    other.kill()


def test_t_at_a_question_and_between_pages(root, monkeypatch, capsys):
    opened = []
    monkeypatch.setattr(tabs, "new", lambda *a: opened.append(a))
    monkeypatch.setattr(shell.State, "ticker", None)
    answers = iter(["t", "30"])
    monkeypatch.setattr(shell, "ask_line", lambda q: next(answers))
    assert shell.ask("Days") == "30" and len(opened) == 1
    pages = iter(["t", "b"])
    monkeypatch.setattr("builtins.input", lambda q: next(pages))
    app.pages(iter([app.Text("\n".join("line" for _ in range(500)))]))
    assert len(opened) == 2


def test_all_is_the_same_as_enter_where_enter_means_all(monkeypatch):
    from hedgedelta import shell

    said = iter(["all", "ALL", "all"])
    monkeypatch.setattr(shell, "ask_line", lambda prompt: next(said))
    assert shell.ask("Company (ticker or name)", "", lambda s: 1 / 0, enter="Enter for all") == ""
    assert shell.ask("From date", "", lambda s: 1 / 0, enter="Enter for all") == ""
    assert shell.ask("Ticker or company name, or all", "x") == "all"  # where all is an answer of its own, it stays one


def test_clear_empties_the_window_and_stays(monkeypatch):
    import io

    from hedgedelta import shell

    buf = io.StringIO()
    monkeypatch.setattr(shell, "out", __import__("rich.console").console.Console(file=buf, force_terminal=True, width=80))
    shell.State.ticker = "TCS"
    shell.wipe()
    assert "\x1b[3J" in buf.getvalue() and shell.State.ticker == "TCS"
    shell.State.ticker = None


def test_esc_goes_back_or_clears_what_is_typed():
    class Line:
        text = ""

        def get_line_text(self):
            return self.text

        def reset_line(self):
            self.text = ""

        def set_line(self, s):
            self.text = s

    class Mode:
        l_buffer = Line()

    press = shell.esc(Mode)
    assert press(None) is True and Mode.l_buffer.text == "b"
    Mode.l_buffer.text = "deals TC"
    assert press(None) is False and Mode.l_buffer.text == ""


def test_options_shows_the_screens_then_the_company_search(monkeypatch):
    from hedgedelta import shell
    monkeypatch.setattr(shell, "ask", lambda *a, **k: "1")
    monkeypatch.setattr(shell, "transport", lambda: "transport tab")
    assert shell.m_options() == "transport tab"  # 1 opens Transport
    monkeypatch.setattr(shell, "ask", lambda *a, **k: "2")
    monkeypatch.setattr(shell, "blockages", lambda: "blockages tab")
    assert shell.m_options() == "blockages tab"  # 2 opens Blockage routes
    monkeypatch.setattr(shell, "ask", lambda *a, **k: "5")
    monkeypatch.setattr(shell, "optdesk", lambda: "options desk tab")
    assert shell.m_options() == "options desk tab"  # 5 opens the options desk
    monkeypatch.setattr(shell, "ask", lambda *a, **k: "tcs")
    monkeypatch.setattr(shell, "pick_company", lambda s, adding: "TCS")
    assert shell.m_options() == ["options", "TCS"]
    assert shell.m_options("INFY") == ["options", "INFY"]


def test_a_screen_in_its_own_tab_does_not_open_another(monkeypatch):
    """Nik, 30 Dec 2026: 37 opened tab after tab. What a new tab is given to type must show the screen there."""
    from hedgedelta import auth, shell, system

    monkeypatch.setattr(system, "WINDOWS", True)
    monkeypatch.setattr(auth, "role", "root")
    monkeypatch.setattr(auth, "allowed", lambda cmd: True)
    given = []
    monkeypatch.setattr(shell, "open_tab", lambda line="", said="", title=None: given.append(line))
    for opens in (shell.sectors, shell.upcoming, shell.institutions, shell.blockages, shell.optdesk):
        given.clear()
        assert opens() is None and len(given) == 1
        line = given.pop()
        args = shell.typed(line)  # what the new tab does with it
        assert not given and args and args[0] == line.split()[0], (opens.__name__, line, args)
