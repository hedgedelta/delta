# HedgeDelta's predictor, whole: the same model that makes the picks in Papers and strategies, written out so you can change any part of it.
#
# What it does:
#   1. Takes the 250 most traded shares of each month over the last 11 years.
#   2. Works out 14 inputs for each share at the end of each month, each one a signal that research papers study:
#      prices (momentum, reversal, calm, 52-week high, trend, Kalman trend, steady rise, busy trading, size)
#      and money (institutions' deals, insiders, short selling, delivery, pledges), each only from the day it was public.
#   3. Turns every input into a place from 0 to 1 within its month, so every month weighs the same.
#   4. Learns, with gradient-boosted trees, which shares beat the others over the next 21 trading days.
#      Walk forward: each year is predicted by a model that learned only from the years before it, with a month between.
#   5. Backtests the picks: the best 20 each month, 0.15% cost a trade, beside all shares and the Sensex.
#
# Change anything: add a column from any table (see the list at the side), drop an input, try another model.
# hd.sql reads the tables from memory; hd.backtest tests a table of date, ticker, score; hd.show puts it on the page.
# For research, not investment advice.

import re
import warnings
from datetime import date, timedelta

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.inspection import permutation_importance

import hd

YEARS, TOP, AHEAD, PLACES, COST = 11, 250, 21, 20, 0.0015
INPUTS = ["momentum", "reversal", "calm", "high52", "ma200", "kalman", "steady", "busy", "size",
          "institutions", "insiders", "shorts", "delivery", "pledges"]
INSTITUTION = re.compile(r"MUTUAL FUND|\bMF\b|INSURANCE|ASSURANCE|ASSET MANAG|\bAMC\b|\bETF\b|\bFUNDS?\b|PENSION|PROVIDENT|SOVEREIGN|"
                         r"\bLIC\b|LIFE INSURANCE|ISHARES|VANGUARD|GOLDMAN|MORGAN STANLEY|CITIGROUP|SOCIETE GENERALE|BNP PARIBAS|NOMURA|"
                         r"HSBC|J\.?P\.? ?MORGAN|BARCLAYS|\bUBS\b|ABU DHABI|GOVERNMENT OF SINGAPORE|NORGES|BANK\b|TRUSTEE|FOREIGN PORTFOLIO|\bFPI\b|CAPITAL GROUP|FIDELITY|BLACKROCK")

warnings.filterwarnings("ignore", category=RuntimeWarning)   # empty months of new shares
start = date.today() - timedelta(days=round(365.25 * YEARS))

# ---------------------------------------------------------------- 1. prices of the most traded shares
hd.say("Reading prices")
px = hd.sql("""
    SELECT r.date, r.ticker, r.adj_close, r.turnover
    FROM returns r JOIN companies c USING (ticker)
    WHERE r.date >= ? AND r.adj_close > 0 AND c.security_type = 'Equity' AND coalesce(c.instrument_type, 'Equity') = 'Equity'
""", [start])
px["date"] = pd.to_datetime(px["date"])
close = px.pivot_table(index="date", columns="ticker", values="adj_close").sort_index()
turn = px.pivot_table(index="date", columns="ticker", values="turnover").reindex_like(close)
busy_days = close.notna().sum(axis=1)
close = close[busy_days > busy_days.median() / 5]          # leave out days when few shares traded
turn = turn.reindex(close.index)
c = close.ffill().to_numpy()
names, days = close.columns.to_numpy(), close.index.to_numpy("datetime64[D]")
size = pd.DataFrame(turn.to_numpy()).rolling(63, min_periods=20).mean().to_numpy()
asks = [t for t in range(260, len(days), AHEAD)]           # the evenings on which it decides

# ---------------------------------------------------------------- 2. the money, each from the day it was public
hd.say("Placing the money: deals, insiders, short selling, delivery, pledges")
col = {t: i for i, t in enumerate(names)}


def place(df, when, value):
    out = np.zeros(c.shape)
    if df.empty:
        return out
    s = df["ticker"].map(col)
    k = np.searchsorted(days, pd.to_datetime(df[when]).to_numpy("datetime64[D]"))   # the first trading day it was known
    ok = s.notna().to_numpy() & (k < len(days))
    np.add.at(out, (k[ok], s[ok].astype(int).to_numpy()), df[value].to_numpy("float64")[ok])
    return out


deals = hd.sql("SELECT ticker, deal_date, client_name, CASE WHEN side = 'BUY' THEN 1 ELSE -1 END * quantity * price AS v FROM deals WHERE deal_date >= ?", [start])
deals = deals[deals["client_name"].fillna("").str.upper().str.contains(INSTITUTION)]
ins = hd.sql("""SELECT ticker, coalesce(disclosed_at, traded_to) AS d, CASE WHEN side = 'Buy' THEN 1 ELSE -1 END * coalesce(value, 0) AS v
                FROM insider_trades WHERE side IN ('Buy', 'Sell') AND coalesce(mode, '') NOT IN ('ESOP', 'Off Market', 'Gift', 'Inter-se-Transfer')
                AND coalesce(category, '') IN ('Promoter', 'Promoters', 'Promoter Group', 'Director', 'Designated Person', 'Key Managerial Personnel')
                AND coalesce(disclosed_at, traded_to) >= ?""", [start])
short = hd.sql("SELECT ticker, date, quantity FROM short_selling WHERE date >= ?", [start])
deliv = hd.sql("SELECT ticker, date, delivered_pct FROM bse_delivery WHERE date >= ? AND delivered_pct BETWEEN 0 AND 100", [start])
pled = hd.sql("""SELECT ticker, coalesce(reported_at, event_date) AS d, CASE WHEN lower(event) LIKE '%release%' THEN -1 ELSE 1 END * coalesce(pct, 0) AS v
                 FROM pledge_changes WHERE lower(event) SIMILAR TO '.*(creation|release|invocation).*' AND coalesce(reported_at, event_date) >= ?""", [start])
cum = {"institutions": np.cumsum(place(deals, "deal_date", "v"), axis=0), "insiders": np.cumsum(place(ins, "d", "v"), axis=0),
       "shorts": np.cumsum(place(short, "date", "quantity") * np.nan_to_num(c), axis=0), "pledges": np.cumsum(place(pled, "d", "v"), axis=0)}
dv = np.full(c.shape, np.nan)
if not deliv.empty:
    s = deliv["ticker"].map(col)
    k = np.searchsorted(days, pd.to_datetime(deliv["date"]).to_numpy("datetime64[D]"))
    ok = s.notna().to_numpy() & (k < len(days))
    dv[k[ok], s[ok].astype(int).to_numpy()] = deliv["delivered_pct"].to_numpy("float64")[ok]


def kalman_slope(x):
    """The trend now of each column, from a local level and trend model, over its own swing."""
    n, m = x.shape
    level, trend = np.where(np.isfinite(x[0]), x[0], 0.0), np.zeros(m)
    P = np.tile(np.array([[1e-2, 0.0], [0.0, 1e-4]]), (m, 1, 1))
    F, Q = np.array([[1.0, 1.0], [0.0, 1.0]]), np.diag([1e-5, 1e-7])
    for k in range(1, n):
        level = level + trend
        P = F @ P @ F.T + Q
        ok = np.isfinite(x[k])
        S = P[:, 0, 0] + 4e-4
        K = P[:, :, 0] / S[:, None]
        y = np.where(ok, x[k] - level, 0.0)
        level, trend = level + K[:, 0] * y, trend + K[:, 1] * y
        P = np.where(ok[:, None, None], P - K[:, :, None] * P[:, None, 0, :], P)
    return trend / np.nanstd(np.diff(x, axis=0), axis=0)


# ---------------------------------------------------------------- 3. the inputs, each month, as places from 0 to 1
hd.say("Working out the inputs for every month")
lc, r = np.log(c), np.diff(np.log(c), axis=0, prepend=np.nan)
win = lambda k, t, n: cum[k][t] - cum[k][max(0, t - n)]
X = np.full((len(asks), len(names), len(INPUTS)), np.nan)
pick = np.zeros((len(asks), len(names)), bool)
with np.errstate(invalid="ignore", divide="ignore"):
    for i, t in enumerate(asks):
        avg = np.nanmean(turn.to_numpy()[t - 62:t + 1], axis=0)
        f = {"momentum": lc[t - 21] - lc[t - 252], "reversal": -(lc[t] - lc[t - 5]), "calm": -np.nanstd(r[t - 62:t + 1], axis=0),
             "high52": c[t] / np.nanmax(c[t - 251:t + 1], axis=0), "ma200": c[t] / np.nanmean(c[t - 199:t + 1], axis=0) - 1,
             "kalman": kalman_slope(lc[t - 249:t + 1]), "steady": (lc[t] - lc[t - 250]) / (np.nanstd(r[t - 249:t + 1], axis=0) * np.sqrt(250)),
             "busy": np.nanmean(turn.to_numpy()[t - 9:t + 1], axis=0) / np.nanmean(turn.to_numpy()[t - 119:t + 1], axis=0), "size": np.log(avg),
             "institutions": win("institutions", t, 63) / (avg * 63), "insiders": win("insiders", t, 63) / (avg * 63),
             "shorts": win("shorts", t, 21) / (avg * 21), "pledges": win("pledges", t, 63),
             "delivery": np.nanmean(dv[t - 20:t + 1], axis=0) - np.nanmean(dv[t - 125:t + 1], axis=0)}
        for j, k in enumerate(INPUTS):
            X[i, :, j] = f[k]
        sz = np.where(np.isfinite(size[t]) & np.isfinite(c[t]), size[t], -np.inf)
        pick[i, np.argsort(-sz)[:TOP]] = np.isfinite(sz[np.argsort(-sz)[:TOP]])   # the most traded that evening, not today
rank = lambda a: pd.DataFrame(a).rank(axis=1, pct=True).to_numpy()
X = np.stack([rank(np.where(pick, X[:, :, j], np.nan)) for j in range(len(INPUTS))], axis=2)

# what came: the rise over the next month, from the next day on, as a place within the month
ahead = np.full((len(asks), len(names)), np.nan)
for i, t in enumerate(asks):
    if t + 1 + AHEAD < len(c):
        ahead[i] = c[t + 1 + AHEAD] / c[t + 1] - 1
y = rank(np.where(pick, ahead, np.nan))

# ---------------------------------------------------------------- 4. learn, walking forward one year at a time
model = lambda: HistGradientBoostingRegressor(max_iter=250, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=200,
                                              l2_regularization=1.0, random_state=7)
when = days[asks]
year = when.astype("datetime64[Y]").astype(int) + 1970


def rows(m):
    xs, ys = X[m].reshape(-1, len(INPUTS)), y[m].reshape(-1)
    ok = np.isfinite(ys) & (np.isfinite(xs).sum(axis=1) >= 6) & pick[m].reshape(-1)
    return xs[ok], ys[ok]


p = np.full(y.shape, np.nan)
for yr in range(int(year.min()) + 3, int(year.max()) + 1):        # three years to learn from before the first test
    hd.say(f"Learning from the years before {yr}, testing on {yr}")
    xs, ys = rows(when < np.datetime64(f"{yr}-01-01") - np.timedelta64(35, "D"))   # a month between what it learns and what it is tested on
    if len(ys) < 2000:
        continue
    m = model().fit(xs, ys)
    for i in np.where(year == yr)[0]:
        ok = pick[i] & (np.isfinite(X[i]).sum(axis=1) >= 6)
        if ok.any():
            p[i, ok] = m.predict(X[i][ok])

# ---------------------------------------------------------------- 5. backtest, and today's picks
i, s = np.nonzero(np.isfinite(p))
scores = pd.DataFrame({"date": when[i], "ticker": names[s], "score": p[i, s]})
res = hd.backtest(scores, places=PLACES, cost=COST)

hd.say("Learning from everything, for today's picks")
xs, ys = rows(when < when[-1] - np.timedelta64(35, "D"))
m = model().fit(xs, ys)
keep = np.random.default_rng(7).choice(len(ys), min(len(ys), 20000), replace=False)
imp = np.clip(permutation_importance(m, xs[keep], ys[keep], n_repeats=3, random_state=7).importances_mean, 0, None)
ok = pick[-1] & (np.isfinite(X[-1]).sum(axis=1) >= 6)
now = np.full(len(names), -np.inf)
now[ok] = m.predict(X[-1][ok])
hd.show(res, inputs=dict(zip(INPUTS, imp / imp.sum() if imp.sum() > 0 else imp)), picks=list(names[np.argsort(-now)[:PLACES]]),
        notes=f"Tested {res['start'][:4]} to {res['end'][:4]}, {len(INPUTS)} inputs, the best {PLACES} each month.")
