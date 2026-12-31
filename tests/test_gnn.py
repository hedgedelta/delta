"""The graph network and its test, on invented companies."""
import json
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from hedgedelta import gnn


def invented(n=60, years=(2017, 2018, 2019), seed=1, strength=0.02):
    """Shares of an industry follow its leader one day later: only a model that sees the links can know."""
    rng = np.random.default_rng(seed)
    days = pd.bdate_range(f"{years[0]}-06-01", f"{years[-1]}-12-31")
    names = [f"S{i:02}" for i in range(n)]
    group = np.arange(n) % 12
    news = rng.normal(0, 1, (len(days), n))
    inside = rng.normal(0, 0.01, (len(days), n))
    for d in range(1, len(days)):
        inside[d] += strength * np.array([news[d - 1][group == g].mean() for g in group])
    inside[:, :] += 0  # news itself shows in how busy a share is
    close = 100 * np.exp(np.cumsum(inside, axis=0))
    rows = [(names[j], days[d], close[d, j] / (1 + inside[d, j]), close[d, j] * 1.01, close[d, j] * 0.98, close[d, j], close[d, j], 1e7 * np.exp(news[d, j]), 50.0) for d in range(len(days)) for j in range(n)]
    f = pd.DataFrame([("S00", "NSE", datetime(2018, 3, 1, 16), "Acquisition of S01"), ("S00", "BSE", datetime(2018, 3, 1, 16, 1), "Acquisition of S01")], columns=["ticker", "exchange", "announced_at", "text"])
    d = pd.DataFrame([("S02", days[200], "A", "BUY", 1e7), ("S03", days[201], "A", "SELL", 1e7), *((t, days[200], "CROWD", "BUY", 1.0) for t in names)], columns=["ticker", "date", "client", "side", "value"])
    return {"chosen": [(y, t) for y in years[1:] for t in names], "prices": pd.DataFrame(rows, columns=["ticker", "date", "open", "high", "low", "close", "plain", "turnover", "deliv_pct"]),
            "filings": f, "deals": d, "industry": {t: f"I{g}" for t, g in zip(names, group)}}


find = lambda text: {w: w for w in text.split() if w.startswith("S0")}  # noqa: E731


def test_a_filing_belongs_to_the_day_whose_next_morning_it_precedes():
    days = pd.DatetimeIndex(["2018-03-01", "2018-03-02", "2018-03-05"])  # Thursday, Friday, Monday
    at = ["2018-03-01 08:59", "2018-03-01 09:01", "2018-03-01 20:00", "2018-03-02 08:59", "2018-03-03 12:00", "2018-03-05 08:59", "2018-03-05 10:00", "2018-03-02"]
    assert list(gnn.owner(days, at)) == [-1, 0, 0, 0, 1, 1, 2, 1]


def test_nothing_from_the_future():
    got = invented(n=24)
    days, tickers, X, Y, names = gnn.features(got)
    d = 300
    late = {k: v.copy() if hasattr(v, "copy") else v for k, v in got.items()}
    late["prices"] = late["prices"].copy()
    after = late["prices"]["date"] > days[d]
    late["prices"].loc[after, ["open", "high", "low", "close", "plain", "turnover"]] *= np.random.default_rng(0).uniform(0.5, 2, (after.sum(), 6))
    assert np.array_equal(gnn.features(late)[2][:d + 1], X[:d + 1])
    p = got["prices"].set_index(["date", "ticker"]).loc[(days[d + 1], tickers[4])]
    assert Y[d, 4] == pytest.approx(p["plain"] / p["open"] - 1, abs=1e-5) and np.isnan(Y[-1]).all()
    i = days.get_loc("2018-03-01")
    assert X[i, 0, names.index("deal_1")] == pytest.approx(np.log(2)) and X[i - 1, 0, names.index("deal_1")] == 0  # told to both exchanges: once
    there = gnn.links(got, days, gnn.named(got["filings"], find))
    shares = [t for y, t in got["chosen"] if y == 2018]
    before, after = (gnn.graphs(there, got["industry"], shares, k) for k in (i, i + 1))
    assert before[2].sum() == 0 and after[2][0, 1] == after[2][1, 0] == 1 and after[0][0, 12] == 1 and after[0][0, 0] == 0
    k = 202
    assert gnn.graphs(there, {}, shares, k)[1][2, 3] == pytest.approx(1) if len(shares) > gnn.CROWD else True
    assert gnn.graphs(there, {}, shares, 201)[1][2, 3] == pytest.approx(0 if len(shares) > gnn.CROWD else 1 / 23) and gnn.graphs(there, {}, shares, k + 70)[1].sum() == 0


def test_the_slopes_are_right():
    rng = np.random.default_rng(0)
    X, A = rng.normal(size=(2, 7, 5)), rng.random((3, 7, 7))
    beat, ok = (rng.random((2, 7)) > 0.5).astype(float), rng.random((2, 7)) > 0.2
    net = gnn.Net(5, 3, 0, hidden=4, dtype="float64")
    g = net.backward(gnn.loss(net.forward(X, A), beat, ok)[1], A)
    assert set(g) == set(net.p)
    for k, w in net.p.items():
        for at in list(np.ndindex(w.shape))[:6]:
            old, out = w[at], []
            for e in (1e-6, -1e-6):
                w[at] = old + e
                out.append(gnn.loss(net.forward(X, A), beat, ok)[0])
            w[at] = old
            assert g[k][at] == pytest.approx((out[0] - out[1]) / 2e-6, abs=1e-6)


def test_the_graph_helps_where_links_matter(tmp_path, monkeypatch):
    for k, v in {"TEST_FROM": 2019, "SEEDS": 1, "EPOCHS": 8, "N": 60}.items():
        monkeypatch.setattr(gnn, k, v)
    told = []
    rows = gnn.run(tmp_path, lambda **k: told.append(k), invented(), find)
    by = {(r[0], r[1]): r for r in rows}
    assert len(rows) == 6 and by["all", "gnn"][6] > 0.2 and by["all", "no graph"][6] < 0.35 and by["all", "gnn, wrong links"][6] < 0.35 and by["all", "gnn"][11] > 5 and by["2019", "no graph"][10] is None
    monkeypatch.setattr(gnn, "teach", lambda *a: 1 / 0)
    assert [r[6] for r in gnn.run(tmp_path, got=invented(), find=find)] == [r[6] for r in rows]  # goes on from what is done
    with gnn.table(tmp_path) as con:
        assert con.execute("SELECT count(*), count(DISTINCT model), year(min(date)) FROM predictions").fetchone()[1:] == (3, 2019)


def test_chance_is_chance():
    rng = np.random.default_rng(3)
    s = gnn.score(rng.normal(size=(400, 100)), rng.normal(0, 0.01, (400, 100)), np.ones((400, 100), bool))
    r = gnn.summary("all", {"no graph": s}, 40000)[0]
    assert abs(r[6]) < 0.02 and abs(r[5] - 0.5) < 0.01 and abs(r[7]) < 3 and r[9] == pytest.approx(r[8] - gnn.COST)


def test_it_waits(tmp_path, monkeypatch):
    from hedgedelta import update

    root = tmp_path / "data"
    (root / "_cache").mkdir(parents=True)
    monkeypatch.setattr(update, "backfill_running", lambda: True)
    assert "full download" in gnn.ready(root) and not gnn.pending(root)
    monkeypatch.setattr(update, "backfill_running", lambda: False)
    monkeypatch.setattr(update, "backfill_finished", lambda: True)
    assert "catch-up" in gnn.ready(root)
    (root / "_cache" / "extra_state.json").write_text(json.dumps({"caught_up": True}))
    assert "database" in gnn.ready(root)
    gnn.note(root, now="x")
    assert gnn.pending(root) and gnn.state(root)["now"] == "x" and not gnn.busy(root)
    gnn.note(root, finished="2026-12-20T10:00:00")
    assert not gnn.pending(root)
