"""The market at a glance and a portfolio optimiser in n dimensions, for the Papers and strategies page.

Nik, 1 Jan 2027: "Use these images to improve the Paper and Strategies page. And add stock market portfolio n dimensional plane,
and the main objective is to minimize risk and maximize profit." (a sector heat map, a portfolio dashboard, an exchange price board,
and a 3D surface of a cost over two inputs)

- heat(): every listed share's move over a day, a week, a month and a year, its market value and its sector; for the heat map and the tape.
- optimise(): a portfolio of n shares is a point in n dimensions (one weight for each share, adding up to 1). Each point has an expected
  return a year and a swing a year (the risk). Thousands of points drawn at random show the whole cloud; the efficient frontier is its
  upper edge, the least risk for each return. On it: the least risk, the best return per risk (Sharpe) and a balance for the chosen
  risk. A surface shows return per risk over two weights, the rest kept in the same proportions, as in the picture Nik sent.
  Expected return a year, as whatif.py and suggest.py judge it: treasury bills + beta to the Sensex x the market premium + a small tilt
  for the predictor's rank (a past average is a poor guess of the next year). Swing from two years of daily returns, covariance shrunk
  (Ledoit and Wolf). Long only, at most 40% in one share (all of it with two shares). For research, not investment advice.
"""
from __future__ import annotations

import threading
import time
from datetime import date, timedelta
from pathlib import Path

from .. import portfolio
from . import build, suggest

_kept: dict = {}
_lock = threading.Lock()
LAMBDA = {"low": 8.0, "medium": 4.0, "high": 2.0}  # how much risk counts against return in the balance: mu - lambda/2 * swing^2


def _keep(key, make, secs: float):
    with _lock:
        k = _kept.get(key)
        if k and time.time() - k[0] < secs:
            return k[1]
    v = make()
    with _lock:
        _kept[key] = (time.time(), v)
    return v


def heat(root: Path, most: int = 600) -> dict:
    """The largest `most` shares by market value: sector, value, price and moves; the last 40 closes of each for a small line."""
    def make():
        con = build.market(root, 30)
        try:
            rows = con.execute("""SELECT l.ticker, l.company_name, coalesce(l.sector, 'Other'), l.close, l.ret_1d, l.ret_1m, l.ret_1y, l.market_cap, l.date, l.pe
                FROM latest l WHERE l.instrument_type = 'Equity' AND l.market_cap > 0 AND l.close > 0 ORDER BY l.market_cap DESC LIMIT ?""", [most]).fetchall()
            ts = [r[0] for r in rows]
            last = max(r[8] for r in rows)
            lines = con.execute("""SELECT ticker, list(close ORDER BY date) FROM (SELECT ticker, date, close, row_number() OVER (PARTITION BY ticker ORDER BY date DESC) n
                FROM returns WHERE ticker IN (SELECT unnest(?)) AND date > ? AND close > 0) WHERE n <= 40 GROUP BY ticker""", [ts, last - timedelta(days=90)]).fetchall()
        finally:
            con.close()
        line = dict(lines)
        out = []
        for t, n, s, c, d1, m1, y1, cap, _, pe in rows:
            ln = line.get(t) or []
            w1 = (c / ln[-6] - 1) if len(ln) >= 6 and ln[-6] else None
            out.append({"t": t, "n": n, "s": s.replace("Media Entertainment & Publication", "Media, Entertainment & Publication").replace("Oil Gas & Consumable Fuels", "Oil, Gas & Consumable Fuels"),
                        "p": round(c, 2), "d": d1, "w": w1, "m": m1, "y": y1, "cap": cap / 1e7, "pe": pe, "l": [round(v, 2) for v in ln]})
        return {"on": str(last), "shares": out}

    return _keep(("heat", most), make, 600)


def _model(root: Path, tickers: tuple[str, ...]):
    """Expected return a year, covariance a year, daily returns and last prices of these shares, kept ten minutes."""
    def make():
        import numpy as np
        from sklearn.covariance import LedoitWolf

        from . import machine

        now = (machine.result(root) or {}).get("now") or {}
        con = build.market(root, 30)
        try:
            start = date.today() - timedelta(days=round(365.25 * 2))
            r, last = suggest.returns(con, list(tickers), start)
            sensex = con.execute("SELECT date, close FROM bse_index_prices WHERE index_name = ? AND date >= ? AND close > 0 ORDER BY date",
                                 [portfolio.BENCHMARK, start]).df().groupby("date")["close"].last()
            info = {t: (n, s) for t, n, s in con.execute("SELECT ticker, company_name, coalesce(sector, industry, 'Other') FROM companies WHERE ticker IN (SELECT unnest(?))",
                                                         [list(tickers)]).fetchall()}
        finally:
            con.close()
        cols = [t for t in tickers if t in r.columns]
        R = r[cols].to_numpy()
        cov = LedoitWolf().fit(R).covariance_ * 252
        b = np.log(sensex.reindex(r.index).ffill()).diff().to_numpy()
        ok = np.isfinite(b)
        vb = b[ok].var() if ok.sum() > 20 else 0
        beta = np.array([np.cov(R[ok, i], b[ok])[0, 1] / vb for i in range(len(cols))]) if vb > 0 else np.ones(len(cols))
        rank = [(now.get(t) or [None])[0] for t in cols]
        mu = suggest.RF + np.clip(beta, 0, 2) * suggest.PREMIUM + np.array([0.0 if k is None else suggest.TILT * (k - 50) / 50 for k in rank])
        return {"cols": cols, "mu": mu, "cov": cov, "R": R, "last": {t: float(last[t]) for t in cols}, "beta": beta, "rank": rank, "info": info}

    return _keep(("model", tickers), make, 600)


def optimise(root: Path, tickers: list[str], worth: dict | None = None, risk: str = "medium", axes: list[str] | None = None, cloud: int = 2500) -> dict:
    """The cloud, the frontier, the best points and a surface over two weights, for these shares."""
    import numpy as np
    from scipy.optimize import minimize

    tickers = list(dict.fromkeys(t for t in tickers if t and not portfolio.is_fund(t)))[:40]
    if len(tickers) < 2:
        raise ValueError("At least two shares are needed: a portfolio of one share has nowhere to move.")
    m = _model(root, tuple(sorted(tickers)))
    cols, mu, cov, R = m["cols"], m["mu"], m["cov"], m["R"]
    n = len(cols)
    if n < 2:
        raise ValueError("Too few of these shares have two years of prices.")
    gone = [t for t in tickers if t not in cols]
    cap = 1.0 if n == 2 else 0.6 if n <= 4 else max(0.4, 1.0 / n)
    lam = LAMBDA.get(risk, 4.0)
    year = min(252, len(R))

    def judge(w) -> dict:
        w = np.asarray(w, float)
        e, s = float(mu @ w), float(np.sqrt(max(w @ cov @ w, 1e-12)))
        path = R @ w
        grow = np.exp(np.cumsum(path))
        return {"weights": {t: round(float(x), 4) for t, x in zip(cols, w) if x > 5e-4}, "expected": e, "swing": s, "sharpe": (e - suggest.RF) / s,
                "past_year": float(np.expm1(path[-year:].sum())), "past_two": float(np.expm1(path.sum())), "worst_fall": float((grow / np.maximum.accumulate(grow) - 1).min())}

    bounds, one = [(0.0, cap)] * n, [{"type": "eq", "fun": lambda w: w.sum() - 1}]
    w0 = np.full(n, 1.0 / n)

    def solve(f, extra=()):
        r = minimize(f, w0, method="SLSQP", bounds=bounds, constraints=one + list(extra), options={"maxiter": 400, "ftol": 1e-10})
        w = np.clip(r.x, 0, cap)
        return w / w.sum()

    least = solve(lambda w: w @ cov @ w)
    best = solve(lambda w: -(mu @ w - suggest.RF) / np.sqrt(w @ cov @ w + 1e-12))
    balance = solve(lambda w: -(mu @ w - lam / 2 * (w @ cov @ w)))
    # the highest return the cap allows: the best shares filled to the cap in turn
    top = np.zeros(n)
    left = 1.0
    for i in np.argsort(-mu):
        top[i] = min(cap, left)
        left -= top[i]
        if left <= 1e-9:
            break
    lo, hi = float(mu @ least), float(mu @ top)
    frontier = []
    for target in np.linspace(lo, hi, 24):
        w = solve(lambda w: w @ cov @ w, [{"type": "eq", "fun": lambda w, t=target: mu @ w - t}])
        frontier.append({"ret": float(mu @ w), "vol": float(np.sqrt(w @ cov @ w))})

    rng = np.random.default_rng(7)
    W = np.empty((0, n))
    for _ in range(40):  # drawn until there are enough within the cap
        d = rng.dirichlet(np.full(n, 0.7), cloud * 2)
        W = np.vstack([W, d[(d <= cap + 1e-9).all(axis=1)]])[:cloud]
        if len(W) >= cloud:
            break
    ret = W @ mu
    vol = np.sqrt(np.einsum("ij,jk,ik->i", W, cov, W))
    pts = [[round(float(v), 4), round(float(r), 4), round(float((r - suggest.RF) / v), 3)] for v, r in zip(vol, ret)]

    points = {"least": judge(least), "best": judge(best), "balance": judge(balance), "equal": judge(w0)}
    now_w = None
    if worth:
        tot = sum(v for t, v in worth.items() if t in cols)
        if tot > 0:
            now_w = np.array([worth.get(t, 0.0) / tot for t in cols])
            points["now"] = judge(now_w)

    # the surface: two weights across, the rest in the proportions of the best portfolio (or equal, when it holds none of them)
    base = now_w if now_w is not None else best
    if axes and all(a in cols for a in axes[:2]) and axes[0] != axes[1]:
        a, b = cols.index(axes[0]), cols.index(axes[1])
    else:
        a, b = [int(i) for i in np.argsort(-base)[:2]]
    rest = np.array([0.0 if i in (a, b) else base[i] for i in range(n)])
    rest = rest / rest.sum() if rest.sum() > 1e-9 else np.array([0.0 if i in (a, b) else 1.0 for i in range(n)]) / max(1, n - 2)
    if n == 2:
        rest = np.zeros(n)
    steps = np.linspace(0, 1, 41)
    z_sharpe, z_ret, z_vol = [], [], []
    for x in steps:
        rs, rr, rv = [], [], []
        for y in steps:
            if x + y > 1 + 1e-9:
                rs.append(None); rr.append(None); rv.append(None)
                continue
            w = rest * (1 - x - y)
            w[a] += x
            w[b] += y
            if n == 2 and abs(w.sum() - 1) > 1e-6:
                w = w / w.sum() if w.sum() > 0 else w
            e, s = float(mu @ w), float(np.sqrt(max(w @ cov @ w, 1e-12)))
            rs.append(round((e - suggest.RF) / s, 4)); rr.append(round(e, 5)); rv.append(round(s, 5))
        z_sharpe.append(rs); z_ret.append(rr); z_vol.append(rv)

    names = {t: (m["info"].get(t) or (t, ""))[0] for t in cols}
    return {"shares": [{"t": t, "n": names[t], "sector": (m["info"].get(t) or ("", "Other"))[1], "expected": float(mu[i]), "swing": float(np.sqrt(cov[i, i])),
                        "beta": float(m["beta"][i]), "rank": m["rank"][i], "price": m["last"][t]} for i, t in enumerate(cols)],
            "gone": gone, "cap": cap, "risk": risk, "rf": suggest.RF, "cloud": pts, "frontier": frontier, "points": points,
            "corr": [[round(float(cov[i, j] / np.sqrt(cov[i, i] * cov[j, j])), 3) for j in range(n)] for i in range(n)],
            "surface": {"x": cols[a], "y": cols[b], "steps": [round(float(s), 3) for s in steps], "sharpe": z_sharpe, "expected": z_ret, "swing": z_vol}}


def for_page(root: Path, user: str | None, name: str = "", tickers: str = "", risk: str = "medium", axes: str = "") -> dict:
    """A portfolio of the user's, by name, or shares given; with neither, the user's first portfolio or else the predictor's top ten."""
    from . import folio, machine

    ax = [a for a in axes.split(",") if a][:2]
    label, worth, amount = "", None, 1_000_000.0
    if tickers and tickers != "*":
        ts = [t.strip().upper() for t in tickers.split(",") if t.strip()]
        label = "Your pick"
    else:
        mine = folio.mine(root, user) if user and tickers != "*" else []
        pick = next((p for p in mine if p["name"] == name), mine[0] if mine else None)
        if pick:
            p = folio._load(folio._user(user), pick["name"])
            ts = [h["ticker"] for h in p["holdings"]]
            info = heat(root)["shares"]
            price = {s["t"]: s["p"] for s in info}
            worth = {h["ticker"]: h["shares"] * price.get(h["ticker"], h["price"]) for h in p["holdings"]}
            label, amount, risk = pick["name"], float(sum(worth.values()) or pick["amount"]), (risk if name else (p.get("risk") or risk))
        else:
            now = (machine.result(root) or {}).get("now") or {}
            ts = [t for t, _ in sorted(now.items(), key=lambda kv: -(kv[1][0] or 0))[:10]]
            label = "The predictor's top ten"
    out = optimise(root, ts, worth, risk, ax)
    out.update(label=label, amount=amount, portfolios=[p["name"] for p in (folio.mine(root, user) if user else [])])
    return out
