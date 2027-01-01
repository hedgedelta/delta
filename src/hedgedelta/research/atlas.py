"""The whole market as one map of connections, in place of the globe (Nik, 1 Jan 2027: "connect all the information interconnected like this").

Companies, the investors and firms tied to them, the people on their boards, their sectors, the signals the research papers study, and the
latest news: each a dot, sized by its ties. Ties come from the graph (deals, holdings, directors, loans, groups ...), from the sector of each
company, from the predictor (a company that ranks in the top tenth on a signal is tied to it) and from the news that names it.
The clusters are found in the page (Louvain), so the colours show which names gather together, not a label anyone gave them."""
from __future__ import annotations

import json
import threading
import time
from collections import defaultdict
from pathlib import Path

KINDS = ("company", "firm", "person", "project", "sector", "signal", "news")
_lock = threading.Lock()
_kept: dict = {}


def _scores(g) -> list[float]:
    """Each entry's weight: the sum of its ties, worked out once for each graph."""
    # while news is read the graph grows by the minute: weigh it again every ten minutes, not on each new story
    if _kept.get("graph") != id(g) or time.time() - _kept.get("at", 0) > 600:
        with g.lock:
            s = [0.0] * len(g.nodes)
            for j, e in enumerate(g.edges):
                w = g.weight(j)
                s[e[0]] += w
                s[e[1]] += w
        _kept.update(graph=id(g), at=time.time(), scores=s)
    s = _kept["scores"]
    if len(s) < len(g.nodes):
        s.extend([0.0] * (len(g.nodes) - len(s)))
    return s


def _signals(root: Path) -> tuple[list[dict], dict[str, list]]:
    try:
        m = json.loads((Path(root) / "research" / "papers" / "machine.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], {}
    return m.get("inputs") or [], m.get("now") or {}


def atlas(g, root: Path, most: int = 420, sector: str = "", kinds: str = "") -> dict:
    """The map, kept a minute; while the graph is busy taking in news, the last one at once instead of a wait (it took half a minute)."""
    key = (id(g), most, sector, kinds)
    old = _maps.get(key)
    if old and time.time() - old[0] < 60:
        return old[1]
    if not g.lock.acquire(timeout=1.5 if old else 120):
        return old[1]
    try:
        m = _atlas(g, root, most, sector, kinds)
    finally:
        g.lock.release()
    _maps[key] = (time.time(), m)
    return m


_maps: dict = {}


def _atlas(g, root: Path, most: int = 420, sector: str = "", kinds: str = "") -> dict:
    """The map: the `most` heaviest names (about half companies), their sectors, the signals and the latest news, and every tie between them."""
    want = set((kinds or ",".join(KINDS)).split(","))
    scores = _scores(g)
    share = {"company": 0.5, "firm": 0.3, "person": 0.12, "project": 0.08}
    picked: list[int] = []
    with g.lock:
        by = defaultdict(list)
        for i, n in enumerate(g.nodes):
            k = n[1]
            if k in share and k in want:
                if sector and k == "company" and (g.about(i).get("sector") or "") != sector:
                    continue
                by[k].append(i)
        for k, ids in by.items():
            ids.sort(key=lambda i: -scores[i])
            picked += ids[: max(4, int(most * share[k]))] if k == "company" or not sector else ids[: int(most * share[k] * 0.5)]
        inside = set(picked)
        if sector:  # others only where they touch a company of the sector
            firms = {i for i in inside if g.nodes[i][1] != "company"}
            touch = {o for i in inside if g.nodes[i][1] == "company" for o, _ in g.near[i]}
            inside -= firms - touch
        nodes = {i: _node(g, i, scores[i]) for i in inside}
        pairs: dict[tuple, dict] = {}
        for i in inside:
            for o, j in g.near[i]:
                if o in inside and i < o:
                    p = pairs.setdefault((i, o), {"a": i, "b": o, "w": 0.0, "kinds": defaultdict(int)})
                    p["w"] += g.weight(j)
                    p["kinds"][g.edges[j][2]] += 1
        news = []
        if "news" in want:
            tickers = {n[3]: i for i, n in enumerate(g.nodes) if n[1] == "company" and i in inside}
            stories = sorted((i for i, n in enumerate(g.nodes) if n[1] == "news"), key=lambda i: str(g.about(i).get("when")), reverse=True)
            for s in stories:
                named = [o for o, _ in g.near[s] if o in inside]
                if named:
                    news.append(s)
                    nodes[s] = _node(g, s, 1.0 + len(named))
                    for o in named[:6]:
                        pairs[(min(s, o), max(s, o))] = {"a": s, "b": o, "w": 1.0, "kinds": {"mentions": 1}}
                if len(news) >= 40:
                    break
    links = [{"a": p["a"], "b": p["b"], "w": round(p["w"], 2), "kind": max(p["kinds"], key=p["kinds"].get), "n": sum(p["kinds"].values())} for p in pairs.values()]
    # sectors: one dot each, tied to its companies
    if "sector" in want:
        for i, n in list(nodes.items()):
            if n["kind"] == "company" and n.get("sector"):
                key = "s:" + n["sector"]
                nodes.setdefault(key, {"id": key, "kind": "sector", "name": n["sector"], "w": 0.0})["w"] += 1
                links.append({"a": i, "b": key, "w": 0.6, "kind": "sector", "n": 1})
    # the signals of the research papers: a company in the top tenth of one is tied to it
    if "signal" in want:
        inputs, now = _signals(root)
        tick = {n.get("ticker"): i for i, n in nodes.items() if n["kind"] == "company"}
        for k, x in enumerate(inputs):
            key = "p:" + x["key"]
            sig = {"id": key, "kind": "signal", "name": x.get("signal") or x["key"], "w": 2.0 + (x.get("papers") or 0) / 60, "about": {"papers": x.get("papers"), "text": x.get("text"), "weight": x.get("weight")}}
            ties = [(t, v[k + 1]) for t, v in now.items() if t in tick and len(v) > k + 1 and v[k + 1] is not None and v[k + 1] >= 90]
            if ties:
                nodes[key] = sig
                links += [{"a": tick[t], "b": key, "w": 0.4, "kind": "signal", "n": 1, "place": v} for t, v in ties]
    degree = defaultdict(int)
    for x in links:
        degree[x["a"]] += 1
        degree[x["b"]] += 1
    out = [n for n in nodes.values() if degree[n["id"]]]
    for n in out:
        n["deg"] = degree[n["id"]]
    return {"nodes": out, "links": links, "sectors": sorted({n["name"] for n in out if n["kind"] == "sector"}), "made": g.meta.get("made")}


def _node(g, i: int, w: float) -> dict:
    n = g.node(i)
    about = n.get("about") or {}
    return {"id": i, "kind": n["kind"], "name": n["name"], "ticker": n.get("ticker"), "sector": about.get("sector"), "w": round(w, 2), "about": {k: about[k] for k in ("sector", "industry", "when", "source", "market_cap") if k in about}}


def sectors(g) -> list[str]:
    with g.lock:
        return sorted({g.about(i).get("sector") for i, n in enumerate(g.nodes) if n[1] == "company"} - {None, ""})
