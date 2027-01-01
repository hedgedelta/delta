"""The portfolio optimiser in n dimensions (Papers and strategies): least risk, most return per risk, a surface over two weights."""
import numpy as np

from hedgedelta.research import optimise


def fake(monkeypatch, n=4):
    rng = np.random.default_rng(1)
    R = rng.normal(0.0004, 0.015, (500, n))
    cov = np.cov(R.T) * 252
    mu = np.array([0.10, 0.14, 0.18, 0.12][:n])
    cols = [f"S{i}" for i in range(n)]
    m = {"cols": cols, "mu": mu, "cov": cov, "R": R, "last": {c: 100.0 for c in cols}, "beta": np.ones(n), "rank": [50] * n, "info": {}}
    monkeypatch.setattr(optimise, "_model", lambda root, t: m)
    return cols


def test_points_sit_where_they_should(monkeypatch, tmp_path):
    cols = fake(monkeypatch)
    o = optimise.optimise(tmp_path, cols, {"S0": 50.0, "S1": 50.0}, "medium", cloud=600)
    p = o["points"]
    swings = [c[0] for c in o["cloud"]] + [v["swing"] for v in p.values()]
    assert p["least"]["swing"] <= min(swings) + 1e-6  # nothing is steadier than the least risk
    sharpes = [c[2] for c in o["cloud"]] + [v["sharpe"] for v in p.values()]
    assert p["best"]["sharpe"] >= max(sharpes) - 1e-3  # nothing pays more per risk
    for v in p.values():
        assert abs(sum(v["weights"].values()) - 1) < 1e-2 and max(v["weights"].values()) <= o["cap"] + 1e-6
    assert len(o["cloud"]) == 600 and "now" in p
    s = o["surface"]
    assert len(s["sharpe"]) == len(s["steps"]) and s["sharpe"][-1][-1] is None and s["sharpe"][0][0] is not None
    assert [r["ret"] for r in o["frontier"]] == sorted(r["ret"] for r in o["frontier"])


def test_one_share_is_refused(monkeypatch, tmp_path):
    fake(monkeypatch)
    try:
        optimise.optimise(tmp_path, ["S0"])
    except ValueError as e:
        assert "two shares" in str(e)
    else:
        raise AssertionError("one share should be refused")
