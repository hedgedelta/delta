"""The ideas of the papers as plain rules, tested on the 200 most traded NSE and BSE shares with the Lab's engine.

Each rule ranks the shares every month (21 trading days) from prices up to that evening and buys the best 20 at the next morning's price,
with 0.15% costs a trade. Beside each stands what 200 portfolios drawn by chance did on the same days, as the Lab always shows:
a rule only means something if it beats most of them. Past results; they do not say what comes next."""
from __future__ import annotations

import json
import warnings
import logging
import time
from datetime import date, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

YEARS, TOP, EVERY, PLACES, COST = 6, 200, 21, 20, 0.0015


def folder(root: Path) -> Path:
    from . import papers

    return papers.folder(root)


def results(root: Path) -> dict:
    try:
        return json.loads((folder(root) / "tested.json").read_text(encoding="utf-8"))["ideas"]
    except (OSError, ValueError, KeyError):
        return {}


def tested_on(root: Path) -> dict | None:
    try:
        x = json.loads((folder(root) / "tested.json").read_text(encoding="utf-8"))
        return {k: x[k] for k in ("at", "start", "end", "top", "every", "places", "cost")}
    except (OSError, ValueError, KeyError):
        return None


def scores(key: str, days, ask):
    """For each decision (row) and share (column), how much the rule likes it; NaN: not at all."""
    import numpy as np

    c = days.close.copy()
    for k in range(1, len(c)):  # a day without trading keeps the last price
        gone = np.isnan(c[k])
        c[k, gone] = c[k - 1, gone]
    lc = np.log(c)
    r = np.diff(lc, axis=0, prepend=np.nan)
    out = np.full((len(ask), c.shape[1]), np.nan)
    turn = np.full_like(c, np.nan)
    if key == "volume" and "turnover" in days.fields:
        turn[days.d, days.s] = days.values[:, days.fields.index("turnover")]
    for i, t in enumerate(ask):
        if t < 260:
            continue
        with np.errstate(invalid="ignore", divide="ignore"):
            if key == "momentum":
                out[i] = lc[t - 21] - lc[t - 252]
            elif key == "reversal":
                out[i] = -(lc[t] - lc[t - 5])
            elif key == "lowvol":
                out[i] = -np.nanstd(r[t - 62:t + 1], axis=0)
            elif key == "high52":
                out[i] = c[t] / np.nanmax(c[t - 251:t + 1], axis=0)
            elif key == "breakout":
                ma = np.nanmean(c[t - 199:t + 1], axis=0)
                out[i] = np.where(c[t] > ma, c[t] / ma - 1, np.nan)
            elif key == "quality":
                out[i] = (lc[t] - lc[t - 250]) / (np.nanstd(r[t - 249:t + 1], axis=0) * np.sqrt(250))
            elif key == "volume":
                busy = np.nanmean(turn[t - 9:t + 1], axis=0) / np.nanmean(turn[t - 119:t + 1], axis=0)
                rise = lc[t] - lc[t - 10]
                out[i] = np.where(rise > 0, busy, np.nan)
            elif key == "kalman":
                out[i] = kalman_slope(lc[t - 249:t + 1])
    return out


def kalman_slope(x):
    """The trend now of each column, from a local level and trend model (one noisy measurement a day), over its own swing.
    In Rust when delta's core is built (imc/native.py), else here in numpy; both give the same numbers."""
    import numpy as np

    from .. import native

    fast = native.kalman_slope(x)
    if fast is not None:
        return fast
    return kalman_slope_numpy(x)


def kalman_slope_numpy(x):
    import numpy as np

    n, m = x.shape
    q_level, q_trend, noise = 1e-5, 1e-7, 4e-4  # a trend that changes slowly under prices that are noisy
    level, trend = np.where(np.isfinite(x[0]), x[0], 0.0), np.zeros(m)
    P = np.tile(np.array([[1e-2, 0.0], [0.0, 1e-4]]), (m, 1, 1))
    F = np.array([[1.0, 1.0], [0.0, 1.0]])
    Q = np.diag([q_level, q_trend])
    for k in range(1, n):
        level, trend = level + trend, trend
        P = F @ P @ F.T + Q
        z = x[k]
        ok = np.isfinite(z)
        S = P[:, 0, 0] + noise
        K = P[:, :, 0] / S[:, None]
        y = np.where(ok, z - level, 0.0)
        level, trend = level + K[:, 0] * y, trend + K[:, 1] * y
        P = np.where(ok[:, None, None], P - K[:, :, None] * P[:, None, 0, :], P)
    swing = np.nanstd(np.diff(x, axis=0), axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        return trend / swing


def run(root: Path, told=lambda t: None, keys: list[str] | None = None) -> dict:
    """Test each idea; kept in tested.json. Done again when the market data is newer than the last test."""
    from . import papers
    from .lab import data, engine, store

    root = Path(root)
    end = date.today()
    start = end - timedelta(days=round(365.25 * YEARS))
    fields = ["open", "close", "turnover"]
    told("Loading the prices of the 200 most traded shares")
    days = store.load(root, fields, f"{start}", f"{end}", TOP)
    if days is None:
        days = data.Days(*data.load(root, fields, f"{start}", f"{end}", TOP, told=told), f"{start}")
    ask = engine.decisions(days, EVERY)
    out = {}
    warnings.filterwarnings("ignore", category=RuntimeWarning)  # empty windows of shares not yet listed: NaN, as meant
    for key in keys or list(papers.FAMILIES):
        told(f"Testing {papers.FAMILIES[key][0]}")
        p = scores(key, days, ask)
        if not np.isfinite_any(p):
            continue
        t = engine.test(days, ask, p, EVERY, PLACES, -1e9, COST)
        out[key] = {"year": t["mine"]["year"], "total": t["mine"]["total"], "sharpe": t["mine"]["sharpe"], "fall": t["mine"]["fall"], "swing": t["mine"]["swing"],
                    "all": t["all"]["year"], "sensex": (t["sensex"] or {}).get("year"), "better": t["luck"]["better"], "ic": t["said"].get("ic"),
                    "line": [[r[0], r[1], r[2], r[3]] for r in t["line"][::5]], "years": t["years"], "now": t["now"][:20]}
    x = {"at": time.strftime("%Y-%m-%d %H:%M"), "start": str(days.days[ask[0]]), "end": str(days.days[-1]), "top": TOP, "every": EVERY, "places": PLACES, "cost": COST, "ideas": out}
    (folder(root) / "tested.json").write_text(json.dumps(x), encoding="utf-8")
    return x


class np:  # the numpy helper the loop above needs, without importing numpy at the top
    @staticmethod
    def isfinite_any(a) -> bool:
        import numpy

        return bool(numpy.isfinite(a).any())
