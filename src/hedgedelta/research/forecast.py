"""Where a share may stand in 5, 15, 30, 60, 90 and 150 days: a likely range, the chance that it is higher, and how good such guesses were in the past.

One line for each company and week since 2016, only with what was known on that day: price and trading, results, block and bulk deals,
insider trades, filings, and how the companies tied to it in the graph did. A ridge regression learns from it which shares did better or
worse than the middle of all shares. It is judged only on years that come after all it has learned from, companies that no longer exist
included. The range comes from how far such guesses were off. Companies' news is not in it: delta has saved it for a short time only, so
nobody could test it; the page shows it beside the forecast."""
from __future__ import annotations

import json
import logging
import time
from datetime import date
from pathlib import Path

from .. import system
from . import build

log = logging.getLogger("hedgedelta.research")
AHEAD = (5, 15, 30, 60, 90, 150)  # days of the calendar
CROWD = 500  # a day counts when more shares than this were traded
LEAST = 1e6  # rupees traded on a usual day; below that a price says little
FIRST = 2019  # the first year that is tested
RANKED = ["r5", "r20", "r60", "r120", "r250", "vol20", "vol60", "high", "low", "busy", "size", "best", "ep", "roe", "grew", "sales", "margin", "deals", "insiders", "filed", "peers5", "peers20", "peers60", "age"]
SAYS = {"r5": "its last week", "r20": "its last month", "r60": "its last three months", "r120": "its last half year", "r250": "its last year", "vol20": "how much it swings lately", "vol60": "how much it swings", "high": "how close it is to its highest price of a year",
        "low": "how far it is above its lowest price of a year", "busy": "how busy trading is lately", "size": "how much of it is traded", "best": "its strongest day of the month", "ep": "profit against price", "roe": "profit against own capital", "grew": "growth of profit", "sales": "growth of sales",
        "margin": "profit margin", "deals": "block and bulk deals", "insiders": "trades of insiders", "filed": "number of filings", "peers5": "the last week of companies tied to it", "peers20": "the last month of companies tied to it", "peers60": "the last three months of companies tied to it", "age": "time since its results"}


def path(root: Path) -> Path:
    return build.folder(root) / "forecast.json"


def table(root: Path, every: int = 5):
    """One line for each company and every fifth trading day, and the returns that followed."""
    import duckdb

    con = duckdb.connect()
    con.execute(f"SET memory_limit = '7GB'; SET threads = 8; SET temp_directory = '{(build.folder(root) / 'tmp').as_posix()}'")
    con.execute(f"ATTACH '{(Path(root) / 'market.duckdb').as_posix()}' AS m (READ_ONLY)")
    con.execute(f"ATTACH '{build.path(root).as_posix()}' AS g (READ_ONLY)")
    con.execute(f"CREATE TABLE days AS SELECT date, row_number() OVER (ORDER BY date) AS k FROM (SELECT date FROM m.returns GROUP BY date HAVING count(*) > {CROWD})")
    con.execute(f"CREATE TABLE pick AS SELECT date FROM days WHERE (SELECT max(k) FROM days) % {every} = k % {every}")
    con.execute("""CREATE TABLE p AS SELECT ticker, date, close, adj_close AS a, ln(1 + greatest(least(ret, 3), -0.9)) AS r, turnover, row_number() OVER w AS n,
            ln(a / nullif(lag(a, 5) OVER w, 0)) AS r5, ln(a / nullif(lag(a, 21) OVER w, 0)) AS r20, ln(a / nullif(lag(a, 63) OVER w, 0)) AS r60, ln(a / nullif(lag(a, 126) OVER w, 0)) AS r120, ln(a / nullif(lag(a, 250) OVER w, 0)) AS r250,
            stddev(r) OVER (w ROWS 20 PRECEDING) AS vol20, stddev(r) OVER (w ROWS 62 PRECEDING) AS vol60, max(r) OVER (w ROWS 20 PRECEDING) AS best, a / max(a) OVER (w ROWS 249 PRECEDING) AS high, a / nullif(min(a) OVER (w ROWS 249 PRECEDING), 0) AS low,
            avg(turnover) OVER (w ROWS 62 PRECEDING) AS size, avg(turnover) OVER (w ROWS 4 PRECEDING) / nullif(avg(turnover) OVER (w ROWS 62 PRECEDING), 0) AS busy
        FROM m.returns WHERE adj_close > 0 AND ticker IN (SELECT ticker FROM m.companies WHERE security_type = 'Equity' AND coalesce(instrument_type, 'Equity') = 'Equity') WINDOW w AS (PARTITION BY ticker ORDER BY date)""")
    con.execute(f"CREATE TABLE x AS SELECT * EXCLUDE (r, turnover) FROM p WHERE date IN (SELECT date FROM pick) AND date >= '2016-01-01' AND n > 120 AND size > {LEAST} AND vol60 > 0.002")
    con.execute("""CREATE TABLE f AS WITH q AS (SELECT ticker, period_end, known_from, revenue, net_profit, total_equity, CASE WHEN abs(eps_basic) > 0.05 AND net_profit / eps_basic > 0 THEN net_profit / eps_basic END AS shares FROM m.fundamentals WHERE months = 3 AND known_from IS NOT NULL
            QUALIFY row_number() OVER (PARTITION BY ticker, period_end ORDER BY nature = 'Consolidated' DESC, known_from) = 1)
        SELECT ticker, period_end, CAST(max(known_from) OVER w AS DATE) AS known, sum(net_profit) OVER w AS year, count(net_profit) OVER w AS many, sum(revenue) OVER w AS sales12, lag(net_profit, 4) OVER o AS np4, net_profit, lag(revenue, 4) OVER o AS rev4, revenue,
            last_value(total_equity IGNORE NULLS) OVER w AS own, last_value(shares IGNORE NULLS) OVER w AS shares, lag(period_end, 3) OVER o AS begin3, lag(period_end, 4) OVER o AS begin4 FROM q WINDOW o AS (PARTITION BY ticker ORDER BY period_end), w AS (PARTITION BY ticker ORDER BY period_end ROWS 3 PRECEDING)""")
    con.execute("""CREATE TABLE x2 AS SELECT x.*, CASE WHEN many = 4 AND date_diff('day', begin3, period_end) < 290 THEN year / nullif(x.close * shares, 0) END AS ep, CASE WHEN many = 4 AND own > 0 THEN year / own END AS roe,
            CASE WHEN date_diff('day', begin4, period_end) < 380 THEN (net_profit - np4) / nullif(x.close * shares, 0) END AS grew, CASE WHEN date_diff('day', begin4, period_end) < 380 AND rev4 > 0 THEN revenue / rev4 END AS sales, CASE WHEN sales12 > 0 THEN year / sales12 END AS margin, date_diff('day', known, date) AS age
        FROM x ASOF LEFT JOIN f ON x.ticker = f.ticker AND x.date > f.known""")
    # deals are published in the evening, insiders have days to report: so only what is a day and ten days old
    con.execute("CREATE TABLE dl AS SELECT ticker, deal_date AS d, sum(CASE side WHEN 'BUY' THEN 1 WHEN 'SELL' THEN -1 ELSE 0 END * quantity * price * CASE WHEN regexp_matches(client_name, 'FUND|INSURANCE|TRUST|LIFE|PENSION|MAURITIUS|SINGAPORE', 'i') THEN 1 ELSE 0.3 END) AS v FROM m.deals GROUP BY ALL")
    con.execute("CREATE TABLE ins AS SELECT ticker, traded_from AS d, sum(CASE side WHEN 'Buy' THEN 1 WHEN 'Sell' THEN -1 ELSE 0 END * least(value, 1e10)) AS v FROM m.insider_trades WHERE traded_from IS NOT NULL AND coalesce(mode, '') NOT ILIKE '%esop%' AND coalesce(mode, '') NOT ILIKE '%gift%' AND coalesce(mode, '') NOT ILIKE '%inter%se%' GROUP BY ALL")
    con.execute("CREATE TABLE fl AS SELECT ticker, CAST(filed_at AS DATE) AS d, count(*) AS v FROM m.bse_filings GROUP BY ALL")
    for name, source, late, days in (("deals", "dl", 1, 31), ("insiders", "ins", 10, 100), ("filed", "fl", 1, 31)):
        con.execute(f"CREATE TABLE s_{name} AS SELECT x.ticker, x.date, sum(s.v) AS v FROM x JOIN {source} s ON s.ticker = x.ticker AND s.d <= x.date - {late} AND s.d > x.date - {days} GROUP BY ALL")
    # companies tied to it, by links that existed on that day: a shared board or owner, business, loans, stakes
    con.execute("""CREATE TABLE ties AS WITH e AS (SELECT a, b, coalesce(first, last) AS since FROM g.edges WHERE kind IN ('director', 'holds', 'insider', 'loan', 'invest', 'trade', 'guarantee', 'group', 'auditor') AND coalesce(first, last) IS NOT NULL), b2 AS (SELECT a, b, since FROM e UNION ALL SELECT b, a, since FROM e),
            deg AS (SELECT a, count(*) AS n FROM b2 GROUP BY a), c AS (SELECT id, ticker FROM g.nodes WHERE kind = 'company')
        SELECT c1.ticker AS t, c2.ticker AS o, min(greatest(l.since, r.since)) AS since FROM c c1 JOIN b2 l ON l.a = c1.id JOIN deg ON deg.a = l.b AND deg.n <= 25 JOIN b2 r ON r.a = l.b JOIN c c2 ON c2.id = r.b AND c2.id <> c1.id GROUP BY 1, 2
        UNION SELECT c1.ticker, c2.ticker, l.since FROM c c1 JOIN b2 l ON l.a = c1.id JOIN c c2 ON c2.id = l.b""")
    con.execute("CREATE TABLE peers AS SELECT x.ticker, x.date, avg(y.r5) AS peers5, avg(y.r20) AS peers20, avg(y.r60) AS peers60 FROM x JOIN ties ON ties.t = x.ticker AND ties.since <= CAST(x.date AS VARCHAR) JOIN x y ON y.ticker = ties.o AND y.date = x.date GROUP BY ALL")
    after = ", ".join(f"p{h}.a AS a{h}, p{h}.date AS d{h}" for h in AHEAD)
    joins = " ".join(f"ASOF LEFT JOIN (SELECT ticker, date, a FROM p) p{h} ON p{h}.ticker = x2.ticker AND p{h}.date <= x2.date + {h}" for h in AHEAD)
    out = con.execute(f"""SELECT x2.*, d.v / x2.size AS deals, i.v / x2.size AS insiders, l.v AS filed, peers5, peers20, peers60, {after} FROM x2 LEFT JOIN s_deals d USING (ticker, date) LEFT JOIN s_insiders i USING (ticker, date) LEFT JOIN s_filed l USING (ticker, date) LEFT JOIN peers USING (ticker, date) {joins} ORDER BY x2.date, x2.ticker""").df()
    con.close()
    return out


def ready(x):
    """The inputs: the place of each figure among all companies of that day, from -0.5 to 0.5, 0 where it is not known; and bends of the strongest."""
    import numpy as np

    for c in ("deals", "insiders"):
        x[c] = x[c].fillna(0)
    ranks = x.groupby("date")[RANKED].rank(pct=True).sub(0.5).fillna(0).to_numpy("float32")
    bends = np.square(ranks) - 1 / 12
    known = (x["ep"].notna().to_numpy("float32") - 0.5)[:, None]
    k = {c: i for i, c in enumerate(RANKED)}
    pairs = np.stack([ranks[:, k[a]] * ranks[:, k[b]] for a, b in (("r250", "vol60"), ("r20", "vol60"), ("r5", "busy"), ("ep", "r250"), ("r20", "size"), ("r5", "size"), ("high", "vol60"), ("ep", "vol60"))], 1)
    return np.hstack([ranks, bends, known, pairs]).astype("float32")


def ridge(X, y, w, strong: float = 0.02):
    import numpy as np

    sw = np.sqrt(w)[:, None]
    A = X * sw
    return np.linalg.solve(A.T @ A + strong * w.sum() / 12 * np.eye(X.shape[1]), A.T @ (y * sw[:, 0]))


def train(root: Path, told=lambda text: None) -> dict:
    """Learn, test on the years after, and guess for each company from its last day. Saves everything the page shows."""
    import numpy as np
    import pandas as pd

    began = time.time()
    told("Forecast: collecting what was known on each day")
    x = table(root)
    X, day = ready(x), x["date"].to_numpy("datetime64[D]")
    last_day, year = day.max(), x["date"].dt.year.to_numpy()
    out = {"made": time.strftime("%Y-%m-%dT%H:%M:%S"), "until": str(last_day), "rows": len(x), "horizons": {}, "companies": {}}
    now = np.flatnonzero(day == last_day)
    log.info("forecast: %d lines, %d companies now, %.0f s", len(x), len(now), time.time() - began)
    for h in AHEAD:
        told(f"Forecast: testing {h} days ahead")
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.log(x[f"a{h}"].to_numpy() / x["a"].to_numpy())
        ok = np.isfinite(r) & (day + np.timedelta64(h, "D") <= last_day)
        r = np.clip(r, -2, 2)
        swing = np.clip(x["vol60"].to_numpy(), 0.008, 0.08) * np.sqrt(h * 250 / 365)
        middle = pd.Series(np.where(ok, r, np.nan)).groupby(x["date"].to_numpy()).transform("median").to_numpy()
        y = np.clip((r - middle) / swing, -4, 4)
        weight = 1 / pd.Series(ok.astype(float)).groupby(x["date"].to_numpy()).transform("sum").clip(lower=1).to_numpy()
        pred, drift, low, high = (np.full(len(x), np.nan) for _ in range(4))
        for t in range(FIRST, int(str(last_day)[:4]) + 1):
            start = np.datetime64(f"{t}-01-01")
            old, new = ok & (day + np.timedelta64(h, "D") < start), ok & (year == t)
            if not new.any():
                continue
            pred[new] = X[new] @ ridge(X[old], y[old], weight[old]) * swing[new]
            drift[new] = np.median(np.unique(np.stack([day[old].astype(float), middle[old]]), axis=1)[1])
            seen = ok & np.isfinite(pred) & (day + np.timedelta64(h, "D") < start)
            if seen.any():
                z = (r[seen] - pred[seen] - drift[seen]) / swing[seen]
                a, b = np.quantile(z, (0.1, 0.9))
                low[new], high[new] = a, b
        test = ok & np.isfinite(pred)
        full = pred + drift
        d = pd.DataFrame({"day": day[test], "year": year[test], "p": pred[test], "r": r[test], "rel": r[test] - middle[test], "full": full[test]})
        by_day = d.groupby("day")
        rank = by_day["p"].rank(pct=True)
        d["right"], d["up"], d["top"], d["low"] = (d["p"] > by_day["p"].transform("median")) == (d["rel"] > 0), d["r"] > 0, rank > 0.9, rank <= 0.1
        ic = by_day[["p", "rel"]].apply(lambda g: g["p"].rank().corr(g["rel"].rank()))
        ic_year = ic.groupby(ic.index.year).mean()
        inside = test & np.isfinite(low)
        cover = np.mean((r[inside] >= full[inside] + low[inside] * swing[inside]) & (r[inside] <= full[inside] + high[inside] * swing[inside]))
        z = (r[test] - full[test]) / swing[test]
        coef = ridge(X[ok], y[ok], weight[ok])
        base = float(np.median(np.unique(np.stack([day[ok].astype(float), middle[ok]]), axis=1)[1]))
        guess, part = X[now] @ coef * swing[now], X[now][:, :len(RANKED)] * coef[:len(RANKED)] + X[now][:, len(RANKED):2 * len(RANKED)] * coef[len(RANKED):2 * len(RANKED)]
        cut, zs = np.quantile(z, (0.1, 0.25, 0.5, 0.75, 0.9)), np.sort(z)
        chance = 1 - np.searchsorted(zs, -(guess + base) / swing[now]) / len(zs)
        # is a chance of 60% right in 60% of cases? told from the same tests
        said = 1 - np.searchsorted(zs, -full[test] / swing[test]) / len(zs)
        bins = [[round(float(said[m].mean()), 3), round(float(d["up"].to_numpy()[m].mean()), 3), int(m.sum())] for lo in np.arange(0.2, 0.8, 0.05) if (m := (said >= lo) & (said < lo + 0.05)).sum() > 2000]
        told_up = said > 0.5
        out["horizons"][h] = {"tested": int(test.sum()), "years": f"{FIRST} to {str(last_day)[:4]}", "right_side": round(float(d["right"].mean()), 4), "direction": round(float((told_up == d["up"]).mean()), 4), "always_same": round(float(max(d["up"].mean(), 1 - d["up"].mean())), 4), "up": round(float(d["up"].mean()), 4),
                              "ic": round(float(ic.mean()), 4), "ic_years": {int(k): round(float(v), 4) for k, v in ic_year.items()}, "top": round(float(d.loc[d["top"], "rel"].median()), 4), "bottom": round(float(d.loc[d["low"], "rel"].median()), 4), "inside": round(float(cover), 4), "bins": bins, "drift": round(base, 4)}
        order = pd.Series(guess).rank(pct=True).to_numpy()
        for j, i in enumerate(now):
            t = x["ticker"].iat[i]
            c = out["companies"].setdefault(t, {"close": float(x["close"].iat[i]), "at": str(last_day), "ahead": {}})
            m, s = float(guess[j] + base), swing[i]
            why = [RANKED[k] for k in np.argsort(-np.abs(part[j]))[:4]]
            c["ahead"][h] = {"mid": round(float(np.expm1(m + cut[2] * s)), 4), "range": [round(float(np.expm1(m + cut[k] * s)), 4) for k in (0, 1, 3, 4)], "up": round(float(chance[j]), 3), "rank": round(float(order[j]), 3), "why": [[SAYS[k], bool(part[j][RANKED.index(k)] > 0)] for k in why]}
        log.info("forecast %d days: %s", h, {k: v for k, v in out["horizons"][h].items() if k != "bins"})
    out["seconds"] = round(time.time() - began)
    new = path(root).with_suffix(".new.json")
    new.write_text(json.dumps(out), encoding="utf-8")
    system.replace(new, path(root))
    return out


_read: tuple = (None, None)


def of(root: Path, t: str | None = None) -> dict | None:
    """The forecast of one company with how well such forecasts did; without a name only the latter."""
    global _read
    p = path(root)
    if not p.exists():
        return None
    at = p.stat().st_mtime_ns
    if _read[0] != at:
        _read = (at, json.loads(p.read_text(encoding="utf-8")))
    x = _read[1]
    head = {k: x[k] for k in ("made", "until", "rows", "horizons")}
    return {**head, **(x["companies"].get(t) or {"ahead": None})} if t else head


def days_old(root: Path) -> int | None:
    x = of(root)
    return (date.today() - date.fromisoformat(x["until"])).days if x else None
