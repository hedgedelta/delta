"""Do the links between companies help to say which shares beat the market the next day?

`python -m hedgedelta.gnn` waits for the full download and its catch-up, then teaches two models with the same inputs, a graph neural network and the same
network without its graph, and tests both on every year from 2020 with what was known before that year. A third one gets links between the wrong companies.

After the close of a day, with everything published until 09:00 the next morning, they guess which shares will rise more than the middle share from the
open to the close of the next trading day. Links: the same industry; the same client in block or bulk deals; a filing of one that names the other.
News of the papers is not used: they do not allow it, and their feeds have no past. Only numpy is needed."""
from __future__ import annotations

import json
import logging
import os
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import duckdb

from . import system

log = logging.getLogger("hedgedelta.gnn")
FIRST, TEST_FROM = 2018, 2020
N, WEEK = 500, 5  # the most traded shares of the year before; the links are drawn anew every 5 trading days
DEAL_DAYS, NAMED_DAYS, CROWD = 60, 120, 25  # trading days a link lasts; a client with more companies than CROWD links nobody
COST = 15.0  # basis points for buying and selling once, an assumption
HIDDEN, LAYERS, SEEDS, EPOCHS, PATIENCE = 32, 2, 3, 20, 4
MODELS = ("no graph", "gnn", "gnn, wrong links")
KINDS = {"results": "financial result|unaudited|audited", "board": "board meeting", "payout": "dividend|bonus|split|buyback|buy back|rights issue", "order": "order|contract|award", "rating": "credit rating",
         "people": "resign|appoint|auditor|director|management", "deal": "acquisition|merger|amalgamation|stake|joint venture", "trouble": "insolvency|penalt|litigation|fraud|default|order passed"}


# --------------------------------------------------------------------------- where it is kept
def path(root: Path) -> Path:
    return Path(root) / "models" / "gnn.duckdb"


TABLES = {"gnn_results": "SELECT * FROM {db}results", "gnn_predictions": "SELECT * FROM {db}predictions"}


@contextmanager
def table(root: Path):
    path(root).parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + 60
    while True:
        try:
            con = duckdb.connect(str(path(root)))
            break
        except duckdb.IOException as e:
            if not system.in_use(e) or time.time() > deadline:
                raise
            time.sleep(0.1)
    try:
        con.execute("""CREATE TABLE IF NOT EXISTS results (run_at TIMESTAMP, test_year VARCHAR, model VARCHAR, days INTEGER, predictions INTEGER, accuracy DOUBLE, auc DOUBLE, rank_ic DOUBLE, rank_ic_t DOUBLE,
            best_tenth_bp DOUBLE, best_tenth_after_costs_bp DOUBLE, ic_above_no_graph DOUBLE, ic_above_no_graph_t DOUBLE, PRIMARY KEY (run_at, test_year, model))""")
        con.execute("CREATE TABLE IF NOT EXISTS predictions (ticker VARCHAR, date DATE, model VARCHAR, score FLOAT, return_above_middle FLOAT, PRIMARY KEY (date, ticker, model))")
        yield con
    finally:
        con.close()


# --------------------------------------------------------------------------- the data
def _market(root: Path, wait: float = 3600):
    deadline = time.time() + wait
    while True:
        try:
            return duckdb.connect(str(Path(root) / "market.duckdb"), read_only=True, config={"memory_limit": "1500MB", "threads": 4})
        except duckdb.IOException as e:
            if not system.in_use(e) or time.time() > deadline:
                raise
            time.sleep(5)


def read(root: Path) -> dict:
    """Everything that is needed, in one go, so that the database is free again at once."""
    con = _market(root)
    try:
        con.execute(f"""CREATE TEMP TABLE chosen AS WITH y AS (SELECT p.ticker, year(date) + 1 AS year, median(turnover) AS size, count(*) AS days FROM daily_prices p JOIN companies c USING (ticker)
            WHERE exchange = 'NSE' AND p.series IN ('EQ', 'BE') AND date >= '{FIRST - 1}-01-01' AND coalesce(c.instrument_type, 'Equity') = 'Equity' GROUP BY ALL HAVING days >= 100)
            SELECT year, ticker, row_number() OVER (PARTITION BY year ORDER BY size DESC, ticker) AS place FROM y QUALIFY place <= {N}""")
        got = {
            "chosen": con.execute("SELECT year, ticker FROM chosen ORDER BY year, place").fetchall(),
            "prices": con.execute(f"""SELECT ticker, date, open * adj_factor AS open, high * adj_factor AS high, low * adj_factor AS low, total_return_close AS close, close * adj_factor AS plain, turnover, deliv_pct
                FROM daily_prices_adjusted WHERE exchange = 'NSE' AND date >= '{FIRST - 1}-06-01' AND ticker IN (SELECT ticker FROM chosen) ORDER BY date, ticker""").df(),
            "filings": con.execute(f"""SELECT ticker, exchange, announced_at, left(concat_ws(' ', category, subject, details), 600) AS text FROM announcements
                WHERE announced_at >= '{FIRST - 1}-06-01' AND ticker IN (SELECT ticker FROM chosen)""").df(),
            "deals": con.execute(f"""SELECT ticker, deal_date AS date, upper(trim(client_name)) AS client, side, quantity * price AS value FROM deals
                WHERE deal_date >= '{FIRST - 1}-06-01' AND ticker IN (SELECT ticker FROM chosen)""").df(),
            "industry": dict(con.execute("SELECT ticker, coalesce(basic_industry, industry, sector) FROM companies WHERE coalesce(basic_industry, industry, sector) IS NOT NULL").fetchall()),
        }
    finally:
        con.close()
    return got


def named(filings, find, log_every: int = 200000):
    """(ticker, ticker it names, when) for the filings that name another company."""
    seen, out = {}, []
    for n, (t, at, text) in enumerate(filings[["ticker", "announced_at", "text"]].itertuples(index=False)):
        if text not in seen:
            if len(seen) > 300000:
                seen.clear()
            seen[text] = tuple(find(text or ""))
        out += [(t, o, at) for o in seen[text] if o != t]
        if n and n % log_every == 0:
            log.info("read %d filings for names, %d links", n, len(out))
    return out


def features(got: dict):
    """(days, tickers, X[day, share, feature], Y[day, share] = the next day's open to close, names of the features). A day owns what came until 09:00 of the next trading day."""
    import numpy as np
    import pandas as pd

    p = got["prices"]
    days = pd.DatetimeIndex(sorted(p["date"].unique()))
    tickers = sorted({t for _, t in got["chosen"]})
    at = {t: i for i, t in enumerate(tickers)}
    D, T = len(days), len(tickers)
    i, j = days.get_indexer(pd.DatetimeIndex(p["date"])), p["ticker"].map(at).to_numpy()

    def wide(c):
        x = np.full((D, T), np.nan, "float32")
        x[i, j] = pd.to_numeric(p[c], errors="coerce").to_numpy("float32", na_value=np.nan)
        return x

    op, hi, lo, cl, plain, money, deliv = (wide(c) for c in ("open", "high", "low", "close", "plain", "turnover", "deliv_pct"))
    op[op <= 0] = np.nan
    back = lambda x, n: np.vstack([np.full((n, T), np.nan, "float32"), x[:-n]])  # noqa: E731
    roll = lambda x, n, how: getattr(pd.DataFrame(x).rolling(n, min_periods=max(n // 2, 1)), how)().to_numpy("float32")  # noqa: E731
    filled = pd.DataFrame(cl).ffill(limit=10).to_numpy("float32")
    with np.errstate(all="ignore"):
        r1 = np.log(cl / back(filled, 1))
        f = {f"return_{n}": np.log(cl / back(filled, n)) for n in (1, 5, 20, 60)}
        f.update(overnight=np.log(op / back(pd.DataFrame(plain).ffill(limit=10).to_numpy("float32"), 1)), inside=plain / op - 1, spread=hi / lo - 1, place=(plain - lo) / (hi - lo), swing=roll(r1, 20, "std"),
                 busy=np.log(money / roll(money, 20, "mean")), size=np.log(roll(money, 60, "mean")), kept=deliv, kept_more=deliv - roll(deliv, 20, "mean"), off_high=filled / roll(filled, 60, "max"))
        out = plain / op - 1
    Y = np.vstack([out[1:], np.full((1, T), np.nan, "float32")])
    here = np.isfinite(cl)

    def rank(x):  # its place among the shares of that day, -1 to 1; 0 where nothing is known
        r = pd.DataFrame(np.where(np.isfinite(x) & here, x, np.nan)).rank(axis=1, pct=True).to_numpy("float32")
        return np.nan_to_num(2 * r - 1)

    X = [rank(x) for x in f.values()]
    names = list(f)

    def counts(d, t, w=None):
        x = np.zeros((D, T), "float32")
        ok = (d >= 0) & (d < D)
        np.add.at(x, (d[ok], t[ok]), 1 if w is None else w[ok])
        return x

    total = lambda x, n: pd.DataFrame(x).rolling(n, min_periods=1).sum().to_numpy("float32")  # noqa: E731
    g = got["filings"]
    if len(g):
        when, who, text = owner(days, g["announced_at"]), g["ticker"].map(at).to_numpy(), g["text"].fillna("").str.lower()
        nse = (g["exchange"] == "NSE").to_numpy()
        for name, words in {"filings": "", **KINDS}.items():
            hit = text.str.contains(words, regex=True).to_numpy() if words else np.ones(len(g), bool)
            x = np.maximum(counts(when[hit & nse], who[hit & nse]), counts(when[hit & ~nse], who[hit & ~nse]))  # most companies tell both exchanges the same
            X += [np.log1p(x), np.log1p(total(x, 5))] + ([np.log1p(total(x, 20))] if not words else [])
            names += [f"{name}_1", f"{name}_5"] + ([f"{name}_20"] if not words else [])
    g = got["deals"]
    if len(g):
        d, who = days.searchsorted(pd.DatetimeIndex(g["date"])), g["ticker"].map(at).to_numpy()
        sign = np.where(g["side"].str.startswith("B"), 1, -1) * g["value"].fillna(0).to_numpy()
        net = counts(d, who, sign)
        with np.errstate(all="ignore"):
            for n in (1, 20):
                X += [np.log1p(total(counts(d, who), n)), np.clip(np.nan_to_num(total(net, n) / roll(money, 20, "mean")), -3, 3)]
                names += [f"deals_{n}", f"deals_net_{n}"]
    X = np.stack(X, axis=-1).astype("float32")
    X[~here] = 0
    Y[~here] = np.nan
    return days, tickers, X, Y, names


def owner(days, stamps):
    """The trading day that a filing belongs to: the last one before whose next morning, 09:00, it came. Without a time of day it counts as the end of that day."""
    import numpy as np
    import pandas as pd

    s = pd.DatetimeIndex(stamps)
    s = s.where(s != s.normalize(), s + pd.Timedelta(hours=23, minutes=59))
    return np.asarray((days + pd.Timedelta(hours=9)).searchsorted(s, side="left")) - 1


def links(got: dict, days, pairs) -> dict:
    """{kind: (day it was known, ticker, ticker, weight)} of the links that come and go."""
    import pandas as pd

    d = got["deals"][["ticker", "date", "client"]].drop_duplicates()
    return {"deals": pd.DataFrame({"day": days.searchsorted(pd.DatetimeIndex(d["date"])), "ticker": d["ticker"], "client": d["client"]}),
            "named": pd.DataFrame({"day": owner(days, [p[2] for p in pairs]) if pairs else [], "a": [p[0] for p in pairs], "b": [p[1] for p in pairs]})}


def graphs(there: dict, industry: dict, shares: list[str], before: int):
    """The links known before that day, one matrix for each kind: row i spreads 1 over the companies that i is linked to."""
    import numpy as np

    at, n = {t: i for i, t in enumerate(shares)}, len(shares)
    A = np.zeros((3, n, n), "float32")
    group = np.array([hash_of(industry.get(t), i) for i, t in enumerate(shares)])
    A[0] = group[:, None] == group[None, :]
    d = there["deals"]
    d = d[(d["day"] < before) & (d["day"] >= before - DEAL_DAYS) & d["ticker"].isin(at)]
    for _, g in d.groupby("client")["ticker"]:
        m = sorted({at[t] for t in g})
        if 1 < len(m) <= CROWD:
            A[1][np.ix_(m, m)] += 1 / (len(m) - 1)
    d = there["named"]
    d = d[(d["day"] < before) & (d["day"] >= before - NAMED_DAYS) & d["a"].isin(at) & d["b"].isin(at)]
    for a, b in d[["a", "b"]].drop_duplicates().itertuples(index=False):
        A[2][at[a], at[b]] = A[2][at[b], at[a]] = 1
    for a in A:
        np.fill_diagonal(a, 0)
        a /= np.maximum(a.sum(1, keepdims=True), 1e-9)
    return A


def hash_of(name, i: int) -> str:
    return name or f"#{i}"  # a company without a known industry is alone


# --------------------------------------------------------------------------- the network
class Net:
    """h = relu(x W + b); then LAYERS times h += relu(h W + sum over the kinds of links A (h V) + b); then one number for each share."""

    def __init__(self, inputs: int, kinds: int, seed: int, hidden: int = HIDDEN, layers: int = LAYERS, dtype="float32"):
        import numpy as np

        self.rng, self.layers, self.kinds, self.t = np.random.default_rng(seed), layers, kinds, 0
        new = lambda a, b, k=1.0: (self.rng.normal(0, k * (2 / (a + b)) ** 0.5, (a, b))).astype(dtype)  # noqa: E731
        self.p = {"in": new(inputs, hidden), "in_b": np.zeros(hidden, dtype), "out": new(hidden, 1, 0.1), "out_b": np.zeros(1, dtype)}
        for n in range(layers):
            self.p.update({f"w{n}": new(hidden, hidden, 0.5), f"b{n}": np.zeros(hidden, dtype), **{f"v{n}{r}": new(hidden, hidden, 0.5) for r in range(kinds)}})
        self.m, self.v = ({k: np.zeros_like(x) for k, x in self.p.items()} for _ in range(2))

    def forward(self, X, A, drop: float = 0.0):
        import numpy as np

        p, z = self.p, X @ self.p["in"] + self.p["in_b"]
        h, self.kept = np.maximum(z, 0), [(X, z > 0)]
        for n in range(self.layers):
            near = [A[r] @ h for r in range(self.kinds)]
            z = h @ p[f"w{n}"] + p[f"b{n}"]
            for r, x in enumerate(near):
                z = z + x @ p[f"v{n}{r}"]
            on = (z > 0).astype(h.dtype)
            if drop:
                on *= (self.rng.random(on.shape) >= drop) / (1 - drop)
            self.kept.append((h, near, on.astype(h.dtype)))
            h = h + z * self.kept[-1][2]
        self.last = h
        return (h @ p["out"] + p["out_b"])[..., 0]

    def backward(self, g, A) -> dict:
        """The slope of the loss for every weight, from its slope for the outputs."""
        p, d = self.p, {}
        flat = lambda x: x.reshape(-1, x.shape[-1])  # noqa: E731
        g = g[..., None]
        d["out"], d["out_b"] = flat(self.last).T @ flat(g), flat(g).sum(0)
        g = g @ p["out"].T
        for n in reversed(range(self.layers)):
            h, near, on = self.kept[n + 1]
            s = g * on
            d[f"w{n}"], d[f"b{n}"] = flat(h).T @ flat(s), flat(s).sum(0)
            g = g + s @ p[f"w{n}"].T
            for r, x in enumerate(near):
                d[f"v{n}{r}"] = flat(x).T @ flat(s)
                g = g + A[r].T @ (s @ p[f"v{n}{r}"].T)
        X, on = self.kept[0]
        s = g * on
        d["in"], d["in_b"] = flat(X).T @ flat(s), flat(s).sum(0)
        return d

    def step(self, d: dict, rate: float = 2e-3, decay: float = 1e-3) -> None:  # Adam
        import numpy as np

        self.t += 1
        for k, g in d.items():
            self.m[k] = 0.9 * self.m[k] + 0.1 * g
            self.v[k] = 0.999 * self.v[k] + 0.001 * g * g
            self.p[k] = self.p[k] * (1 - rate * decay) - rate * (self.m[k] / (1 - 0.9**self.t)) / (np.sqrt(self.v[k] / (1 - 0.999**self.t)) + 1e-8)


def loss(z, beat, ok):
    """(how wrong the guesses are, the slope for each): log loss of "beats the middle share"."""
    import numpy as np

    n = max(ok.sum(), 1)
    prob = 1 / (1 + np.exp(-np.clip(z, -30, 30)))
    return float((np.logaddexp(0, z) - beat * z)[ok].sum() / n), np.where(ok, (prob - beat) / n, 0).astype(z.dtype)


def teach(train: list[dict], check: list[dict], seed: int, graph: str | None, told=lambda: None) -> Net:
    """One network; it stops when the last quarter before the test year gets no better."""
    import numpy as np

    net = Net(train[0]["X"].shape[-1], 3 if graph else 0, seed)
    best, kept, bad = 1e9, net.p, 0
    for _ in range(EPOCHS):
        for k in net.rng.permutation(len(train)):
            w = train[k]
            A = w[graph]() if graph else ()
            net.step(net.backward(loss(net.forward(w["X"], A, 0.2), w["beat"], w["ok"])[1], A))
        told()
        now = np.mean([loss(net.forward(w["X"], w[graph]() if graph else ()), w["beat"], w["ok"])[0] for w in check])
        if now < best - 1e-5:
            best, kept, bad = now, {k: x.copy() for k, x in net.p.items()}, 0
        elif (bad := bad + 1) >= PATIENCE:
            break
    net.p = kept
    return net


# --------------------------------------------------------------------------- the test
def weeks(days, tickers, X, Y, got, there) -> dict[int, list[dict]]:
    """The trading days in pieces of WEEK days, by year; each year has its own shares."""
    import numpy as np

    at, out, by = {t: i for i, t in enumerate(tickers)}, {}, {}
    for y, t in got["chosen"]:
        by.setdefault(y, []).append(t)
    for y, shares in sorted(by.items()):
        ds = [i for i, d in enumerate(days) if d.year == y and i + 1 < len(days)]
        if y < FIRST or not ds:
            continue
        col = [at[t] for t in shares]
        mix = np.random.default_rng(y).permutation(len(shares))
        for k in range(0, len(ds), WEEK):
            d = ds[k:k + WEEK]
            r = Y[np.ix_(d, col)]
            ok = np.isfinite(r)
            ok[ok.sum(1) < min(50, len(shares) // 2)] = False
            middle = np.array([np.median(row[o]) if o.any() else 0 for row, o in zip(r, ok)], "float32")[:, None]
            more = np.where(ok, r - middle, 0).astype("float32")
            A = graphs(there, got["industry"], shares, d[0])
            few = [np.nonzero(a) for a in A]
            few = [(i.astype("int16"), j.astype("int16"), a[i, j]) for a, (i, j) in zip(A, few)]

            def full(few=few, n=len(shares), mix=None):
                B = np.zeros((3, n, n), "float32")
                for b, (i, j, w) in zip(B, few):
                    b[(i, j) if mix is None else (mix[i], mix[j])] = w
                return B

            out.setdefault(y, []).append({"days": d, "shares": shares, "X": X[np.ix_(d, col)], "ok": ok, "more": more, "beat": (more > 0).astype("float32"), "gnn": full,
                                          "gnn, wrong links": lambda full=full, mix=mix: full(mix=mix), "links": [len(i) for i, *_ in few]})
    return out


def score(guess, more, ok) -> dict:
    """For each day: how well the order of the guesses fits that of the returns, and what the best tenth earned above the middle share."""
    import numpy as np
    import pandas as pd

    ic, top, right, auc = [], [], [], []
    for z, r, o in zip(guess, more, ok):
        if o.sum() < 10:
            ic.append(np.nan), top.append(np.nan), right.append(np.nan), auc.append(np.nan)
            continue
        z, r = z[o], r[o]
        a, b = pd.Series(z).rank().to_numpy(), pd.Series(r).rank().to_numpy()
        ic.append(np.corrcoef(a, b)[0, 1] if a.std() and b.std() else 0)
        top.append(r[np.argsort(-z, kind="stable")[:max(len(z) // 10, 1)]].mean() * 1e4)
        up = r > 0
        right.append(((z > np.median(z)) == up).mean())
        n = up.sum() * (~up).sum()
        auc.append((a[up].sum() - up.sum() * (up.sum() + 1) / 2) / n if n else np.nan)
    return {k: np.array(v, float) for k, v in (("ic", ic), ("top", top), ("right", right), ("auc", auc))}


def summary(year: str, by: dict[str, dict], counts: int) -> list[tuple]:
    import numpy as np

    def t(x):
        x = x[np.isfinite(x)]
        return float(x.mean() / (x.std(ddof=1) / len(x) ** 0.5)) if len(x) > 2 and x.std() else None

    mean = lambda x: float(np.nanmean(x))  # noqa: E731
    base, rows = by[MODELS[0]], []
    for m, s in by.items():
        d = s["ic"] - base["ic"]
        rows.append((year, m, int(np.isfinite(s["ic"]).sum()), counts, mean(s["right"]), mean(s["auc"]), mean(s["ic"]), t(s["ic"]), mean(s["top"]), mean(s["top"]) - COST, None if s is base else mean(d), None if s is base else t(d)))
    return rows


def run(root: Path, told=lambda **k: None, got: dict | None = None, find=None) -> list[tuple]:
    """The whole test. A year that is done is kept, so after a stop it goes on with the next one."""
    import numpy as np
    import pandas as pd

    from . import names

    told(now="Reading prices, filings and deals")
    got = got or read(root)
    if not find:
        n = names.known(root)
        find = lambda text: n.find(text, True, title=False)  # noqa: E731
    log.info("%d prices, %d filings, %d deals, %d companies with an industry", *(len(got[k]) for k in ("prices", "filings", "deals", "industry")))
    told(now="Looking for companies that filings name")
    pairs = named(got["filings"], find)
    told(now="Preparing the days")
    days, tickers, X, Y, inputs = features(got)
    there = links(got, days, pairs)
    by = weeks(days, tickers, X, Y, got, there)
    log.info("%d days, %d shares, %d inputs: %s", len(days), len(tickers), len(inputs), ", ".join(inputs))
    for y, ws in by.items():
        log.info("%d: %d weeks; links on average: industry %d, deals %d, named in filings %d", y, len(ws), *np.mean([w["links"] for w in ws], axis=0))
    del X, Y
    mark = f"{days[-1]:%Y%m%d}-{len(got['prices'])}-{len(got['filings'])}-{len(got['deals'])}-{len(got['industry'])}"
    home, tests, scores = path(root).parent, [y for y in by if y >= TEST_FROM], {}
    home.mkdir(parents=True, exist_ok=True)
    frames = []
    for k, y in enumerate(tests):
        file = home / f"guesses_{y}_{mark}.parquet"
        if not file.exists():
            train = [w for z in by if z < y for w in by[z]]
            train, check = train[:-13], train[-13:]
            guess = {}
            for m in MODELS:
                for s in range(SEEDS):
                    told(now=f"Testing {y}: {m}, {s + 1} of {SEEDS}", done=k, total=len(tests))
                    begun, graph = time.time(), None if m == MODELS[0] else m
                    net = teach(train, check, 100 * y + s, graph, lambda: told())
                    z = [net.forward(w["X"], w[graph]() if graph else ()) for w in by[y]]
                    guess[m] = [a + b / SEEDS for a, b in zip(guess.get(m, [0] * len(z)), z)]
                    log.info("%d %s %d: %.0f s", y, m, s + 1, time.time() - begun)
                    if y == tests[-1]:
                        np.savez(home / f"weights_{m.replace(', ', '_').replace(' ', '_')}_{s}.npz", inputs=inputs, **net.p)
            rows = [pd.DataFrame({"ticker": np.array(w["shares"])[j], "date": days[np.array(w["days"])[i] + 1], "model": m, "score": guess[m][n][i, j], "return_above_middle": w["more"][i, j]})
                    for m in MODELS for n, w in enumerate(by[y]) for i, j in [np.nonzero(w["ok"])]]
            pd.concat(rows).to_parquet(file.with_suffix(".tmp"), index=False)
            file.with_suffix(".tmp").replace(file)
        frames.append(pd.read_parquet(file))
        f, by_model = frames[-1], {}
        for m in MODELS:
            g = f[f["model"] == m]
            z, r = (g.pivot(index="date", columns="ticker", values=c) for c in ("score", "return_above_middle"))
            by_model[m] = score(z.to_numpy(), r.to_numpy(), z.notna().to_numpy())
        scores[y] = by_model, len(f) // len(MODELS)
        log.info("%d: %s", y, "; ".join(f"{r[1]}: ic {r[6]:.4f}, best tenth {r[8]:.1f} bp" for r in summary(str(y), *scores[y])))
    rows = [r for y in scores for r in summary(str(y), *scores[y])]
    if scores:
        rows += summary("all", {m: {k: np.concatenate([scores[y][0][m][k] for y in scores]) for k in ("ic", "top", "right", "auc")} for m in MODELS}, sum(c for _, c in scores.values()))
    with table(root) as con:
        every = pd.concat(frames) if frames else None
        con.begin()
        con.executemany(f"INSERT INTO results VALUES ('{datetime.now()}', {', '.join('?' * 12)})", rows)
        con.execute("DELETE FROM predictions")
        con.execute("INSERT INTO predictions SELECT ticker, date::DATE, model, score, return_above_middle FROM every")
        con.commit()
    return rows


# --------------------------------------------------------------------------- the queue
def state(root: Path) -> dict:
    p = Path(root) / "_cache" / "gnn_state.json"
    return json.loads(p.read_text()) if p.exists() else {}


def note(root: Path, **k) -> None:
    p = Path(root) / "_cache" / "gnn_state.json"
    s = {**state(root), **k, "at": datetime.now().isoformat(timespec="seconds"), "pid": os.getpid()}
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(s))
    tmp.replace(p)


def busy(root: Path) -> bool:
    return system.held(Path(root) / "_cache" / "gnn.lock")


def pending(root: Path) -> bool:
    s = state(root)
    return bool(s) and not s.get("finished") and s.get("tries", 0) < 3


def start(root: Path) -> None:
    if not busy(root):
        (Path(root).parent / "logs").mkdir(exist_ok=True)
        system.background(system.python("-m", "hedgedelta.gnn"), system.HERE, Path(root).parent / "logs" / "gnn.log")


def ready(root: Path) -> str | None:
    """None if it can begin; otherwise what it waits for."""
    from . import update

    p = Path(root) / "_cache" / "extra_state.json"
    if not update.backfill_finished() or update.backfill_running():
        return "Waiting for the full download to finish"
    if not p.exists() or not (s := json.loads(p.read_text())).get("caught_up") and not s.get("finished"):
        return "Waiting for the catch-up after the full download"
    con = None
    try:
        con = _market(root, 0)
        if con.execute("SELECT count(*) FROM announcements").fetchone()[0] < 100000:
            return "Waiting for the filings to be loaded into the database"
    except duckdb.Error:
        return "Waiting for the database"
    finally:
        if con:
            con.close()
    return None


def main() -> None:
    from . import update

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    root = update.PROJECT / "data"
    f = (root / "_cache" / "gnn.lock").open("a")
    if not system.lock(f):
        log.info("already running")
        return
    if state(root).get("finished"):
        log.info("finished already; delete data/_cache/gnn_state.json to do it again")
        return
    system.stay_awake()
    if hasattr(os, "nice"):
        os.nice(10)  # everything else goes first
    log.info("queued")
    while why := ready(root):
        note(root, now=why)
        time.sleep(60)
    note(root, started=datetime.now().isoformat(timespec="seconds"), tries=state(root).get("tries", 0) + 1)
    try:
        run(root, lambda **k: note(root, **k))
    except Exception as e:
        log.exception("stopped")
        note(root, now=f"Stopped: {type(e).__name__}: {str(e)[:150]}. See logs/gnn.log")
        raise
    note(root, finished=datetime.now().isoformat(timespec="seconds"), now=None)
    log.info("FINISHED")


if __name__ == "__main__":
    main()
