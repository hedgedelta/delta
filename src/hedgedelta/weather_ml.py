"""Machine learning and deep learning forecasts for the Weather screen: a month's average temperature and its rain, up to 5 years ahead.

Learned from NASA POWER's daily record of the place since 1981, month by month. Each month is told as its difference from the usual
value of that calendar month (an anomaly); the models learn how such differences carry on and how they drift over the years.
- ML: gradient-boosted trees (scikit-learn), three of them for the 10th, 50th and 90th percentile, so that each figure has a range.
- DL: a small LSTM network (PyTorch) that reads the last 36 months and gives the same three percentiles.
Both are tested on the last two full years, which they did not see, next to the usual month as the plain guess to beat."""
from __future__ import annotations

import json
import math
import time
from datetime import date, datetime, timedelta

from . import app

LOOK = 36  # months the network reads
AHEAD = 72  # months ahead: the rest of this year and 5 full years
SECONDS = (25, 35)  # the longest the network trains: for the test, then on all of it
QS = (0.1, 0.5, 0.9)
WHAT = ("temp", "rain")
FIRST = date(1981, 1, 1)


# --------------------------------------------------------------------------- the record, by month
def history(p: dict) -> list[tuple[int, int, float, float]]:
    """[(year, month, average °C, rain mm)] of every full month since 1981."""
    from . import weather

    last = date.today() - timedelta(days=4)
    where = f"{p['lat']:.2f}_{p['lon']:.2f}"

    def fetch():
        got = weather._get("https://power.larc.nasa.gov/api/temporal/daily/point",
                           {"parameters": "T2M,PRECTOTCORR", "community": "AG", "latitude": f"{p['lat']:.4f}", "longitude": f"{p['lon']:.4f}",
                            "start": f"{FIRST:%Y%m%d}", "end": f"{last:%Y%m%d}", "format": "JSON"}, "NASA POWER", timeout=300)
        return got["properties"]["parameter"]

    got = weather._kept(f"history_{where}", 7, fetch)
    by: dict[tuple[int, int], list] = {}
    for d, t in got["T2M"].items():
        r = got["PRECTOTCORR"].get(d, -999)
        if t is None or t < -900 or r is None or r < -900:
            continue
        day = datetime.strptime(d, "%Y%m%d").date()
        by.setdefault((day.year, day.month), []).append((t, r))
    out = []
    for (y, m), xs in sorted(by.items()):
        if len(xs) >= 25:
            out.append((y, m, sum(t for t, _ in xs) / len(xs), sum(r for _, r in xs) * _days(y, m) / len(xs)))
    while out and (out[-1][0], out[-1][1]) == (last.year, last.month) and last.day < 25:  # this month is not over
        out.pop()
    return out


def _days(y: int, m: int) -> int:
    return ((date(y + m // 12, m % 12 + 1, 1)) - date(y, m, 1)).days


# --------------------------------------------------------------------------- features
def _series(rows):
    """Temperature as it is, rain on a log scale: it is never below 0 and a wet month can be ten times a dry one."""
    import numpy as np

    return {"temp": np.array([r[2] for r in rows]), "rain": np.log1p(np.array([r[3] for r in rows]))}, [r[1] for r in rows], [r[0] + (r[1] - 0.5) / 12 for r in rows]


def _usual(x, months, upto: int, years: int = 15):
    """The usual value of each calendar month over the last 15 years before `upto`, and none after: recent enough to hold the warming."""
    import numpy as np

    lo = max(0, upto - 12 * years)
    return np.array([x[[i for i in range(lo, upto) if months[i] == m]].mean() for m in range(1, 13)])


def _pairs(a, months, years, origins, horizons=range(1, AHEAD + 1)):
    """One row for each (last month known, months ahead): what the trees and the network learn from."""
    import numpy as np

    feats, target, seqs, idx = [], [], [], []
    n = len(a)
    for t in origins:
        if t < LOOK - 1:
            continue
        last12 = a[t - 11:t + 1]
        seq = a[t - LOOK + 1:t + 1]
        for h in horizons:
            m = (months[t] - 1 + h) % 12 + 1
            year = years[t] + h / 12
            feats.append([h, math.sin(2 * math.pi * m / 12), math.cos(2 * math.pi * m / 12), year, *last12, last12[-3:].mean(), last12.mean()])
            seqs.append(seq)
            target.append(a[t + h] if t + h < n else np.nan)
            idx.append((t, h))
    return np.array(feats), np.array(seqs), np.array(target), idx


# --------------------------------------------------------------------------- ML: gradient-boosted trees
def _trees(X, y):
    from sklearn.ensemble import HistGradientBoostingRegressor

    return [HistGradientBoostingRegressor(loss="quantile", quantile=q, max_iter=300, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=40, random_state=7).fit(X, y) for q in QS]


def _trees_say(models, X):
    import numpy as np

    out = np.stack([m.predict(X) for m in models], axis=1)
    return np.sort(out, axis=1)  # the 10th never above the 50th


# --------------------------------------------------------------------------- DL: a small LSTM
def _net(S, X, y, seconds: float = 40):
    import numpy as np
    import torch
    from torch import nn

    torch.manual_seed(7)
    np.random.seed(7)

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.lstm = nn.LSTM(1, 32, batch_first=True)
            self.head = nn.Sequential(nn.Linear(32 + 3, 64), nn.ReLU(), nn.Linear(64, len(QS)))

        def forward(self, seq, f):
            _, (h, _) = self.lstm(seq.unsqueeze(-1))
            return self.head(torch.cat([h[-1], f], dim=1))

    side = lambda X: np.stack([X[:, 0] / AHEAD, X[:, 1], X[:, 2]], axis=1)  # noqa: E731  # no year: a network drifts when it runs past the years it knows
    seq, f, target = (torch.tensor(v, dtype=torch.float32) for v in (S, side(X), y))
    scale = float(target.std()) or 1.0
    net, qs = Net(), torch.tensor(QS)
    opt = torch.optim.Adam(net.parameters(), lr=3e-3)
    start, n = time.monotonic(), len(target)
    for epoch in range(40):
        order = torch.randperm(n)
        for i in range(0, n, 512):
            b = order[i:i + 512]
            out = net(seq[b] / scale, f[b])
            err = (target[b] / scale).unsqueeze(1) - out
            loss = torch.maximum(qs * err, (qs - 1) * err).mean()  # the pinball loss: one output for each percentile
            opt.zero_grad()
            loss.backward()
            opt.step()
        if time.monotonic() - start > seconds:
            break

    def say(S2, X2):
        with torch.no_grad():
            out = net(torch.tensor(S2, dtype=torch.float32) / scale, torch.tensor(side(X2), dtype=torch.float32)).numpy() * scale
        return np.sort(out, axis=1)

    return say


# --------------------------------------------------------------------------- test, then forecast
def run(rows, test_years: int = 2) -> dict:
    """Train on everything before the last `test_years` full years and test on them; then train on all of it and look AHEAD months ahead."""
    import numpy as np

    x, months, years = _series(rows)
    n = len(rows)
    last_full = max(i for i in range(n) if months[i] == 12)
    cut = last_full - 12 * test_years  # the last December the test may know
    out = {"months": n, "since": f"{rows[0][0]}-{rows[0][1]:02d}", "test": [rows[cut + 1][0], rows[last_full][0]], "ahead": [], "check": {}}
    for what in WHAT:
        series = x[what]
        # the test: learn from months up to `cut`, predict the 24 months after it
        usual = _usual(series, months, cut + 1)
        a = series - usual[np.array(months) - 1]
        Xa, Sa, ya, ia = _pairs(a, months, years, range(LOOK - 1, cut + 1))
        ok = [k for k, (t, h) in enumerate(ia) if t + h <= cut]  # nothing from the test years
        Xt, St, _, _ = _pairs(a, months, years, [cut], range(1, 12 * test_years + 1))
        trees = _trees(Xa[ok], ya[ok])
        net = _net(Sa[ok], Xa[ok], ya[ok], seconds=SECONDS[0])
        back = (lambda v, m: v + usual[m - 1]) if what == "temp" else (lambda v, m: np.expm1(v + usual[m - 1]))
        seen = [rows[cut + h][2] if what == "temp" else rows[cut + h][3] for h in range(1, 12 * test_years + 1)]
        mo = [months[cut + h] for h in range(1, 12 * test_years + 1)]
        res = {}
        for name, said in (("ml", _trees_say(trees, Xt)), ("dl", net(St, Xt))):
            got = [[float(back(v, m)) for v in row] for row, m in zip(said, mo)]
            res[name] = {"error": float(np.mean([abs(g[1] - s) for g, s in zip(got, seen)])), "inside": int(sum(g[0] <= s <= g[2] for g, s in zip(got, seen)))}
        res["usual"] = {"error": float(np.mean([abs(float(back(0.0, m)) - s) for m, s in zip(mo, seen)]))}
        res["n"] = len(seen)
        out["check"][what] = res

        # the forecast: learn from all of it
        usual = _usual(series, months, n)
        a = series - usual[np.array(months) - 1]
        pairs = _pairs(a, months, years, range(LOOK - 1, n))
        ok = [k for k, (t, h) in enumerate(pairs[3]) if t + h < n]
        trees = _trees(pairs[0][ok], pairs[2][ok])
        net = _net(pairs[1][ok], pairs[0][ok], pairs[2][ok], seconds=SECONDS[1])
        Xf, Sf, _, _ = _pairs(a, months, years, [n - 1])
        mo = [(months[n - 1] - 1 + h) % 12 + 1 for h in range(1, AHEAD + 1)]
        ml, dl = _trees_say(trees, Xf), net(Sf, Xf)
        for h in range(AHEAD):
            if len(out["ahead"]) <= h:
                y0, m0 = rows[-1][0], rows[-1][1]
                out["ahead"].append({"year": y0 + (m0 - 1 + h + 1) // 12, "month": mo[h]})
            out["ahead"][h][what] = {"ml": [float(back(v, mo[h])) for v in ml[h]], "dl": [float(back(v, mo[h])) for v in dl[h]], "usual": float(back(0.0, mo[h]))}
    return out


def forecast(p: dict) -> dict:
    """Trained once a week for a place, and kept in data/weather."""
    from . import weather

    where = f"{p['lat']:.2f}_{p['lon']:.2f}"
    return weather._kept(f"learned_{where}", 7, lambda: run(history(p)))


def ready() -> str | None:
    """None, or why the models cannot run here."""
    try:
        import sklearn  # noqa: F401
        import torch  # noqa: F401
    except ImportError as e:
        return f"{e.name} is not installed: .venv\\Scripts\\python -m pip install scikit-learn torch --index-url https://download.pytorch.org/whl/cpu"
    return None
