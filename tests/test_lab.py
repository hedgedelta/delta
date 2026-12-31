"""The Lab of HedgeDelta Research: predictors in four languages, backtests and simulations, on made-up prices."""
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hedgedelta.research.lab import data, engine, languages, service, simulate, store  # noqa: E402

DAYS = [d for i in range(1100) if (d := date(2021, 1, 1) + timedelta(days=i)).weekday() < 5]


@pytest.fixture(scope="module")
def past(tmp_path_factory):
    """Three years of thirty shares. T29 rises by 0.5% each day, T0 stops trading after two years."""

    def make(until=DAYS[-1]):
        root = tmp_path_factory.mktemp("lab")
        rng = np.random.default_rng(3)
        with duckdb.connect(str(root / "market.duckdb")) as con:
            con.execute("CREATE TABLE returns(date DATE, ticker VARCHAR, close DOUBLE, adj_close DOUBLE, ret DOUBLE, gap_days SMALLINT, turnover BIGINT)")
            con.execute("CREATE TABLE daily_prices_adjusted(ticker VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, adj_factor DOUBLE, adj_volume DOUBLE, volume BIGINT, deliv_pct DOUBLE, exchange VARCHAR)")
            con.execute("CREATE TABLE companies(ticker VARCHAR, company_name VARCHAR, security_type VARCHAR, instrument_type VARCHAR)")
            con.execute("CREATE TABLE fundamentals(ticker VARCHAR, period_end DATE, known_from TIMESTAMP, revenue DOUBLE, net_profit DOUBLE, total_equity DOUBLE, eps_basic DOUBLE, months INTEGER, nature VARCHAR)")
            con.execute("CREATE TABLE deals(ticker VARCHAR, deal_date DATE, client_name VARCHAR, side VARCHAR, quantity BIGINT, price DOUBLE)")
            con.execute("CREATE TABLE insider_trades(ticker VARCHAR, side VARCHAR, value DOUBLE, mode VARCHAR, traded_from DATE)")
            con.execute("CREATE TABLE bse_filings(ticker VARCHAR, filed_at TIMESTAMP)")
            con.execute("CREATE TABLE corporate_actions(ticker VARCHAR, exchange VARCHAR, ex_date DATE, subject VARCHAR)")
            con.execute("CREATE TABLE bse_index_prices(index_name VARCHAR, date DATE, close DOUBLE)")
            con.executemany("INSERT INTO bse_index_prices VALUES ('BSE SENSEX', ?, ?)", [(d, 50000 + 10 * i) for i, d in enumerate(DAYS) if d <= until])
            for k in range(30):
                r = np.full(len(DAYS), 0.005) if k == 29 else np.expm1(rng.normal(0, 0.015, len(DAYS)))
                p, size = 100 * np.cumprod(1 + r), rng.integers(1, 50, len(DAYS)) * 10**7
                x = pd.DataFrame({"date": pd.to_datetime(DAYS), "ticker": f"T{k}", "close": p, "adj_close": p, "ret": r, "gap_days": 1, "turnover": size})
                x = x[(x["date"] <= pd.Timestamp(until)) & ((k > 0) | (x["date"] < "2023-01-01"))]  # noqa: F841
                con.execute("INSERT INTO returns SELECT * FROM x")
                con.execute("INSERT INTO daily_prices_adjusted SELECT ticker, date, close, close * 1.01, close * 0.99, close, 1, turnover / close, CAST(turnover / close AS BIGINT), 50, 'NSE' FROM x")
                con.execute("INSERT INTO companies VALUES (?, ?, 'Equity', 'Equity')", [f"T{k}", f"Test {k} Limited"])
                for q in range(12):
                    end = date(2021 + q // 4, 3 * (q % 4) + 3, 28)
                    if (known := end + timedelta(days=40)) <= until:
                        con.execute("INSERT INTO fundamentals VALUES (?, ?, ?, 1e9, ?, 1e10, 10, 3, 'Consolidated')", [f"T{k}", end, known, 1e8 * (1 + (k + q) % 5)])
                for i in range(40, len(DAYS), 90 + k):
                    if DAYS[i] <= until:
                        con.execute("INSERT INTO deals VALUES (?, ?, 'X', 'BUY', 1000, 100)", [f"T{k}", DAYS[i]])
                        con.execute("INSERT INTO bse_filings VALUES (?, ?)", [f"T{k}", f"{DAYS[i]} 18:00:00"])
                        con.execute("INSERT INTO insider_trades VALUES (?, 'Buy', 1e6, 'Market Purchase', ?)", [f"T{k}", DAYS[i]])
        return root

    return make


@pytest.fixture(scope="module")
def root(past):
    return past()


def days(root, fields=(), start="2022-06-01", end=str(DAYS[-1]), **k):
    return data.Days(*data.load(root, [*data.ALWAYS, *fields], start, end, **k), start)


def test_no_day_knows_a_later_one(past, root):
    """Every figure of a day is the same whether the market ended that day or a year later."""
    until = date(2022, 12, 30)
    a = data.load(past(until), list(data.FIELDS), "2022-03-01", str(until), 20)[0]
    b = data.load(root, list(data.FIELDS), "2022-03-01", str(DAYS[-1]), 20)[0]
    both = a.merge(b, on=["ticker", "date"], suffixes=("", "_later"))
    assert len(both) == len(a) > 5000
    for c in ("pick", *data.FIELDS):
        assert np.allclose(both[c].astype(float), both[c + "_later"].astype(float), equal_nan=True), c
    assert both["pe"].notna().any() and both["deals"].any() and both["insiders"].any() and both["filings"].any()


def test_the_code_sees_only_what_was_known(root, tmp_path):
    """What the predictor gets on each evening ends with that evening."""
    x = days(root, top=5)
    ask = engine.decisions(x, 21)
    p, printed, _ = languages.predict(root, "python", "def predict(d):\n    if d.ticker == 'T29': print(d.today, d.n, len(d.close))\n    return d.close[-1]", x, ask, 21, tmp_path, lambda t: None, lambda: True)
    for i, k in enumerate(ask):
        ok = np.isfinite(p[i])
        assert ok.sum() <= 5 and (ok == x.pick[k]).all() and np.allclose(p[i][ok], x.close[k][ok])
    for line in printed.splitlines():
        today, n, many = map(int, line.split())
        at = [int(str(d).replace("-", "")) for d in x.days].index(today)
        assert n == many <= at + 1


@pytest.mark.parametrize("key", service.EXAMPLES)
def test_examples_say_the_same_in_every_language(root, tmp_path, key):
    ready = [k for k, v in languages.ready(service.HERE.parents[3] / "data").items() if v]
    home = service.HERE.parents[3] / "data"  # where the compilers are looked for
    x, said = days(root, ("turnover", "pe", "roe", "profit_growth"), top=25), {}
    ask = engine.decisions(x, 5)
    for lang in ready:
        work = tmp_path / lang
        work.mkdir()
        code = (service.HERE / "examples" / f"{key}.{languages.ENDS[lang]}").read_text(encoding="utf-8")
        said[lang] = languages.predict(home, lang, code, x, ask, 5, work, lambda t: None, lambda: True)[0]
    assert np.isfinite(said["python"]).sum() > 500
    for lang, p in said.items():
        assert np.allclose(p, said["python"], atol=1e-9, equal_nan=True), lang


def test_wrong_code_is_explained(root, tmp_path):
    x = days(root, top=5)
    with pytest.raises(languages.Wrong, match="ZeroDivisionError"):
        languages.predict(root, "python", "def predict(d):\n    return 1 / 0", x, engine.decisions(x, 21), 21, tmp_path, lambda t: None, lambda: True)
    with pytest.raises(InterruptedError):  # an endless loop ends when the page is closed
        languages.predict(root, "python", "def predict(d):\n    while True: pass", x, engine.decisions(x, 21), 21, tmp_path, lambda t: None, lambda: False)


def test_money_is_counted_right(root):
    x = days(root, start="2022-12-01", tickers=["T0", "T29"])
    ask, one = engine.decisions(x, 21), list(x.names).index("T29")
    p = np.full((len(ask), 2), np.nan)
    p[:, one] = 0.1
    r = engine.test(x, ask, p, 21, 1, 0, 0.001)
    n = len(x.days) - x.first
    # bought at the first price of the second day, which is its last price here; then 0.5% a day, and 0.1% once
    assert r["mine"]["total"] == pytest.approx(1.005 ** (n - 2) * 0.999 - 1, rel=1e-6)
    assert r["paid"] == pytest.approx(0.001) and r["held"] == 1 and r["luck"]["better"] > 0.6
    p[:] = 0.1  # everything there is: chance cannot choose anything else
    assert engine.test(x, ask, p, 21, 2, 0, 0.001)["luck"]["better"] == 0.5
    p[:, one], p[:, 1 - one] = np.nan, 0.1  # the share that stops trading: its last price is kept, and that is said
    r = engine.test(x, ask, p, 21, 1, 0, 0)
    assert r["stuck"] == 1 and np.isfinite(r["mine"]["total"])


def test_who_knows_the_future_is_seen(root):
    x = days(root, top=30)
    ask = engine.decisions(x, 10)
    a = np.array(ask)
    real = np.full((len(ask), len(x.names)), np.nan)
    ok = a + 11 < len(x.days)
    real[ok] = x.open[a[ok] + 11] / x.open[a[ok] + 1] - 1
    s = engine.judge(real, x, ask, 10)
    assert s["direction"] == 1 and s["ic"] == pytest.approx(1) and s["groups"][0] < 0 < s["groups"][4]
    chance = engine.judge(np.random.default_rng(0).normal(size=real.shape), x, ask, 10)
    assert abs(chance["ic"]) < 0.1 and 0.4 < chance["direction"] < 0.6


def test_simulation():
    r = np.random.default_rng(1).normal(0.001, 0.02, 800)
    v = simulate.paths(r, 100, 4000)
    assert v.shape == (4000, 101) and np.median(v[:, -1]) == pytest.approx(np.exp(np.log1p(r).mean() * 100), rel=0.03)
    x = simulate.tell(simulate.paths(r, 250, 4000, "walk", drift=0.1, shock=-0.2), 100, 120, 70)
    assert x["ends"][2] == pytest.approx(88, rel=0.05) and 0 < x["target"] < x["stop"] < 1 and sum(x["first"]) <= 1
    with pytest.raises(ValueError):
        simulate.paths(r[:20], 10, 100)


def test_a_test_from_the_page(root):
    lab, said = service.Lab(root), []
    x = {"lang": "python", "code": "def predict(d):\n    return d.close[-1] / d.close[0] - 1", "name": "try", "start": "2022-06-01", "end": str(DAYS[-1]), "top": 20, "every": 21, "places": 3, "tickers": ""}
    lab.test(x, said.append, lambda: False)
    out = said[-1]["done"]
    assert out["mine"]["total"] > out["all"]["total"] and out["names"]["T29"] == "Test 29 Limited" and service.runs(root)[0]["name"] == "try"
    assert lab.simulate({"what": "test", "days": 20})["up"] > 0.5 and lab.simulate({"ticker": "t1", "days": 20})["name"] == "Test 1 Limited"
    for wrong in ({"every": 0}, {"lang": "perl"}, {"start": "2024-01-01", "end": "2023-01-01"}):
        with pytest.raises(ValueError):
            service.settings({**x, **wrong})
    for name in ("../x.py", "a/b.py", "x.exe", ".py"):
        with pytest.raises(ValueError):
            service.save(root, name, "1")
    assert Path(service.save(root, "my one.rs", "// x")["path"]).read_text(encoding="utf-8") == "// x"


def test_the_kept_days_are_the_same(root):
    """The files on the disk give the same days as the database, and are not used when the database is newer."""
    assert store.make(root) and store.ready(root)
    for k in ({"top": 12}, {"tickers": ["T0", "T7"]}, {"top": 30, "warm": 10}):
        a, b = days(root, data.FIELDS, end="2023-08-15", **k), store.load(root, list(data.FIELDS), "2022-06-01", "2023-08-15", **k)
        assert (a.names == b.names).all() and (a.days == b.days).all() and a.fields == b.fields and a.first == b.first and (a.pick == b.pick).all() and (a.row == b.row).all()
        assert np.allclose(a.values, b.values, equal_nan=True) and np.allclose(a.bench, b.bench, equal_nan=True) and b.values[:, b.fields.index("deals")].any()
    for wrong in ({"start": "2030-01-01", "end": "2031-01-01"}, {"start": "2022-01-01", "end": "2023-01-01", "tickers": ["NONE"]}):
        with pytest.raises(ValueError):
            store.load(root, list(data.ALWAYS), **wrong)
    p = root / "market.duckdb"
    was = p.stat()
    os.utime(p, ns=(was.st_atime_ns, was.st_mtime_ns + 10**9))
    assert store.load(root, list(data.ALWAYS), "2022-06-01", "2023-06-01") is None
    os.utime(p, ns=(was.st_atime_ns, was.st_mtime_ns))


def test_the_same_code_is_compiled_once(root, tmp_path, monkeypatch):
    home = service.HERE.parents[3] / "data"
    if not languages.ready(home)["c"]:
        pytest.skip("no compiler")
    monkeypatch.setattr(languages, "tool", lambda name, r, real=languages.tool: real(name, home))
    code = "double predict(const Data *d) { return d->close[d->n - 1]; }"
    a = languages.make(root, "c", code, ["close"], tmp_path)
    monkeypatch.setattr(languages, "run", None)  # a second compilation would fail
    assert languages.make(root, "c", code, ["close"], tmp_path) == a and Path(a[0]).exists()
    with pytest.raises(TypeError):
        languages.make(root, "c", code + " ", ["close"], tmp_path)
