"""The trading side of the menu (39 to 61, K): it lines up, it never sends, it asks for HALT."""
import json

import pytest
from rich.console import Console

from hedgedelta import app, auth, shell
from hedgedelta import ats
from hedgedelta.ats import oms_ems, post_trade_ops, risk_compliance, strategy_backtest

# what 1 to 38 were before the trading side came: the command each number runs, and its name (38 only renamed)
BEFORE = {1: "status", 2: "search", 3: "company", 4: "price", 5: "deals", 6: "filings", 7: "news", 8: "results", 9: "shareholding", 10: "actions",
          11: "futures", 12: "options", 13: "export", 14: "files", 17: "sql", 18: "download", 19: "update", 20: "refresh", 21: "newsfeed", 22: "live",
          23: "bse", 24: "downloads", 25: "investor", 26: "financials", 27: "summary", 28: "infra", 29: "trades", 30: "daily", 31: "research",
          32: "transport", 33: "upcoming", 34: "institutions", 35: "investments", 36: "portfolio", 37: "sectors", 38: "hft"}
KEYS = {"s", "t", "/", "clear", "sort", "sql", "0", "i", "K", "q"}


@pytest.fixture
def research(tmp_path, monkeypatch):
    monkeypatch.setenv("HEDGEDELTA_TRADING_CONFIG", str(tmp_path / "trading.json"))
    monkeypatch.delenv("HEDGEDELTA_MODE", raising=False)
    monkeypatch.setattr(auth, "user", "root")
    monkeypatch.setattr(auth, "role", "root")
    return tmp_path / "trading.json"


def test_every_number_once_and_1_to_38_unchanged(research):
    assert set(shell.MENU) == set(range(1, 80))  # a number written twice would leave one out
    for n, cmd in BEFORE.items():
        assert shell.MENU[n]["root"][0] == cmd
    assert shell.MENU[38]["root"][1] == "Microstructure / Depth"
    names = [x[0] for n, w in shell.MENU.items() for k, x in w.items() if k == "root"]
    new = [shell.MENU[n]["root"][0] for n in range(39, 75)]
    assert len(set(new)) == len(new) and not set(new) & set(BEFORE.values()) - {"upcoming"} and not set(new) & KEYS
    assert len(names) == 77  # 15 and 16 are a user's own


def test_each_new_screen_shows_its_state_and_returns(research, capsys):
    for fn in (oms_ems.order_ticket, oms_ems.active_orders, oms_ems.exec_algos, oms_ems.broker, strategy_backtest.runner, strategy_backtest.backtest,
               strategy_backtest.paper, strategy_backtest.factors, risk_compliance.limits, risk_compliance.otr, risk_compliance.greeks,
               risk_compliance.surveillance, risk_compliance.identity, post_trade_ops.positions, post_trade_ops.recon, post_trade_ops.nav,
               post_trade_ops.tca, post_trade_ops.audit):
        fn()
    text = capsys.readouterr().out
    assert text.count("MODE: RESEARCH  |  OMS: disconnected  |  FEED: offline") == 17  # 49 lists the factors instead
    assert "not configured" in text and "Config: " in text


def test_orders_are_refused_in_research_and_until_everything_is_set(research, monkeypatch):
    for fn in (oms_ems.order_ticket, oms_ems.active_orders, oms_ems.exec_algos):
        assert "MODE is RESEARCH" in fn(wait=False)
    research.write_text(json.dumps({"mode": "PAPER"}))
    assert "limits are not set" in ats.may_send()[1]
    research.write_text(json.dumps({"mode": "LIVE", "limits": {"max_order_value": 1, "max_position_value": 1, "max_orders_per_second": 1, "max_daily_loss": 1}}))
    assert "Algo-ID" in ats.may_send()[1]
    monkeypatch.setenv("DELTA_TEST_TOKEN", "x")
    research.write_text(json.dumps({"mode": "LIVE", "limits": {"max_order_value": 1, "max_position_value": 1, "max_orders_per_second": 1, "max_daily_loss": 1},
                                    "algo": {"id": "A1", "static_ip": "10.0.0.1"}, "auth": {"token_env": "DELTA_TEST_TOKEN"}}))
    assert ats.may_send() == (False, "Refused: no active OMS session connected. Nothing was sent.")  # there is never a session in delta itself
    monkeypatch.setenv("HEDGEDELTA_MODE", "RESEARCH")
    assert "MODE is RESEARCH" in ats.may_send()[1]


def test_kill_switch_needs_halt(research, monkeypatch):
    called = []
    monkeypatch.setattr(risk_compliance, "halt", lambda: called.append(1) or "halted")
    assert risk_compliance.kill("halt") == "Not halted: HALT was not typed."
    assert risk_compliance.kill("") == "Not halted: HALT was not typed."
    assert risk_compliance.kill("HALT") == "No active OMS session connected. Nothing to cancel or halt."
    assert not called
    monkeypatch.setattr(risk_compliance, "session", lambda: True)
    assert risk_compliance.kill("yes") == "Not halted: HALT was not typed." and not called
    assert risk_compliance.kill("HALT") == "halted" and called == [1]
    assert shell.MENU[55]["root"][1] == "Kill switch"


def test_costs_come_from_the_rates_file(research):
    r = strategy_backtest.rates()
    assert r["version"] == "2026-04-01" and r["segments"]["futures"]["stt_sell_pct"] == 0.05
    c = strategy_backtest.charges("delivery", 100000, 100000, 0, r)
    assert round(c["STT"], 2) == 200.0 and round(c["Stamp duty"], 2) == 15.0 and c["Margin"] == 100000
    code = open(strategy_backtest.__file__, encoding="utf-8").read().split("def charges")[1].split("def runner")[0]
    assert not any(x in code for x in ("0.1", "0.025", "0.05", "0.15", "0.003", "18"))  # no rate written in the code


@pytest.mark.parametrize("width", [160, 120, 80])
def test_the_menu_fits(research, monkeypatch, width):
    c = Console(width=width, height=40, record=True)
    monkeypatch.setattr(app, "out", c)
    monkeypatch.setattr(shell, "out", c)
    monkeypatch.setattr(shell.State, "ticker", None)
    for x in shell.menu_parts():
        c.print(x)
    lines = c.export_text().splitlines()
    assert all(len(x.rstrip()) <= width for x in lines)
    text = "\n".join(lines)
    assert "MODE: RESEARCH  |  OMS: disconnected  |  FEED: offline" in text
    for n, name in ((38, "Microstructure / Depth"), (39, "Order ticket / Blotter"), (55, "Kill switch"), (61, "Latency & health telemetry"), (73, "PMS")):
        assert f"{n}  {name}" in text
    assert "K  Kill switch (confirm)" in text


def test_a_menu_name_works_as_its_number(monkeypatch):
    from rich.console import Console

    from hedgedelta import app, auth, shell
    monkeypatch.setattr(auth, "user", "root")
    monkeypatch.setattr(auth, "role", "root")
    c = Console(width=160, record=True)
    monkeypatch.setattr(app, "out", c)
    monkeypatch.setattr(shell, "out", c)
    assert shell.by_name("Stocks") == 62 and shell.by_name("live market") == 22 and shell.by_name("news") == 7 and shell.by_name("tata") is None
    assert shell.by_name("trading desk") == 0 and "Kill switch" in c.export_text()
    assert shell.by_part("fund") == [(67, "Mutual funds")]
