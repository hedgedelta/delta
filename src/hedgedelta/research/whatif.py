"""What if: take out the weakest holdings of a portfolio and put the same money into suggested shares instead.

Nik, 30 Dec 2026: "do research if-else: if i remove the worst performing stocks and add some other stocks (Suggested) what can be achieved.
Store all these calculations in database. so that it opens super fast when clicked."

How it is worked out, and why so:
- Weakest: each holding is scored on its last year (its return) and on the predictor's rank today (where it stands among the shares the
  predictor ranks each evening, 0 to 100). The weakest are those low on both: a share that fell but that the predictor ranks high is not
  thrown out on its past alone.
- Replacements: for each one taken out, the best-ranked share of the same sector that the portfolio does not hold, so the mix of sectors
  stays as it was; and in a second set, the best-ranked shares of any sector that move least with what is kept (lowest correlation).
- The same money: what a weak holding is worth today goes into its replacement. Nothing is added or taken out.
- Each mix is judged the way suggest.py judges one: expected return a year = treasury bills + beta to the Sensex times the market premium
  + a small tilt for the predictor's rank (CAPM; a past average is a poor guess of the next year); swing a year from two years of daily
  returns with a shrunk covariance (Ledoit and Wolf); and how the mix would have done over the last year and two, kept at these weights.
  The look back is hindsight: the replacements were chosen with today's ranks.
For research, not investment advice.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from .. import portfolio
from . import build, suggest

YEARS = 2


AHEAD = [("1 week", 7), ("1 month", 30), ("3 months", 91), ("6 months", 182), ("1 year", 365), ("2 years", 730), ("3 years", 1096), ("5 years", 1826)]


def ahead(worth: float, expected: float, swing: float) -> list[dict]:
    """What the same holdings may be worth from today on: the middle of the likely outcomes and the band 8 times in 10 fall in.
    A share price moves like a random walk with a drift (lognormal): the drift is the expected return a year, the spread grows with
    the square root of time. A model's spread, not a promise; a crash beyond the last two years' swings is not in it."""
    import math

    out = []
    for label, days in AHEAD:
        y = days / 365.25
        mid = (math.log1p(expected) - swing ** 2 / 2) * y
        wide = 1.2816 * swing * math.sqrt(y)  # 10% and 90%
        out.append({"label": label, "days": days, "mid": worth * math.exp(mid), "low": worth * math.exp(mid - wide), "high": worth * math.exp(mid + wide),
                    "gain": worth * (math.exp(mid) - 1), "chance_up": 0.5 * (1 + math.erf(mid / (swing * math.sqrt(y) * math.sqrt(2)))) if swing else None})
    return out


def research(root: Path, hold: list[dict]) -> dict:
    import numpy as np
    from sklearn.covariance import LedoitWolf

    from . import machine

    now = (machine.result(root) or {}).get("now") or {}
    if not now:
        raise ValueError("The predictor has not ranked the shares yet; it does so each evening after the papers are read.")
    held = [h["ticker"] for h in hold if not portfolio.is_fund(h["ticker"])]
    if len(held) < 2:
        raise ValueError("A portfolio of at least two shares is needed to try taking some out.")
    con = build.market(root, 10)
    try:
        info = {t: (n, s) for t, n, s in con.execute("SELECT ticker, company_name, coalesce(sector, industry, 'Other') FROM companies WHERE ticker IN (SELECT unnest(?))",
                                                     [held]).fetchall()}
        cands = [c for c in suggest.candidates(con, now, set(held)) if c["kind"] == "Share"]
        start = date.today() - timedelta(days=round(365.25 * YEARS))
        r, last = suggest.returns(con, held + [c["ticker"] for c in cands], start)
        sensex = con.execute("SELECT date, close FROM bse_index_prices WHERE index_name = ? AND date >= ? AND close > 0 ORDER BY date",
                             [portfolio.BENCHMARK, start]).df().set_index("date")["close"]
    finally:
        con.close()
    held = [t for t in held if t in r.columns]
    cands = [c for c in cands if c["ticker"] in r.columns]
    if len(held) < 2:
        raise ValueError("Too few of these shares have two years of prices to try this.")
    shares = {h["ticker"]: h["shares"] for h in hold}
    worth = {t: shares[t] * float(last[t]) for t in held}
    total = sum(worth.values())

    cols = list(r.columns)
    R = r.to_numpy()
    cov = LedoitWolf().fit(R).covariance_ * 252
    b = np.log(sensex.reindex(r.index).ffill()).diff().to_numpy()
    ok = np.isfinite(b)
    vb = b[ok].var()
    beta = np.array([np.cov(R[ok, i], b[ok])[0, 1] / vb for i in range(len(cols))]) if vb > 0 else np.ones(len(cols))
    rank = {t: (now.get(t) or [None])[0] for t in cols}
    mu = suggest.RF + np.clip(beta, 0, 2) * suggest.PREMIUM + np.array([0.0 if rank[t] is None else suggest.TILT * (rank[t] - 50) / 50 for t in cols])
    year = min(252, len(R))
    past1 = {t: float(np.expm1(R[-year:, cols.index(t)].sum())) for t in cols}

    def judge(w: dict) -> dict:
        v = np.zeros(len(cols))
        for t, x in w.items():
            v[cols.index(t)] = x / total
        path = R @ v
        return {"expected": float(mu @ v), "swing": float(np.sqrt(v @ cov @ v)), "sharpe": float((mu @ v - suggest.RF) / np.sqrt(v @ cov @ v)),
                "past_year": float(np.expm1(path[-year:].sum())), "past_two": float(np.expm1(path.sum())),
                "worst_fall": float((np.exp(np.cumsum(path)) / np.maximum.accumulate(np.exp(np.cumsum(path))) - 1).min())}

    # the weakest: low on the last year and on today's rank, each as a place among the holdings
    order_r = sorted(held, key=lambda t: past1[t])
    order_k = sorted(held, key=lambda t: rank[t] if rank[t] is not None else 50)
    score = {t: order_r.index(t) + order_k.index(t) for t in held}
    # only shares the predictor ranks may be taken out: an ETF of gold or bonds is there to steady the rest, not to be judged as a share
    weakest = [t for t in sorted(held, key=lambda t: score[t]) if rank[t] is not None] + [t for t in held if rank[t] is None]
    can_go = [t for t in weakest if rank[t] is not None]
    rows = [{"ticker": t, "name": info.get(t, (t, ""))[0], "sector": info.get(t, ("", "Other"))[1], "worth": worth[t], "past_year": past1[t],
             "rank": rank[t], "weak": i if rank[t] is not None else None} for i, t in enumerate(weakest)]

    def same_sector(out: list[str], keep: list[str]) -> dict[str, dict]:
        taken, picks = set(keep), {}
        for t in out:
            s = info.get(t, ("", "Other"))[1]
            fits = [c for c in cands if c["ticker"] not in taken and float(last[c["ticker"]]) <= worth[t]]  # the money buys at least one share
            pool = sorted([c for c in fits if c["sector"] == s], key=lambda c: -c["rank"]) or sorted(fits, key=lambda c: -c["rank"])
            if pool:
                picks[t] = pool[0]
                taken.add(pool[0]["ticker"])
        return picks

    def apart(out: list[str], keep: list[str]) -> dict[str, dict]:
        """The best ranked shares that move least with what is kept: of the top quarter by rank, the lowest correlation."""
        corr = np.corrcoef(R.T)
        kept_i = [cols.index(t) for t in keep]
        top = sorted(cands, key=lambda c: -c["rank"])[: max(20, len(cands) // 4)]
        taken, picks = set(keep), {}
        for t in out:
            pool = [c for c in top if c["ticker"] not in taken and float(last[c["ticker"]]) <= worth[t]]
            if not pool:
                break
            c = min(pool, key=lambda c: float(np.mean([corr[cols.index(c["ticker"]), i] for i in kept_i])) - 0.002 * c["rank"])
            picks[t] = c
            taken.add(c["ticker"])
        return picks

    base = judge(worth)
    base["ahead"] = ahead(total, base["expected"], base["swing"])
    tries = []
    for k in range(1, min(3, len(can_go), len(held) - 1) + 1):
        out = can_go[:k]
        keep = [t for t in held if t not in out]
        for how, pick in (("Same sector, best ranked", same_sector), ("Any sector, moves least with the rest", apart)):
            picks = pick(out, keep)
            if len(picks) < len(out):
                continue
            w = {t: worth[t] for t in keep}
            for t in out:
                w[picks[t]["ticker"]] = w.get(picks[t]["ticker"], 0) + worth[t]
            j = judge(w)
            j["ahead"] = ahead(total, j["expected"], j["swing"])
            tries.append({"take_out": k, "how": how, "swaps": [{"out": t, "out_name": info.get(t, (t,))[0], "in": picks[t]["ticker"], "in_name": picks[t]["name"],
                                                                 "in_sector": picks[t]["sector"], "in_rank": picks[t]["rank"], "money": worth[t],
                                                                 "in_shares": int(worth[t] // float(last[picks[t]["ticker"]])),
                                                                 "in_price": float(last[picks[t]["ticker"]])} for t in out],
                          **j, "better": {x: j[x] - base[x] for x in ("expected", "swing", "sharpe", "past_year", "past_two", "worst_fall")}})
    best = max(tries, key=lambda x: x["sharpe"]) if tries else None
    return {"as_of": str(r.index[-1])[:10], "worth": total, "now": base, "holdings": rows, "tries": tries,
            "best": tries.index(best) if best else None,
            "assumptions": {"rf": suggest.RF, "premium": suggest.PREMIUM, "tilt": suggest.TILT, "years": YEARS}}
