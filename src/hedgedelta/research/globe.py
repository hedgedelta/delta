"""What moves with a company and what moves against it, for the globe.

Correlation of the daily changes over the last year. Between two shares the middle of all shares is taken out first: otherwise nearly everything
moves together with the market. A tie counts only if it has the same direction in both halves of the year. It shows what went together, not why."""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

from . import ram
from .figures import LARGE

log = logging.getLogger("hedgedelta.research")
LEAST = 0.12
THINGS = {"BSE Energy": "Energy", "BSE 500 OIL & GAS": "Oil and gas", "BSE BANKEX": "Banks", "BSE Financial Services": "Financial services", "BSE Information Technology": "IT", "BSE Healthcare": "Healthcare", "BSE 500 AUTO": "Cars", "BSE 500 METAL": "Metals", "BSE Fast Moving Consumer Goods": "Consumer goods", "BSE 500 REALTY": "Real estate", "BSE POWER": "Power", "BSE 500 CAPITAL GOODS": "Capital goods",
          "BSE Telecommunication": "Telecom", "BSE 500 Chemicals": "Chemicals", "BSE India Defence": "Defence", "BSE India Infrastructure Index": "Infrastructure", "BSE PSU": "State-owned companies", "BSE SmallCap": "Small companies", "BSE SENSEX": "Sensex", "BSE 500 Media Entertainment and Publication": "Media", "BSE 500 Textiles": "Textiles", "BSE 8-13 Year G-Sec Index": "Government bonds"}
FUNDS = {"GOLDBEES": "Gold", "SILVERBEES": "Silver", "MON100": "Nasdaq 100", "HNGSNGBEES": "Hong Kong shares"}


class Together:
    """The daily changes of the last year, read once for each market database."""

    def __init__(self, root: Path):
        self.root, self.of, self.lock, self.ties = Path(root), None, threading.Lock(), {}

    def read(self) -> bool:
        with self.lock:
            at = ram.state(self.root)
            if self.of == at:
                return at is not None
            con = ram.market(self.root, 5)
            try:
                d = con.execute("SELECT ticker, date, ret FROM returns WHERE date > (SELECT max(date) FROM returns) - 366 AND (ticker IN (SELECT ticker FROM latest WHERE avg_turnover_1m > 1e6))").df().pivot(index="date", columns="ticker", values="ret")
                d = d[d.notna().sum(axis=1) > d.shape[1] / 5]
                i = con.execute("SELECT index_name, date, max(close) AS close FROM bse_index_prices WHERE date > (SELECT max(date) FROM returns) - 366 GROUP BY 1, 2").df().pivot(index="date", columns="index_name", values="close")
                self.large = {t for t, in con.execute("SELECT ticker FROM latest WHERE market_cap > ?", [LARGE]).fetchall()}
            finally:
                con.close()
            i = i.reindex(d.index)
            things = {name: i[k].pct_change(fill_method=None) for k, name in THINGS.items() if k in i}
            if "BSE DOLLEX 30" in i and "BSE SENSEX" in i:
                things["Rupee against the dollar"] = (i["BSE DOLLEX 30"] / i["BSE SENSEX"]).pct_change(fill_method=None)  # the same shares in dollars and in rupees
            things |= {name: d[k] for k, name in FUNDS.items() if k in d}
            self.raw, self.own, self.things, self.ties, self.of = d, d.sub(d.median(axis=1), axis=0), things, {}, at
            self.last = str(d.index[-1])[:10] if len(d) else None
            return True

    @staticmethod
    def pair(a, b) -> float | None:
        """The correlation; None when it rests on few days or changes its direction between the halves of the year."""
        import numpy as np

        ok = (a.notna() & b.notna()).to_numpy()
        x, y = a.to_numpy(float)[ok], b.to_numpy(float)[ok]
        if len(x) < 120:
            return None
        x, y = np.clip(x, -0.15, 0.15), np.clip(y, -0.15, 0.15)  # one wild day must not make a tie
        h = len(x) // 2
        parts = [np.corrcoef(x[s], y[s])[0, 1] for s in (slice(None), slice(h), slice(h, None))]
        return round(float(parts[0]), 3) if np.isfinite(parts).all() and parts[1] * parts[2] > 0 else None

    def shares(self, a: str, b: str) -> float | None:
        if not self.read() or a not in self.own or b not in self.own:
            return None
        ties, k = self.ties, (a, b)
        if k not in ties:
            ties[k] = self.pair(self.own[a], self.own[b])
        return ties[k]

    def all(self, t: str, best: int = 13) -> tuple[list, list]:
        """The large companies with the strongest ties to a share, and the parts of the market."""
        if not self.read() or t not in self.own:
            return [], []
        ties, k = self.ties, (t, best)
        if k not in ties:
            ties[k] = self._all(t, best)
        return ties[k]

    def _all(self, t: str, best: int) -> tuple[list, list]:
        me = self.own[t]
        r = [(o, v) for o in self.large if o != t and o in self.own and (v := self.pair(me, self.own[o])) is not None and abs(v) >= LEAST]
        r.sort(key=lambda x: (-x[1], x[0]))
        up, down = [x for x in r if x[1] > 0][:best], [x for x in reversed(r) if x[1] < 0][:best - 3]
        things = [(n, v) for n, s in self.things.items() if (v := self.pair(self.raw[t], s)) is not None and abs(v) >= LEAST]
        return up + down, sorted(things, key=lambda x: -abs(x[1]))[:12]


def sign(g, both: Together | None, part: dict) -> dict:
    """Give each link of a piece of the graph its direction: r from -1 to 1. Links without one are only ties."""
    kinds, done = {n["id"]: n for n in part["nodes"]}, {}
    for x in part["links"]:
        a, b = kinds.get(x["a"]), kinds.get(x["b"])
        if not a or not b or "r" in x:
            continue
        news, other = (a, b) if a["kind"] == "news" else (b, a)
        if news["kind"] == "news" and other["kind"] == "company":
            said = g.tones.get((g.nodes[news["id"]][0], other["ticker"]))
            if said and said[0] == "event" and said[1]:
                x["r"], x["means"] = 0.5 * (1 if said[1] > 0 else -1), "good news" if said[1] > 0 else "bad news"
        elif a["kind"] == b["kind"] == "company" and both:
            k = tuple(sorted((a["ticker"], b["ticker"])))
            if k not in done:
                try:
                    done[k] = both.shares(*k)
                except Exception as e:  # noqa: BLE001 - the database is being written: the tie stays without a direction
                    log.info("correlation: %s", e)
                    done[k] = None
            if done[k] is not None and abs(done[k]) >= LEAST:
                x["r"] = done[k]
    return part


def around(g, both: Together, i: int) -> dict:
    """The globe of one entry: a company with what moves with it and against it, its news, and its closest ties; others with their ties."""
    n = g.nodes[i]
    if n[1] != "company":
        return sign(g, both, g.around(i, 44))
    nodes, links, t = {i: g.node(i)}, [], n[3]
    try:
        shares, things = both.all(t)
    except Exception as e:  # noqa: BLE001
        log.info("globe: %s", e)
        shares, things = [], []
    for o, v in shares:
        k = g.at.get("c:" + o)
        if k is not None:
            nodes[k] = g.node(k)
            links.append({"id": f"r{k}", "a": i, "b": k, "kind": "price", "says": "Prices move together" if v > 0 else "Prices move against each other", "label": f"{v:+.2f}, the market taken out", "r": v, "money": 0, "amount": None, "last": both.last, "facts": []})
    for name, v in things:
        k = "x:" + name
        nodes[k] = {"id": k, "kind": "market", "name": name, "ticker": None, "links": 1, "leads": 0, "about": {}}
        links.append({"id": k, "a": i, "b": k, "kind": "price", "says": "Moves together with it" if v > 0 else "Moves against it", "label": f"{v:+.2f}", "r": v, "money": 0, "amount": None, "last": both.last, "facts": []})
    with g.lock:
        near = [(o, j) for o, j in g.near[i] if g.nodes[o][1] == "news"]
        near.sort(key=lambda x: str(g.about(x[0]).get("when")), reverse=True)
        judged = [x for x in near if (y := g.tones.get((g.nodes[x[0]][0], t))) and y[0] == "event" and y[1]][:8]
        ties = sorted(((g.weight(j), o, j) for o, j in g.near[i] if g.nodes[o][1] in ("person", "firm", "project", "company") and o not in nodes), reverse=True)
        seen, close = set(), []
        for _, o, j in ties:
            if o not in seen and sum(g.nodes[o][1] == g.nodes[p][1] for p, _ in close) < 5:
                seen.add(o)
                close.append((o, j))
            if len(close) >= 12:
                break
        for o, j in judged + close:
            nodes[o] = g.node(o)
            links.append(g.edge(j))
    return sign(g, both, {"nodes": list(nodes.values()), "links": links, "total": len(g.near[i]), "until": both.last if shares or things else None})
