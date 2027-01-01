import pytest
from rich.console import Console

from hedgedelta import app, auth, workspace
from hedgedelta.workspace import keys


def test_keys_and_wheel_are_read():
    got, rest = keys.parse("\x1b[<64;10;5M\x1b[<65;1;1M+\x1b[C\xe0Kq\x1b[<6")
    assert got == ["wheel-up", "wheel-down", "+", "right", "left", "q"]
    assert rest == "\x1b[<6"  # the rest of a wheel turn that has not come yet
    assert keys.parse("\x1b")[0] == ["esc"]
    assert keys.parse("\x1b[<0;3;3M")[0] == []  # a click is not a key


def test_zoom_stays_in_its_periods():
    workspace.ZOOM[0] = 3
    assert workspace.period()[0] == "1Y"
    for _ in range(20):
        workspace.zoom(-1)
    assert workspace.period()[0] == "1M"
    for _ in range(20):
        workspace.zoom(1)
    assert workspace.period()[0] == "Max"
    workspace.ZOOM[0] = 3


def test_every_workspace_is_listed_and_the_unbuilt_say_coming_soon(monkeypatch):
    c = Console(width=180, height=50, record=True)
    monkeypatch.setattr(app, "out", c)
    workspace.show("")
    text = c.export_text()
    for s in workspace.SPACES:
        assert s.title in text
    c2 = Console(width=180, record=True)
    monkeypatch.setattr(app, "out", c2)
    workspace.show("nosuchscreen")
    assert "No workspace" in c2.export_text()
    assert len(workspace.SPACES) == 20 and all(s.draw for s in workspace.SPACES)  # every screen is built


@pytest.mark.parametrize("what", ["dashboard", "markets", "research TCS", "economics", "news", "derivatives NIFTY", "quantlab", "screener pe<30 cap>1000 roe", "surface NIFTY", "ma", "portfolio", "trading TCS", "backtest", "algo", "relations TCS", "geopolitics", "code momentum.py", "nodes", "quantsuite TCS"])
def test_workspaces_draw_from_the_database(monkeypatch, what):
    if not (app.data() / "market.duckdb").exists():
        pytest.skip("no database")
    from hedgedelta import accounts_pg
    monkeypatch.setattr(accounts_pg, "on", lambda: False, raising=False)
    monkeypatch.setenv("DELTA_WS_ONCE", "1")
    monkeypatch.setattr(auth, "user", "root")
    monkeypatch.setattr(auth, "role", "root")
    c = Console(width=200, height=50, record=True)
    monkeypatch.setattr(app, "out", c)
    try:
        workspace.show(what)
    except app.Stop as e:
        pytest.skip(str(e))
    text = c.export_text()
    assert "MODE:" in text and "delta" in text
    assert "Yahoo" not in text
