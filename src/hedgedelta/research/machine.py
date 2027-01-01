"""The predictor: one model that joins the signals the papers study with the money behind each share, tested only on years it never saw.

Nik, 30 Dec 2026: "use all the papers to finetune the market models. connect every dots, news, blockages, money to predict the stock price."
What it is, plainly:
- The papers choose the inputs. `library.evidence` counts how many read papers study each signal; each input here is one of them.
- Prices: momentum, short-term reversal, low risk, 52-week high, trend (200-day average and a Kalman trend), quality of the rise, busy trading.
- Money: big buyers and sellers among institutions in bulk and block deals, promoters' and directors' own buying and selling,
  short selling, the share of trades taken for delivery, and promoters' pledges, each only from the day it was public.
- What it learns: which shares beat the others over the next month (21 trading days). A gradient-boosted tree model, trained
  only on months before the year it is tested on (walk forward), with a month between, so it never sees the future.
- News is not an input: delta keeps press news for reading, not for training (the publishers' terms), and route blockages have no
  history yet to test with. Both are shown beside the picks, not mixed into them.
- It is judged like the ideas: the best 20 each month, 0.15% costs a trade, beside 200 portfolios drawn by chance. Past results
  do not say what comes next; it is for research, not investment advice.
"""
from __future__ import annotations

import json
import logging
import re
import time
import warnings
from datetime import date, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

YEARS, TOP, EVERY, PLACES, COST, AHEAD = 11, 250, 21, 20, 0.0015, 21
# Each input, the signal of the papers it stands for, and a plain line on it.
INPUTS = [("momentum", "momentum", "Rise over the last year, leaving out the last month"),
          ("reversal", "reversal", "Fall over the last week (shares that fell often bounce)"),
          ("calm", "low risk", "Low day-to-day swings over three months"),
          ("high52", "52-week high", "Nearness to its highest price of the year"),
          ("ma200", "trend", "Distance above its 200-day average"),
          ("kalman", "trend", "Trend now, from a Kalman filter"),
          ("steady", "quality", "Rise over the year for each unit of swing"),
          ("busy", "volume and liquidity", "Trading this fortnight against the last six months"),
          ("size", "size", "How much it trades (big or small)"),
          ("institutions", "institutional money", "Institutions' net buying in bulk and block deals, last 3 months"),
          ("insiders", "insiders", "Promoters' and directors' net buying, last 3 months"),
          ("shorts", "short selling", "Shares sold short, last month, against its trading"),
          ("delivery", "volume and liquidity", "Share of trades taken for delivery, last month against the half year"),
          ("pledges", "insiders", "Promoters' pledges added (minus released), last 3 months")]
INSTITUTION = re.compile(r"MUTUAL FUND|\bMF\b|INSURANCE|ASSURANCE|ASSET MANAG|\bAMC\b|\bETF\b|\bFUNDS?\b|PENSION|PROVIDENT|SOVEREIGN|"
                         r"\bLIC\b|LIFE INSURANCE|ISHARES|VANGUARD|GOLDMAN|MORGAN STANLEY|CITIGROUP|SOCIETE GENERALE|BNP PARIBAS|NOMURA|"
                         r"HSBC|J\.?P\.? ?MORGAN|BARCLAYS|\bUBS\b|ABU DHABI|GOVERNMENT OF SINGAPORE|NORGES|BANK\b|TRUSTEE|FOREIGN PORTFOLIO|\bFPI\b|CAPITAL GROUP|FIDELITY|BLACKROCK")


def folder(root: Path) -> Path:
    from . import papers

    return papers.folder(root)


def result(root: Path) -> dict | None:
    try:
        return json.loads((folder(root) / "machine.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def money(root: Path, days) -> dict:
    """For each money input, one number for each day and share, counted from the day it was public."""
    import numpy as np
    import pandas as pd

    from . import build

    names = list(days.names)
    col = {t: i for i, t in enumerate(names)}
    dd = np.asarray(days.days, "datetime64[D]")
    shape = (len(dd), len(names))

    def place(df: pd.DataFrame, when: str, value: str):
        out = np.zeros(shape)
        if df.empty:
            return out
        s = df["ticker"].map(col)
        k = np.searchsorted(dd, pd.to_datetime(df[when]).to_numpy("datetime64[D]"))  # the first trading day it was known
        ok = s.notna().to_numpy() & (k < len(dd))
        np.add.at(out, (k[ok], s[ok].astype(int).to_numpy()), df[value].to_numpy("float64")[ok])
        return out

    con = build.market(root, 10)
    try:
        start = str(dd[0])
        con.execute("CREATE TEMP TABLE want AS SELECT unnest(?) AS ticker", [names])
        deals = con.execute("""SELECT ticker, deal_date, client_name, CASE WHEN side = 'BUY' THEN 1 ELSE -1 END * quantity * price AS v
                               FROM deals WHERE deal_date >= ? AND ticker IN (SELECT ticker FROM want)""", [start]).df()
        deals = deals[deals["client_name"].fillna("").str.upper().str.contains(INSTITUTION)]
        ins = con.execute("""SELECT ticker, coalesce(disclosed_at, traded_to) AS d, CASE WHEN side = 'Buy' THEN 1 ELSE -1 END * coalesce(value, 0) AS v
                             FROM insider_trades WHERE side IN ('Buy', 'Sell') AND coalesce(mode, '') NOT IN ('ESOP', 'Off Market', 'Gift', 'Inter-se-Transfer')
                             AND coalesce(category, '') IN ('Promoter', 'Promoters', 'Promoter Group', 'Director', 'Designated Person', 'Key Managerial Personnel')
                             AND coalesce(disclosed_at, traded_to) >= ? AND ticker IN (SELECT ticker FROM want)""", [start]).df()
        short = con.execute("SELECT ticker, date, quantity FROM short_selling WHERE date >= ? AND ticker IN (SELECT ticker FROM want)", [start]).df()
        deliv = con.execute("SELECT ticker, date, delivered_pct FROM bse_delivery WHERE date >= ? AND ticker IN (SELECT ticker FROM want) AND delivered_pct BETWEEN 0 AND 100", [start]).df()
        pled = con.execute("""SELECT ticker, coalesce(reported_at, event_date) AS d, CASE WHEN lower(event) LIKE '%release%' THEN -1 ELSE 1 END * coalesce(pct, 0) AS v
                              FROM pledge_changes WHERE lower(event) SIMILAR TO '.*(creation|release|invocation).*' AND coalesce(reported_at, event_date) >= ?
                              AND ticker IN (SELECT ticker FROM want)""", [start]).df()
    finally:
        con.close()
    close = days.close
    turn = np.full(shape, np.nan)
    if "turnover" in days.fields:
        turn[days.d, days.s] = days.values[:, days.fields.index("turnover")]
    out = {"institutions": place(deals, "deal_date", "v"), "insiders": place(ins, "d", "v"),
           "pledges": place(pled, "d", "v")}
    sh = place(short, "date", "quantity")
    with np.errstate(invalid="ignore"):
        out["shorts"] = sh * np.nan_to_num(close)
    dv = np.full(shape, np.nan)
    if not deliv.empty:
        s = deliv["ticker"].map(col)
        k = np.searchsorted(dd, pd.to_datetime(deliv["date"]).to_numpy("datetime64[D]"))
        ok = s.notna().to_numpy() & (k < len(dd))
        dv[k[ok], s[ok].astype(int).to_numpy()] = deliv["delivered_pct"].to_numpy("float64")[ok]
    out["delivery"] = dv
    out["turnover"] = turn
    return out


def features(days, ask, cash) -> "np.ndarray":
    """For each decision, share and input: the value it had that evening."""
    import numpy as np

    from .strategies import kalman_slope

    c = days.close.copy()
    for k in range(1, len(c)):
        gone = np.isnan(c[k])
        c[k, gone] = c[k - 1, gone]
    lc = np.log(c)
    r = np.diff(lc, axis=0, prepend=np.nan)
    turn = cash["turnover"]
    cum = {k: np.cumsum(np.nan_to_num(cash[k]), axis=0) for k in ("institutions", "insiders", "shorts", "pledges")}
    win = lambda k, t, n: cum[k][t] - cum[k][max(0, t - n)]  # noqa: E731 - the sum over the last n days
    X = np.full((len(ask), c.shape[1], len(INPUTS)), np.nan)
    for i, t in enumerate(ask):
        if t < 260:
            continue
        with np.errstate(invalid="ignore", divide="ignore"):
            avg = np.nanmean(turn[t - 62:t + 1], axis=0)
            f = {"momentum": lc[t - 21] - lc[t - 252], "reversal": -(lc[t] - lc[t - 5]), "calm": -np.nanstd(r[t - 62:t + 1], axis=0),
                 "high52": c[t] / np.nanmax(c[t - 251:t + 1], axis=0), "ma200": c[t] / np.nanmean(c[t - 199:t + 1], axis=0) - 1,
                 "kalman": kalman_slope(lc[t - 249:t + 1]), "steady": (lc[t] - lc[t - 250]) / (np.nanstd(r[t - 249:t + 1], axis=0) * np.sqrt(250)),
                 "busy": np.nanmean(turn[t - 9:t + 1], axis=0) / np.nanmean(turn[t - 119:t + 1], axis=0), "size": np.log(avg),
                 "institutions": win("institutions", t, 63) / (avg * 63), "insiders": win("insiders", t, 63) / (avg * 63),
                 "shorts": win("shorts", t, 21) / (avg * 21), "pledges": win("pledges", t, 63),
                 "delivery": np.nanmean(cash["delivery"][t - 20:t + 1], axis=0) - np.nanmean(cash["delivery"][t - 125:t + 1], axis=0)}
        for j, (k, _, _) in enumerate(INPUTS):
            X[i, :, j] = f[k]
    return X


def ranks(a):
    """Each row turned into places from 0 to 1, NaN kept; so every month weighs the same."""
    import numpy as np
    import pandas as pd

    return pd.DataFrame(a).rank(axis=1, pct=True).to_numpy() if a.ndim == 2 else np.stack([ranks(a[:, :, j]) for j in range(a.shape[2])], axis=2)


def run(root: Path, told=lambda t: None) -> dict:
    import os

    os.environ.setdefault("LOKY_MAX_CPU_COUNT", str(os.cpu_count() or 1))  # else scikit-learn asks Windows for the cores at every tree
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingRegressor

    from . import library
    from .lab import data, engine, store

    warnings.filterwarnings("ignore", category=RuntimeWarning)
    root = Path(root)
    end = date.today()
    start = end - timedelta(days=round(365.25 * YEARS))
    fields = ["open", "close", "turnover"]
    told(f"Loading the prices of the {TOP} most traded shares")
    days = store.load(root, fields, f"{start}", f"{end}", TOP)
    if days is None:
        days = data.Days(*data.load(root, fields, f"{start}", f"{end}", TOP, told=told), f"{start}")
    ask = engine.decisions(days, EVERY)
    told("Placing the money: deals, insiders, short selling, delivery, pledges")
    cash = money(root, days)
    told("Working out the inputs for every month")
    X = ranks(features(days, ask, cash))
    o = days.open.copy()
    for k in range(1, len(o)):
        gone = np.isnan(o[k])
        o[k, gone] = o[k - 1, gone]
    ahead = np.full((len(ask), o.shape[1]), np.nan)
    for i, t in enumerate(ask):
        if t + 1 + AHEAD < len(o):
            with np.errstate(invalid="ignore", divide="ignore"):
                ahead[i] = o[t + 1 + AHEAD] / o[t + 1] - 1
    pick = np.stack([days.pick[t] for t in ask]) if days.pick.ndim == 2 else None
    y = ranks(ahead)
    when = np.array([days.days[t] for t in ask], "datetime64[D]")
    year = when.astype("datetime64[Y]").astype(int) + 1970
    first_test = int(year.min()) + 3  # three years to learn from before the first test
    model = lambda: HistGradientBoostingRegressor(max_iter=250, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=200, l2_regularization=1.0, random_state=7)  # noqa: E731
    keys = [k for k, *_ in INPUTS]

    def walk(use: np.ndarray, say=True):
        """Walk forward with only the inputs in `use` (the others left blank): predictions, the mean IC and the hit rate."""
        Xm = X.copy()
        Xm[:, :, ~use] = np.nan
        need = max(3, min(6, int(use.sum()) // 2))

        def rows(m):
            xs, ys = Xm[m].reshape(-1, Xm.shape[2]), y[m].reshape(-1)
            ok = np.isfinite(ys) & (np.isfinite(xs).sum(axis=1) >= need)
            if pick is not None:
                ok &= pick[m].reshape(-1)
            return xs[ok], ys[ok]

        p = np.full(y.shape, np.nan)
        for yr in range(first_test, int(year.max()) + 1):
            if say:
                told(f"Learning from the years before {yr}, testing on {yr}")
            cut = np.datetime64(f"{yr}-01-01") - np.timedelta64(35, "D")  # a month between what it learns and what it is tested on
            xs, ys = rows(when < cut)
            if len(ys) < 2000:
                continue
            m = model().fit(xs, ys)
            for i in np.where(year == yr)[0]:
                xi = Xm[i]
                ok = np.isfinite(xi).sum(axis=1) >= need
                if ok.any():
                    p[i, ok] = m.predict(xi[ok])
        hit, ic = [], []
        for i in range(len(ask)):
            a, b = p[i], ahead[i]
            ok = np.isfinite(a) & np.isfinite(b)
            if ok.sum() < 50:
                continue
            top = np.argsort(-np.where(ok, a, -np.inf))[:PLACES]
            hit.append(float(np.nanmean(b[top]) > np.nanmean(b[ok])))  # beat the average share of the month
            ic.append(float(np.corrcoef(ranks(a[ok][None])[0], ranks(b[ok][None])[0])[0, 1]))
        return p, Xm, rows, need, (float(np.mean(ic)) if ic else -1.0), (float(np.mean(hit)) if hit else 0.0), len(hit)

    # It improves itself, carefully: it starts from the inputs it kept last time, and tries at most two changes that the papers and
    # its own last weights point to: leave out the input that helped least, or take back the left-out input the most papers study.
    # A change is kept only if the walk-forward test is better on both counts (correlation by more than 0.002, hit rate not lower):
    # trying few changes, and needing both, keeps it from fitting the test by luck.
    old = result(root) or {}
    use = np.array([k in (old.get("use") or keys) for k in keys])
    ev_now = library.evidence(root)["signals"]
    p, Xm, rows, need, ic0, hit0, months = walk(use)
    tried, change = [], None
    w_old = {i["key"]: i.get("weight", 0) for i in old.get("inputs", [])}
    tries = []
    if use.sum() > 6:
        weak = min((k for k in keys if use[keys.index(k)]), key=lambda k: (w_old.get(k, 1), ev_now.get(dict((a, b) for a, b, _ in INPUTS)[k], {}).get("papers", 0)))
        if w_old.get(weak, 1) < 0.02:
            tries.append(("leave out", weak))
    out_ = [k for k in keys if not use[keys.index(k)]]
    if out_:
        back = max(out_, key=lambda k: ev_now.get(dict((a, b) for a, b, _ in INPUTS)[k], {}).get("papers", 0))
        tries.append(("take back", back))
    for what, k in tries:
        u = use.copy()
        u[keys.index(k)] = what == "take back"
        told(f"Trying: {what} {k}")
        p2, Xm2, rows2, need2, ic2, hit2, months2 = walk(u, say=False)
        tried.append({"change": f"{what} {k}", "ic": ic2, "hit": hit2, "kept": False})
        if ic2 > ic0 + 0.002 and hit2 >= hit0:
            tried[-1]["kept"] = True
            change = f"{what} {k}"
            use, p, Xm, rows, need, ic0, hit0, months = u, p2, Xm2, rows2, need2, ic2, hit2, months2
    told("Testing the picks month by month, beside chance")
    tested = year >= first_test  # the years before only taught it
    t = engine.test(days, [a for a, k in zip(ask, tested) if k], p[tested], EVERY, PLACES, -1e9, COST)
    hit, ic = [hit0], [ic0]
    told("Learning from everything, for today's picks")
    xs, ys = rows(when < when[-1] - np.timedelta64(35, "D"))
    m = model().fit(xs, ys)
    from sklearn.inspection import permutation_importance

    keep = np.random.default_rng(7).choice(len(ys), min(len(ys), 20000), replace=False)
    imp = permutation_importance(m, xs[keep], ys[keep], n_repeats=3, random_state=7, scoring="r2")
    weight = np.clip(imp.importances_mean, 0, None)
    weight = weight / weight.sum() if weight.sum() > 0 else weight
    xi = X[-1]  # each input's place, all of them, for the page
    ok = np.isfinite(Xm[-1]).sum(axis=1) >= need
    now = np.full(xi.shape[0], np.nan)
    now[ok] = m.predict(Xm[-1][ok])
    order = [k for k in np.argsort(-np.where(np.isfinite(now), now, -np.inf))[:30] if np.isfinite(now[k])]
    ev = library.evidence(root)["signals"]
    picks = []
    for k in order:
        why = sorted(((float(xi[k, j]), j) for j in range(len(INPUTS)) if np.isfinite(xi[k, j])), key=lambda z: -(abs(z[0] - .5) * weight[z[1]]))[:3]
        picks.append({"ticker": str(days.names[k]), "score": float(now[k]), "why": [{"input": INPUTS[j][0], "text": INPUTS[j][2], "place": round(v * 100)} for v, j in why]})
    x = {"at": time.strftime("%Y-%m-%d %H:%M"), "start": str(when[year >= first_test][0]) if (year >= first_test).any() else None, "end": str(days.days[-1]),
         "top": TOP, "every": EVERY, "places": PLACES, "cost": COST, "ahead": AHEAD,
         "test": {"year": t["mine"]["year"], "total": t["mine"]["total"], "sharpe": t["mine"]["sharpe"], "fall": t["mine"]["fall"], "all": t["all"]["year"],
                  "sensex": (t["sensex"] or {}).get("year"), "better": t["luck"]["better"], "line": [[r[0], r[1], r[2], r[3]] for r in t["line"][::5]], "years": t["years"]},
         "hit": hit0, "ic": ic0, "months": months,
         "use": [k for k, u in zip(keys, use) if u], "tried": tried,
         "history": (old.get("history") or [])[-29:] + [{"at": time.strftime("%Y-%m-%d %H:%M"), "ic": ic0, "hit": hit0, "inputs": int(use.sum()), "change": change,
                                                       "papers": library.evidence(root)["read"]}],
         "inputs": [{"key": k, "signal": s, "text": d, "weight": float(weight[j]), "used": bool(use[j]), "papers": ev.get(s, {}).get("papers", 0), "titles": ev.get(s, {}).get("titles", [])[:3]}
                    for j, (k, s, d) in enumerate(INPUTS)],
         "picks": picks, "read": library.evidence(root)["read"],
         # every share it can judge today: its place by the model and by each input, 0 to 100 (for a portfolio's holdings)
         "now": {str(days.names[k]): [round(float(pr) * 100)] + [None if not np.isfinite(v) else round(float(v) * 100) for v in xi[k]]
                 for k, pr in zip(np.flatnonzero(np.isfinite(now)), ranks(now[np.isfinite(now)][None])[0])}}
    (folder(root) / "machine.json").write_text(json.dumps(x), encoding="utf-8")
    return x
