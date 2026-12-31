"""A graph neural network for this graph: it learns from who is linked to whom which links are usual, and which are missing.

Every kind of link has weights of its own in each direction (a relational network), and a link counts for more when it is recent and large.
It is tested on the links that were first seen in the last months, which it did not get to see, against simpler ways of guessing. Then it
learns from all links, and what it keeps is a row of numbers for each entry: entries with similar rows stand in similar places of the graph.
News of the papers is not used here: their terms do not allow training. Only numpy is needed."""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta
from pathlib import Path

import duckdb

from . import build

log = logging.getLogger("hedgedelta.research")
SIZE, STEPS, MORE, RATE = 32, 110, 25, 0.01
FAMILY = {"insider": 0, "director": 1, "holds": 2, "funds": 2, "group": 3, "loan": 4, "repay": 4, "invest": 4, "guarantee": 4, "lends": 4, "trade": 5, "pay": 5, "other": 5, "order": 5, "deal": 6, "swap": 6, "pledge": 7, "auditor": 8, "builds": 9, "rates": 10}
NAMES = ["insider", "director", "holding", "group", "loan or investment", "business", "deal", "pledge", "auditor", "project", "rating"]


def path(root: Path) -> Path:
    return build.folder(root) / "net.npz"


class Wires:
    """The links of one kind in one direction: adds up what comes in at each entry."""

    def __init__(self, src, dst, w, n):
        import numpy as np

        self.n, self.src, self.dst, self.w = n, src, dst, w.astype("float32")
        self.by_dst, self.by_src = np.argsort(dst, kind="stable"), np.argsort(src, kind="stable")
        self.at_dst, self.at_src = (self.starts(x[o]) for x, o in ((dst, self.by_dst), (src, self.by_src)))
        self.use(np.ones(len(src), "float32"))

    @staticmethod
    def starts(x):
        import numpy as np

        first = np.flatnonzero(np.r_[True, x[1:] != x[:-1]]) if len(x) else np.zeros(0, int)
        return first, x[first]

    def use(self, on) -> None:
        import numpy as np

        w = self.w * on
        self.now = (w / np.maximum(np.bincount(self.dst, w, self.n), 1e-6)[self.dst]).astype("float32")

    def __call__(self, h, back: bool = False):
        import numpy as np

        out = np.zeros((self.n, h.shape[1]), "float32")
        if len(self.src):
            order, (first, who), take = (self.by_src, self.at_src, self.dst) if back else (self.by_dst, self.at_dst, self.src)
            out[who] = np.add.reduceat(h[take[order]] * self.now[order, None], first, axis=0)
        return out


class Net:
    def __init__(self, inputs, families: int, seed: int = 1):
        import numpy as np

        self.rng, self.X, self.t = np.random.default_rng(seed), inputs, 0
        new = lambda a, b, k=1.0: (self.rng.normal(0, k * (2 / (a + b)) ** 0.5, (a, b))).astype("float32")  # noqa: E731
        self.p = {"own": self.rng.normal(0, 0.1, (len(inputs), SIZE)).astype("float32"), "in": new(inputs.shape[1], SIZE)}
        for layer in (0, 1):
            self.p[f"w{layer}"] = np.eye(SIZE, dtype="float32") * 0.5
            self.p.update({f"v{layer}{r}": new(SIZE, SIZE, 0.4) for r in range(2 * families)})
        self.p["rel"] = (np.ones((families, SIZE)) * 0.5 + self.rng.normal(0, 0.1, (families, SIZE))).astype("float32")
        self.p["bias"] = np.zeros((families, 1), "float32")
        self.m, self.v = ({k: np.zeros_like(x) for k, x in self.p.items()} for _ in range(2))

    def forward(self, wires):
        import numpy as np

        h = self.p["own"] + self.X @ self.p["in"]
        self.kept = []
        for layer in (0, 1):
            near = [w(h) if len(w.src) else None for w in wires]
            z = h @ self.p[f"w{layer}"]
            for r, x in enumerate(near):
                if x is not None:
                    z += x @ self.p[f"v{layer}{r}"]
            t = np.tanh(z)
            self.kept.append((h, near, 1 - t * t))
            h = h * 0.5 + t
        return h

    def backward(self, g, wires) -> dict:
        d = {}
        for layer in (1, 0):
            h, near, slope = self.kept[layer]
            s = g * slope
            d[f"w{layer}"] = h.T @ s
            g = g * 0.5 + s @ self.p[f"w{layer}"].T
            for r, x in enumerate(near):
                if x is not None:
                    d[f"v{layer}{r}"] = x.T @ s
                    g += wires[r](s @ self.p[f"v{layer}{r}"].T, back=True)
        d["own"], d["in"] = g, self.X.T @ g
        return d

    def guess(self, h, a, r, b):
        return (h[a] * self.p["rel"][r] * h[b]).sum(1) + self.p["bias"][r, 0]

    def step(self, wires, a, r, b, y, rate: float) -> float:
        import numpy as np

        h = self.forward(wires)
        z = self.guess(h, a, r, b)
        prob = 1 / (1 + np.exp(-np.clip(z, -30, 30)))
        e = ((prob - y) / len(y)).astype("float32")[:, None]
        g = np.zeros_like(h)
        rel = self.p["rel"][r]
        for c in range(SIZE):
            g[:, c] = np.bincount(a, (e[:, 0] * rel[:, c] * h[b, c]), len(h)) + np.bincount(b, (e[:, 0] * rel[:, c] * h[a, c]), len(h))
        d = self.backward(g, wires)
        d["rel"], d["bias"] = np.zeros_like(self.p["rel"]), np.zeros_like(self.p["bias"])
        np.add.at(d["rel"], r, e * h[a] * h[b])
        np.add.at(d["bias"], r, e)
        self.t += 1
        for k, x in d.items():
            self.m[k] = 0.9 * self.m[k] + 0.1 * x
            self.v[k] = 0.99 * self.v[k] + 0.01 * x * x
            self.p[k] = self.p[k] * (1 - rate * 0.01) - rate * (self.m[k] / (1 - 0.9**self.t)) / (np.sqrt(self.v[k] / (1 - 0.99**self.t)) + 1e-8)
        return float((np.logaddexp(0, z) - y * z).mean())


def auc(good, bad) -> float:
    """How often a real link gets a higher score than a made-up one; 0.5 is guessing."""
    import pandas as pd

    r = pd.Series([*good, *bad]).rank().to_numpy()
    n, m = len(good), len(bad)
    return float((r[:n].sum() - n * (n + 1) / 2) / (n * m)) if n and m else float("nan")


def read(root: Path):
    with duckdb.connect(str(build.path(root)), read_only=True) as con:
        nodes = con.execute("SELECT id, kind, json_extract_string(about, 'sector') AS sector FROM nodes ORDER BY id").df()
        edges = con.execute("SELECT a, b, kind, first, last, amount, times FROM edges WHERE kind IN (SELECT unnest(?))", [list(FAMILY)]).df()
    return nodes, edges


def train(root: Path, told=lambda text: None, nodes=None, edges=None, steps: int = STEPS, more: int = MORE) -> dict:
    import numpy as np
    import pandas as pd

    begun = time.time()
    if nodes is None:
        nodes, edges = read(root)
    n, k = len(nodes), len(NAMES)
    a, b = edges["a"].to_numpy(), edges["b"].to_numpy()
    r = edges["kind"].map(FAMILY).to_numpy()
    last = pd.to_datetime(edges["last"], errors="coerce")
    now = last.max() if last.notna().any() else pd.Timestamp(datetime.now())
    age = ((now - last).dt.days / 365).fillna(6).clip(0, 20).to_numpy()
    weight = (np.exp(-age / 4) + 0.1) * (1 + np.log10(1 + edges["amount"].fillna(0).to_numpy(float) / 1e6))
    sector = pd.Categorical(nodes["sector"]).codes
    X = np.zeros((n, 5 + 2 * k + 24), "float32")
    X[np.arange(n), pd.Categorical(nodes["kind"], ["company", "firm", "person", "project", "filing"]).codes] = 1
    X[np.flatnonzero(sector >= 0), 5 + 2 * k + sector[sector >= 0] % 24] = 1
    rng = np.random.default_rng(7)

    def ready(on):
        """The wires of these links, and how many of each kind every entry has."""
        Y = X.copy()
        for f in range(k):
            m = on & (r == f)
            Y[:, 5 + 2 * f], Y[:, 6 + 2 * f] = np.log1p(np.bincount(a[m], minlength=n)) / 3, np.log1p(np.bincount(b[m], minlength=n)) / 3
        at = [np.flatnonzero(on & (r == f)) for f in range(k)]
        return Y, at, [w for i in at for w in (Wires(a[i], b[i], weight[i], n), Wires(b[i], a[i], weight[i], n))]

    def false_ones(i):
        """Links that are not there: the same kind, one end swapped for an end of another link of that kind, so busy entries come up as often as in real ones."""
        x, y = a[i].copy(), b[i].copy()
        for f in np.unique(r[i]):
            m = np.flatnonzero(r[i] == f)
            pool = np.flatnonzero(r == f)
            other = pool[rng.integers(0, len(pool), len(m))]
            left = rng.random(len(m)) < 0.5
            x[m[left]], y[m[~left]] = a[other[left]], b[other[~left]]
        new = ~np.isin(x.astype("int64") * n + y, real) & (x != y)
        return x[new], r[i][new], y[new]

    real = a.astype("int64") * n + b

    def learn(net, on, steps, rate, what):
        net.X, at, wires = ready(on)
        for s in range(steps):
            asked = []
            for f, i in enumerate(at):  # a part of the links is hidden, and has to be guessed from the others
                hide = rng.random(len(i)) < 0.25
                wires[2 * f].use(~hide), wires[2 * f + 1].use(~hide)
                asked.append(i[hide])
            i = np.concatenate(asked)
            fa, fr, fb = false_ones(i)
            loss = net.step(wires, np.r_[a[i], fa], np.r_[r[i], fr], np.r_[b[i], fb], np.r_[np.ones(len(i)), np.zeros(len(fa))].astype("float32"), rate * min(1, (steps - s) / (steps * 0.3)))
            if s % 10 == 9:
                told(f"{what}: {s + 1} of {steps}")
                log.info("%s %d of %d: loss %.4f, %.0f s", what, s + 1, steps, loss, time.time() - begun)
        for w in wires:
            w.use(np.ones(len(w.src), "float32"))
        return net.forward(wires)

    # the test: only links from before the last months
    cut = now - timedelta(days=180)
    first = pd.to_datetime(edges["first"], errors="coerce")
    fresh = (first >= cut).to_numpy()
    known = np.bincount(np.r_[a[~fresh], b[~fresh]], minlength=n) > 0
    test = np.flatnonzero(fresh & known[a] & known[b])
    net = Net(X, k)
    h = learn(net, ~fresh, steps, RATE, "Learning")
    fa, fr, fb = false_ones(test)
    degree = np.bincount(np.r_[a[~fresh], b[~fresh]], minlength=n)
    near: dict[int, set] = {}
    wanted = set(np.r_[a[test], b[test], fa, fb].tolist())
    for x, y in zip(a[~fresh].tolist(), b[~fresh].tolist()):
        if x in wanted:
            near.setdefault(x, set()).add(y)
        if y in wanted:
            near.setdefault(y, set()).add(x)

    def via(x, y):  # a new link between a and b is likely if the neighbours of a are linked to neighbours of b: paths of three
        out = []
        for p, q in zip(x.tolist(), y.tolist()):
            s, t = near.get(p, set()), near.get(q, set())
            out.append(sum(len(near.get(z, set()) & t) / max(degree[z], 1) for z in s if z in near) + len(s & t))
        return out

    good, bad = net.guess(h, a[test], r[test], b[test]), net.guess(h, fa, fr, fb)
    result = {"links": int(len(a)), "entries": int(n), "tested": int(len(test)), "since": str(cut.date()), "auc": auc(good, bad), "auc_common": auc(via(a[test], b[test]), via(fa, fb)), "auc_busy": auc(np.log1p(degree[a[test]]) + np.log1p(degree[b[test]]), np.log1p(degree[fa]) + np.log1p(degree[fb])),
              "by_kind": {NAMES[f]: [int((r[test] == f).sum()), round(auc(good[r[test] == f], bad[fr == f]), 3)] for f in range(k) if (r[test] == f).sum() >= 30}}
    log.info("test: %s", result)
    h = learn(net, np.ones(len(a), bool), more, RATE / 2, "Learning from all links")
    result |= {"at": datetime.now().isoformat(timespec="seconds"), "seconds": round(time.time() - begun)}
    if root:
        with duckdb.connect(str(build.path(root)), read_only=True) as con:
            made = con.execute("SELECT made FROM meta").fetchone()[0]
        new = path(root).with_name("net.new.npz")
        np.savez(new, h=h.astype("float32"), rel=net.p["rel"], bias=net.p["bias"], made=made, result=json.dumps(result))
        from .. import system

        system.replace(new, path(root))
    return result
