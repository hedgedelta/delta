"""The Rust core must give the numbers its numpy twins give."""
from types import SimpleNamespace as NS

import numpy as np
import pytest

from hedgedelta import native
from hedgedelta.research import strategies
from hedgedelta.research.lab import engine

pytestmark = pytest.mark.skipif(not native.on(), reason="delta's Rust core is not built (delta-admin native)")


def test_kalman_slope_matches_numpy():
    rng = np.random.default_rng(1)
    x = np.cumsum(rng.normal(0, 0.02, (250, 120)), 0) + 5
    x[rng.random(x.shape) < 0.05] = np.nan
    x[:, 3] = np.nan        # a share never traded
    x[:10, 5] = np.nan      # one listed late
    with np.errstate(all="ignore"), pytest.warns(RuntimeWarning):
        a = strategies.kalman_slope_numpy(x)
    b = native.kalman_slope(x)
    assert np.array_equal(np.isnan(a), np.isnan(b))
    assert np.allclose(a[np.isfinite(a)], b[np.isfinite(b)], rtol=1e-9, atol=1e-12)


def test_lab_trade_matches_numpy():
    rng = np.random.default_rng(3)
    D, S = 900, 60
    c = np.exp(np.cumsum(rng.normal(0, 0.02, (D, S)), 0)) * 100
    o = c * np.exp(rng.normal(0, 0.005, (D, S)))
    c[rng.random(c.shape) < 0.03] = np.nan
    o[np.isnan(c)] = np.nan
    c[:300, :5] = np.nan; o[:300, :5] = np.nan           # listed late
    c[600:, 40:45] = np.nan; o[600:, 40:45] = np.nan     # stopped trading
    days = NS(close=c, open=o, days=list(range(D)))
    ask = list(range(260, D - 1, 21))
    picks = rng.integers(-1, S, (25, len(ask), 10))
    with np.errstate(all="ignore"):
        a = engine.trade_numpy(days, ask, picks, 0.0015)
    b = engine.trade(days, ask, picks, 0.0015)
    assert np.array_equal(np.isnan(a[0]), np.isnan(b[0]))
    ok = np.isfinite(a[0])
    assert np.allclose(a[0][ok], b[0][ok], rtol=1e-10)
    assert np.allclose(a[1], b[1]) and np.allclose(a[2], b[2]) and a[3] == b[3]
