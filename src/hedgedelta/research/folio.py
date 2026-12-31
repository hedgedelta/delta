"""Portfolios on the research page: the same ones as `portfolio` in the terminal, in the same table, for the delta user who opened the page.

Nik, 30 Dec 2026: "the strategies should be used against the portfolio saved. I should be able to create the same portfolio here too
like in the terminal ... get a pie chart of the portfolio as well."
Rules as in the terminal: shares only, a whole number; the price is the market's (the last close, or the close of the day it was bought),
never typed; the total may not pass the amount. The ideas and the predictor judge each holding by its place today among the shares
they test (the most traded); a share outside them is said to be so.
"""
from __future__ import annotations

import re
import threading
import time
from datetime import date, timedelta
from pathlib import Path

from .. import auth, portfolio
from . import build

NAME = re.compile(r"^[\w .&()+-]{1,40}$")
# The ideas of the papers and the predictor's inputs that measure each (see machine.INPUTS).
IDEAS = [("momentum", "Momentum", "momentum"), ("reversal", "Short-term reversal", "reversal"), ("lowvol", "Low volatility", "calm"),
         ("high52", "Near the 52-week high", "high52"), ("breakout", "Moving average trend", "ma200"), ("quality", "Steady risers", "steady"),
         ("volume", "Volume and attention", "busy"), ("kalman", "Kalman trend", "kalman")]


def _user(user: str | None) -> str:
    if not user:
        raise PermissionError("Open this page from delta (number 31) to see your portfolios.")
    return user


# A user's portfolios, read in one go and kept for half a minute: the users database is delta's PostgreSQL, where each connection takes about a second.
# Saving or deleting here forgets them at once; a change made in the terminal shows within half a minute.
_rows_kept: dict[str, tuple[float, list, list]] = {}
_rows_lock = threading.Lock()


def _rows(u: str) -> tuple[list, list]:
    with _rows_lock:
        k = _rows_kept.get(u)
        if k and time.time() - k[0] < 30:
            return k[1], k[2]
    with auth.table() as con:
        portfolio._tables(con)
        ps = con.execute("SELECT name, amount, risk, created_at FROM portfolios WHERE user_id = ? ORDER BY created_at", [u]).fetchall()
        hs = con.execute("SELECT portfolio, ticker, shares, price, bought_on FROM portfolio_holdings WHERE user_id = ? ORDER BY shares * price DESC", [u]).fetchall()
    with _rows_lock:
        _rows_kept[u] = (time.time(), ps, hs)
    return ps, hs


def _forget(u: str) -> None:
    with _rows_lock:
        _rows_kept.pop(u, None)


def mine(root: Path, user: str | None) -> list[dict]:
    u = _user(user)
    ps, hs = _rows(u)
    return [{"name": n, "amount": a, "risk": r, "created": str(c)[:10], "count": sum(1 for h in hs if h[0] == n), "put": sum(h[2] * h[3] for h in hs if h[0] == n)}
            for n, a, r, c in ps]


def _load(user: str, name: str) -> dict:
    ps, hs = _rows(user)
    p = [x for x in ps if x[0] == name]
    if not p:
        raise KeyError(f"You have no portfolio called {name}")
    return {"name": p[0][0], "amount": p[0][1], "risk": p[0][2],
            "holdings": [{"ticker": t, "shares": s, "price": pr, "bought_on": d if isinstance(d, date) else date.fromisoformat(str(d)[:10])} for n, t, s, pr, d in hs if n == name]}


_day_kept: list = [0.0, None]


def price_day(root: Path):
    """The latest day with prices in the database: the answers below are kept until it changes. Looked up at most every five minutes (it takes 20 ms);
    not the database file's own time, which changes with every 5-minute update of deals and would throw the kept answers away."""
    if time.time() - _day_kept[0] > 300:
        con = build.market(root, 10)
        try:
            _day_kept[:] = [time.time(), con.execute("SELECT max(date) FROM daily_prices").fetchone()[0]]
        finally:
            con.close()
    return _day_kept[1]


def holdings(user: str | None) -> dict:
    """Each portfolio's shares, for the tabs that mark or filter by them."""
    return {"user": user, "portfolios": portfolio.shares_of(user) if user else {}}


def news(desk, user: str | None, most: int = 60) -> dict:
    """The latest stories and filings about the shares in each portfolio, from the graph the globe draws."""
    by = portfolio.shares_of(_user(user))
    g = desk.ready()
    with g.lock:
        company = {n[3]: i for i, n in enumerate(g.nodes) if n[1] == "company" and n[3]}
        out = []
        for name, tickers in by.items():
            stories: dict[int, list[str]] = {}
            hold = []
            for t in tickers:
                i = company.get(t)
                hold.append({"ticker": t, "id": i, "name": g.nodes[i][2] if i is not None else t})
                if i is None:
                    continue
                for o, _ in g.near[i]:
                    if g.nodes[o][1] == "news":
                        stories.setdefault(o, []).append(t)
            ids = sorted(stories, key=lambda o: str(g.about(o).get("when") or ""), reverse=True)[:most]
            out.append({"name": name, "holdings": hold, "news": [g.node(o) | {"holds": stories[o]} for o in ids]})
    return {"user": user, "portfolios": out}


def find(root: Path, text: str) -> list[dict]:
    """Shares and ETFs for the builder, with their last close."""
    from .. import app

    if len(text.strip()) < 2:
        return []
    con = build.market(root, 10)
    try:
        hits = [h for h in app.find(con, text, 12) if (h[5] or "Equity") in ("Equity", "ETF") and h[4] is not False][:8]
        out = []
        for h in hits:
            c = portfolio.close_on(con, h[0])
            if c:
                out.append({"ticker": h[0], "name": h[1], "sector": h[3] or (h[5] if h[5] != "Equity" else ""), "price": c[1], "on": str(c[0])})
        return out
    finally:
        con.close()


def why_later(con, ticker: str, first) -> str:
    """Why a share had no price before `first`, its first day of trading: a demerger from a company of the same first name (the parent's
    corporate action, in the 90 days before), an IPO (the ipos table), or only the date."""
    try:
        r = con.execute("SELECT issue_price FROM ipos WHERE ticker = ? AND listed IS NOT NULL LIMIT 1", [ticker]).fetchall()
        if r:
            return f"it first traded on {first:%d %b %Y}, after its IPO" + (f" at ₹{r[0][0]:,.0f}." if r[0][0] else ".")
        name = (con.execute("SELECT company_name FROM companies WHERE ticker = ?", [ticker]).fetchone() or [""])[0] or ""
        word = name.split()[0].lower() if name.split() else ""
        for parent, pname, ex in con.execute("""SELECT a.ticker, c.company_name, a.ex_date FROM corporate_actions a JOIN companies c USING (ticker)
                WHERE a.subject ILIKE '%demerg%' AND a.ticker <> ? AND a.ex_date BETWEEN ? AND ? ORDER BY a.ex_date DESC""",
                                             [ticker, first - timedelta(days=90), first]).fetchall():
            if word and (pname or "").split() and pname.split()[0].lower() == word:
                return f"it was demerged from {pname} ({parent}, record date {ex:%d %b %Y}) and first traded on {first:%d %b %Y}."
    except Exception:  # noqa: BLE001 - the reason is a courtesy; the date is enough
        pass
    return f"it first traded on {first:%d %b %Y}, after this day (a new listing)."


def price(root: Path, ticker: str, on: str | None) -> dict:
    """The price a buy gets unless the buyer says what they paid: the day's average (turnover over shares traded), on that day or the last
    before it; with the day's low, high and close to show beside it."""
    con = build.market(root, 10)
    try:
        when = date.fromisoformat(on) if on else None
        a = portfolio.average_on(con, ticker, when)
        if not a:
            raise ValueError(f"No price of {ticker} on or before {on or 'today'}")
        out = {"ticker": ticker, "price": a["average"], "on": str(a["on"]), "close": a["close"], "low": a["low"], "high": a["high"]}
        if a["listed_later"]:
            out["note"] = f"{ticker} did not trade on {when:%d %b %Y}: {why_later(con, ticker, a['on'])} The price starts at that first day's average, ₹{a['average']:,.2f}; type what you paid if it differs."
        return out
    finally:
        con.close()


def save(root: Path, user: str | None, x: dict) -> dict:
    """Make or replace a portfolio. Prices come from the market, not from the page."""
    u = _user(user)
    _forget(u)
    name = str(x.get("name", "")).strip()
    if not NAME.match(name):
        raise ValueError("A name of up to 40 letters, digits and spaces")
    amount = float(x.get("amount") or 0)
    if not 0 < amount <= 1e12:
        raise ValueError("The amount must be more than ₹0")
    risk = str(x.get("risk", "medium"))
    if risk not in portfolio.RISKS:
        raise ValueError("Risk is low, medium or high")
    on = date.fromisoformat(x["bought_on"]) if x.get("bought_on") else date.today()
    if on > date.today() or on < date(2000, 1, 1):
        raise ValueError("The day it was bought must be between 2000 and today")
    rows, seen = [], set()
    con = build.market(root, 10)
    try:
        for h in x.get("holdings", [])[:200]:
            t, n = str(h["ticker"]), h.get("shares")
            if not isinstance(n, int) or n < 1:
                raise ValueError(f"{t}: shares are a whole number above 0")
            if t in seen:
                raise ValueError(f"{t} is in it twice")
            seen.add(t)
            day = on  # each holding may have its own day bought; the portfolio's otherwise
            if h.get("bought_on"):
                day = date.fromisoformat(str(h["bought_on"])[:10])
                if day > date.today() or day < date(2000, 1, 1):
                    raise ValueError(f"{t}: the day it was bought must be between 2000 and today")
            a = portfolio.average_on(con, t, day)
            if not a:
                raise ValueError(f"No price of {t} on or before {day}")
            c = (day if a["listed_later"] else a["on"], a["average"])  # bought before it first traded: the day you say, at the first day's price
            if h.get("price") not in (None, ""):  # what the buyer says they paid; within reason of that day, to catch a slip of the keys
                paid = float(h["price"])
                if not 0 < paid < 1e7:
                    raise ValueError(f"{t}: the price paid must be more than ₹0")
                if not a["listed_later"] and not a["low"] * 0.5 <= paid <= a["high"] * 2:
                    raise ValueError(f"{t}: ₹{paid:,.2f} is far from that day's ₹{a['low']:,.2f} to ₹{a['high']:,.2f}")
                c = (c[0], paid)
            rows.append({"ticker": t, "shares": n, "price": float(c[1]), "bought_on": c[0]})
    finally:
        con.close()
    put = sum(r["shares"] * r["price"] for r in rows)
    if put > amount + 1e-6:
        raise ValueError(f"The shares cost ₹{put:,.0f}, more than the ₹{amount:,.0f} to invest")
    old = str(x.get("was") or name)
    with auth.table() as con:
        portfolio._tables(con)
        if old != name and con.execute("SELECT 1 FROM portfolios WHERE user_id = ? AND name = ?", [u, name]).fetchall():
            raise ValueError(f"You already have a portfolio called {name}")
        con.execute("BEGIN")
        for n_ in {old, name}:
            con.execute("DELETE FROM portfolio_holdings WHERE user_id = ? AND portfolio = ?", [u, n_])
            con.execute("DELETE FROM portfolios WHERE user_id = ? AND name = ?", [u, n_])
        con.execute("INSERT INTO portfolios (user_id, name, amount, risk) VALUES (?, ?, ?, ?)", [u, name, amount, risk])
        for r in rows:
            con.execute("INSERT INTO portfolio_holdings (user_id, portfolio, ticker, shares, price, bought_on) VALUES (?, ?, ?, ?, ?, ?)",
                        [u, name, r["ticker"], r["shares"], r["price"], r["bought_on"]])
        con.execute("COMMIT")
    _forget(u)
    return {"name": name, "put": put}


def delete(root: Path, user: str | None, name: str) -> dict:
    u = _user(user)
    _forget(u)
    with auth.table() as con:
        portfolio._tables(con)
        con.execute("BEGIN")
        con.execute("DELETE FROM portfolio_holdings WHERE user_id = ? AND portfolio = ?", [u, name])
        con.execute("DELETE FROM portfolios WHERE user_id = ? AND name = ?", [u, name])
        con.execute("COMMIT")
    _forget(u)
    return {"ok": True}


def one(root: Path, user: str | None, name: str) -> dict:
    """A portfolio as it stands: each holding's worth, its slice, its sector, how it went against the Sensex, and what the ideas say."""
    from . import machine

    u = _user(user)
    p = _load(u, name)
    hold = p["holdings"]
    tickers = [h["ticker"] for h in hold]
    con = build.market(root, 10)
    try:
        names = dict(con.execute("SELECT ticker, company_name FROM companies WHERE ticker IN (SELECT unnest(?))", [tickers]).fetchall())
        names.update(portfolio.fund_names(tickers))
        kinds = portfolio.groups(con, tickers)
        first = min((h["bought_on"] for h in hold), default=date.today())
        year = date.today() - timedelta(days=365)
        far = date.today() - timedelta(days=round(365.25 * 5))  # for "if you had bought it back then"
        raw = {t: portfolio.series(con, t, min(first, far)) for t in tickers}
        divs = portfolio.dividends(con, tickers, min(first, far))
        data = {t: portfolio.with_dividends(raw[t], divs.get(t, [])) for t in tickers}  # dividends in: the worth is a total return
        bench = dict(con.execute("SELECT date, close FROM bse_index_prices WHERE index_name = ? AND date >= ? AND close > 0 ORDER BY date",
                                 [portfolio.BENCHMARK, min(first, year) - timedelta(days=10)]).fetchall())
    finally:
        con.close()
    put = sum(h["shares"] * h["price"] for h in hold)
    cash = p["amount"] - put
    rows = []
    for h in hold:  # its worth: the shares at today's price, plus the dividends paid on them since, as cash received
        s = raw[h["ticker"]]
        before = [x for x in s if x[0] <= h["bought_on"]]
        base = (before[-1] if before else s[0])[2] if s else None
        got = portfolio.dividends_got(s, divs.get(h["ticker"], []), h["shares"], h["bought_on"])
        worth = (h["shares"] * h["price"] * s[-1][2] / base if s and base else h["shares"] * h["price"]) + got
        rows.append({"ticker": h["ticker"], "name": names.get(h["ticker"], ""), "sector": kinds.get(h["ticker"], "") or "Other", "shares": h["shares"],
                     "paid": h["price"], "bought_on": str(h["bought_on"]), "close": s[-1][1] if s else None, "worth": worth, "cost": h["shares"] * h["price"],
                     "dividends": got, "paid_out": [[str(d), v] for d, v in divs.get(h["ticker"], []) if d > h["bought_on"]]})
    total = sum(r["worth"] for r in rows) + cash
    for r in rows:
        r["weight"] = r["worth"] / total if total else 0
        r["gain"] = r["worth"] / r["cost"] - 1 if r["cost"] else 0
    # day by day, as in `portfolio test`: each holding counted from the day it was bought, at cost before
    days = sorted({d for s in data.values() for d, *_ in s if d >= first})
    line, last, base_of, b0 = [], {}, {}, None
    for h in hold:
        s = data[h["ticker"]]
        before = [x for x in s if x[0] <= h["bought_on"]]
        base_of[h["ticker"]] = (before[-1] if before else s[0])[2] if s else None
    idx = {t: 0 for t in data}
    for d in days:
        v = cash
        for h in hold:
            t, s = h["ticker"], data[h["ticker"]]
            while idx[t] < len(s) and s[idx[t]][0] <= d:
                last[t] = s[idx[t]][2]
                idx[t] += 1
            v += h["shares"] * h["price"] * (last[t] / base_of[t] if d >= h["bought_on"] and t in last and base_of[t] else 1)
        b = bench.get(d)
        if b and b0 is None:
            b0 = b
        line.append([str(d), v / p["amount"] if p["amount"] else None, None, b / b0 if b and b0 else None])
    pnl = held_pnl(hold, data, cash, first)
    pnl["dividends"] = sum(r["dividends"] for r in rows)  # in the profit already: the series carry them
    # bought lately: so that there is something to see, the same rupees in each holding as if bought a year ago (a look back, said so)
    back = None
    if len(line) < 20 and hold:
        days_b = sorted({d for s in data.values() for d, *_ in s if d >= year})
        start = {}
        for h in hold:
            s = [x for x in data[h["ticker"]] if x[0] >= year]
            start[h["ticker"]] = s[0][2] if s else None
        back, last_b, idx_b, b0 = [], {}, {t: 0 for t in data}, None
        for d in days_b:
            v = cash
            for h in hold:
                t, s = h["ticker"], data[h["ticker"]]
                while idx_b[t] < len(s) and s[idx_b[t]][0] <= d:
                    last_b[t] = s[idx_b[t]][2]
                    idx_b[t] += 1
                v += h["shares"] * h["price"] * (last_b[t] / start[t] if t in last_b and start[t] and d >= year else 1)
            b = bench.get(d)
            if b and b0 is None:
                b0 = b
            back.append([str(d), v / p["amount"] if p["amount"] else None, None, b / b0 if b and b0 else None])
        back = back[:: max(1, len(back) // 300)]
    # what the ideas and the predictor say of each holding today
    m = machine.result(root) or {}
    keys = [k for k, *_ in machine.INPUTS]
    now = m.get("now", {})
    verdicts = []
    for r in rows:
        x = now.get(r["ticker"])
        if not x:
            verdicts.append({"ticker": r["ticker"], "model": None, "ideas": {}})
            continue
        verdicts.append({"ticker": r["ticker"], "model": x[0], "ideas": {k: x[1 + keys.index(inp)] for k, _, inp in IDEAS}})
    judged = [(v, r) for v, r in zip(verdicts, rows) if v["model"] is not None]
    w = sum(r["weight"] for _, r in judged)
    summary = {"model": sum(v["model"] * r["weight"] for v, r in judged) / w if w else None,
               "ideas": {k: (sum((v["ideas"][k] or 50) * r["weight"] for v, r in judged) / w if w else None) for k, *_ in IDEAS},
               "judged": len(judged), "of": len(rows)}
    sectors: dict[str, float] = {}
    for r in rows:
        sectors[r["sector"]] = sectors.get(r["sector"], 0) + r["weight"]
    if cash > 0.5:
        sectors["Cash"] = cash / total
    most_vol, most_one, most_sector = portfolio.RISKS[p["risk"]]
    return {"name": p["name"], "amount": p["amount"], "risk": p["risk"], "cash": cash, "worth": total, "dividends": sum(r["dividends"] for r in rows), "gain": total / p["amount"] - 1 if p["amount"] else 0,
            "holdings": rows, "sectors": sorted(sectors.items(), key=lambda x: -x[1]), "back": back, "line": line[::max(1, len(line) // 400)] + (line[-1:] if len(line) > 1 and (len(line) - 1) % max(1, len(line) // 400) else []),
            "verdicts": verdicts, "summary": summary, "ideas": [{"key": k, "name": n} for k, n, _ in IDEAS],
            "limits": {"one": most_one, "sector": most_sector}, "as_of": m.get("end"), "pnl": pnl}


AGO = [("1 week", 7), ("1 month", 30), ("3 months", 91), ("6 months", 182), ("1 year", 365), ("2 years", 730), ("3 years", 1096), ("5 years", 1826)]


def held_pnl(hold: list[dict], data: dict, cash: float, first: date) -> dict:
    """The same holdings, the same number of shares, held over the past five years: each day's worth, and from it the profit and loss of each
    day, month and year, both before and after the day they were bought, and what buying them 1 week to 5 years ago would have made by now."""
    days = sorted({d for s in data.values() for d, *_ in s})
    if not days or not hold:
        return profit_and_loss([], 0) | {"ago": [], "bought": str(first)}
    base, idx, last = {}, {t: 0 for t in data}, {}
    for h in hold:  # the share's adjusted close on the day it was bought: its worth on any day is what was paid times the change since
        s = data[h["ticker"]]
        before = [x for x in s if x[0] <= h["bought_on"]]
        base[h["ticker"]] = (before[-1] if before else s[0])[2] if s else None
    values = []
    for d in days:
        v, known = cash, True
        for h in hold:
            t, s = h["ticker"], data[h["ticker"]]
            while idx[t] < len(s) and s[idx[t]][0] <= d:
                last[t] = s[idx[t]][2]
                idx[t] += 1
            if t not in last or not base[t]:
                known = False  # not listed yet: that day says nothing of the whole
                break
            v += h["shares"] * h["price"] * last[t] / base[t]
        if known:
            values.append((d, v))
    if not values:
        return profit_and_loss([], 0) | {"ago": [], "bought": str(first)}
    out = profit_and_loss(values[1:], values[0][1])
    for k in ("daily", "monthly", "yearly"):
        for r in out[k]:
            r["before"] = r["when"] < (str(first) if k == "daily" else str(first)[:7] if k == "monthly" else str(first)[:4])  # before you bought: a look back
    now_d, now_v = values[-1]
    ago = []
    for label, n in AGO:
        then = [x for x in values if x[0] <= now_d - timedelta(days=n)]
        if then:
            d0, v0 = then[-1]
            ago.append({"label": label, "on": str(d0), "pct": now_v / v0 - 1, "rupees": (now_v / v0 - 1) * (sum(h["shares"] * h["price"] for h in hold) + cash)})
    paid = next((v for d, v in values if d >= first), None)
    out |= {"ago": ago, "bought": str(first), "real": (now_v - paid) if paid is not None else 0.0, "real_pct": now_v / paid - 1 if paid else None}
    return out


def profit_and_loss(values: list[tuple], start: float) -> dict:
    """Profit and loss in rupees and per cent: each of the last 30 trading days, each month and each year, each against the close before it
    (the first against the amount put in)."""
    if not values:
        return {"daily": [], "monthly": [], "yearly": [], "total": 0.0}

    def steps(points):
        out, before = [], start
        for k, v in points:
            out.append({"when": k, "rupees": v - before, "pct": v / before - 1 if before else None, "worth": v})
            before = v
        return out

    def last_of(key):
        ends: dict = {}
        for d, v in values:
            ends[key(d)] = v
        return list(ends.items())

    return {"daily": steps([(str(d), v) for d, v in values])[-60:], "monthly": steps(last_of(lambda d: f"{d.year}-{d.month:02d}"))[-60:],
            "yearly": steps(last_of(lambda d: str(d.year))), "total": values[-1][1] - start, "since": str(values[0][0])}


def _sum(s: str) -> str:
    import hashlib

    return hashlib.sha1(s.encode()).hexdigest()[:16]


def one_now(root: Path, user: str | None, name: str, mark=None) -> dict | None:
    """one() as stored for these holdings, or None while it is worked out the first time (started behind). The same answer serves the
    profit and loss card and Your portfolios."""
    from . import cache, machine

    u = _user(user)
    mark = mark or (price_day(root), cache.stamp(machine.folder(root) / "machine.json"), date.today(), "dividends")
    hold = _load(u, name)["holdings"]
    return cache.get(root, f"folio|{u}|one|{name}|{_sum(repr(hold))}", mark, lambda: one(root, user, name), disk=True, stale=True, wait=False)


def pnl_now(root: Path, user: str | None) -> dict:
    """The profit and loss of each portfolio as far as it is ready: one stored is given at once; one not worked out yet is started in the
    background and said to be coming ("making"), and the page asks again. A slow one never holds up the others or the page."""
    from . import cache, machine

    u = _user(user)
    mark = (price_day(root), cache.stamp(machine.folder(root) / "machine.json"), date.today(), "dividends")
    out = []
    for x in mine(root, user):
        n = x["name"]
        try:
            o = one_now(root, user, n, mark)
        except Exception as e:  # noqa: BLE001 - one that cannot be priced should not hide the others
            out.append({"name": n, "wrong": str(e)[:200]})
            continue
        out.append({"name": n, "making": True} if o is None else {"name": o["name"], "amount": o["amount"], "worth": o["worth"], "gain": o["gain"], **o["pnl"]})
    return {"user": user, "portfolios": out}


def warm_all(root: Path, users: list[str]) -> None:
    """At start: the profit and loss and the what-if of every portfolio of the people signed in lately, one after another and before they
    are asked for, so that the page finds them stored."""
    import time as _t

    for user in users:
        try:
            for x in mine(root, user):
                pnl_now(root, user)
                while any(_busy_one(user)):
                    _t.sleep(1)
                whatif(root, user, x["name"])
        except Exception:  # noqa: BLE001 - a user whose portfolios cannot be read is left to the page
            pass


def _busy_one(user: str):
    from . import cache

    u = _user(user)
    return [k for k, lk in list(cache._busy.items()) if k.startswith(f"folio|{u}|one|") and lk.locked()]


def kept(root: Path, user: str | None, what: str, name: str = "") -> dict:
    """one() or pnl(), kept until the portfolio, the prices or the predictor change."""
    from . import cache, machine

    u = _user(user)
    mark = (price_day(root), cache.stamp(machine.folder(root) / "machine.json"), date.today(), "dividends")
    # stale: the answer stored before shows at once while a new one is made behind it. Only for newer prices or a retrained predictor:
    # the portfolios themselves are in the key, so a saved change is never answered with the one before it
    return cache.get(root, f"folio|{u}|{what}|{name}|{_sum(repr(_rows(u)))}", mark, (lambda: one(root, user, name)) if what == "one" else (lambda: pnl(root, user)), disk=True, stale=True)


def whatif(root: Path, user: str | None, name: str, wait: bool = True) -> dict:
    """Take out the weakest holdings and put the money into suggested shares: what can be had (whatif.py). It takes seconds to work out, so it is
    kept in the database (cache.sqlite3) until the portfolio, the prices or the predictor change; worked out ahead when the profit and loss is."""
    from . import cache, machine, whatif as w

    u = _user(user)
    p = _load(u, name)
    mark = (3, price_day(root), cache.stamp(machine.folder(root) / "machine.json"), date.today())  # 2: with the look ahead
    x = cache.get(root, f"whatif|{u}|{name}|{_sum(repr(p['holdings']))}", mark, lambda: w.research(root, p["holdings"]), disk=True, stale=True, wait=wait)
    if x is None:
        return {"name": name, "making": True}
    return {"name": name, "portfolio": {"amount": p.get("amount"), "risk": p.get("risk"), "holdings": [{"ticker": h["ticker"], "shares": h["shares"]} for h in p["holdings"]]}, **x}


_warming: set = set()  # users whose what-ifs are being worked out now: one at a time each


def warm_whatif(root: Path, user: str | None) -> None:
    """Work out the what-if of each portfolio in the background, so that it is ready, stored, when it is opened."""
    import threading

    if user in _warming:
        return
    _warming.add(user)

    def go():
        try:
            run()
        finally:
            _warming.discard(user)

    def run():
        import time as _t

        for _ in range(600):  # the profit and loss first: the what-if waits until it is made
            if not _busy_one(user):
                break
            _t.sleep(1)
        for x in mine(root, user):
            try:
                whatif(root, user, x["name"])
            except Exception:  # noqa: BLE001 - one that cannot be worked out is said when it is opened
                pass

    threading.Thread(target=go, daemon=True, name="what if").start()


_names_kept: dict[tuple, dict] = {}


def moved(root: Path, user: str | None, name: str, step: str) -> dict:
    """Which holdings gained or lost, in each second, minute, hour, day, week, month or year: see moves.py."""
    from . import cache, moves

    if step not in moves.STEPS:
        raise ValueError("second, minute, hour, day, week, month or year")
    u = _user(user)
    p = _load(u, name)
    hold = p["holdings"]
    tickers = [h["ticker"] for h in hold]
    out = {"name": p["name"], "step": step, "wrong": {}, "note": "", "bought": str(min((h["bought_on"] for h in hold), default=date.today()))}
    if (k := tuple(sorted(tickers))) not in _names_kept:  # names hardly change: looked up once for each set of shares
        con = build.market(root, 10)
        try:
            names = dict(con.execute("SELECT ticker, company_name FROM companies WHERE ticker IN (SELECT unnest(?))", [tickers]).fetchall())
            names.update(portfolio.fund_names(tickers))
        finally:
            con.close()
        _names_kept[k] = names
    out["names"] = _names_kept[k]
    if step in ("day", "week", "month", "year"):
        def made():
            c = build.market(root, 10)
            try:
                far = date.today() - timedelta(days=round(365.25 * 5))
                divs = portfolio.dividends(c, tickers, far)
                data = {t: portfolio.with_dividends(portfolio.series(c, t, far), divs.get(t, [])) for t in tickers}  # dividends in, as in one()
            finally:
                c.close()
            first = min((h["bought_on"] for h in hold), default=date.today())
            return moves.daily(hold, data, first, step)
        mark = (price_day(root), date.today(), "dividends")
        out["periods"] = cache.get(root, f"moves|{u}|{name}|{step}|{_sum(repr(hold))}", mark, made, stale=True)
    elif step in ("minute", "hour"):
        out["periods"], out["wrong"] = moves.intraday(root, [h for h in hold if not portfolio.is_fund(h["ticker"])], step)
        if not out["periods"]:
            out["note"] = "NSE gave no prices for today yet: minutes and hours show from the pre-open, 9:00 IST, of a trading day."
    else:
        s = moves.seconds(root)
        s.ask([h for h in hold if not portfolio.is_fund(h["ticker"])])
        out["periods"], out["note"] = s.periods(hold), s.note or "Recording: about one look a second at each share while this is open."
    return out


def pnl(root: Path, user: str | None) -> dict:
    """Profit and loss of each of the user's portfolios."""
    out = []
    for x in mine(root, user):
        try:
            o = one(root, user, x["name"])
            out.append({"name": o["name"], "amount": o["amount"], "worth": o["worth"], "gain": o["gain"], **o["pnl"]})
        except Exception as e:  # one that cannot be priced should not hide the others
            out.append({"name": x["name"], "wrong": str(e)[:200]})
    return {"user": user, "portfolios": out}
