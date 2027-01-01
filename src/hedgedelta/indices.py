"""Indian indices: every standard index of NSE and BSE with how it did (returns, risk, falls, trend), and indices of your own.

    indices                     all of them, by group: broad market, sectors, themes, strategies, bonds and rates, volatility, yours
    indices sectors             one group (broad, sectors, themes, strategies, bonds, volatility, mine)
    indices nifty it            one index: price, returns, risk, its worst falls, every month and year
    indices compare nifty 50, nifty it, my banks
    indices make                make your own: its shares, how they are weighed, the day it starts
    indices delete NAME

An index of your own is worked out from the prices in the database, like the real ones: 1,000 on the day it starts, then each day
what the shares did, weighed as you chose. It is kept with your portfolios, so the research page sees it too.
"""
from __future__ import annotations

import math
import re
from datetime import date, timedelta

from rich.text import Text

from . import app, auth

GROUPS = ["Broad market", "Sectors", "Themes", "Strategies", "Bonds and rates", "Volatility", "Yours"]
SAID = {"broad": "Broad market", "market": "Broad market", "sector": "Sectors", "sectors": "Sectors", "sectoral": "Sectors", "theme": "Themes",
        "themes": "Themes", "thematic": "Themes", "strategy": "Strategies", "strategies": "Strategies", "factor": "Strategies", "bonds": "Bonds and rates",
        "bond": "Bonds and rates", "rates": "Bonds and rates", "volatility": "Volatility", "vix": "Volatility", "mine": "Yours", "my": "Yours", "yours": "Yours",
        "own": "Yours"}
# the ones most people look at first, in this order, at the top of their group
FIRST = ["Nifty 50", "BSE SENSEX", "Nifty Bank", "Nifty Financial Services", "Nifty Midcap Select", "BSE SENSEX 50", "BSE BANKEX", "Nifty Next 50",
         "Nifty 100", "Nifty 500", "Nifty Midcap 100", "Nifty Smallcap 100", "India VIX"]
SECTOR = re.compile(r"\b(auto|bank|bankex|financial|fmcg|it\b|information technology|teck|media|metal|pharma|realty|healthcare|consumer durables|oil|gas|"
                    r"chemicals|cement|capital goods|energy|power|telecom|insurance|nbfc|housing finance|hospitals|construction|industrials|utilities|"
                    r"services|textiles|diversified|commodities|basic materials|psu bank|private bank|capital markets)", re.I)
STRATEGY = re.compile(r"alpha|momentum|quality|value|low.?volatility|equal|dividend|high beta|growth|multifactor|leverage|inverse|arbitrage|futures|"
                      r"shariah|esg|ahimsa|saatvik|tmc|liquid 15|enhanced|stable", re.I)
BONDS = re.compile(r"g-?sec|bond|rate index|\brate\b|sovereign|t-bill|gilt", re.I)
BROAD = re.compile(r"^(nifty|bse) ?(sensex|50|next 50|100|200|500|1000|midcap|smallcap|microcap|largemidcap|largecap|midsmallcap|total market|allcap|"
                   r"midcap select|smallcap select|next 500|sensex next|sensex sixty|india 150|250|400|150|midsmall|largemid|nifty 50 usd)", re.I)


def group_of(name: str) -> str:
    n = name.lower()
    if "vix" in n:
        return "Volatility"
    if BONDS.search(n):
        return "Bonds and rates"
    if STRATEGY.search(n):
        return "Strategies"
    if SECTOR.search(n) and not re.search(r"consumption|manufacturing|infrastructure|defence|digital|railway|tourism|mobility|internet|ev |"
                                          r"new age|housing\b|rural|cpse|pse\b|psu\b|mnc|ipo|group", n):
        return "Sectors"
    if BROAD.search(n) and not re.search(r"consumption|manufacturing|infrastructure|healthcare|financial|it & telecom|defence", n):
        return "Broad market"
    return "Themes"


# --------------------------------------------------------------------------- prices
def standard(con, since: date | None = None) -> dict[tuple[str, str], list[tuple[date, float, float | None]]]:
    """(exchange, name) → [(date, close, P/E)] of every index still published, from the database."""
    since = since or date.today() - timedelta(days=int(365.25 * 10) + 10)
    out: dict[tuple[str, str], list] = {}
    for ex, table in (("NSE", "index_prices"), ("BSE", "bse_index_prices")):
        try:
            rows = con.execute(f"""WITH x AS (SELECT index_name, date, any_value(close) AS close, any_value(pe) AS pe FROM {table}
                                      WHERE date >= ? AND close > 0 GROUP BY 1, 2)
                                   SELECT index_name, date, close, pe FROM x WHERE index_name IN
                                      (SELECT index_name FROM x GROUP BY 1 HAVING max(date) >= (SELECT max(date) FROM x) - 20)
                                   ORDER BY 1, 2""", [since]).fetchall()
        except Exception:  # noqa: BLE001  that table is not there yet
            continue
        for n, d, c, pe in rows:
            out.setdefault((ex, n), []).append((d, float(c), pe))
    return out


def one_standard(con, name: str) -> tuple[str, str, list] | None:
    """(exchange, exact name, prices) of the standard index these words name, or None."""
    s = _squash(name)
    names = []
    for ex, table in (("NSE", "index_prices"), ("BSE", "bse_index_prices")):
        try:
            names += [(ex, n) for (n,) in con.execute(f"SELECT DISTINCT index_name FROM {table} WHERE date > current_date - 40").fetchall()]
        except Exception:  # noqa: BLE001
            pass
    from .candles import INDEX_SAID

    want = _squash(INDEX_SAID.get(s, "")) or s
    hit = next(((ex, n) for ex, n in names if _squash(n) in (want, "nifty" + want, "bse" + want)), None)
    if not hit:
        close = sorted(((ex, n) for ex, n in names if want in _squash(n)), key=lambda x: (len(x[1]), x[0]))
        hit = close[0] if close else None
    if not hit:
        return None
    ex, n = hit
    table = "index_prices" if ex == "NSE" else "bse_index_prices"
    rows = con.execute(f"SELECT date, any_value(close), any_value(pe) FROM {table} WHERE index_name = ? AND close > 0 GROUP BY 1 ORDER BY 1", [n]).fetchall()
    return ex, n, [(d, float(c), pe) for d, c, pe in rows]


def _squash(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


# --------------------------------------------------------------------------- how it did
def stats(s: list[tuple[date, float]]) -> dict:
    """Returns over each span, yearly rates over 3 and 5 years, risk, falls and trend, from (date, close) in date order."""
    if len(s) < 2:
        return {}
    ds, xs = [d for d, _ in s], [x for _, x in s]
    last, at = xs[-1], ds[-1]

    def back(days: int) -> float | None:
        cut = at - timedelta(days=days)
        if ds[0] > cut:
            return None
        i = _before(ds, cut)
        return xs[i]

    def ch(days: int) -> float | None:
        b = back(days)
        return 100 * (last / b - 1) if b else None

    def cagr(years: int) -> float | None:
        b = back(int(365.25 * years))
        return 100 * ((last / b) ** (1 / years) - 1) if b else None

    i_year = _before(ds, date(at.year - 1, 12, 31))
    ytd = 100 * (last / xs[i_year] - 1) if ds[0] <= date(at.year - 1, 12, 31) else None
    yr = [(d, x) for d, x in s if d >= at - timedelta(days=365)]
    rets = [b / a - 1 for (_, a), (_, b) in zip(yr, yr[1:]) if a > 0]
    vol = _sd(rets) * math.sqrt(252) * 100 if len(rets) > 20 else None
    hi, lo = max(x for _, x in yr), min(x for _, x in yr)
    dd1, dd_all = _fall(yr), _fall(s)
    m50, m200 = _mean(xs[-50:]), _mean(xs[-200:]) if len(xs) >= 200 else None
    trend = "–" if m200 is None else "rising" if last > m50 > m200 else "falling" if last < m50 < m200 else "above 200-day" if last > m200 else "below 200-day"
    one = ch(365)
    return {"date": at, "close": last, "day": 100 * (last / xs[-2] - 1), "1w": ch(7), "1m": ch(30), "3m": ch(91), "6m": ch(182), "ytd": ytd, "1y": one,
            "3y": cagr(3), "5y": cagr(5), "10y": cagr(10), "vol": vol, "high": hi, "low": lo, "from_high": 100 * (last / hi - 1), "fall_1y": dd1,
            "fall_all": dd_all, "trend": trend, "since": ds[0],
            "ratio": (one - 6.5) / vol if one is not None and vol else None}  # a year's return over a 6.5% safe rate, for each unit of swing


def _before(ds: list[date], cut: date) -> int:
    lo, hi = 0, len(ds) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if ds[mid] <= cut:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def _sd(xs):
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) if len(xs) > 1 else 0.0


def _fall(s) -> float:
    """The worst fall from a high, in %."""
    top, worst = 0.0, 0.0
    for _, x in s:
        top = max(top, x)
        worst = min(worst, x / top - 1)
    return 100 * worst


COLS = ["Index", "Exch.", "Close", "Day %", "1W %", "1M %", "3M %", "YTD %", "1Y %", "3Y %/yr", "5Y %/yr", "Swing %", "From high %", "Worst fall 1Y %",
        "Trend", "P/E"]
TREND = {"rising": "bold #4fd18b", "falling": "bold #ff6b68", "above 200-day": "#4fd18b", "below 200-day": "#ff6b68"}
PAINT = {"3Y %/yr": app.signed_colour, "5Y %/yr": app.signed_colour, "From high %": app.signed_colour, "Worst fall 1Y %": app.signed_colour,
         "Trend": lambda v: TREND.get(v.strip(), "")}


def _row(name: str, ex: str, st: dict, pe) -> tuple:
    r = lambda k: round(st[k], 2) if st.get(k) is not None else None  # noqa: E731
    return (name, ex, round(st["close"], 2), r("day"), r("1w"), r("1m"), r("3m"), r("ytd"), r("1y"), r("3y"), r("5y"), r("vol"), r("from_high"),
            r("fall_1y"), st["trend"], round(pe, 2) if pe else None)


# --------------------------------------------------------------------------- your own
def _tables(con) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS my_indices (user_id VARCHAR NOT NULL, name VARCHAR NOT NULL, weighting VARCHAR NOT NULL,
        rebalance VARCHAR NOT NULL, starts DATE NOT NULL, created_at TIMESTAMP NOT NULL DEFAULT current_localtimestamp(), PRIMARY KEY (user_id, name))""")
    con.execute("""CREATE TABLE IF NOT EXISTS my_index_members (user_id VARCHAR NOT NULL, index_name VARCHAR NOT NULL, ticker VARCHAR NOT NULL,
        weight DOUBLE NOT NULL, PRIMARY KEY (user_id, index_name, ticker))""")


def mine(user: str | None = None) -> list[dict]:
    """This user's own indices, with their shares and weights."""
    try:
        with auth.table() as con:
            _tables(con)
            heads = con.execute("SELECT name, weighting, rebalance, starts, created_at FROM my_indices WHERE user_id = ? ORDER BY created_at",
                                [user or auth.user]).fetchall()
            members = con.execute("SELECT index_name, ticker, weight FROM my_index_members WHERE user_id = ? ORDER BY weight DESC",
                                  [user or auth.user]).fetchall()
    except Exception:  # noqa: BLE001  no store: none
        return []
    out = []
    for n, w, rb, st, made in heads:
        out.append({"name": n, "weighting": w, "rebalance": rb, "starts": st if isinstance(st, date) else date.fromisoformat(str(st)[:10]),
                    "made": made, "members": [(t, x) for i, t, x in members if i == n]})
    return out


def find_mine(text: str) -> dict | None:
    """Your index these words name ("my banks", "index banks" or "banks"), or None."""
    s = re.sub(r"^(my|index|mine)\s+", "", text.strip(), flags=re.I)
    have = mine()
    return next((x for x in have if x["name"].lower() == s.lower()), None) or next((x for x in have if _squash(x["name"]) == _squash(s)), None)


def save_mine(d: dict) -> None:
    with auth.table() as con:
        _tables(con)
        con.execute("BEGIN")
        con.execute("DELETE FROM my_index_members WHERE user_id = ? AND index_name = ?", [auth.user, d["name"]])
        con.execute("DELETE FROM my_indices WHERE user_id = ? AND name = ?", [auth.user, d["name"]])
        con.execute("INSERT INTO my_indices (user_id, name, weighting, rebalance, starts) VALUES (?, ?, ?, ?, ?)",
                    [auth.user, d["name"], d["weighting"], d["rebalance"], d["starts"]])
        for t, w in d["members"]:
            con.execute("INSERT INTO my_index_members (user_id, index_name, ticker, weight) VALUES (?, ?, ?, ?)", [auth.user, d["name"], t, w])
        con.execute("COMMIT")


def drop_mine(name: str) -> None:
    with auth.table() as con:
        _tables(con)
        con.execute("DELETE FROM my_index_members WHERE user_id = ? AND index_name = ?", [auth.user, name])
        con.execute("DELETE FROM my_indices WHERE user_id = ? AND name = ?", [auth.user, name])


def levels(con, d: dict) -> tuple[list[tuple[date, float]], str]:
    """Each day's level of your index: 1,000 on the first day all its shares have prices on or after the start, then what they did
    (prices with dividends and splits taken in), weighed as chosen. Rebalanced each month back to those weights, or left to drift.
    Also a remark on the day it really starts."""
    tickers = [t for t, _ in d["members"]]
    want = dict(d["members"])
    total = sum(want.values()) or 1.0
    want = {t: w / total for t, w in want.items()}
    rows = con.execute("""SELECT date, ticker, adj_close FROM returns WHERE ticker IN (SELECT unnest(?)) AND date >= ? AND adj_close > 0
                          ORDER BY date""", [tickers, d["starts"]]).fetchall()
    if not rows:
        return [], "None of its shares has prices from that day."
    first: dict[str, date] = {}
    for dt, t, _ in rows:
        first.setdefault(t, dt)
    missing = [t for t in tickers if t not in first]
    begin = max(first.values())
    said = ""
    if begin > d["starts"] + timedelta(days=7):
        late = max(first, key=first.get)
        said = f"It starts on {begin:%d %b %Y}, the first day {late} has a price."
    if missing:
        said += f" No prices for {', '.join(missing)}: left out."
        want = {t: w for t, w in want.items() if t not in missing}
        s = sum(want.values()) or 1.0
        want = {t: w / s for t, w in want.items()}
    price: dict[str, float] = {}
    units: dict[str, float] = {}
    level, out, month = 1000.0, [], None
    by_day: dict[date, dict] = {}
    for dt, t, p in rows:
        by_day.setdefault(dt, {})[t] = p
    for dt in sorted(by_day):
        price.update(by_day[dt])
        if dt < begin:
            continue
        if units:
            level = sum(u * price[t] for t, u in units.items())
        if not units or (d["rebalance"] == "monthly" and month is not None and dt.month != month):
            units = {t: level * w / price[t] for t, w in want.items()}
        month = dt.month
        out.append((dt, level))
    return out, said.strip()


def weights_for(con, tickers: list[str], how: str, given: dict | None = None) -> list[tuple[str, float]]:
    """Weights in %: equal, by market value today, or as given."""
    if how == "custom" and given:
        return [(t, float(given[t])) for t in tickers]
    if how == "value":
        caps = dict(con.execute("SELECT ticker, any_value(market_cap) FROM latest WHERE ticker IN (SELECT unnest(?)) AND market_cap > 0 GROUP BY 1",
                                [tickers]).fetchall())
        if len(caps) == len(tickers):
            s = sum(caps.values())
            return [(t, 100 * caps[t] / s) for t in tickers]
        app.out.print(Text(f"No market value for {', '.join(t for t in tickers if t not in caps)}: weighed equally instead.", "#b8a888"))
    return [(t, 100 / len(tickers)) for t in tickers]


# --------------------------------------------------------------------------- screens
def show(a) -> None:
    words = " ".join(a.words).strip()
    low = words.lower()
    if low in ("make", "new", "create", "add"):
        return make()
    if low.startswith(("delete ", "remove ", "drop ")):
        return delete(words.split(None, 1)[1])
    if low.startswith("compare"):
        return compare([x for x in re.split(r"\s*(?:,|\bvs\b|\band\b)\s*", words[7:].strip()) if x])
    if not low or low in SAID or low == "all":
        return listing(SAID.get(low))
    return one(words)


def listing(only: str | None = None) -> None:
    app.need_db()
    with app.loading(), app.connect() as con:
        every = standard(con)
        rows: dict[str, list] = {g: [] for g in GROUPS}
        for (ex, n), s in every.items():
            st = stats([(d, c) for d, c, _ in s])
            if st:
                rows[group_of(n)].append(_row(n, ex, st, s[-1][2]))
        for d in mine():
            s, _ = levels(con, d)
            if st := stats(s):
                rows["Yours"].append(_row(d["name"], "yours", st, None))
    order = {n: i for i, n in enumerate(FIRST)}
    shown = [g for g in GROUPS if (only is None or g == only)]
    parts, n_all = [], 0
    for g in shown:
        rs = sorted(rows[g], key=lambda r: (order.get(r[0], 99), r[1] != "NSE", r[0].lower()))
        n_all += len(rs)
        if not rs:
            if g == "Yours":
                parts += [Text(""), Text("Yours", "bold"), Text("None yet. indices make builds one from the shares you pick.", "#b8a888")]
            continue
        res = app.Found(COLS, rs, None, app.db_path())
        parts += list(app.section(f"{g} · {len(rs)}", res, "", app.grid(COLS, rs, None, paint=PAINT)[1]))
    end = (f"{n_all} indices. Close: the last day in the database. Swing: how much it moved over the year (annual volatility). From high: below "
           "the highest close of the year. Trend: rising above its 50 and 200-day averages, falling below both.\n"
           "One index in full: indices NAME · a chart: candles NAME · side by side: indices compare A, B · your own: indices make")
    app.emit(app._then(parts, end))


def _find(con, words: str):
    """(name, exchange or 'yours', [(date, close)], P/E list, remark) of a standard index or one of yours."""
    if d := find_mine(words):
        s, said = levels(con, d)
        parts = ", ".join(f"{t} {w:.0f}%" for t, w in d["members"][:12]) + (" …" if len(d["members"]) > 12 else "")
        return d["name"], "yours", s, [], f"Your index of {len(d['members'])} shares ({d['weighting']} weights, {'rebalanced each month' if d['rebalance'] == 'monthly' else 'left to drift'}): {parts}. {said}".strip()
    hit = one_standard(con, words)
    if not hit:
        raise app.Stop(f"No index called {words!r}. Type indices for the list, or indices make for your own.")
    ex, n, rows = hit
    return n, ex, [(d, c) for d, c, _ in rows], [(d, pe) for d, _, pe in rows if pe], ""


def one(words: str) -> None:
    app.need_db()
    with app.loading(), app.connect() as con:
        name, ex, s, pes, said = _find(con, words)
    st = stats(s)
    if not st:
        raise app.Stop(f"{name} has too few prices yet.")
    pct = lambda v: "–" if v is None else f"{v:+.2f}%"  # noqa: E731
    sign = lambda v: "" if v is None else app.GAIN if v > 0 else app.LOSS if v < 0 else ""  # noqa: E731
    parts = [Text(""), Text.assemble((name, "bold #f0e2c0"), (f"   {ex} · {group_of(name) if ex != 'yours' else 'yours'} · since {st['since']:%d %b %Y}", "#b8a888"))]
    if said:
        parts.append(Text(said, "#b8a888"))
    head = Text.assemble(("  ", ""), (f"{st['close']:,.2f}", "bold #f0e2c0"), ("   ", ""), (pct(st["day"]), sign(st["day"])), (f"  on {st['date']:%d %b %Y}", "#b8a888"),
                         ("   trend ", "#b8a888"), (st["trend"], TREND.get(st["trend"], "")))
    parts.append(head)
    spans = [("1 week", "1w"), ("1 month", "1m"), ("3 months", "3m"), ("6 months", "6m"), ("This year", "ytd"), ("1 year", "1y"), ("3 years, a year", "3y"),
             ("5 years, a year", "5y"), ("10 years, a year", "10y")]
    risk = [("Swing over the year", f"{st['vol']:.1f}%" if st["vol"] else "–", ""), ("Year's high", f"{st['high']:,.2f}", ""), ("Year's low", f"{st['low']:,.2f}", ""),
            ("Below the year's high", pct(st["from_high"]), sign(st["from_high"])), ("Worst fall in a year", pct(st["fall_1y"]), sign(st["fall_1y"])),
            ("Worst fall ever", pct(st["fall_all"]), sign(st["fall_all"])),
            ("Return for its risk", f"{st['ratio']:.2f}" if st["ratio"] is not None else "–", "")]
    if pes:
        p = [v for _, v in pes[-1300:]]
        risk.append(("P/E now, 5-year range", f"{p[-1]:.1f}  ({min(p):.1f} to {max(p):.1f})", ""))
    t1 = app.table("Over", "Return", right=(1,), title="Returns")
    for lab, k in spans:
        t1.add_row(lab, Text(pct(st[k]), sign(st[k])))
    t2 = app.table("Risk and range", "", right=(1,), title="Risk")
    for lab, v, style in risk:
        t2.add_row(lab, Text(v, style))
    from rich.columns import Columns
    parts.append(Columns([t1, t2], padding=(0, 3)))
    # every month, and the year
    months: dict[tuple[int, int], float] = {}
    for d, x in s:
        months[(d.year, d.month)] = x
    keys = sorted(months)
    years = sorted({y for y, _ in keys})[-10:]
    t3 = app.table("Year", *[date(2000, m, 1).strftime("%b") for m in range(1, 13)], "Year", right=tuple(range(1, 14)), title="Every month, %")
    prev_year_end = {}
    for y in sorted({y for y, _ in keys}):
        prev_year_end[y] = months.get((y, 12)) or max((months[k] for k in keys if k[0] == y), default=None)
    for y in years:
        cells = []
        for m in range(1, 13):
            k = (y, m)
            pk = (y, m - 1) if m > 1 else (y - 1, 12)
            if k in months and pk in months:
                v = 100 * (months[k] / months[pk] - 1)
                cells.append(Text(f"{v:+.1f}", sign(v)))
            else:
                cells.append(Text("", ""))
        base = prev_year_end.get(y - 1)
        last_v = max((months[k] for k in keys if k[0] == y and k == max(kk for kk in keys if kk[0] == y)), default=None)
        yv = 100 * (last_v / base - 1) if base and last_v else None
        t3.add_row(str(y), *cells, Text("" if yv is None else f"{yv:+.1f}", f"bold {sign(yv)}" if yv is not None else ""))
    parts += [Text(""), t3]
    parts.append(Text(f"A chart of it: candles {name if ex != 'yours' else 'my ' + name} · against Nifty 50: candles {name if ex != 'yours' else 'my ' + name} --vs nifty",
                      "#b8a888"))
    app.emit(parts)


def compare(names: list[str]) -> None:
    if len(names) < 2:
        raise app.Stop("Name two or more: indices compare nifty 50, nifty it, sensex")
    app.need_db()
    got = []
    with app.loading(), app.connect() as con:
        for w in names:
            n, ex, s, pes, _ = _find(con, w)
            got.append((n, ex, s, pes))
    cols = ["", *[n for n, *_ in got]]
    keys = [("Close", "close", False), ("Day %", "day", True), ("1W %", "1w", True), ("1M %", "1m", True), ("3M %", "3m", True), ("YTD %", "ytd", True),
            ("1Y %", "1y", True), ("3Y %/yr", "3y", True), ("5Y %/yr", "5y", True), ("10Y %/yr", "10y", True), ("Swing %", "vol", False),
            ("From high %", "from_high", True), ("Worst fall 1Y %", "fall_1y", True), ("Worst fall ever %", "fall_all", True),
            ("Return for its risk", "ratio", False), ("Trend", "trend", False)]
    sts = [stats(s) for _, _, s, _ in got]
    t = app.table(*cols, right=tuple(range(1, len(cols))), title="Side by side")
    for lab, k, signed in keys:
        cells = []
        for st in sts:
            v = st.get(k)
            if isinstance(v, str):
                cells.append(Text(v, TREND.get(v, "")))
            elif v is None:
                cells.append(Text("–"))
            else:
                cells.append(Text(f"{v:+,.2f}" if signed else f"{v:,.2f}", (app.GAIN if v > 0 else app.LOSS if v < 0 else "") if signed else ""))
        t.add_row(lab, *cells)
    # how closely they moved together over the last year, day by day
    daily = []
    for _, _, s, _ in got:
        yr = {d: x for d, x in s if d >= s[-1][0] - timedelta(days=365)}
        daily.append(yr)
    common = sorted(set.intersection(*(set(d) for d in daily)))
    c = app.table("Moved together, last year", *[n for n, *_ in got], right=tuple(range(1, len(got) + 1)), title="Correlation of daily moves")
    rets = [[x[common[i + 1]] / x[common[i]] - 1 for i in range(len(common) - 1)] for x in daily]
    for i, (n, *_) in enumerate(got):
        row = []
        for j in range(len(got)):
            r = _corr(rets[i], rets[j])
            row.append(Text("–" if r is None else f"{r:.2f}", "#b8a888" if i == j else ""))
        c.add_row(n, *row)
    app.emit([Text(""), t, Text(""), c,
              Text(f"1 moves exactly together, 0 not at all. On a chart: candles {_said(got[0])} --vs {_said(got[1])}", "#b8a888")])


def _said(x) -> str:
    """How to name it to the chart: yours with my in front."""
    return f"my {x[0]}" if x[1] == "yours" else x[0]


def _corr(a, b):
    if len(a) < 20:
        return None
    ma, mb = _mean(a), _mean(b)
    va, vb = sum((x - ma) ** 2 for x in a), sum((y - mb) ** 2 for y in b)
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb) if va and vb else None


def make() -> None:
    """Build your own index: a name, its shares, how they are weighed, the day it starts."""
    from . import portfolio as pf
    from . import shell

    app.need_db()
    name = shell.ask("Name of your index (for example My banks)", "").strip()
    if not name:
        return
    if find_mine(name):
        if shell.ask(f"You have an index called {name} already. Replace it? (y/N)", "", shell.yes_no, enter="Enter for no").lower() not in ("y", "yes"):
            return
    text = shell.ask("Its shares, with commas (HDFCBANK, ICICIBANK, SBIN), or a portfolio's name", "").strip()
    if not text:
        return
    tickers: list[str] = []
    given: dict[str, float] = {}
    with app.connect() as con:
        held = pf.shares_of()
        port = next((n for n in held if n.lower() == text.lower()), None)
        items = held[port] if port else [x for x in re.split(r"\s*,\s*", text) if x]
        for item in items:
            m = re.match(r"(.+?)\s+(\d+(?:\.\d+)?)%?$", item)  # "TCS 30" gives it 30%
            word, w = (m.group(1), float(m.group(2))) if m else (item, None)
            hit = pf.company(con, word)
            if not hit:
                app.out.print(Text(f"No company matches {word!r}: left out.", "#ff6b68"))
                continue
            if hit[0] not in tickers:
                tickers.append(hit[0])
                if w is not None:
                    given[hit[0]] = w
        if len(tickers) < 2:
            raise app.Stop("An index needs two shares or more.")
        if len(given) == len(tickers):
            how = "custom"
        else:
            n = shell.choose("Equal: each share the same", "By market value: bigger companies weigh more (as today)",
                             "My own: I type a % for each", title="How the shares are weighed")
            how = ["equal", "value", "custom"][n - 1]
            if how == "custom":
                for t in tickers:
                    given[t] = float(shell.ask(f"Weight of {t}, %", f"{100 / len(tickers):.0f}") or 0)
        members = weights_for(con, tickers, how, given)
        rb = ["monthly", "drift"][shell.choose("Back to these weights each month", "Left to drift with prices, as if bought once", title="Each month") - 1]
        start = shell.ask("It starts on (YYYY-MM-DD)", (date.today() - timedelta(days=5 * 365)).isoformat())
        try:
            starts = date.fromisoformat(start.strip())
        except ValueError:
            raise app.Stop("Write the day as YYYY-MM-DD, for example 2021-01-01.") from None
        d = {"name": name, "weighting": how, "rebalance": rb, "starts": starts, "members": members}
        s, said = levels(con, d)
    if not s:
        raise app.Stop("No prices for those shares from that day.")
    save_mine(d)
    app.out.print(Text(f"Saved {name}: {len(members)} shares, 1,000 on {s[0][0]:%d %b %Y}, {s[-1][1]:,.2f} on {s[-1][0]:%d %b %Y}. {said}".strip(), "bold #4fd18b"))
    one(name)


def delete(name: str) -> None:
    from . import shell

    d = find_mine(name)
    if not d:
        raise app.Stop(f"You have no index called {name!r}.")
    if shell.ask(f"Delete your index {d['name']}? It cannot be undone. (y/N)", "", shell.yes_no, enter="Enter for no").lower() not in ("y", "yes"):
        app.out.print(Text("Nothing deleted.", "#b8a888"))
        return
    drop_mine(d["name"])
    app.out.print(Text(f"{d['name']} deleted.", "#4fd18b"))
