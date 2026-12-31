"""A suggested portfolio on the efficient frontier, for a sum and a risk appetite.

Nik, 30 Dec 2026: "can it be a AI powered portfolio? That it created a suggested portfolio of effective frontier based on risk? It should provide
excellent protfolio for suggestion as possible and as diverse as possible based on input".

How it is made, and why so:
- Candidates: the most traded shares the predictor ranks every evening (machine.json "now"), the best few of each sector, and ETFs for
  gold, silver, government bonds and the index, so that the money can sit outside shares too.
- Risk: daily returns of the last 2 years, their covariance shrunk to a steadier one (Ledoit and Wolf, 2004): a raw covariance of
  hundreds of shares over 500 days is mostly noise, and an optimiser loves noise.
- Return: a past average return is a poor guess of the next one, so it is not used. Each candidate earns the risk-free rate plus its
  beta times a market premium (CAPM), plus a small tilt from the predictor's rank today: at most +-4% a year, less than the gap the
  predictor showed in its own test (+12.0% against +8.8% a year for all shares, 2018 to 2026).
- Diversity: no share above a cap (tighter for low risk), no sector above the cap of the risk appetite, at least the number of
  holdings asked for, and a penalty on concentration so the weights spread out (as in DeMiguel et al. 2009 on norm-constrained portfolios).
- The frontier: the best expected return for each level of swing, from the least swing possible up. The pick is the point with the best
  return for each unit of swing (Sharpe) within the swing the risk appetite allows.
- Whole shares at the last close; what does not fit stays as cash.
Expected returns are a model's, not a promise; for research, not investment advice.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from .. import portfolio
from . import build

RF, PREMIUM, TILT = 0.065, 0.06, 0.04  # a year: treasury bills, the equity premium over them, the most the predictor may add or take
YEARS = 2
EACH_SECTOR = 6  # candidates from each sector, the best ranked
CAP = {"low": 0.06, "medium": 0.08, "high": 0.12}  # most in one share
COUNT = {"low": 20, "medium": 15, "high": 12}  # holdings, unless asked otherwise
TARGET = {"low": 0.10, "medium": 0.15, "high": 0.22}  # the swing a year aimed at: the point on the frontier
DIVERSIFIERS = {"GOLDBEES": "Gold", "SILVERBEES": "Silver", "LTGILTBEES": "Government bonds", "GILT5YBEES": "Government bonds",
                "EBBETF0431": "Government bonds", "EBBETF0433": "Government bonds", "NIFTYBEES": "Index", "JUNIORBEES": "Index"}
SAFE = ("Government bonds", "Gold", "Silver")  # what moves apart from shares
FLOOR = {"low": 0.25, "medium": 0.12, "high": 0.0}  # at least so much in them: diversity beyond shares, where the risk asks for it
ETF_CAP = {"Gold": 0.15, "Silver": 0.08, "Government bonds": 0.35, "Index": 0.25}  # a whole class, and so the most of it in a portfolio


def candidates(con, now: dict, ask_out: set[str]) -> list[dict]:
    """The best ranked shares of each sector, and the ETFs of other kinds of asset."""
    rows = con.execute("SELECT ticker, company_name, coalesce(sector, industry, 'Other') FROM companies WHERE ticker IN (SELECT unnest(?))", [list(now)]).fetchall()
    by: dict[str, list] = {}
    for t, n, s in rows:
        if t not in ask_out:
            by.setdefault(s, []).append({"ticker": t, "name": n, "sector": s, "rank": now[t][0], "kind": "Share"})
    out = []
    for s, xs in by.items():
        out += sorted(xs, key=lambda x: -x["rank"])[:EACH_SECTOR]
    names = dict(con.execute("SELECT ticker, company_name FROM companies WHERE ticker IN (SELECT unnest(?))", [list(DIVERSIFIERS)]).fetchall())
    out += [{"ticker": t, "name": names.get(t, t), "sector": c, "rank": None, "kind": "ETF"} for t, c in DIVERSIFIERS.items() if t in names and t not in ask_out]
    return out


def returns(con, tickers: list[str], start: date):
    import numpy as np
    import pandas as pd

    x = con.execute("""SELECT ticker, date, adj_close FROM daily_prices_adjusted WHERE ticker IN (SELECT unnest(?)) AND date >= ? AND adj_close > 0
        AND exchange = 'NSE' ORDER BY date""", [tickers, start]).df()
    p = x.pivot_table(index="date", columns="ticker", values="adj_close", aggfunc="last").sort_index()
    p = p.loc[:, p.notna().mean() >= 0.9].ffill()
    r = np.log(p).diff().iloc[1:]
    return r.dropna(axis=1, how="any"), p.iloc[-1]


def suggest(root: Path, amount: float, risk: str, count: int | None = None, avoid: list[str] | None = None) -> dict:
    import numpy as np
    from scipy.optimize import minimize
    from sklearn.covariance import LedoitWolf

    from . import machine

    if risk not in portfolio.RISKS:
        raise ValueError("Risk is low, medium or high")
    if not 10_000 <= amount <= 1e11:
        raise ValueError("An amount from ₹10,000")
    m = machine.result(root) or {}
    now = m.get("now")
    if not now:
        raise ValueError("The predictor has not ranked the shares yet; it does so after the papers are read. Try again in a few minutes.")
    most_vol, _, most_sector = portfolio.RISKS[risk]
    cap = CAP[risk]
    want = int(count or COUNT[risk])
    want = max(5, min(want, 40))
    cap = max(cap, 1.0 / want * 1.5)  # room enough for fewer holdings when fewer are asked for
    avoid_s = {a.lower() for a in (avoid or [])}
    con = build.market(root, 10)
    try:
        cands = candidates(con, now, set())
        cands = [c for c in cands if c["sector"].lower() not in avoid_s]
        r, last = returns(con, [c["ticker"] for c in cands], date.today() - timedelta(days=round(365.25 * YEARS)))
        sensex = con.execute("SELECT date, close FROM bse_index_prices WHERE index_name = ? AND date >= ? AND close > 0 ORDER BY date",
                             [portfolio.BENCHMARK, r.index[0]]).df().set_index("date")["close"]
    finally:
        con.close()
    cands = [c for c in cands if c["ticker"] in r.columns]
    if len(cands) < want:
        raise ValueError("Too few shares with two years of prices for this choice")
    tick = [c["ticker"] for c in cands]
    R = r[tick].to_numpy()
    n = len(tick)
    cov = LedoitWolf().fit(R).covariance_ * 252
    vol1 = np.sqrt(np.diag(cov))
    # beta to the Sensex from the same days
    b = np.log(sensex.reindex(r.index).ffill()).diff().to_numpy()
    ok = np.isfinite(b)
    vb = b[ok].var()
    beta = np.array([np.cov(R[ok, i], b[ok])[0, 1] / vb for i in range(n)]) if vb > 0 else np.ones(n)
    tilt = np.array([0.0 if c["rank"] is None else TILT * (c["rank"] - 50) / 50 for c in cands])
    mu = RF + np.clip(beta, 0, 2) * PREMIUM + tilt
    # caps: each holding, each sector (a kind of ETF counts as its own sector, with its own cap)
    upper = np.array([min(cap, ETF_CAP.get(c["sector"], 1)) if c["kind"] == "ETF" else cap for c in cands])
    sectors = sorted({c["sector"] for c in cands})
    S = np.array([[1.0 if c["sector"] == s else 0.0 for c in cands] for s in sectors])
    s_cap = np.array([ETF_CAP.get(s, most_sector) for s in sectors])
    floor = FLOOR[risk]
    safe = np.array([c["sector"] in SAFE for c in cands])

    def best(target: float | None, keep=None, spread: float = 0.0):
        """Weights over the candidates in `keep` (all if None): the most return, less a cost of concentration, for at most `target` swing;
        None: the least swing."""
        k = np.arange(n) if keep is None else np.asarray(keep)
        C, M, U, Sk = cov[np.ix_(k, k)], mu[k], upper[k].copy(), S[:, k]
        if U.sum() < 1:  # few names: let each hold enough to add up
            U = np.minimum(1.0, U * (1.0 / U.sum()) * 1.001)
        m_ = len(k)
        cons = [{"type": "eq", "fun": lambda w: w.sum() - 1, "jac": lambda w: np.ones(m_)},
                {"type": "ineq", "fun": lambda w: s_cap - Sk @ w, "jac": lambda w: -Sk}]
        g = safe[k]
        if floor > 0 and g.any() and U[g].sum() >= floor:
            cons.append({"type": "ineq", "fun": lambda w: g @ w - floor, "jac": lambda w: g.astype(float)})
        if target is None:
            f = lambda w: (w @ C @ w, 2 * C @ w)  # noqa: E731
        else:
            cons.append({"type": "ineq", "fun": lambda w: target ** 2 - w @ C @ w, "jac": lambda w: -2 * C @ w})
            f = lambda w: (-(M @ w) + spread * (w @ w), -M + 2 * spread * w)  # noqa: E731
        w0 = np.minimum(U, 1 / m_)
        w0 /= w0.sum()
        res = minimize(f, w0, jac=True, method="SLSQP", bounds=list(zip(np.zeros(m_), U)), constraints=cons, options={"maxiter": 500, "ftol": 1e-11})
        w = np.zeros(n)
        w[k] = np.clip(res.x, 0, None)
        return w / w.sum()

    stat = lambda w: (float(np.sqrt(w @ cov @ w)), float(mu @ w))  # noqa: E731
    # the frontier over all candidates, from the least swing to the most the caps allow
    w_min = best(None)
    v_min, _ = stat(w_min)
    frontier, v_top = [], v_min
    for v in np.linspace(v_min, max(most_vol, v_min * 1.05), 12):
        w = best(float(v))
        sv, sr = stat(w)
        if sv < v_top - 1e-4 or (frontier and sv - frontier[-1]["vol"] < 1e-3):
            continue  # the caps allow no more swing
        v_top = sv
        frontier.append({"vol": sv, "ret": sr, "in": sv <= most_vol + 1e-4})
    # the point of the risk appetite: low near the least swing, high at the most it allows
    target = min(TARGET[risk], most_vol, v_top)
    target = max(target, v_min)
    w_all = best(target, spread=0.02)
    keep = np.argsort(-w_all)[:want]  # the holdings that matter most there; then the weights once more over them alone
    keep = keep[w_all[keep] > 0]
    if floor > 0:  # the safe part needs room among the holdings kept: the best weighted of each kind of it
        for kind in SAFE:
            js = [j for j in range(n) if cands[j]["sector"] == kind]
            if js and not any(cands[j]["sector"] == kind for j in keep):
                keep = np.append(keep, max(js, key=lambda j: w_all[j]))
    v_k = max(target, stat(best(None, keep))[0])
    w = best(v_k, keep, spread=0.05)
    w = np.where(w >= 0.003, w, 0)
    w /= w.sum()
    # whole shares: each its whole number, then what is left goes, a share at a time, where the weight is furthest from its aim
    price = np.array([float(last[x]) for x in tick])
    shares = np.floor(amount * w / price)
    left = amount - (shares * price).sum()
    held = np.flatnonzero(w > 0)
    while held.size:
        gap = (amount * w - shares * price)[held]
        j = held[np.argmax(gap)]
        if price[j] > left or gap.max() <= 0:
            fits = held[price[held] <= left]
            if not fits.size:
                break
            j = fits[np.argmax((amount * w - shares * price)[fits])]
            if amount * w[j] - shares[j] * price[j] < -0.5 * price[j]:
                break
        shares[j] += 1
        left -= price[j]
    picks = [{**cands[i], "weight": float(shares[i] * price[i] / amount), "aim": float(w[i]), "price": float(price[i]), "shares": int(shares[i]),
              "cost": float(shares[i] * price[i]), "beta": float(beta[i]), "vol": float(vol1[i]), "expected": float(mu[i]), "tilt": float(tilt[i])}
             for i in np.argsort(-w) if shares[i] >= 1]
    put = sum(p["cost"] for p in picks)
    idx = [tick.index(p["ticker"]) for p in picks]
    wv = np.array([p["cost"] / amount for p in picks])
    real = np.zeros(n)
    real[idx] = wv
    v_real, r_real = stat(real)  # cash: no swing, earns treasury bills
    r_real += (1 - real.sum()) * RF
    by_sector: dict[str, float] = {}
    for p in picks:
        by_sector[p["sector"]] = by_sector.get(p["sector"], 0) + p["cost"] / amount
    # how these weights would have gone over the two years (the risk model saw them: a look, not a test)
    path = np.exp(np.cumsum(R[:, idx] @ wv[: len(idx)] if idx else np.zeros(len(R))))
    sx = sensex.reindex(r.index).ffill()
    line = [[str(d)[:10], float(path[k] * real.sum() + (1 - real.sum())), None, float(sx.iloc[k] / sx.dropna().iloc[0]) if np.isfinite(sx.iloc[k]) else None]
            for k, d in enumerate(r.index)][:: max(1, len(r) // 300)]
    return {"amount": amount, "risk": risk, "count": len(picks), "want": want, "cash": amount - put, "put": put,
            "expected": r_real, "vol": v_real, "sharpe": (r_real - RF) / v_real if v_real else None, "allowed_vol": most_vol,
            "effective": float(1 / (wv ** 2).sum() * (real.sum() ** 2)) if len(wv) else 0, "sectors": sorted(by_sector.items(), key=lambda x: -x[1]),
            "frontier": frontier, "min_vol": {"vol": v_min, "ret": stat(w_min)[1]}, "target": target, "picks": picks, "line": line, "as_of": str(r.index[-1])[:10],
            "assumptions": {"rf": RF, "premium": PREMIUM, "tilt": TILT, "years": YEARS, "cap": cap, "sector_cap": most_sector}}


if __name__ == "__main__":  # a look from the command line: python -m hedgedelta.research.suggest 1000000 medium
    import sys

    from .. import app

    x = suggest(app.data(), float(sys.argv[1]), sys.argv[2])
    print(json.dumps({k: v for k, v in x.items() if k not in ("line", "frontier")}, default=str, indent=1)[:4000])
