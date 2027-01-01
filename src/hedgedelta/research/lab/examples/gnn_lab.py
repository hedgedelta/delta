# %% [markdown]
# # Graph neural network on the Indian market
# Each month, every one of the most traded shares is a **node**. Shares are **tied** when they are in the same sector, when their prices
# moved together over the last six months, or when they share an investor, a director or a group (from the research graph).
# A GraphSAGE network learns which shares will do better over the **next month** from each share's own signals *and* its neighbours'.
# It stands beside a plain neural network (the same without the ties), gradient-boosted trees, all shares equally, and 200 random
# portfolios, sector by sector. Then it is tuned, and the best one is **deployed**: its ranks show in delta and on this page.
#
# Everything reads delta's database, read-only, on this PC. Change any cell and run it again (Shift Enter).

# %%
import time, math, json
import numpy as np, pandas as pd, torch, torch.nn as nn
import matplotlib.pyplot as plt
import hd

torch.manual_seed(7); np.random.seed(7)
START, TOP, AHEAD, COST = "2016-01-01", 300, 21, 0.0015   # first month, shares each month, days ahead, cost of a trade (each way)
TEST_YEARS = list(range(2019, 2027))                         # walk forward: each year is predicted by a model trained only on the years before
print("torch", torch.__version__, "· threads", torch.get_num_threads())

# %% [markdown]
# ## 1. Signals of each share, at the end of each month
# Momentum (12 months, leaving out the last), the last month's fall, three-month swings, turnover, distance from the 52-week high and
# from the 200-day average. Each is turned into a rank from 0 to 1 within the month, so that months are comparable.

# %%
px = hd.sql(f"""
    SELECT ticker, date, adj_close AS p, turnover AS v FROM returns
    WHERE date >= DATE '{START}' - INTERVAL 400 DAY AND adj_close > 0 AND gap_days < 12""")
px["date"] = pd.to_datetime(px["date"])
P = px.pivot_table(index="date", columns="ticker", values="p").sort_index()
V = px.pivot_table(index="date", columns="ticker", values="v").sort_index()
R = P.pct_change(fill_method=None).clip(-0.5, 0.5)
ends = P.resample("ME").last().index
ends = [P.index[P.index <= e][-1] for e in ends if e >= pd.Timestamp(START)]
fwd = P.shift(-AHEAD) / P - 1                                          # what happened next: the target, never an input

def signals(d):
    i = P.index.get_loc(d)
    if i < 260: return None
    p = P.iloc[: i + 1]
    liquid = V.iloc[i - 62 : i + 1].median().nlargest(TOP).index          # the most traded of the last three months, that month
    f = pd.DataFrame(index=liquid)
    f["momentum"] = p.iloc[-21][liquid] / p.iloc[-252][liquid] - 1
    f["reversal"] = -(p.iloc[-1][liquid] / p.iloc[-21][liquid] - 1)
    f["calm"] = -R.iloc[i - 62 : i + 1][liquid].std()
    f["busy"] = np.log1p(V.iloc[i - 62 : i + 1][liquid].median())
    f["high52"] = p.iloc[-1][liquid] / p.iloc[-252:][liquid].max()
    f["ma200"] = p.iloc[-1][liquid] / p.iloc[-200:][liquid].mean()
    f = f.rank(pct=True).fillna(0.5)
    f["target"] = fwd.iloc[i][liquid]
    f["date"] = d
    return f

t = time.time()
panel = pd.concat([x for d in ends if (x := signals(d)) is not None]).rename_axis("ticker").reset_index()
FEATS = ["momentum", "reversal", "calm", "busy", "high52", "ma200"]
print(f"{len(panel):,} share-months, {panel.date.nunique()} months, {panel.ticker.nunique()} shares, in {time.time()-t:.0f} s")
panel.tail()

# %% [markdown]
# ## 2. The ties: sector, moving together, and the research graph
# Three kinds of edge, each its own weight in the network: same sector; the 8 shares whose daily moves were closest over the last
# six months (the market taken out); and shares that share an investor, director, group or loan in the research graph.

# %%
sector = hd.sql("SELECT ticker, any_value(sector) AS sector FROM companies WHERE sector IS NOT NULL GROUP BY 1").set_index("ticker")["sector"]
import duckdb, itertools
from collections import defaultdict
g = duckdb.connect(str(hd.ROOT / "research" / "graph.duckdb"), read_only=True)
ties = g.execute("""
    WITH c AS (SELECT id, ticker FROM nodes WHERE kind = 'company' AND ticker IS NOT NULL),
         e AS (SELECT a AS x, b AS y FROM edges WHERE kind IN ('holds','director','group','insider','loan','invest','guarantee','funds')
               UNION ALL SELECT b, a FROM edges WHERE kind IN ('holds','director','group','insider','loan','invest','guarantee','funds'))
    SELECT c1.ticker, c2.ticker FROM e e1 JOIN e e2 ON e1.y = e2.y AND e1.x < e2.x
    JOIN c c1 ON c1.id = e1.x JOIN c c2 ON c2.id = e2.x
    WHERE e1.y NOT IN (SELECT id FROM c) GROUP BY 1, 2 HAVING count(*) >= 1""").fetchall()
g.close()
shared = defaultdict(set)
for a, b in ties:
    shared[a].add(b); shared[b].add(a)
print(f"{len(ties):,} pairs of companies that share an investor, director or group")

def edges(month_rows, d, k=8):
    """Edge lists (2 x E) for one month: sector, moved together, shared people and money."""
    names = list(month_rows.ticker); at = {t: i for i, t in enumerate(names)}
    i = P.index.get_loc(d); r = R.iloc[max(0, i - 126) : i + 1][names]
    r = r.sub(r.median(axis=1), axis=0).fillna(0)
    with np.errstate(invalid="ignore", divide="ignore"):
        c = np.corrcoef(r.T.values)
    np.fill_diagonal(c, -1); c = np.nan_to_num(c, nan=-1)
    near = np.argsort(-c, axis=1)[:, :k]
    corr = [(a, b) for a in range(len(names)) for b in near[a] if c[a, b] > 0.1]
    by = defaultdict(list)
    for t in names:
        if t in sector.index: by[sector[t]].append(at[t])
    sect = [(a, b) for m in by.values() for a in m for b in m if a != b]
    money = [(at[a], at[b]) for a in names for b in shared.get(a, ()) if b in at]
    to = lambda L: torch.tensor(L, dtype=torch.long).T if L else torch.zeros((2, 0), dtype=torch.long)
    return [to(sect), to(corr), to(money)]

months = sorted(panel.date.unique())
data = {}
t = time.time()
for d in months:
    m = panel[panel.date == d].reset_index(drop=True)
    y = m["target"]
    data[d] = dict(rows=m, x=torch.tensor(m[FEATS].values, dtype=torch.float32), y=torch.tensor(y.rank(pct=True).fillna(0.5).values - 0.5, dtype=torch.float32),
                   known=torch.tensor(y.notna().values), e=edges(m, d))
one = data[months[-1]]
print(f"graphs built in {time.time()-t:.0f} s · last month: {len(one['rows'])} nodes, edges", [int(x.shape[1]) for x in one["e"]], "(sector, moved together, shared)")

# %% [markdown]
# ## 3. The models
# **GraphSAGE** with one weight per kind of tie (a relational SAGE): each layer mixes a share's own signals with the mean of its neighbours'
# of each kind. **Plain net**: the same layers without the ties. **Trees**: scikit-learn's gradient-boosted trees on the same signals.

# %%
def mean_of(x, e, n):
    if e.shape[1] == 0: return torch.zeros(n, x.shape[1])
    s = torch.zeros(n, x.shape[1]).index_add_(0, e[1], x[e[0]])
    c = torch.zeros(n).index_add_(0, e[1], torch.ones(e.shape[1])).clamp(min=1)
    return s / c[:, None]

class SAGE(nn.Module):
    def __init__(self, inp, hidden=32, layers=2, kinds=3, drop=0.2, graph=True):
        super().__init__()
        self.graph, self.drop = graph, drop
        dims = [inp] + [hidden] * layers
        self.own = nn.ModuleList(nn.Linear(a, b) for a, b in zip(dims, dims[1:]))
        self.near = nn.ModuleList(nn.ModuleList(nn.Linear(a, b, bias=False) for _ in range(kinds)) for a, b in zip(dims, dims[1:]))
        self.out = nn.Linear(hidden, 1)
    def forward(self, x, e):
        for own, near in zip(self.own, self.near):
            h = own(x)
            if self.graph:
                for lin, ek in zip(near, e): h = h + lin(mean_of(x, ek, x.shape[0]))
            x = nn.functional.dropout(torch.relu(h), self.drop, self.training)
        return self.out(x).squeeze(-1)

def train(months_in, hidden=32, layers=2, drop=0.2, lr=3e-3, epochs=25, graph=True, use=(0, 1, 2)):
    net = SAGE(len(FEATS), hidden, layers, 3, drop, graph)
    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=1e-4)
    for _ in range(epochs):
        net.train()
        for d in np.random.permutation(months_in):
            b = data[d]; e = [b["e"][k] if k in use else torch.zeros((2, 0), dtype=torch.long) for k in range(3)]
            loss = ((net(b["x"], e) - b["y"])[b["known"]] ** 2).mean()
            opt.zero_grad(); loss.backward(); opt.step()
    return net

def score(net, d, use=(0, 1, 2)):
    net.eval(); b = data[d]
    with torch.no_grad():
        return net(b["x"], [b["e"][k] if k in use else torch.zeros((2, 0), dtype=torch.long) for k in range(3)]).numpy()

from sklearn.ensemble import HistGradientBoostingRegressor
print("models ready")

# %% [markdown]
# ## 4. Walk forward, year by year
# For each year from 2019, each model learns from the months before it, leaving a month's gap, and ranks the shares of every month of
# that year. Nothing it sees is from after the day it ranks.

# %%
def before(y):  # training months: ending a month before the year, so the target (21 days ahead) is known
    cut = pd.Timestamp(f"{y}-01-01") - pd.Timedelta(days=35)
    return [d for d in months if d <= cut]

preds = []
t = time.time()
for y in TEST_YEARS:
    train_m, test_m = before(y), [d for d in months if pd.Timestamp(d).year == y]
    if not test_m: continue
    gnn, mlp = train(train_m), train(train_m, graph=False)
    tr = panel[panel.date.isin(train_m)].dropna(subset=["target"])
    trees = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, max_leaf_nodes=15).fit(tr[FEATS], tr.groupby("date")["target"].rank(pct=True))
    for d in test_m:
        m = data[d]["rows"]
        preds.append(pd.DataFrame({"date": d, "ticker": m.ticker, "target": m.target, "sector": m.ticker.map(sector),
                                   "GNN": score(gnn, d), "Plain net": score(mlp, d), "Trees": trees.predict(m[FEATS])}))
    hd.say(f"{y} done")
    print(f"{y}: trained on {len(train_m)} months, ranked {len(test_m)} · {time.time()-t:.0f} s")
pred = pd.concat(preds).dropna(subset=["target"])
MODELS = ["GNN", "Plain net", "Trees"]

# %% [markdown]
# ## 5. Side by side: rank correlation, hit rate, and what ₹100 became
# Each month each model buys its top 20 in equal parts and pays 0.15% a side on what changes. Beside them: all shares equally,
# and 200 portfolios of 20 drawn at random each month (the band holds 90 of 100 of them).

# %%
def month_stats(df, col, n=20):
    out = []
    prev = set()
    for d, m in df.groupby("date"):
        top = m.nlargest(n, col)
        turn = len(set(top.ticker) - prev) / n; prev = set(top.ticker)
        out.append({"date": d, "ret": top.target.mean() - 2 * COST * turn, "ic": m[col].corr(m.target, method="spearman"),
                    "hit": (np.sign(m[col] - m[col].median()) == np.sign(m.target - m.target.median())).mean()})
    return pd.DataFrame(out).set_index("date")

S = {k: month_stats(pred, k) for k in MODELS}
allm = pred.groupby("date").target.mean()
rng = np.random.default_rng(1)
luck = np.array([[m.target.sample(20, random_state=int(rng.integers(1e9))).mean() for _, m in pred.groupby("date")] for _ in range(200)])
years = len(allm) / 12
table = pd.DataFrame({k: {"a year": (1 + s.ret).prod() ** (1 / years) - 1, "IC (rank corr.)": s.ic.mean(), "IC t-stat": s.ic.mean() / s.ic.std() * math.sqrt(len(s)),
                          "hit rate": s.hit.mean(), "worst fall": ((1 + s.ret).cumprod() / (1 + s.ret).cumprod().cummax() - 1).min(),
                          "beats random": (np.prod(1 + luck, axis=1) < (1 + s.ret).prod()).mean()} for k, s in S.items()}).T
table.loc["All shares"] = [(1 + allm).prod() ** (1 / years) - 1, np.nan, np.nan, np.nan, ((1 + allm).cumprod() / (1 + allm).cumprod().cummax() - 1).min(), np.nan]

fig, ax = plt.subplots(figsize=(11, 4.2))
cum = lambda r: 100 * (1 + r).cumprod()
band = np.percentile(100 * np.cumprod(1 + luck, axis=1), [5, 95], axis=0)
ax.fill_between(allm.index, band[0], band[1], alpha=0.18, label="90 of 100 random")
for k, s in S.items(): ax.plot(s.index, cum(s.ret), lw=2.2 if k == "GNN" else 1.4, label=k)
ax.plot(allm.index, cum(allm), lw=1.2, ls="--", label="All shares")
ax.set_title("What ₹100 became, after costs"); ax.legend(ncol=5, loc="upper left"); plt.show()
table.style.format({"a year": "{:+.1%}", "IC (rank corr.)": "{:.3f}", "IC t-stat": "{:.1f}", "hit rate": "{:.1%}", "worst fall": "{:.0%}", "beats random": "{:.0%}"}, na_rep="–")

# %% [markdown]
# ## 6. Sector by sector
# The same models, judged inside each sector: the rank correlation of each model with what came next, and the top fifth against the
# sector as a whole. Sectors with fewer than 8 shares in a month are left out.

# %%
sec = []
for (s_, d), m in pred.groupby(["sector", "date"]):
    if len(m) < 8: continue
    row = {"sector": s_, "date": d}
    for k in MODELS:
        row[k] = m[k].corr(m.target, method="spearman")
        row[k + " top"] = m.nlargest(max(2, len(m) // 5), k).target.mean() - m.target.mean()
    sec.append(row)
sec = pd.DataFrame(sec)
by = sec.groupby("sector")[MODELS].mean().sort_values("GNN")
by["months"] = sec.groupby("sector").size()
fig, axs = plt.subplots(1, 2, figsize=(12, 0.32 * len(by) + 1.5), sharey=True)
by[MODELS].plot.barh(ax=axs[0], width=0.8); axs[0].axvline(0, lw=0.8); axs[0].set_title("Rank correlation with the next month")
edge_ = sec.groupby("sector")[[k + " top" for k in MODELS]].mean().loc[by.index] * 12
edge_.columns = MODELS; edge_.plot.barh(ax=axs[1], width=0.8, legend=False); axs[1].axvline(0, lw=0.8); axs[1].set_title("Top fifth over the sector, a year")
plt.tight_layout(); plt.show()
by.style.format({k: "{:.3f}" for k in MODELS})

# %% [markdown]
# ## 7. Tune it
# Optuna searches the width, depth, dropout, learning rate and which ties to use, judged on 2021–2022 only (validation), so that the
# later years stay an honest test. Raise `TRIALS` for a longer search.

# %%
import optuna
optuna.logging.set_verbosity(optuna.logging.WARNING)
TRIALS, VAL = 8, [2021, 2022]

def objective(trial):
    p = dict(hidden=trial.suggest_categorical("hidden", [16, 32, 64]), layers=trial.suggest_int("layers", 1, 3), drop=trial.suggest_float("drop", 0.0, 0.5),
             lr=trial.suggest_float("lr", 5e-4, 1e-2, log=True), epochs=trial.suggest_int("epochs", 10, 35))
    use = tuple(k for k, name in enumerate(["sector", "together", "shared"]) if trial.suggest_categorical("use_" + name, [True, False]))
    ics = []
    for y in VAL:
        net = train(before(y), use=use, **p)
        for d in [d for d in months if pd.Timestamp(d).year == y]:
            b = data[d]["rows"]; ics.append(pd.Series(score(net, d, use)).corr(b.target.reset_index(drop=True), method="spearman"))
    return float(np.nanmean(ics))

study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=7))
t = time.time(); study.optimize(objective, n_trials=TRIALS, callbacks=[lambda s, tr: hd.say(f"trial {tr.number + 1}/{TRIALS}: IC {tr.value:.3f}")])
trials = study.trials_dataframe()[["number", "value"] + [c for c in study.trials_dataframe() if c.startswith("params_")]].sort_values("value", ascending=False)
print(f"best validation IC {study.best_value:.3f} in {time.time()-t:.0f} s:", study.best_params)
fig, ax = plt.subplots(figsize=(8, 3)); ax.plot(trials.number, trials.value, "o"); ax.plot(sorted(trials.number), np.maximum.accumulate(trials.sort_values("number").value), lw=2)
ax.set_title("Validation IC of each trial, and the best so far"); plt.show()
trials.head(8)

# %% [markdown]
# ## 8. Deploy
# The tuned network learns from every month known today and ranks the shares of the latest month. `hd.deploy` keeps it: the ranks show
# in delta and on this page beside each company, with the test results above, until you deploy again.

# %%
bp = study.best_params
use = tuple(k for k, name in enumerate(["sector", "together", "shared"]) if bp.get("use_" + name, True))
final = train([d for d in months if data[d]["known"].any()], use=use, **{k: bp[k] for k in ("hidden", "layers", "drop", "lr", "epochs")})
last = months[-1]
now = data[last]["rows"][["ticker"]].assign(score=score(final, last, use), sector=lambda x: x.ticker.map(sector))
now["place"] = (now.score.rank(pct=True) * 100).round().astype(int)
hd.deploy("GNN (GraphSAGE)", now, metrics={k: (None if pd.isna(v) else float(v)) for k, v in table.loc["GNN"].items()}, params=bp, month=str(pd.Timestamp(last).date()))
torch.save(final.state_dict(), hd.ROOT / "lab" / "deployed" / "gnn_sage.pt")
now.sort_values("score", ascending=False).head(20)
