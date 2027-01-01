"""What a whole model in the Lab can use: the tables of delta's database held in memory, a backtest, and a way to show what it found.

    import hd
    df = hd.sql("SELECT date, ticker, adj_close FROM returns WHERE date >= '2020-01-01'")   # any table; copied into memory the first time it is named
    hd.say("Working out the inputs")                                                       # a line under the Run button
    res = hd.backtest(scores)        # scores: a table with date, ticker, score, made from what was known on the evening of `date`
    hd.show(res, inputs={"momentum": 0.31, ...}, notes="what I changed")                   # the result on the page

Everything runs on this PC, in its memory; the database itself is opened read-only and never changed.
"""
from __future__ import annotations

import json
import re
import sys
import time

import duckdb
import numpy as np
import pandas as pd

ROOT = None  # the data folder, set by the runner
_con = None
_have: set[str] = set()
_names: dict[str, str] = {}  # lower name: name, of every table and view in the database
_last = None
_shown = False


def _db():
    global _con
    if _con is None:
        _con = duckdb.connect(":memory:")
        _con.execute("SET memory_limit = '70%'")
        end = time.time() + 120
        while True:
            try:
                _con.execute(f"ATTACH '{(ROOT / 'market.duckdb').as_posix()}' AS m (READ_ONLY)")
                break
            except duckdb.IOException:
                if time.time() > end:
                    raise
                time.sleep(1)  # delta is writing to it this moment
        for (t,) in _con.execute("SELECT table_name FROM information_schema.tables WHERE table_catalog = 'm' AND table_schema = 'main'").fetchall():
            _names[t.lower()] = t
    return _con


def tables() -> list[str]:
    _db()
    return sorted(_names.values())


def columns(table: str) -> list[str]:
    _db()
    return [c for c, in _con.execute("SELECT column_name FROM information_schema.columns WHERE table_catalog = 'm' AND table_name = ? ORDER BY ordinal_position", [_names.get(table.lower(), table)]).fetchall()]


def sql(query: str, params: list | None = None) -> pd.DataFrame:
    """A query on the tables, answered from memory. A table it names is copied into memory the first time (this can take a while for the big ones)."""
    con = _db()
    for w in set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", query)):
        t = _names.get(w.lower())
        if t and t not in _have:
            say(f"Copying {t} into memory")
            con.execute(f'CREATE TABLE "{t}" AS SELECT * FROM m.main."{t}"')
            _have.add(t)
    return con.execute(query, params or []).df()


def say(text: str) -> None:
    print("\x01" + str(text).replace("\n", " ")[:200], flush=True)


def _sensex(first, last) -> pd.Series:
    s = sql("SELECT date, max(close) AS close FROM bse_index_prices WHERE index_name = 'BSE SENSEX' AND date BETWEEN ? AND ? GROUP BY date ORDER BY date", [first, last])
    return pd.Series(s["close"].to_numpy(float), index=pd.to_datetime(s["date"]))


def backtest(scores: pd.DataFrame, places: int = 20, cost: float = 0.0015) -> dict:
    """Each decision day, buy the `places` shares with the highest score at the next day's close, hold them to the next decision, pay `cost` on each trade.

    Judged beside all scored shares held equally, and beside the Sensex. Also: how well the order matched what came (rank correlation), and how often the picks beat the average."""
    global _last
    s = scores.dropna(subset=["score"]).copy()
    if s.empty:
        raise ValueError("backtest got no scores")
    s["date"] = pd.to_datetime(s["date"])
    when = sorted(s["date"].unique())
    last = s[s["date"] == when[-1]]
    today = dict(zip(last["ticker"].astype(str), last["score"].rank(pct=True).round(4)))  # each share's place today, 1 the best: for the page to mark the user's own
    say("Backtest: reading prices")
    px = sql("SELECT date, ticker, adj_close FROM returns WHERE date >= ? AND ticker IN (SELECT unnest(?)) AND adj_close > 0",
             [pd.Timestamp(when[0]).date(), sorted(s["ticker"].unique().tolist())])
    px["date"] = pd.to_datetime(px["date"])
    p = px.pivot_table(index="date", columns="ticker", values="adj_close").sort_index().ffill(limit=5)
    cal = p.index
    k = np.searchsorted(cal, when, side="right")  # the next trading day: bought at its close
    line, ics, hits, held = [], [], [], set()
    mine = allv = 1.0
    sx = _sensex(cal[0].date(), cal[-1].date())
    for i, d in enumerate(when):
        a = k[i]
        b = k[i + 1] if i + 1 < len(when) else len(cal) - 1
        if a >= len(cal) or b <= a:
            continue
        g = s[s["date"] == d].set_index("ticker")["score"]
        g = g[g.index.isin(p.columns)]
        r = (p.iloc[b][g.index] / p.iloc[a][g.index] - 1).dropna()
        g = g[r.index]
        if len(g) < places:
            continue
        top = g.nlargest(places).index
        turn = len(set(top) - held) / places if held else 1.0
        held = set(top)
        got = float(r[top].mean()) - 2 * cost * turn
        avg = float(r.mean())
        mine *= 1 + got
        allv *= 1 + avg
        hits.append(float(r[top].mean() > avg))
        ics.append(float(g.rank().corr(r.rank())))
        sv = sx.asof(cal[b]) / sx.asof(cal[a]) if len(sx) else np.nan
        line.append([str(cal[b].date()), mine, allv, sv])
    if not line:
        raise ValueError("backtest: no decision had enough shares with prices")
    for j in range(len(line)):  # the Sensex as a growing line too
        line[j][3] = (line[j - 1][3] if j else 1.0) * (line[j][3] if np.isfinite(line[j][3]) else 1.0)
    years = (pd.Timestamp(line[-1][0]) - pd.Timestamp(when[0])).days / 365.25
    v = np.array([x[1] for x in line])
    steps = np.diff(np.concatenate([[1.0], v])) / np.concatenate([[1.0], v[:-1]])
    per = len(line) / max(years, 1e-9)
    _last = {"year": v[-1] ** (1 / years) - 1 if years > 0 else None, "all": line[-1][2] ** (1 / years) - 1 if years > 0 else None,
             "sensex": line[-1][3] ** (1 / years) - 1 if years > 0 else None, "total": v[-1] - 1,
             "sharpe": float(steps.mean() / steps.std() * np.sqrt(per)) if steps.std() > 0 else None,
             "fall": float((v / np.maximum.accumulate(v) - 1).min()), "ic": float(np.nanmean(ics)), "hit": float(np.mean(hits)),
             "decisions": len(line), "places": places, "cost": cost, "start": str(pd.Timestamp(when[0]).date()), "end": line[-1][0],
             "line": [[x[0], round(x[1], 5), round(x[2], 5), round(x[3], 5)] for x in line], "today": today, "today_on": str(pd.Timestamp(when[-1]).date())}
    return _last


def show(result: dict | None = None, inputs: dict | None = None, picks: list | None = None, notes: str = "") -> None:
    """Put the result on the page: the backtest, how much each input helped, today's picks, and a note."""
    global _shown
    _shown = True
    out = dict(result or _last or {})
    if inputs:
        out["inputs"] = {str(k): float(v) for k, v in inputs.items()}
    if picks is not None:
        out["picks"] = [str(x) for x in picks][:50]
    if notes:
        out["notes"] = str(notes)[:2000]
    print("\x02" + json.dumps(out, default=lambda x: x.item() if hasattr(x, "item") else str(x)), flush=True)
    sys.stdout.flush()


def deploy(name: str, scores: pd.DataFrame, metrics: dict | None = None, params: dict | None = None, month: str | None = None) -> dict:
    """Keep a model's ranks of today, for delta and the research page: scores needs ticker and score (place 0-100 is worked out if missing).
    Written to data/lab/deployed/<name>.json; the last one of a name is the one shown."""
    from datetime import datetime
    from pathlib import Path

    folder = Path(ROOT) / "lab" / "deployed"
    folder.mkdir(parents=True, exist_ok=True)
    s = scores.copy()
    if "place" not in s:
        s["place"] = (s["score"].rank(pct=True) * 100).round().astype(int)
    key = re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_")[:60] or "model"
    out = {"name": name, "key": key, "at": datetime.now().isoformat(timespec="seconds"), "month": month, "metrics": metrics or {}, "params": params or {},
           "ranks": {str(t): {"score": round(float(v), 5), "place": int(p)} for t, v, p in zip(s["ticker"], s["score"], s["place"])}}
    (folder / f"{key}.json").write_text(json.dumps(out, default=str), encoding="utf-8")
    say(f"Deployed {name}: {len(out['ranks'])} shares ranked")
    return {"name": name, "file": str(folder / f"{key}.json"), "shares": len(out["ranks"])}
