"""Portfolio: who is long and short in a company, portfolios of one's own, and how a saved one would have done with real prices.

  By company   portfolio holders TICKER
               Long: every promoter and every holder of 1% or more by name, from the latest shareholding pattern, and each kind of holder
               (mutual funds, insurers, FPIs, HNIs, retail ...) in total. Block and bulk deals of the last six months, net by name.
               Short: the exchanges publish short selling only as a total for each day, and futures open interest only as a total, never
               by name; both are shown, with what the futures say (long or short build-up, short covering, long unwinding).
               Politicians' holdings are not published as data: they are in the affidavits filed at elections, one PDF each.
  Create       portfolio create    a name, the amount to invest, the risk appetite, then companies: shares or an amount in ₹, and the
               price (the last close unless another is given). Saved in delta's accounts database, for this user only.
  Test         portfolio test NAME [--from 1y|3y|5y|YYYY-MM-DD]
               the value each day with real closing prices (splits and bonuses allowed for, dividends not counted), against the
               BSE Sensex: return, a year's return, volatility, the worst fall, beta, Sharpe, each holding's profit, and a check of
               the portfolio against the risk appetite chosen. --from: as if the same rupee weights were bought then.
Past prices only: nothing here says what a share will do."""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta

from rich.text import Text

from . import app, auth

RISKS = {  # appetite: (highest yearly volatility, largest single holding, most in one sector of the portfolio), as a share
    "low": (0.18, 0.15, 0.30), "medium": (0.28, 0.25, 0.45), "high": (0.45, 0.40, 0.70)}
RISK_FREE = 0.065  # a year: about what Indian treasury bills paid in 2025 and 2026; for Sharpe
BENCHMARK = "BSE SENSEX"


def rs(x: float, sign: bool = False) -> str:
    """A whole number in the Indian way: 12,34,567."""
    s = app.num(round(abs(x)))
    return ("-" if x < 0 else "+" if sign and x > 0 else "") + s


# --------------------------------------------------------------------------- saved in the accounts database
def _tables(con) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS portfolios (user_id VARCHAR NOT NULL, name VARCHAR NOT NULL, amount DOUBLE NOT NULL, risk VARCHAR NOT NULL,
        created_at TIMESTAMP NOT NULL DEFAULT current_localtimestamp(), PRIMARY KEY (user_id, name))""")
    con.execute("""CREATE TABLE IF NOT EXISTS portfolio_holdings (user_id VARCHAR NOT NULL, portfolio VARCHAR NOT NULL, ticker VARCHAR NOT NULL,
        shares DOUBLE NOT NULL, price DOUBLE NOT NULL, bought_on DATE NOT NULL, PRIMARY KEY (user_id, portfolio, ticker))""")


def saved() -> list[tuple]:
    """This user's portfolios: (name, amount, risk, created, holdings)."""
    with auth.table() as con:
        _tables(con)
        return con.execute("""SELECT p.name, p.amount, p.risk, p.created_at, count(h.ticker) FROM portfolios p LEFT JOIN portfolio_holdings h
            ON h.user_id = p.user_id AND h.portfolio = p.name WHERE p.user_id = ? GROUP BY p.name, p.amount, p.risk, p.created_at ORDER BY p.created_at""",
                           [auth.user]).fetchall()


def shares_of(user: str | None = None) -> dict[str, list[str]]:
    """Every portfolio of this user and its shares, biggest first: for the other tabs, which offer them."""
    try:
        with auth.table() as con:
            _tables(con)
            rows = con.execute("""SELECT p.name, h.ticker FROM portfolios p JOIN portfolio_holdings h ON h.user_id = p.user_id AND h.portfolio = p.name
                WHERE p.user_id = ? ORDER BY p.created_at, h.shares * h.price DESC""", [user or auth.user]).fetchall()
    except Exception:
        return {}
    out: dict[str, list[str]] = {}
    for n, t in rows:
        out.setdefault(n, []).append(t)
    return out


def held(user: str | None = None) -> dict[str, list[str]]:
    """Each share in any of the user's portfolios, with the portfolios it is in."""
    out: dict[str, list[str]] = {}
    for n, ts in shares_of(user).items():
        for t in ts:
            out.setdefault(t, []).append(n)
    return out


def load(name: str) -> dict:
    with auth.table() as con:
        _tables(con)
        p = con.execute("SELECT name, amount, risk FROM portfolios WHERE user_id = ? AND lower(name) = lower(?)", [auth.user, name]).fetchall()
        if not p:
            have = [n for n, *_ in saved()]
            raise app.Stop(f"You have no portfolio called {name!r}." + (f" Yours: {', '.join(have)}" if have else " Make one: portfolio create"))
        name, amount, risk = p[0]
        rows = con.execute("SELECT ticker, shares, price, bought_on FROM portfolio_holdings WHERE user_id = ? AND portfolio = ? ORDER BY shares * price DESC",
                           [auth.user, name]).fetchall()
    return {"name": name, "amount": amount, "risk": risk,
            "holdings": [{"ticker": t, "shares": s, "price": p, "bought_on": d if isinstance(d, date) else date.fromisoformat(str(d)[:10])} for t, s, p, d in rows]}


def save(p: dict) -> None:
    """Replace the portfolio of that name with this one, in one go."""
    with auth.table() as con:
        _tables(con)
        con.execute("BEGIN")
        con.execute("DELETE FROM portfolio_holdings WHERE user_id = ? AND portfolio = ?", [auth.user, p["name"]])
        con.execute("DELETE FROM portfolios WHERE user_id = ? AND name = ?", [auth.user, p["name"]])
        con.execute("INSERT INTO portfolios (user_id, name, amount, risk) VALUES (?, ?, ?, ?)", [auth.user, p["name"], p["amount"], p["risk"]])
        for h in p["holdings"]:
            con.execute("INSERT INTO portfolio_holdings (user_id, portfolio, ticker, shares, price, bought_on) VALUES (?, ?, ?, ?, ?, ?)",
                        [auth.user, p["name"], h["ticker"], h["shares"], h["price"], h["bought_on"]])
        con.execute("COMMIT")


def delete(name: str | None) -> None:
    """Delete a portfolio, after asking."""
    from . import shell

    p = load(name or pick("delete"))
    if shell.ask(f"Delete {p['name']} and its {len(p['holdings'])} companies? It cannot be undone. (y/N)", "", shell.yes_no, enter="Enter for no").lower() not in ("y", "yes"):
        app.out.print(Text("Nothing deleted.", "dim"))
        return
    _drop(p["name"])
    app.out.print(Text(f"Portfolio {p['name']} deleted.", "green"))


# --------------------------------------------------------------------------- prices
FUND = "MF:"  # a mutual fund in a portfolio: MF: and its AMFI scheme code, held in units at the NAV


def is_fund(ticker: str) -> bool:
    return ticker.startswith(FUND)


def fund_history(code: int) -> list[tuple[date, float]]:
    """Every NAV of a scheme, oldest first, from mfapi.in (AMFI's NAVs, all years); kept on this PC for a day."""
    import json
    import time as _time

    import requests

    from . import funds

    f = funds.folder(app.data()) / "history" / f"{code}.json"
    f.parent.mkdir(exist_ok=True)
    if not f.exists() or _time.time() - f.stat().st_mtime > 20 * 3600:
        try:
            r = requests.get(f"https://api.mfapi.in/mf/{int(code)}", headers=funds.AGENT, timeout=60)
            r.raise_for_status()
            f.write_text(r.text, encoding="utf-8")
        except Exception:  # noqa: BLE001 - the kept copy, if any
            if not f.exists():
                return []
    data = json.loads(f.read_text(encoding="utf-8")).get("data") or []
    out = []
    for x in data:
        try:
            out.append((datetime.strptime(x["date"], "%d-%m-%Y").date(), float(x["nav"])))
        except (KeyError, ValueError):
            pass
    return sorted(out)


def fund_names(tickers) -> dict[str, str]:
    from . import funds

    codes = {int(t[len(FUND):]) for t in tickers if is_fund(t)}
    df = funds.load(app.data()) if codes else None
    if df is None:
        return {}
    df = df[df["code"].isin(codes)]
    return {f"{FUND}{r.code}": f"{r.scheme} ({(r.plan or '').replace(' Plan', '')}{', ' + r.option if r.option else ''})" for r in df.itertuples()}


def series(con, ticker: str, start: date) -> list[tuple[date, float, float]]:
    """(date, close, close allowed for splits and bonuses) from `start` on, from the exchange with the most days, one row a day."""
    if is_fund(ticker):
        return [(d, v, v) for d, v in fund_history(int(ticker[len(FUND):])) if d >= start - timedelta(days=10)]
    rows = con.execute("""SELECT exchange, date, close, adj_close, coalesce(volume, 0) FROM daily_prices_adjusted
        WHERE ticker = ? AND date >= ? AND close > 0 ORDER BY date""", [ticker, start - timedelta(days=10)]).fetchall()
    if not rows:
        return []
    days: dict[str, int] = {}
    for x, *_ in rows:
        days[x] = days.get(x, 0) + 1
    best = max(days, key=days.get)
    one: dict[date, tuple] = {}
    for x, d, c, a, v in rows:
        if x == best and (d not in one or v > one[d][2]):
            one[d] = (c, a, v)
    return [(d, c, a) for d, (c, a, _) in sorted(one.items())]


def dividends(con, tickers: list[str], start: date) -> dict[str, list[tuple[date, float]]]:
    """Cash dividends a share paid from `start` on: (ex-date, rupees a share as declared then). NSE and BSE both list most of them, so the
    larger of the two exchanges' totals for an ex-date (an interim and a special on one day are added up)."""
    rows = con.execute("""SELECT ticker, ex_date, max(paid) FROM (SELECT ticker, exchange, ex_date, sum(dividend) AS paid FROM corporate_actions
        WHERE ticker IN (SELECT unnest(?)) AND ex_date >= ? AND ex_date <= current_date AND dividend > 0 GROUP BY ALL) GROUP BY ticker, ex_date
        ORDER BY ticker, ex_date""", [list(tickers), start]).fetchall()
    out: dict[str, list] = {}
    for t, d, v in rows:
        out.setdefault(t, []).append((d, float(v)))
    return out


def with_dividends(s: list[tuple[date, float, float]], divs: list[tuple[date, float]]) -> list[tuple[date, float, float]]:
    """A price series (date, close, close allowed for splits) with its dividends put back in: from each ex-date on, the allowed close is
    raised by the dividend over the close the day before, as if the cash had bought more of the share (a total return). The close itself
    stays as traded."""
    if not s or not divs:
        return s
    out, k, grow, prev = [], 0, 1.0, None
    for d, c, a in s:
        while k < len(divs) and divs[k][0] <= d:
            if prev and prev[1] > 0 and divs[k][0] > prev[0]:  # declared in that day's rupees: against that day's traded close
                grow *= 1 + divs[k][1] / prev[1]
            k += 1
        out.append((d, c, a * grow))
        prev = (d, c)
    return out


def dividends_got(s: list[tuple[date, float, float]], divs: list[tuple[date, float]], shares: float, bought: date) -> float:
    """Rupees of dividend paid on `shares` bought on `bought`, ex-dates after it; shares counted after any later split or bonus (from the
    series: the close over the allowed close changes with each)."""
    if not s or not divs:
        return 0.0
    f0 = next((c / a for d, c, a in reversed(s) if d <= bought and a), None) or (s[0][1] / s[0][2] if s[0][2] else 1)
    got = 0.0
    for ex, v in divs:
        if ex <= bought:
            continue
        on = next((c / a for d, c, a in reversed(s) if d <= ex and a), None)
        got += v * shares * (f0 / on if on else 1)
    return got


def close_on(con, ticker: str, when: date | None = None) -> tuple[date, float] | None:
    """The last close on or before `when` (today if None)."""
    if is_fund(ticker):
        before = [x for x in fund_history(int(ticker[len(FUND):])) if x[0] <= (when or date.today())]
        return before[-1] if before else None
    r = con.execute("""SELECT date, close FROM daily_prices WHERE ticker = ? AND close > 0 AND date <= ? ORDER BY date DESC,
        CASE exchange WHEN 'NSE' THEN 0 ELSE 1 END LIMIT 1""", [ticker, when or date.today()]).fetchall()
    return (r[0][0], r[0][1]) if r else None


def average_on(con, ticker: str, when: date | None = None) -> dict | None:
    """The day's average price a buyer paid: turnover over shares traded (the volume-weighted average), on that day or the last before it;
    with the day's low, high and close. Where turnover is missing or off the day's range, the middle of high, low and close. A fund: its NAV."""
    if is_fund(ticker):
        c = close_on(con, ticker, when)
        return {"on": c[0], "average": c[1], "close": c[1], "low": c[1], "high": c[1]} if c else None
    r = con.execute("""SELECT date, low, high, close, turnover / nullif(volume, 0) FROM daily_prices WHERE ticker = ? AND close > 0 AND date <= ?
        ORDER BY date DESC, CASE exchange WHEN 'NSE' THEN 0 ELSE 1 END, volume DESC NULLS LAST LIMIT 1""", [ticker, when or date.today()]).fetchall()
    listed_later = False
    if not r:  # not yet trading that day (a new listing, or a demerger's shares before they list): the first day it traded, said so
        r = con.execute("""SELECT date, low, high, close, turnover / nullif(volume, 0) FROM daily_prices WHERE ticker = ? AND close > 0 AND date > ?
            ORDER BY date, CASE exchange WHEN 'NSE' THEN 0 ELSE 1 END, volume DESC NULLS LAST LIMIT 1""", [ticker, when or date.today()]).fetchall()
        if not r:
            return None
        listed_later = True
    d, lo, hi, c, vw = r[0]
    lo, hi = lo or c, hi or c
    avg = vw if vw and lo * 0.995 <= vw <= hi * 1.005 else (lo + hi + c) / 3
    return {"on": d, "average": round(float(avg), 2), "close": float(c), "low": float(lo), "high": float(hi), "listed_later": listed_later}


def company(con, text: str) -> tuple[str, str] | None:
    """(ticker, name) of one company from a ticker, code or name; asks which when several match. None if none."""
    text = app.bare(text)
    if found := app.by_id(con, text):
        return found[0], found[1]
    hits = app.find(con, text, 10)
    if sure := app.the_one(hits, text):
        return sure[0], sure[1]
    if not hits:
        return None
    from . import shell

    n = shell.choose(*(f"{h[0]:<12} {h[1]}" for h in hits), keys=[h[0] for h in hits])
    return hits[n - 1][0], hits[n - 1][1]


# --------------------------------------------------------------------------- create
def _money(s: str) -> float:
    """₹ amounts as people type them: 500000, 5,00,000, 5 lakh, 2.5 crore, 10L, 1cr, 50k."""
    t = s.lower().replace(",", "").replace("₹", "").replace("rs", "").strip()
    m = re.fullmatch(r"([\d.]+)\s*(k|thousand|l|lakh|lakhs|lac|cr|crore|crores)?", t)
    if not m:
        raise ValueError("Type an amount in ₹, such as 500000, 5 lakh or 1.5 crore.")
    n = float(m[1]) * {"k": 1e3, "thousand": 1e3, "l": 1e5, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "cr": 1e7, "crore": 1e7, "crores": 1e7}.get(m[2] or "", 1)
    if n <= 0:
        raise ValueError("The amount must be more than 0.")
    return n


def _shares(s: str) -> None:
    """Shares only, a whole number above 0: the price is the market's, not typed."""
    if not s.strip().replace(",", "").isdigit() or int(s.strip().replace(",", "")) < 1:
        raise ValueError("The number of shares, a whole number such as 100.")


def price_now(con, ticker: str, when: date | None) -> tuple[float, str] | None:
    """The price a buy gets, and where it is from: live on NSE or BSE for today, else the close of that day (or the last before)."""
    if is_fund(ticker):
        from . import funds

        df = funds.load(app.data())
        row = df[df["code"] == int(ticker[len(FUND):])] if df is not None and (when is None or when >= date.today()) else None
        if row is not None and len(row) and row["nav"].iloc[0]:
            return float(row["nav"].iloc[0]), f"NAV of {row['nav_date'].iloc[0]:%d %b %Y}"
        last = close_on(con, ticker, when)
        return (last[1], f"NAV of {last[0]:%d %b %Y}") if last else None
    if when is None or when >= date.today():
        try:
            from . import live_quote

            q = live_quote.get_live_quote(ticker, app.data())
            for x in ("NSE", "BSE"):
                if q.get(x) and q[x].get("last"):
                    at = q.get("fetched_at")
                    state = "live" if q.get("market") == "open" else "last traded"
                    return float(q[x]["last"]), f"{state} price on {x}" + (f" at {at:%H:%M}" if at else "")
        except Exception:  # noqa: BLE001 - no live price: the last close will do
            pass
    last = close_on(con, ticker, when)
    if not last:
        return None
    d, close = last
    return close, f"close of {d:%d %b %Y}"


def _date(s: str) -> date:
    if s.strip().lower() in ("today", "now"):
        return date.today()
    try:
        d = date.fromisoformat(s)
    except ValueError:
        raise ValueError("A date such as 2024-04-01.") from None
    if d > date.today():
        raise ValueError("Not a day in the future.")
    return d


def create(a) -> None:
    """Asks for a name, the amount, the risk appetite and the companies; saves the portfolio."""
    from . import lists, shell

    app.need_db()
    out = app.out
    out.print(Text("Create a portfolio", f"bold {app.LIME}"))
    out.print(Text("Saved in delta's database for you only. q cancels at any question; nothing is saved until the end.", "dim"))
    have = {n.lower() for n, *_ in saved()}
    name = shell.ask("Name of the portfolio", check=lambda s: None if len(s) <= 40 else (_ for _ in ()).throw(ValueError("40 letters at most.")))
    if name.lower() in have and shell.ask(f"You have a portfolio called {name} already. Replace it? (y/N)", "", shell.yes_no, enter="Enter for no").lower() not in ("y", "yes"):
        raise shell.Back
    amount = _money(shell.ask("Amount to invest, ₹ (such as 10 lakh)", check=_money))
    risk = shell.ask("Risk appetite: low, medium or high", "medium",
                     check=lambda s: None if s.lower() in RISKS else (_ for _ in ()).throw(ValueError("low, medium or high")), enter="").lower()
    lo, one, _ = RISKS[risk]
    out.print(Text(f"  {risk.title()} risk: a yearly swing of at most {lo:.0%} and no more than {one:.0%} in one company are what the test checks.", "dim"))
    when = shell.ask("Bought on (Enter for today, or a date such as 2024-04-01 to start from then)", "", check=lambda s: _date(s), enter="today")
    when = _date(when) if when else None
    holdings: list[dict] = []
    left = amount
    with app.connect() as con:
        while True:
            if holdings:
                out.print()
                table({"name": name, "amount": amount, "risk": risk, "holdings": holdings}, con)
            out.print(Text(f"  Left to invest: ₹{rs(left)} of ₹{rs(amount)}. Add {ADD_HELP}.", app.LIME))
            try:
                s = shell.ask("Add", "", complete=shell.tickers, enter="done")
            except shell.Back:
                if not holdings or shell.ask("Leave without saving? (y/N)", "", shell.yes_no, enter="Enter for no").lower() in ("y", "yes"):
                    raise
                continue
            if not s:
                if holdings:
                    break
                out.print(Text("  Add at least one company.", "red"))
                continue
            left -= add_row(con, {"amount": amount, "risk": risk, "holdings": holdings}, when, left, s)
    p = {"name": name, "amount": amount, "risk": risk, "holdings": holdings}
    save(p)
    out.print()
    out.print(Text(f"Saved {name}: {len(holdings)} holding{'' if len(holdings) == 1 else 's'}, ₹{rs(amount - left)} invested, ₹{rs(left)} kept as cash. Test it: portfolio test {name}", "green"))
    show(name)


ADD_HELP = "a company or ticker, or  s  by sector,  e  an ETF,  f  a mutual fund,  r  remove a row  (Enter when done)"


def add_row(con, p: dict, when: date | None, left: float, text: str) -> float:
    """One row of the table: a company typed, or chosen by sector, an ETF, or a mutual fund. Returns what it cost; 0 if nothing went in."""
    from . import shell

    word = text.strip().lower()
    try:
        if word in ("s", "sector", "sectors"):
            ticker = by_sector(con)
        elif word in ("e", "etf", "etfs"):
            ticker = an_etf(con)
        elif word in ("f", "fund", "funds", "mf"):
            code = a_fund()
            return add_fund(con, p, code, when, left) if code else 0
        elif word in ("r", "remove"):
            if not p["holdings"]:
                app.out.print(Text("  Nothing to remove yet.", "red"))
                return 0
            k = shell.choose(*(f"{h['ticker']:<14} {h['shares']:,.3f}".rstrip("0").rstrip(".") + f" at ₹{h['price']:,.2f}" for h in p["holdings"]),
                             keys=[h["ticker"] for h in p["holdings"]]) - 1
            gone = p["holdings"].pop(k)
            app.out.print(Text(f"  Removed {gone['ticker']}.", "green"))
            return -gone["shares"] * gone["price"]
        else:
            return add_company(con, p, text, when, left)
    except shell.Back:
        return 0
    return add_company(con, p, ticker, when, left) if ticker else 0


def _numbered(cols: list[str], rows: list[tuple], title: str) -> None:
    app.out.print(Text(title, "bold"))
    app.emit(app.grid(["No", *cols], [(n, *r) for n, r in enumerate(rows, 1)])[1])


def _which(rows: list, what: str) -> int:
    from . import shell

    n = shell.ask(f"{what}: a number (b goes back)", check=lambda s: None if s.isdigit() and 1 <= int(s) <= len(rows) else (_ for _ in ()).throw(ValueError(f"A number from 1 to {len(rows)}.")))
    return int(n) - 1


def by_sector(con) -> str | None:
    """A sector, then one of its companies, the largest first."""
    from . import market_sectors as ms, shell

    items = ms.rows(con)
    sectors = ms.by(items, "sector")
    names = list(sectors)
    _numbered(["Sector", "Companies", "1y %"], [(s, len(g), ms.weighted(g, "y1")) for s, g in sectors.items()], "Sectors")
    g = sectors[names[_which(names, "Sector")]]
    look = shell.ask("Industry or name to narrow it (Enter for the largest)", "", enter="the largest").lower()
    if look:
        g = [x for x in g if look in f"{x['industry']} {x['basic']} {x['name']} {x['ticker']}".lower()] or g
    g = sorted(g, key=lambda x: -(x["cap"] or 0))[:40]
    _numbered(["Ticker", "Company", "Industry", "Price ₹", "1y %", "Market cap ₹ cr"],
              [(x["ticker"], x["name"][:40], x["basic"][:30], x["close"], ms.pct(x["y1"]), ms.crore(x["cap"])) for x in g], f"{len(g)} companies")
    return g[_which(g, "Company")]["ticker"]


def an_etf(con) -> str | None:
    """An ETF: the most traded first, or found by name (gold, nifty, bank, liquid...)."""
    from . import shell

    look = shell.ask("ETF name such as gold, nifty, bank or silver (Enter for the most traded)", "", enter="most traded")
    rows = con.execute("""SELECT c.ticker, c.company_name, l.close, l.ret_1y, l.avg_turnover_1m FROM companies c JOIN latest l USING (ticker)
        WHERE c.instrument_type = 'ETF' AND (? = '' OR c.company_name ILIKE '%' || ? || '%' OR c.ticker ILIKE '%' || ? || '%')
        ORDER BY l.avg_turnover_1m DESC NULLS LAST LIMIT 40""", [look, look, look]).fetchall()
    if not rows:
        app.out.print(Text(f"  No ETF with {look!r} in its name.", "red"))
        return None
    _numbered(["Ticker", "ETF", "Price ₹", "1y %", "Traded a day ₹ cr"],
              [(t, n[:44], c, round(y * 100, 2) if y is not None else None, round(v / 1e7, 2) if v else None) for t, n, c, y, v in rows], f"{len(rows)} ETFs")
    return rows[_which(rows, "ETF")][0]


def a_fund() -> int | None:
    """A mutual fund: its class, its category, then the fund, the best year first."""
    from . import funds, market_sectors as ms, shell

    df = ms.schemes()
    if df is None:
        with app.loading():
            funds.record(app.data())
        df = ms.schemes()
    one = ms.one_per_fund(df)
    look = shell.ask("Fund name or fund house to find one (Enter to go by class and category)", "", enter="by category").lower()
    if look:
        g = one[one["scheme"].str.lower().str.contains(look, regex=False) | one["house"].str.lower().str.contains(look, regex=False)]
        if not len(g):
            app.out.print(Text(f"  No fund with {look!r} in its name or fund house.", "red"))
            return None
    else:
        classes = [c for c in funds.CLASSES if c in set(one["asset_class"])]
        _numbered(["Class", "Funds"], [(c, int((one["asset_class"] == c).sum())) for c in classes], "Mutual funds")
        g = one[one["asset_class"] == classes[_which(classes, "Class")]]
        cats = sorted(set(g["category"]))
        _numbered(["Category", "Funds"], [(c, int((g["category"] == c).sum())) for c in cats], "Categories")
        g = g[g["category"] == cats[_which(cats, "Category")]]
    g = g.sort_values("ret_1y", ascending=False, na_position="last").head(40)
    pc = lambda v: None if v is None or v != v else round(float(v) * 100, 2)  # noqa: E731
    _numbered(["Fund", "Fund house", "Plan", "NAV ₹", "1y %", "3y % a year", "5y % a year"],
              [(r.scheme[:44], r.house.replace(" Mutual Fund", ""), (r.plan or "").replace(" Plan", ""), r.nav, pc(r.ret_1y), pc(r.ret_3y), pc(r.ret_5y)) for r in g.itertuples()],
              f"{len(g)} funds, Direct plan, growth option where there is one")
    return int(g.iloc[_which(list(range(len(g))), "Fund")]["code"])


def add_fund(con, p: dict, code: int, when: date | None, left: float) -> float:
    """A mutual fund is bought for an amount, in units at the NAV, as funds are."""
    from . import shell

    ticker = f"{FUND}{code}"
    got = price_now(con, ticker, when)
    if not got:
        app.out.print(Text("  No NAV for this fund on that day.", "red"))
        return 0
    nav, said = got
    app.out.print(Text(f"  {fund_names([ticker]).get(ticker, ticker)}: ₹{nav:,.4f}, the {said}. ₹{rs(left)} left to invest.", "dim"))
    amount = _money(shell.ask("Amount to put in, ₹ (such as 50000 or 2 lakh)", check=_money))
    if amount > left + 0.01:
        app.out.print(Text(f"  ₹{rs(amount)} is more than the ₹{rs(left)} left.", "red"))
        return 0
    units = round(amount / nav, 3)
    cost = units * nav
    for h in p["holdings"]:
        if h["ticker"] == ticker:
            h["price"] = (h["price"] * h["shares"] + cost) / (h["shares"] + units)
            h["shares"] += units
            break
    else:
        p["holdings"].append({"ticker": ticker, "shares": units, "price": nav, "bought_on": when or date.today()})
    app.out.print(Text(f"  Added {units:,.3f} units for ₹{rs(cost)} ({cost / p['amount']:.1%} of the amount).", "green"))
    return cost


def add_company(con, p: dict, s: str, when: date | None, left: float) -> float:
    """Asks the price and the shares of the company typed, and puts it in the portfolio. Returns what it cost; 0 if nothing went in."""
    from . import lists, shell

    out = app.out
    found = company(con, s)
    if not found:
        out.print(Text(f"  There is no company {s!r}. Try another spelling.", "red"))
        return 0
    ticker, cname = found
    kind = (con.execute("SELECT instrument_type FROM companies WHERE ticker = ?", [ticker]).fetchone() or ["Equity"])[0] if con else "Equity"
    if kind == "Equity" and lists.missing(ticker):
        out.print(Text(f"  {cname} ({ticker}) is not on your list, so you cannot use it. Add it first: 15 {ticker}", "red"))
        return 0
    got = price_now(con, ticker, when)
    if got:
        price, said = got
        out.print(Text(f"  {cname} ({ticker}): ₹{price:,.2f}, the {said}. Up to {int(left // price):,} shares fit in the ₹{rs(left)} left.", "dim"))
    else:  # not traded yet: shares from an IPO, at the issue price
        out.print(Text(f"  {cname} ({ticker}) has no price yet. If you got it in an IPO, type the issue price; q skips it.", "#d8c39a"))
        try:
            price = _money(shell.ask("IPO price per share, ₹", check=_money))
        except shell.Back:
            return 0
        d = when or date.today()
    shares = int(shell.ask("Shares (such as 100)", check=_shares).replace(",", ""))
    cost = shares * price
    if cost > left + 0.01:
        out.print(Text(f"  {shares:,} shares cost ₹{rs(cost)}, more than the ₹{rs(left)} left.", "red"))
        return 0
    for h in p["holdings"]:
        if h["ticker"] == ticker:  # the same company again: more shares, at the average price
            h["price"] = (h["price"] * h["shares"] + cost) / (h["shares"] + shares)
            h["shares"] += shares
            break
    else:
        p["holdings"].append({"ticker": ticker, "name": cname, "shares": shares, "price": price, "bought_on": when or date.today()})
    one = RISKS[p["risk"]][1]
    out.print(Text(f"  Added {shares:,} shares of {ticker} for ₹{rs(cost)} ({cost / p['amount']:.1%} of the amount).", "green"))
    if sum(h["shares"] * h["price"] for h in p["holdings"] if h["ticker"] == ticker) / p["amount"] > one:
        out.print(Text(f"  {ticker} is now more than the {one:.0%} in one company that {p['risk']} risk allows.", "#d8c39a"))
    return cost


def edit(name: str | None) -> None:
    """Change a saved portfolio: add a company, change shares or price, remove one, change the amount or the risk, rename it.
    Each change is saved at once."""
    from . import shell

    out = app.out
    app.need_db()
    if not name:
        name = pick("edit")
    p = load(name)
    while True:
        show(p["name"])
        put = sum(h["shares"] * h["price"] for h in p["holdings"])
        n = shell.choose("Add a company, ETF or mutual fund", "Change the shares of one", "Remove a company", "Change the amount or the risk appetite", "Rename it", "Done")
        if n == 6:
            return
        if n == 1:
            s = shell.ask(f"Add {ADD_HELP}", complete=shell.tickers)
            when = shell.ask("Bought on (Enter for today, or a date such as 2024-04-01)", "", check=lambda x: _date(x), enter="today")
            with app.connect() as con:
                if not add_row(con, p, _date(when) if when else None, p["amount"] - put, s):
                    continue
        elif n in (2, 3):
            if not p["holdings"]:
                out.print(Text("  It has no companies yet.", "red"))
                continue
            k = shell.choose(*(f"{h['ticker']:<12} {h['shares']:,.0f} shares at ₹{h['price']:,.2f}" for h in p["holdings"]), keys=[h["ticker"] for h in p["holdings"]]) - 1
            h = p["holdings"][k]
            if n == 3:
                if shell.ask(f"Remove {h['ticker']} from {p['name']}? (y/N)", "", shell.yes_no, enter="Enter for no").lower() not in ("y", "yes"):
                    continue
                p["holdings"].pop(k)
            else:
                shares = shell.ask("Shares", f"{h['shares']:.0f}", check=_shares, enter="").replace(",", "")
                price = h["price"]
                if int(shares) > h["shares"]:  # the extra shares are bought now, at today's price; the average moves
                    with app.connect() as con:
                        got = price_now(con, h["ticker"], None)
                    if got:
                        extra = int(shares) - h["shares"]
                        out.print(Text(f"  {extra:,} more at ₹{got[0]:,.2f}, the {got[1]}.", "dim"))
                        price = (h["price"] * h["shares"] + got[0] * extra) / int(shares)
                bought = shell.ask("Bought on", f"{h['bought_on']}", check=lambda x: _date(x), enter="")
                cost = int(shares) * price - h["shares"] * h["price"]
                if put + cost > p["amount"] + 0.01:
                    out.print(Text(f"  That is ₹{rs(put + cost - p['amount'])} more than the amount of the portfolio; raise the amount first.", "red"))
                    continue
                h.update(shares=int(shares), price=price, bought_on=_date(bought))
        elif n == 4:
            amount = _money(shell.ask("Amount, ₹", rs(p["amount"]), check=_money, enter=""))
            if amount + 0.01 < put:
                out.print(Text(f"  ₹{rs(put)} is invested already; the amount cannot be less.", "red"))
                continue
            p["amount"] = amount
            p["risk"] = shell.ask("Risk appetite: low, medium or high", p["risk"], check=lambda s: None if s.lower() in RISKS else (_ for _ in ()).throw(ValueError("low, medium or high")), enter="").lower()
        elif n == 5:
            new = shell.ask("New name", check=lambda s: None if len(s) <= 40 else (_ for _ in ()).throw(ValueError("40 letters at most.")))
            if new.lower() != p["name"].lower() and new.lower() in {x.lower() for x, *_ in saved()}:
                out.print(Text(f"  You have a portfolio called {new} already.", "red"))
                continue
            old = p["name"]
            p["name"] = new
            save(p)
            if new != old:
                _drop(old)
            out.print(Text(f"  Renamed {old} to {new}.", "green"))
            continue
        save(p)
        out.print(Text(f"  Saved {p['name']}.", "green"))


def _drop(name: str) -> None:
    with auth.table() as con:
        con.execute("DELETE FROM portfolio_holdings WHERE user_id = ? AND portfolio = ?", [auth.user, name])
        con.execute("DELETE FROM portfolios WHERE user_id = ? AND name = ?", [auth.user, name])


def pick(what: str) -> str:
    """One of this user's portfolios, by its number."""
    from . import shell

    have = saved()
    if not have:
        raise app.Stop("You have no portfolio yet. Make one: portfolio create")
    app.out.print(Text(f"Which portfolio to {what}?", "bold"))
    return have[shell.choose(*(f"{n}  ₹{rs(m)}, {r} risk, {k} companies" for n, m, r, _, k in have), keys=[n for n, *_ in have]) - 1][0]


# --------------------------------------------------------------------------- show and test
def show(name: str) -> None:
    with app.connect() as con:
        table(load(name), con)


def table(p: dict, con) -> None:
    """The portfolio as a table: each row its sector or kind, the total, and the cash left."""
    names = dict(con.execute("SELECT ticker, company_name FROM companies WHERE ticker IN (SELECT unnest(?))", [[h["ticker"] for h in p["holdings"]]]).fetchall())
    names.update(fund_names(h["ticker"] for h in p["holdings"]))
    put = sum(h["shares"] * h["price"] for h in p["holdings"])
    kinds = groups(con, [h["ticker"] for h in p["holdings"]])
    rows = [(n, kinds.get(h["ticker"], ""), h["ticker"], (names.get(h["ticker"]) or "")[:44], round(h["shares"], 3 if is_fund(h["ticker"]) else 0), round(h["price"], 2),
             round(h["shares"] * h["price"]), round(h["shares"] * h["price"] / p["amount"] * 100, 1), f"{h['bought_on']:%Y-%m-%d}") for n, h in enumerate(p["holdings"], 1)]
    rows.append(("", "", "Total", "", None, None, round(put), round(put / p["amount"] * 100, 1), ""))
    rows.append(("", "", "Cash", "left to invest", None, None, round(p["amount"] - put), round((p["amount"] - put) / p["amount"] * 100, 1), ""))
    app.out.print(Text.assemble((f"Portfolio {p['name']}", f"bold {app.LIME}"), (f"   ₹{rs(p['amount'])}, {p['risk']} risk; ₹{rs(put)} invested, ₹{rs(p['amount'] - put)} cash", "dim")))
    app.emit(app.grid(["No", "Sector or kind", "Ticker", "Name", "Shares or units", "Price ₹", "Cost ₹", "% of amount", "Bought on"], rows)[1])


def groups(con, tickers: list[str]) -> dict[str, str]:
    """What each holding is: its sector for a share, ETF and so on for the rest, the fund's class and category for a fund."""
    from . import funds

    out = {t: (s or k or "") if k == "Equity" else (k or "") for t, s, k in con.execute(
        "SELECT ticker, sector, instrument_type FROM companies WHERE ticker IN (SELECT unnest(?))", [list(tickers)]).fetchall()}
    df = funds.load(app.data()) if any(is_fund(t) for t in tickers) else None
    if df is not None:
        for r in df[df["code"].isin([int(t[len(FUND):]) for t in tickers if is_fund(t)])].itertuples():
            out[f"{FUND}{r.code}"] = f"Fund: {r.asset_class}, {r.category}"
    return out


def _start(text: str | None, p: dict) -> date | None:
    if not text:
        return None
    if m := re.fullmatch(r"(\d+)\s*y", text.strip().lower()):
        return date.today() - timedelta(days=round(365.25 * int(m[1])))
    return _date(text)


def test(name: str, since: str | None = None) -> None:
    """The portfolio day by day with real closing prices, against the Sensex."""
    p = load(name)
    out = app.out
    start = _start(since, p)
    with app.connect() as con:
        names = dict(con.execute("SELECT ticker, company_name FROM companies WHERE ticker IN (SELECT unnest(?))", [[h["ticker"] for h in p["holdings"]]]).fetchall())
        names.update(fund_names(h["ticker"] for h in p["holdings"]))
        hold = [dict(h) for h in p["holdings"]]
        put = sum(h["shares"] * h["price"] for h in hold)
        if start:  # the same rupee weights, bought at the close of that day
            for h in hold:
                c = close_on(con, h["ticker"], start)
                if not c:
                    raise app.Stop(f"No price of {h['ticker']} on or before {start}: try a later --from.")
                h["shares"], h["price"], h["bought_on"] = h["shares"] * h["price"] / c[1], c[1], c[0]
        first = min(h["bought_on"] for h in hold)
        data = {h["ticker"]: series(con, h["ticker"], first) for h in hold}
        bench = con.execute("SELECT date, close FROM bse_index_prices WHERE index_name = ? AND date >= ? AND close > 0 ORDER BY date",
                            [BENCHMARK, first - timedelta(days=10)]).fetchall()
    cash = p["amount"] - put
    days = sorted({d for s in data.values() for d, *_ in s if d >= first})
    if len(days) < 2:
        raise app.Stop(f"Not enough prices since {first:%d %b %Y} to test it yet. To see how the same weights would have done, start it earlier: "
                       f"portfolio test {p['name']} --from 3y")
    value, last_adj, base = [], {}, {}
    for t, s in data.items():
        h = next(h for h in hold if h["ticker"] == t)
        before = [x for x in s if x[0] <= h["bought_on"]]
        base[t] = (before[-1] if before else s[0])[2] if s else None
    idx = {t: 0 for t in data}
    for d in days:
        v = cash
        for h in hold:
            t, s = h["ticker"], data[h["ticker"]]
            while idx[t] < len(s) and s[idx[t]][0] <= d:
                last_adj[t] = s[idx[t]][2]
                idx[t] += 1
            if d < h["bought_on"] or t not in last_adj or not base[t]:
                v += h["shares"] * h["price"]  # not bought yet, or no price yet: at cost
            else:
                v += h["shares"] * h["price"] * last_adj[t] / base[t]
        value.append(v)
    total = p["amount"]
    rets = [value[i] / value[i - 1] - 1 for i in range(1, len(value))]
    years = max((days[-1] - days[0]).days / 365.25, 1 / 365.25)
    gain = value[-1] / total - 1
    yearly = (1 + gain) ** (1 / years) - 1 if years >= 1 else None
    mean = sum(rets) / len(rets)
    vol = math.sqrt(sum((r - mean) ** 2 for r in rets) / max(1, len(rets) - 1)) * math.sqrt(252)
    peak, worst, worst_at = value[0], 0.0, days[0]
    for d, v in zip(days, value):
        peak = max(peak, v)
        if v / peak - 1 < worst:
            worst, worst_at = v / peak - 1, d
    sharpe = (mean * 252 - RISK_FREE) / vol if vol else None
    b = dict(bench)
    bvals = [b.get(d) for d in days]
    pairs = [(rets[i - 1], bvals[i] / bvals[i - 1] - 1) for i in range(1, len(days)) if bvals[i] and bvals[i - 1]]
    beta = bench_gain = None
    if len(pairs) > 20:
        mb = sum(y for _, y in pairs) / len(pairs)
        mp = sum(x for x, _ in pairs) / len(pairs)
        var = sum((y - mb) ** 2 for _, y in pairs)
        beta = sum((x - mp) * (y - mb) for x, y in pairs) / var if var else None
        have = [x for x in bvals if x]
        bench_gain = have[-1] / have[0] - 1 if len(have) > 1 else None

    out.print(Text.assemble((f"Test of {p['name']}", f"bold {app.LIME}"), (f"   {p['risk']} risk, ₹{rs(total)}; real closing prices {days[0]:%d %b %Y} to {days[-1]:%d %b %Y}"
                                                                          + (f", as if bought on {start:%d %b %Y} with the same weights" if start else ""), "dim")))
    sign = lambda x: app.GAIN if x > 0 else app.LOSS if x < 0 else ""  # noqa: E731
    lines = [("Worth now", f"₹{rs(value[-1])}", f"from ₹{rs(total)}, cash ₹{rs(cash)} counted at its value"),
             ("Return", f"{gain:+.2%}", f"₹{rs(value[-1] - total, sign=True)}"),
             ("A year, on average", f"{yearly:+.2%}" if yearly is not None else "–", "" if yearly is not None else "under a year: not annualised"),
             ("Sensex, same days", f"{bench_gain:+.2%}" if bench_gain is not None else "–", (f"{'ahead' if gain > bench_gain else 'behind'} by {abs(gain - bench_gain):.2%}" if bench_gain is not None else "no Sensex prices")),
             ("Volatility, a year", f"{vol:.1%}", "how much it swings; Sensex is usually 12 to 18%"),
             ("Worst fall", f"{worst:.1%}", f"from a high, lowest on {worst_at:%d %b %Y}"),
             ("Beta to the Sensex", f"{beta:.2f}" if beta is not None else "–", "1: moves with the market; above 1: more"),
             ("Sharpe", f"{sharpe:.2f}" if sharpe is not None else "–", f"return over {RISK_FREE:.1%} treasury bills, for each unit of swing")]
    t = Text()
    for k, v, note in lines:
        t.append(f"  {k:<20}", "bold")
        t.append(f"{v:>14}", sign(float(v.strip('%₹+,').replace(',', '')) if k in ("Return", "A year, on average") and v != "–" else 0))
        t.append(f"   {note}\n", "dim")
    out.print(t, end="")

    rows = []
    for h in hold:
        t_, s = h["ticker"], data[h["ticker"]]
        worth = h["shares"] * h["price"] * s[-1][2] / base[t_] if s and base[t_] else None
        now = s[-1][1] if s else None  # the last close as it traded
        held = worth / now if worth and now else None  # more after a split or bonus
        rows.append((t_, (names.get(t_) or "")[:30], round(h["shares"], 2 if start else 0), round(h["price"], 2), round(held, 2 if start else 0) if held else None,
                     round(now, 2) if now else None, round(worth) if worth else None, round(worth - h["shares"] * h["price"]) if worth else None,
                     round((worth / (h["shares"] * h["price"]) - 1) * 100, 1) if worth else None, round(worth / value[-1] * 100, 1) if worth else None))
    rows.sort(key=lambda r: -(r[6] or 0))
    out.print()
    out.print(Text.assemble(("Each holding", f"bold {app.LIME}"), ("   Shares now: more than bought after a split or bonus; Close: the last close; dividends not counted", "dim")))
    app.emit(app.grid(["Ticker", "Company", "Shares", "Paid ₹", "Shares now", "Close ₹", "Worth ₹", "Profit ₹", "Profit %", "Weight %"], rows,
                      paint={"Profit ₹": lambda v: app.LOSS if str(v).startswith("-") else app.GAIN, "Profit %": lambda v: app.LOSS if str(v).startswith("-") else app.GAIN})[1])

    most_vol, most_one, _ = RISKS[p["risk"]]
    big = max(rows, key=lambda r: r[9] or 0)
    out.print()
    out.print(Text.assemble(("Against your risk appetite", f"bold {app.LIME}"), (f"   {p['risk']}", "dim")))
    checks = [(vol <= most_vol, f"Swing {vol:.0%} a year, {'within' if vol <= most_vol else 'above'} the {most_vol:.0%} {p['risk']} risk allows"),
              ((big[9] or 0) <= most_one * 100, f"Largest holding {big[0]} at {big[9] or 0:.0f}%, {'within' if (big[9] or 0) <= most_one * 100 else 'above'} the {most_one:.0%} in one company"),
              (len(hold) >= {"low": 10, "medium": 6, "high": 3}[p["risk"]], f"{len(hold)} companies; {p['risk']} risk asks for {({'low': 10, 'medium': 6, 'high': 3})[p['risk']]} or more")]
    for ok, what in checks:
        out.print(Text.assemble(("  ✓ " if ok else "  ✗ ", app.GAIN if ok else app.LOSS), what))
    out.print(Text("Past prices only. They do not say what the shares will do; for study, not investment advice.", "dim"))


# --------------------------------------------------------------------------- by company
def holders(ticker: str) -> None:
    """Who is long and who is short in one company, as far as it is published."""
    from . import investments as inv

    out = app.out
    app.need_db()
    with app.connect() as con:
        found = app.by_id(con, app.bare(ticker))
        if not found:
            raise app.Stop(f"There is no company {ticker!r}.")
        ticker, name = found[0], found[1]
        deals = con.execute("""SELECT client_name, sum(CASE WHEN upper(side) LIKE 'B%' THEN quantity ELSE 0 END), sum(CASE WHEN upper(side) LIKE 'S%' THEN quantity ELSE 0 END),
            sum(CASE WHEN upper(side) LIKE 'B%' THEN quantity * price ELSE -quantity * price END) / 1e7, max(deal_date)
            FROM deals WHERE ticker = ? AND deal_type IN ('block', 'bulk') AND deal_date >= current_date - INTERVAL 180 DAY GROUP BY 1""", [ticker]).fetchall()
        deals = sorted(deals, key=lambda r: -abs(r[3] or 0))[:25]
        short = con.execute("SELECT date, sum(quantity) FROM short_selling WHERE ticker = ? AND date >= current_date - INTERVAL 60 DAY GROUP BY 1 ORDER BY 1 DESC", [ticker]).fetchall()
        fut = con.execute("""SELECT date, sum(oi), sum(oi_change), max(close) FROM futures WHERE (ticker = ? OR symbol = ?) AND date >= current_date - INTERVAL 30 DAY
            GROUP BY 1 ORDER BY 1 DESC""", [ticker, ticker]).fetchall()
    out.print(Text(f"Long and short in {name} ({ticker})", f"bold {app.LIME}"))
    out.print(Text("Long: who holds shares, from the latest shareholding pattern, and who bought and sold in block and bulk deals. Short: the exchanges publish "
                   "short selling and futures positions only as totals, never by name.", "dim"))

    qs = inv.quarters(ticker, 2)
    if qs:
        end, now = qs[0]
        rows = []
        mine = sorted(inv.promoters(now).values(), key=lambda x: -x[1])
        rows += [(who[:40], "Promoter", round(shares), round(pct, 2)) for who, shares, pct in mine[:10]]
        if len(mine) > 10:
            rows.append((f"{len(mine) - 10} more promoters", "Promoter", round(sum(x[1] for x in mine[10:])), round(sum(x[2] for x in mine[10:]), 2)))
        for g, who, shares, pct, _ in sorted(now["named"], key=lambda x: -x[2]):
            if g not in inv.PROMOTER_GROUPS and shares:
                kind = {"custodian or d r holder": "DR custodian", "Foreign institution": "Foreign inst."}.get(inv.kind_of(g), inv.kind_of(g))
                rows.append((who[:40], kind[:14], round(shares), round((pct or 0) * 100, 2)))
        kinds = [(label, *inv._kind(now, parts)[:2]) for label, parts in inv.KINDS if inv._kind(now, parts) and inv._kind(now, parts)[0]]
        out.print()
        out.print(Text.assemble(("Long: by name", f"bold {app.LIME}"), (f"   as on {end:%d %b %Y}: every promoter, and everyone else with 1% or more", "dim")))
        app.emit(app.grid(["Holder", "Kind", "Shares", "%"], rows)[1])
        out.print()
        out.print(Text.assemble(("Long: by kind", f"bold {app.LIME}"), ("   everyone together, named or not; HNIs are individuals with more than ₹2 lakh of shares at face value", "dim")))
        app.emit(app.grid(["Kind of holder", "Shares", "%"], sorted(((k, round(s), round(p, 2)) for k, s, p in kinds), key=lambda r: -r[2]))[1])
    else:
        out.print(Text("No shareholding pattern of it was found on NSE.", "dim"))

    out.print()
    out.print(Text.assemble(("Bought and sold in block and bulk deals", f"bold {app.LIME}"), ("   the last six months, each name net; ₹ crore at the deal prices", "dim")))
    if deals:
        app.emit(app.grid(["Who", "Bought", "Sold", "Net ₹ cr", "Last deal"], [(w[:40], round(b or 0), round(s or 0), round(n or 0, 2), f"{d:%Y-%m-%d}") for w, b, s, n, d in deals],
                          paint={"Net ₹ cr": lambda v: app.LOSS if str(v).startswith("-") else app.GAIN})[1])
    else:
        out.print(Text("  None in the last six months.", "dim"))

    out.print()
    out.print(Text.assemble(("Short", f"bold {app.LIME}"), ("   totals only: who is short is not published in India", "dim")))
    if short:
        n = sum(q or 0 for _, q in short)
        out.print(Text(f"  Short sold on the exchange: {rs(n)} shares over {len(short)} days since {short[-1][0]:%d %b %Y}; the most on {max(short, key=lambda x: x[1] or 0)[0]:%d %b %Y}.", ""))
    else:
        out.print(Text("  No short selling reported in the last two months.", "dim"))
    if len(fut) >= 2:
        (d1, oi1, _, c1), (d0, oi0, _, c0) = fut[0], fut[min(len(fut) - 1, 5)]
        up_oi, up_px = (oi1 or 0) > (oi0 or 0), (c1 or 0) > (c0 or 0)
        what = {(True, True): "long build-up: new buyers", (True, False): "short build-up: new sellers", (False, True): "short covering: sellers buying back",
                (False, False): "long unwinding: buyers getting out"}[(up_oi, up_px)]
        out.print(Text(f"  Futures: open interest {rs(oi1)} on {d1:%d %b}, {'up' if up_oi else 'down'} from {rs(oi0)} on {d0:%d %b}, while the price went "
                       f"{'up' if up_px else 'down'} ({c0:,.2f} → {c1:,.2f}): {what}.", ""))
    else:
        out.print(Text("  No futures of it, or none in the database lately.", "dim"))
    out.print(Text("Hedge funds' short positions, and what politicians hold, are not published as data in India: politicians declare their shares in the "
                   "affidavits filed at each election, one PDF a candidate.", "dim"))


# --------------------------------------------------------------------------- the command
def run(a) -> None:
    what = (a.what or "").lower()
    rest = " ".join(a.rest or [])
    if what in ("holders", "company", "by"):
        if not rest:
            raise app.Stop("Which company? portfolio holders TCS")
        return holders(rest)
    if what in ("create", "new", "make"):
        return create(a)
    if what in ("test", "check", "backtest"):
        if not rest:
            rest = pick("test")
        return test(rest, a.since)
    if what in ("show", "open"):
        return show(rest or pick("show"))
    if what in ("edit", "change"):
        return edit(rest)
    if what in ("delete", "remove"):
        return delete(rest)
    have = saved()
    app.out.print(Text("Your portfolios", f"bold {app.LIME}"))
    if have:
        app.emit(app.grid(["Name", "Amount ₹", "Risk", "Companies", "Made"], [(n, round(m), r, k, str(c)[:10]) for n, m, r, c, k in have])[1])
    else:
        app.out.print(Text("  None yet.", "dim"))
    app.out.print(Text("portfolio holders TCS: who is long and short in a company · portfolio create · portfolio test NAME [--from 3y] · portfolio show NAME · "
                       "portfolio edit NAME · portfolio delete NAME", "dim"))
