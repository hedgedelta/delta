"""Personal portfolio: every portfolio of a user at once, for the tab of that name on the Research page.

Nik, 1 Jan 2027: "Make them in a new tab called personal portfolio with all your portfolios and combination of all of these ...
Build this tab like a million dollar project. Make it super fast." (pictures: a personal stock portfolio dashboard, a fund
dashboard, a model portfolio page with performance against a benchmark, holdings mix, sector exposure and the downside.)

One answer holds it all: the total and today's move, each portfolio, every holding across them (with today's move and a year of
closes), the sectors, returns over each span against the Sensex, and the worst fall. It is kept a minute, and every portfolio in it
comes from folio's own store (folio.one_now), so it opens at once.
"""
from __future__ import annotations

import threading
import time
from datetime import date, timedelta
from pathlib import Path

from . import build, folio, optimise

_kept: dict = {}
_lock = threading.Lock()
SPANS = [("1W", 7), ("1M", 30), ("3M", 91), ("6M", 182), ("YTD", None), ("1Y", 365)]


def _spans(line: list) -> dict:
    """Returns over each span from a line of [date, portfolio, _, sensex] (each as a growth of 1), and the worst fall of each."""
    pts = [(date.fromisoformat(str(r[0])[:10]), r[1], r[3]) for r in line if r[1] is not None]
    if len(pts) < 2:
        return {}
    last_day, last_p = pts[-1][0], pts[-1][1]
    sx = [(d, s) for d, _, s in pts if s is not None]
    last_s = sx[-1][1] if sx else None

    # in the first week of January "this year" has no days yet: the year just ended takes its place
    ytd = date(last_day.year, 1, 1) if (last_day - date(last_day.year, 1, 1)).days >= 7 else date(last_day.year - 1, 1, 1)

    def at(days):
        start = ytd if days is None else last_day - timedelta(days=days)
        if pts[0][0] > start + timedelta(days=3):
            return None
        p0 = next((p for d, p, _ in pts if d >= start), None)
        s0 = next((s for d, s in sx if d >= start), None)
        return {"mine": last_p / p0 - 1 if p0 else None, "sensex": (last_s / s0 - 1) if s0 and last_s else None}

    def fall(vals):
        top, worst = vals[0], 0.0
        for v in vals:
            top = max(top, v)
            worst = min(worst, v / top - 1)
        return worst

    return {"spans": {k: at(d) for k, d in SPANS}, "fall": fall([p for _, p, _ in pts]), "fall_sensex": fall([s for _, s in sx]) if len(sx) > 1 else None,
            "from": str(pts[0][0]), "to": str(last_day), "ytd_label": "YTD" if ytd.year == last_day.year else str(ytd.year)}


def overview(root: Path, user: str | None, only: str = "") -> dict:
    """`only`: one portfolio by name; left out, all of them as one."""
    if not user:
        return {"user": None, "portfolios": []}
    key = f"{user}|{only}"
    with _lock:
        k = _kept.get(key)
        if k and time.time() - k[0] < 60:
            return k[1]
    every = [p["name"] for p in folio.mine(root, user)]
    names = [n for n in every if n == only] if only in every else every
    heat = {s["t"]: s for s in optimise.heat(root)["shares"]}
    ports, making = [], []
    for n in names:
        p = folio.one_now(root, user, n)
        if not p or p.get("making"):
            making.append(n)
            continue
        today = sum(h["worth"] * (heat.get(h["ticker"], {}).get("d") or 0) / (1 + (heat.get(h["ticker"], {}).get("d") or 0)) for h in p["holdings"])
        s = _spans(p.get("back") or p.get("line") or [])
        ports.append({"name": n, "worth": p["worth"], "cash": p["cash"], "amount": p["amount"], "risk": p["risk"], "gain": p["gain"], "dividends": p["dividends"],
                      "real": (p.get("pnl") or {}).get("real"), "bought": (p.get("pnl") or {}).get("bought"), "today": today, "count": len(p["holdings"]),
                      "line": [[r[0], r[1], r[3]] for r in (p.get("back") or p.get("line") or [])], "back": bool(p.get("back")), **s,
                      "model": (p.get("summary") or {}).get("model")})
        for h in p["holdings"]:
            h["_in"] = n
        ports[-1]["_holdings"] = p["holdings"]
        ports[-1]["_verdicts"] = {v["ticker"]: v for v in p.get("verdicts") or []}

    # every holding across the portfolios, the same share added up
    merged: dict[str, dict] = {}
    for p in ports:
        for h in p.pop("_holdings"):
            m = merged.setdefault(h["ticker"], {"ticker": h["ticker"], "name": h["name"], "sector": h["sector"], "shares": 0.0, "worth": 0.0, "cost": 0.0, "dividends": 0.0, "in": []})
            m["shares"] += h["shares"]; m["worth"] += h["worth"]; m["cost"] += h["cost"]; m["dividends"] += h.get("dividends") or 0
            m["in"].append(p["name"])
            m["close"] = h["close"]
            v = p["_verdicts"].get(h["ticker"])
            if v and v.get("model") is not None:
                m["model"] = v["model"]
        p.pop("_verdicts")
    tickers = list(merged)
    year: dict = {}
    if tickers:
        con = build.market(root, 30)
        try:
            year = dict(con.execute("""SELECT ticker, list(close ORDER BY date) FROM returns WHERE ticker IN (SELECT unnest(?)) AND date > current_date - 372 AND close > 0
                GROUP BY ticker""", [tickers]).fetchall())
        finally:
            con.close()
    total = sum(p["worth"] for p in ports) or 0.0
    for t, m in merged.items():
        hx = heat.get(t, {})
        d = hx.get("d")
        m.update(today=m["worth"] * d / (1 + d) if d is not None else None, day=d, month=hx.get("m"), y1=hx.get("y"), gain=m["worth"] - m["cost"],
                 gain_pct=m["worth"] / m["cost"] - 1 if m["cost"] else None, weight=m["worth"] / total if total else 0,
                 year=[round(v, 2) for v in (year.get(t) or [])][::3])  # every third day: 80 points draw a year well
    sectors: dict[str, float] = {}
    for m in merged.values():
        sectors[m["sector"] or "Other"] = sectors.get(m["sector"] or "Other", 0) + m["worth"]
    cash = sum(p["cash"] for p in ports)
    cost = sum(m["cost"] for m in merged.values())
    out = {"user": user, "every": every, "only": only if only in every else "", "making": making, "portfolios": ports, "holdings": sorted(merged.values(), key=lambda m: -m["worth"]),
           "sectors": sorted(([k, v / total] for k, v in sectors.items()), key=lambda kv: -kv[1]) if total else [],
           "total": {"worth": total, "cash": cash, "invested": sum(p["amount"] or 0 for p in ports), "cost": cost, "unrealised": sum(m["worth"] for m in merged.values()) - cost,
                     "today": sum(p["today"] for p in ports), "dividends": sum(p["dividends"] or 0 for p in ports), "holdings": len(merged), "sectors": len(sectors)},
           "on": optimise.heat(root)["on"]}
    # the whole of them as one: each portfolio's line weighted by its worth now, over the days all have
    lines = [{r[0]: (r[1], r[2]) for r in p["line"] if r[1] is not None} for p in ports]
    if lines:
        days = sorted(set.intersection(*(set(x) for x in lines)))
        w = [p["worth"] / total if total else 1 / len(ports) for p in ports]
        comb = [[d, sum(wi * x[d][0] for wi, x in zip(w, lines)), next((x[d][1] for x in lines if x[d][1] is not None), None)] for d in days]
        out["line"] = comb
        out.update(_spans([[d, a, None, b] for d, a, b in comb]))
    with _lock:
        _kept[key] = (time.time(), out)
    return out


def forget(user: str | None) -> None:
    with _lock:
        for k in [k for k in _kept if k.split("|")[0] == str(user)]:
            _kept.pop(k, None)
