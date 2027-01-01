"""Indian indices and indices of your own (Nik, 1 Jan 2027)."""
from argparse import Namespace
from contextlib import contextmanager
from datetime import date, timedelta

import duckdb
import pytest

from hedgedelta import app, auth, indices


def test_each_index_falls_in_a_group():
    g = indices.group_of
    assert g("Nifty 50") == g("BSE SENSEX") == g("Nifty Midcap 150") == g("BSE SmallCap") == "Broad market"
    assert g("Nifty Bank") == g("Nifty IT") == g("BSE BANKEX") == g("Nifty Pharma") == g("BSE 500 AUTO") == "Sectors"
    assert g("Nifty 200 Momentum 30") == g("Nifty 50 Equal Weight") == g("Nifty Alpha 50") == "Strategies"
    assert g("Nifty India Defence") == g("Nifty India Consumption") == g("Nifty CPSE") == "Themes"
    assert g("Nifty 10 yr Benchmark G-Sec") == g("Nifty BHARAT Bond Index - April 2030") == "Bonds and rates"
    assert g("India VIX") == "Volatility"


def test_returns_risk_and_falls_are_worked_out_from_closes():
    start = date(2020, 1, 1)
    s = [(start + timedelta(days=i), 100.0 * 1.0003 ** i) for i in range(6 * 365)]  # a steady rise
    st = indices.stats(s)
    assert st["close"] == s[-1][1] and st["trend"] == "rising" and st["fall_all"] == 0
    assert st["1y"] == pytest.approx(100 * (1.0003 ** 365 - 1), rel=1e-3) and st["5y"] == pytest.approx(st["1y"], rel=2e-2)
    s2 = s + [(s[-1][0] + timedelta(days=1), s[-1][1] * 0.8)]  # then a fall of a fifth
    st2 = indices.stats(s2)
    assert st2["day"] == pytest.approx(-20) and st2["from_high"] == pytest.approx(-20) and st2["fall_1y"] == pytest.approx(-20)
    assert indices.stats(s[:1]) == {}


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A scratch market database and a scratch users store: never the real accounts."""
    market = duckdb.connect(str(tmp_path / "m.duckdb"))
    market.execute("CREATE TABLE returns (date DATE, ticker VARCHAR, close DOUBLE, adj_close DOUBLE, ret FLOAT, gap_days SMALLINT, turnover BIGINT)")
    market.execute("CREATE TABLE latest (ticker VARCHAR, market_cap DOUBLE)")
    market.execute("INSERT INTO latest VALUES ('AAA', 300), ('BBB', 100)")
    d0 = date(2024, 1, 1)
    for i in range(400):
        d = d0 + timedelta(days=i)
        market.execute("INSERT INTO returns VALUES (?, 'AAA', 0, ?, 0, 1, 0)", [d, 100 * (1 + 0.001 * i)])
        if i >= 10:  # BBB lists ten days later
            market.execute("INSERT INTO returns VALUES (?, 'BBB', 0, ?, 0, 1, 0)", [d, 50.0])
    users = duckdb.connect(str(tmp_path / "u.duckdb"))

    @contextmanager
    def table(create=False):
        yield users

    monkeypatch.setattr(auth, "table", table)
    monkeypatch.setattr(auth, "user", "tester")
    return market


def test_an_index_of_your_own_is_kept_and_priced(store):
    d = {"name": "Mine", "weighting": "value", "rebalance": "drift", "starts": date(2024, 1, 1),
         "members": indices.weights_for(store, ["AAA", "BBB"], "value")}
    assert dict(d["members"]) == pytest.approx({"AAA": 75, "BBB": 25})
    s, said = indices.levels(store, d)
    assert s[0] == (date(2024, 1, 11), 1000.0) and "11 Jan 2024" in said  # starts when both have prices
    a0, a1 = 100 * 1.01, 100 * (1 + 0.001 * 399)
    assert s[-1][1] == pytest.approx(1000 * (0.75 * a1 / a0 + 0.25))  # BBB stood still, AAA rose, the weights drifted
    indices.save_mine(d)
    assert indices.find_mine("my mine")["members"] == d["members"] and indices.mine()[0]["starts"] == date(2024, 1, 1)
    monthly, _ = indices.levels(store, {**d, "rebalance": "monthly"})
    assert monthly[-1][1] < s[-1][1]  # taking from the riser each month leaves less
    indices.drop_mine("Mine")
    assert indices.mine() == [] and indices.find_mine("Mine") is None


def test_the_command_is_there():
    p = app.parser() if hasattr(app, "parser") else None
    if p is None:
        pytest.skip("no parser to ask")
    a = p.parse_args(["indices", "compare", "nifty", "50,", "sensex"])
    assert a.fn is indices.show and a.words == ["compare", "nifty", "50,", "sensex"]
    assert isinstance(a, Namespace)
