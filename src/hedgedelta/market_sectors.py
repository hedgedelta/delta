"""Sectors (37): the whole market split the way NSE and BSE classify it, sector, industry and basic industry, with every
company of yours under its group and its numbers side by side. After the sectors, everything else that trades or is sold
in India: every mutual fund scheme (from AMFI), ETFs, bonds, government securities, gold bonds, REITs and InvITs.

The classification is the exchanges' own four levels (macro sector, sector, industry, basic industry), kept in `companies`;
prices, returns, size and results come from `latest`.
"""
from __future__ import annotations

import sys
from datetime import date, datetime

from rich.text import Text

from . import app

UNSORTED = "Not classified yet"
SAME = {"Media Entertainment & Publication": "Media, Entertainment & Publication", "Oil Gas & Consumable Fuels": "Oil, Gas & Consumable Fuels"}


def rows(con) -> list[dict]:
    """Every listed equity this user may open, with its groups and latest numbers."""
    from . import lists

    allowed = lists.mine()
    found = con.execute(f"""
        SELECT c.ticker, c.company_name, c.macro_sector, coalesce(c.sector, l.sector), c.industry, c.basic_industry,
               l.close, l.ret_1d, l.ret_1m, l.ret_1y, l.market_cap, l.pe, l.revenue_12m, l.net_profit_12m, l.promoter_pct, l.date
        FROM companies c LEFT JOIN latest l USING (ticker)
        WHERE c.instrument_type = 'Equity' AND coalesce(c.currently_listed, true)
          {"AND c.ticker IN (SELECT unnest(?))" if allowed is not None else ""}""", [allowed] if allowed is not None else []).fetchall()
    keys = ["ticker", "name", "macro", "sector", "industry", "basic", "close", "d1", "m1", "y1", "cap", "pe", "revenue", "profit", "promoter", "date"]
    out = []
    for r in found:
        x = dict(zip(keys, r))
        x["sector"] = SAME.get(x["sector"], x["sector"]) or UNSORTED
        x["industry"] = x["industry"] or "Other"
        x["basic"] = x["basic"] or "Other"
        if x["cap"] and x["close"] and x["cap"] / x["close"] >= 2e11:  # a wrong unit in a filing: more shares than any Indian company has
            x["cap"] = x["pe"] = None
        out.append(x)
    return out


def crore(v) -> float | None:
    return round(v / 1e7, 2) if v is not None else None


def pct(v) -> float | None:
    return round(v * 100, 2) if v is not None else None


def weighted(group: list[dict], key: str) -> float | None:
    """A return for the whole group, each company counting by its size."""
    have = [(x[key], x["cap"]) for x in group if x[key] is not None and x["cap"]]
    w = sum(c for _, c in have)
    return pct(sum(v * c for v, c in have) / w) if w else None


def median(values: list[float]) -> float | None:
    v = sorted(x for x in values if x is not None and x > 0)
    if not v:
        return None
    m = len(v) // 2
    return round(v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2, 1)


def summary(groups: dict[str, list[dict]], first: str, total: float, numbered: bool = False) -> tuple[list[str], list[tuple]]:
    cols = [*(["No"] if numbered else []), first, "Companies", "Market cap ₹ cr", "Share %", "1d %", "1m %", "1y %", "Median P/E", "Revenue 12m ₹ cr", "Profit 12m ₹ cr"]
    out = []
    for n, (name, g) in enumerate(groups.items(), 1):
        cap = sum(x["cap"] or 0 for x in g)
        out.append((*([n] if numbered else []), name, len(g), crore(cap), round(cap / total * 100, 2) if total else None,
                    weighted(g, "d1"), weighted(g, "m1"), weighted(g, "y1"), median([x["pe"] for x in g]),
                    crore(sum(x["revenue"] or 0 for x in g)), crore(sum(x["profit"] or 0 for x in g))))
    return cols, out


def by(items: list[dict], key: str) -> dict[str, list[dict]]:
    """Groups, the largest by market cap first; the ones without a group last."""
    groups: dict[str, list[dict]] = {}
    for x in items:
        groups.setdefault(x[key], []).append(x)
    return dict(sorted(groups.items(), key=lambda kv: (kv[0] in (UNSORTED, "Other"), -sum(x["cap"] or 0 for x in kv[1]))))


def overview(items: list[dict]) -> dict[str, list[dict]]:
    sectors = by(items, "sector")
    total = sum(x["cap"] or 0 for x in items)
    day = max((x["date"] for x in items if x["date"]), default=None)
    app.out.print(Text("Sectors", f"bold {app.LIME}"))
    app.out.print(Text(f"The market split the way NSE and BSE classify it: {len(items):,} companies in {len(sectors)} sectors"
                       + (f", prices of {day:%d %b %Y}" if day else "") + ". Returns are weighted by market cap.", "dim"))
    app.out.print()
    app.emit(app.grid(*summary(sectors, "Sector", total, numbered=True))[1])
    with app.connect() as con:
        rest = others(con)
    app.out.print()
    app.out.print(Text.assemble(("Not shares", f"bold {app.LIME}"), ("  funds, bonds and the rest", "dim")))
    app.emit(app.grid(["No", "Kind", "What is there"], [(len(sectors) + n, k, w) for n, (k, w) in enumerate(rest, 1)])[1])
    app.out.print()
    app.out.print(Text.assemble(("Every kind of investment", f"bold {app.LIME}"), ("  where each is in delta", "dim")))
    app.emit(app.grid(["Kind", "Where", "What"], KINDS_OF_INVESTMENT)[1])
    return sectors


# The usual list of what one can invest in, and where delta has each; what has no public source says so.
KINDS_OF_INVESTMENT = [
    ("Stocks", "sectors, or 2 Search", "every share on NSE and BSE, by sector; themes too: sectors solar"),
    ("Commodities", "sectors gold, sectors etf", "sovereign gold bonds, gold and silver ETFs; electronic gold receipts in the table gold_receipts; MCX futures are not in delta yet"),
    ("IPOs", "33 Upcoming IPO and FPO", "upcoming and recent issues, and what their offer documents say"),
    ("F&O", "11 Futures, 12 Options", "futures and options on NSE"),
    ("Bonds", "sectors bonds, gsec, sdl, tbill", "listed bonds and NCDs, government securities, state loans, treasury bills, with yields"),
    ("MLD", "sectors bonds", "market-linked debentures that are listed are among the bonds, their names with MLD; few are"),
    ("Mutual funds", "sectors funds", "every scheme from AMFI, by class and category, with returns"),
    ("REITs and InvITs", "sectors reit, sectors invit", "listed real estate and infrastructure trusts"),
    ("Insurance", "sectors insurance", "the listed insurers as shares; policies themselves have no public price list"),
    ("Loans", "not in delta", "a loan is borrowed, not bought; no public market"),
    ("Corporate FDs", "not in delta", "each company sets its own rate; there is no public list to download"),
    ("AIF", "not in delta", "funds for large investors; SEBI publishes only totals"),
    ("PMS", "not in delta", "SEBI publishes monthly figures per manager; not downloaded yet"),
]


def sector(name: str, group: list[dict], theme_of: bool = False) -> None:
    """One sector: its industries, then each industry's companies under their basic industry, side by side."""
    total = sum(x["cap"] or 0 for x in group)
    industries = by(group, "industry")
    macro = "" if theme_of else next((x["macro"] for x in group if x["macro"]), "")
    app.out.print()
    app.out.print(Text.assemble((name, f"bold {app.LIME}"), (f"  {macro + ' · ' if macro and macro != name else ''}{len(group):,} companies in {len(industries)} industries", "dim")))
    app.emit(app.grid(*summary(industries, "Industry", total))[1])
    cols = ["Basic industry", "Ticker", "Company", "Price ₹", "1d %", "1m %", "1y %", "Market cap ₹ cr", "P/E", "Revenue 12m ₹ cr", "Profit 12m ₹ cr", "Promoter %"]
    try:
        from . import portfolio
        held = portfolio.held()
    except Exception:
        held = {}
    mine = [x for x in group if x["ticker"] in held]
    if mine:
        app.out.print(Text.assemble(("  In your portfolios: ", "dim"), ", ".join(f"{x['ticker']} ({', '.join(held[x['ticker']])})" for x in mine)), soft_wrap=True)
        cols.append("In your portfolio")
    for industry, members in industries.items():
        table = []
        for basic, inside in by(members, "basic").items():
            for x in sorted(inside, key=lambda x: -(x["cap"] or 0)):
                table.append((basic, x["ticker"], x["name"], x["close"], pct(x["d1"]), pct(x["m1"]), pct(x["y1"]), crore(x["cap"]),
                              round(x["pe"], 1) if x["pe"] else None, crore(x["revenue"]), crore(x["profit"]), x["promoter"], *([", ".join(held.get(x["ticker"], []))] if mine else [])))
        app.out.print()
        app.out.print(Text.assemble((industry, "bold"), (f"  {len(members)} companies", "dim")))
        app.emit(app.grid(cols, table)[1])


# --------------------------------------------------------------------------- not shares: funds, bonds and the rest
FUNDS = "Mutual funds"
KINDS = [(FUNDS, None), ("ETFs", "ETF"), ("Bonds and NCDs", "Bond/NCD"), ("Government securities", "G-Sec"), ("State development loans", "State loan"),
         ("Treasury bills", "T-Bill"), ("Sovereign gold bonds", "SGB"), ("REITs", "REIT"), ("InvITs", "InvIT"), ("Mutual fund units on the exchange", "Mutual fund"),
         ("Rights entitlements", "Rights"), ("Partly paid shares", "Partly paid"), ("Preference shares", "Preference")]
DEBT = {"Bond/NCD", "G-Sec", "State loan", "T-Bill", "SGB"}


def schemes():
    """Every mutual fund scheme still running (a NAV in the last 30 days), or None before the first download."""
    from . import funds

    df = funds.load(app.data())
    if df is None or not len(df):
        return None
    return df[df["nav_date"] >= df["nav_date"].max() - __import__("pandas").Timedelta(days=30)]


def one_per_fund(df):
    """One line per fund: the Direct plan's growth option where there is one, else the regular plan's, else the first."""
    rank = (~df["plan"].fillna("").str.contains("direct", case=False)).astype(int) * 2 + (~df["option"].fillna(df["scheme"]).str.contains("growth", case=False)).astype(int)
    return df.assign(_r=rank).sort_values("_r").drop_duplicates(["house", "scheme"]).drop(columns="_r")


def listed(con, kind: str) -> list[tuple]:
    """Bonds and other listed kinds still alive (not past maturity), with their latest prices where there are any."""
    today = __import__("datetime").date.today()
    # Bonds and the like are not in `latest`: their last trade and the one a year before it, from the daily prices.
    rows = con.execute("""WITH k AS (SELECT ticker FROM companies WHERE instrument_type = ? AND coalesce(currently_listed, true)),
        p AS (SELECT d.ticker, d.date, d.close, d.close * coalesce(d.volume, 0) AS value FROM daily_prices d JOIN k USING (ticker) WHERE d.close > 0),
        last AS (SELECT ticker, max(date) AS date, arg_max(close, date) AS close FROM p GROUP BY 1),
        ago AS (SELECT p.ticker, arg_max(p.close, p.date) AS close FROM p JOIN last USING (ticker) WHERE p.date <= last.date - 365 GROUP BY 1),
        turn AS (SELECT ticker, sum(value) / 22 AS v FROM p WHERE date >= current_date - 31 GROUP BY 1)
        SELECT c.ticker, c.company_name, i.company_name, c.coupon_pct, c.maturity, coalesce(l.close, last.close), l.ret_1d, l.ret_1m,
               coalesce(l.ret_1y, last.close / ago.close - 1), coalesce(l.avg_turnover_1m, turn.v), coalesce(l.date, last.date)
        FROM companies c JOIN k USING (ticker) LEFT JOIN latest l USING (ticker) LEFT JOIN companies i ON i.ticker = c.issuer_ticker
        LEFT JOIN last USING (ticker) LEFT JOIN ago USING (ticker) LEFT JOIN turn USING (ticker) ORDER BY c.maturity NULLS LAST, c.ticker""", [kind]).fetchall()
    def alive(m):
        if not m:
            return True
        return str(m) >= (f"{today:%Y-%m-%d}" if len(str(m)) == 10 else f"{today:%Y-%m}" if len(str(m)) == 7 else f"{today:%Y}")
    return [r for r in rows if alive(r[4])]


def others(con) -> list[tuple]:
    """The second table of the first screen: each kind, how many, and what it holds."""
    out = []
    df = schemes()
    if df is not None:
        n = one_per_fund(df)
        out.append((FUNDS, f"{len(n):,} funds ({len(df):,} plans and options) from {df['house'].nunique()} fund houses, in {n['asset_class'].nunique()} classes "
                    f"and {n['category'].nunique()} categories; NAVs of {df['nav_date'].max():%d %b %Y}"))
    else:
        out.append((FUNDS, "not downloaded yet: it comes with the daily download after the market closes, or type: sectors funds"))
    for name, kind in KINDS[1:]:
        rows = listed(con, kind)
        if rows:
            priced = sum(1 for r in rows if r[5] is not None)
            out.append((name, f"{len(rows):,} listed" + (" and not yet matured" if kind in DEBT else "") + (f", {priced:,} with prices" if priced else "")))
    return out


def fund_pages(pick: str, ask: bool = True) -> None:
    """Mutual funds: the classes, then every category of the ones asked for, one line per fund, the best year first."""
    from . import funds

    df = schemes()
    if df is None:
        with app.loading():
            funds.record(app.data())
        df = schemes()
    one = one_per_fund(df)
    every = [c for c in funds.CLASSES if c in set(one["asset_class"])]
    if pick.strip().isdigit():  # a class by its number in the table
        n = int(pick.strip())
        if not 1 <= n <= len(every):
            raise app.Stop(f"Type a class number from 1 to {len(every)}, or a category such as small cap, liquid or ELSS.")
        pick = every[n - 1]
        one = one[one["asset_class"] == pick]  # that class alone, not the categories elsewhere with its word in them
    words = pick.lower().split()
    if words:  # 'equity', 'small cap', 'parag parikh'
        text = " ".join(words)
        hit = one[one["asset_class"].str.lower().str.contains(text, regex=False) | one["category"].str.lower().str.contains(text, regex=False)]
        one = hit if len(hit) else one[one["scheme"].str.lower().str.contains(text, regex=False) | one["house"].str.lower().str.contains(text, regex=False)]
        if not len(one):
            raise app.Stop(f"No fund class, category, fund or fund house '{pick}'. Try equity, debt, small cap, liquid, ELSS, gold or a fund house.")
    p = lambda v: None if v is None or v != v else round(float(v) * 100, 2)  # noqa: E731
    med = lambda s: p(s.median()) if s.notna().any() else None  # noqa: E731
    app.out.print()
    app.out.print(Text.assemble((FUNDS, f"bold {app.LIME}"), (f"  every scheme in India, as AMFI lists it; NAVs of {df['nav_date'].max():%d %b %Y}. One line per fund: "
                                                               "the Direct plan, growth option where there is one. Returns over 3 and 5 years are a year.", "dim")))
    classes = [c for c in funds.CLASSES if c in set(one["asset_class"])]
    cols = ["No", "Class", "Categories", "Funds", "Fund houses", "Median 1m %", "Median 1y %", "Median 3y % a year", "Median 5y % a year"]
    app.emit(app.grid(cols, [(every.index(c) + 1, c, g["category"].nunique(), len(g), g["house"].nunique(), med(g["ret_1m"]), med(g["ret_1y"]), med(g["ret_3y"]), med(g["ret_5y"]))
                             for c in classes for g in [one[one["asset_class"] == c]]])[1])
    if not words:
        app.out.print(Text("A class by its number or name, a category such as small cap, liquid or ELSS, a fund or a fund house: the funds themselves. "
                           "Also from the menu: sectors funds small cap.", "dim"))
        if ask and sys.stdin.isatty() and sys.stdout.isatty():
            from . import shell

            while True:  # choose one after another, then Enter to go back to the sectors
                try:
                    pick = shell.ask("Funds: a class number, a category, a fund or a fund house (Enter or b to go back)", "", enter="back")
                except shell.Back:
                    return
                if not pick:
                    return
                try:
                    fund_pages(pick, ask=False)
                except app.Stop as e:
                    app.err.print(Text(str(e), "red"))
                app.out.print()
        return
    cols = ["Fund", "Fund house", "Plan", "NAV ₹", "1m %", "1y %", "3y % a year", "5y % a year", "Type"]
    for c in classes:
        for cat, g in one[one["asset_class"] == c].groupby("category", sort=True):
            g = g.sort_values("ret_1y", ascending=False, na_position="last")
            app.out.print()
            app.out.print(Text.assemble((f"{c} · {cat}", "bold"), (f"  {len(g)} funds", "dim")))
            app.emit(app.grid(cols, [(r.scheme, r.house.replace(" Mutual Fund", ""), r.plan or "", r.nav, p(r.ret_1m), p(r.ret_1y), p(r.ret_3y), p(r.ret_5y), r.structure)
                                     for r in g.itertuples()])[1])


LIVE_MOST = 25  # live prices asked for at most this many, the most traded first: the exchanges answer one at a time


def matures(m) -> date | None:
    """The maturity as a day; a year alone is taken as its middle, a month as its 15th."""
    s = str(m or "")
    try:
        return date.fromisoformat(s) if len(s) == 10 else date(int(s[:4]), int(s[5:7]), 15) if len(s) == 7 else date(int(s), 7, 1) if len(s) == 4 else None
    except ValueError:
        return None


def ytm(price: float | None, coupon: float | None, when: date | None, today: date | None = None) -> float | None:
    """Yield to maturity, % a year, with coupons twice a year (none for a T-bill or STRIPS). The face is 100 or 1,000, whichever the price is near."""
    today = today or date.today()
    if not price or not when or when <= today:
        return None
    face = 100.0 if price < 300 else 1000.0 if price < 3000 else None
    if not face:
        return None
    years = (when - today).days / 365.25
    if not coupon:  # zero coupon
        return round(((face / price) ** (1 / years) - 1) * 100, 2) if years >= 1 else round((face / price - 1) / years * 100, 2)
    c, n = face * coupon / 100 / 2, max(1, round(years * 2))

    def worth(y: float) -> float:
        r = y / 2
        return sum(c / (1 + r) ** k for k in range(1, n + 1)) + face / (1 + r) ** n

    lo, hi = -0.5, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if worth(mid) > price else (lo, mid)
    y = (lo + hi) / 2
    return round(y * 100, 2) if -20 < y * 100 < 60 else None


def live_prices(tickers: list[str]) -> dict[str, tuple]:
    """(price, bid, ask, exchange, time) for each, from NSE and BSE now; the one updated last wins. A price from days ago is not live: left out."""
    from concurrent.futures import ThreadPoolExecutor

    from . import live_quote

    root = app.data()

    def one(t):
        try:
            q = live_quote.get_live_quote(t, root)
        except Exception:  # noqa: BLE001 - that one is left without
            return t, None
        today = date.today()
        fresh = [(x, q[x]) for x in ("NSE", "BSE") if q.get(x) and q[x].get("updated") and q[x]["updated"].date() == today]
        if not fresh:
            return t, None
        traded = [e for e in fresh if e[1].get("volume") and e[1].get("last")]  # a trade today; otherwise only bids and offers
        x, v = max(traded or fresh, key=lambda e: e[1].get("volume") or 0)
        bid = max((e[1]["bid"] for e in fresh if e[1].get("bid")), default=None)
        ask = min((e[1]["ask"] for e in fresh if e[1].get("ask")), default=None)
        return t, (v["last"] if traded else None, bid, ask, x, v.get("updated"))

    with ThreadPoolExecutor(6) as pool:
        return {t: v for t, v in pool.map(one, tickers) if v}


def kind_page(con, name: str, kind: str, live: bool = True) -> None:
    rows = listed(con, kind)
    app.out.print()
    app.out.print(Text.assemble((name, f"bold {app.LIME}"), (f"  {len(rows):,}" + (" not yet matured" if kind in DEBT else ""), "dim")))
    if kind in DEBT:
        today = date.today()
        traded = sorted((r for r in rows if r[10] and (today - r[10]).days <= 31), key=lambda r: -(r[9] or 0))
        now = {}
        if live and traded:
            with app.loading():
                now = live_prices([r[0] for r in traded[:LIVE_MOST]])
        out = []
        for t, n, i, c, m, cl, d, mo, y, tv, last in rows:
            lv = now.get(t)
            # The yield from a trade today, else from what buyers bid now, else from a close of the last week; an older price would mislead.
            price = (lv[0] or lv[1]) if lv and (lv[0] or lv[1]) else cl if last and (today - last).days <= 7 else None
            out.append((t, n, i or "", c, m, lv[0] if lv else None, lv[1] if lv else None, lv[2] if lv else None, f"{lv[3]} {lv[4]:%H:%M}" if lv and lv[4] else "",
                        cl, f"{last:%d %b %Y}" if last else "", pct(y), None if kind == "SGB" else ytm(price, c, matures(m), today), crore(tv)))
        out.sort(key=lambda r: (r[5] is None, r[6] is None, r[9] is None, -(r[13] or 0)))
        cols = ["Ticker", "Name", "Issuer", "Coupon %", "Matures", "Traded today ₹", "Bid ₹", "Offer ₹", "Quote at", "Last close ₹", "Last traded", "1y %",
                "Gold, no yield" if kind == "SGB" else "Yield to maturity %", "Traded a day ₹ cr"]
        app.emit(app.grid(cols, out)[1])
        app.out.print(Text(f"Live from NSE and BSE for the {min(LIVE_MOST, len(traded))} most traded in the last month: the last trade today, and the best bid and offer "
                           "standing now; the rest show their last close. Yield to maturity from today's trade, else the bid, else a close of the last week; "
                           "a maturity given only as a year is taken as 1 July. Live prices take about a minute.", "dim"))
    else:
        cols = ["Ticker", "Name", "Price ₹", "1d %", "1m %", "1y %", "Turnover a day ₹ cr"]
        rows = sorted(rows, key=lambda r: -(r[9] or 0))
        app.emit(app.grid(cols, [(t, n, cl, pct(d), pct(mo), pct(y), crore(tv)) for t, n, i, c, m, cl, d, mo, y, tv, _ in rows])[1])


# Themes the exchanges do not class as a sector: companies found by words in their names, plus large ones whose names do not say it.
THEMES = {
    "solar": ("Solar and renewable power", ("solar", "photovolt", "renewab", "green energ", "wind energ", "inox wind", "indowind"),
              {"WAAREEENER", "PREMIERENE", "SUZLON", "WEBELSOLAR", "WAAREEINDO"}, {"Explosives", "Pharmaceuticals"}),
}
THEMES["insurance"] = ("Insurers", ("insurance", "assurance"), set(), set())
THEMES["insurers"] = THEMES["insurance"]
for _w in ("renewable", "renewables", "green", "wind", "solar power", "clean energy"):
    THEMES[_w] = THEMES["solar"]


def theme(items: list[dict], pick: str) -> tuple[str, list[dict]] | None:
    """A theme by name: its title and companies, or None."""
    t = THEMES.get(pick.strip().lower())
    if not t:
        return None
    title, words, also, not_in = t
    return title, [x for x in items if (x["ticker"] in also or any(w in x["name"].lower() for w in words)) and x["basic"] not in not_in]


def find(sectors: dict[str, list[dict]], pick: str) -> list[str]:
    names = list(sectors)
    p = pick.strip()
    if p.lower() == "all":
        return names
    several = app.numbers(p, len(names))
    if several:
        return [names[n - 1] for n in several]
    hits = [n for n in names if p.lower() in n.lower()]
    if not hits:  # an industry or basic industry: its sector
        hits = list(dict.fromkeys(x["sector"] for g in sectors.values() for x in g if p.lower() in f"{x['industry']} {x['basic']}".lower()))
    if not hits:
        raise app.Stop(f"No sector '{pick}'. Type sectors for the list, then a number or a name such as cement or IT; or a theme: sectors solar.")
    return hits


def show(a) -> None:
    app.need_db()
    with app.connect() as con:
        items = rows(con)
    if not items:
        raise app.Stop("None of your companies is a listed equity yet. Add some with 15, then come back.")
    pick = " ".join(a.which or []).strip()
    pick = "" if pick.lower() in ("list", "overview") else pick
    sectors = by(items, "sector")
    if pick:
        open_(sectors, pick)
        return
    overview(items)
    app.out.print()
    app.out.print(Text("sectors 5 or sectors cement: that sector's companies, industry by industry. sectors 1,3 for several; sectors all for every sector. "
                       "sectors funds, sectors bonds, sectors etf, or their number: the rest.", "dim"))
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return
    from . import shell

    while True:  # in its own tab: choose one after another
        try:
            pick = shell.ask("Sector: a number or a name (Enter or b to leave)", "", enter="leave")
        except shell.Back:
            return
        if not pick:
            return
        try:
            open_(sectors, pick)
        except app.Stop as e:
            app.err.print(Text(str(e), "red"))
        app.out.print()


# Kinds of investment that have no list here, or only a part: what there is, said plainly.
ABOUT = {"loans": "Loans", "loan": "Loans", "corporate fds": "Corporate FDs", "corporate fd": "Corporate FDs", "fd": "Corporate FDs", "fds": "Corporate FDs",
         "aif": "AIF", "aifs": "AIF", "pms": "PMS", "mld": "MLD", "mlds": "MLD", "commodities": "Commodities", "commodity": "Commodities"}


def about(kind: str) -> None:
    row = next(r for r in KINDS_OF_INVESTMENT if r[0] == kind)
    app.out.print()
    app.out.print(Text.assemble((kind, f"bold {app.LIME}"), (f"  {row[2]}", "dim")))
    if kind == "MLD":
        with app.connect() as con:
            found = con.execute("""SELECT ticker, company_name, coupon_pct, maturity FROM companies WHERE instrument_type = 'Bond/NCD'
                                   AND (company_name ILIKE '%MLD%' OR company_name ILIKE '%market link%') AND coalesce(maturity, '9999') >= ? ORDER BY maturity""",
                                [str(date.today())]).fetchall()
        if found:
            app.emit(app.grid(["Ticker", "Name", "Coupon %", "Matures"], found)[1])
        else:
            app.out.print(Text("No listed market-linked debenture that has not matured.", "dim"))
    elif kind == "Commodities":
        with app.connect() as con:
            kind_page(con, "Sovereign gold bonds", dict(KINDS)["Sovereign gold bonds"], live=False)
        app.out.print(Text("Gold and silver ETFs: sectors etf. Electronic gold receipts: the table gold_receipts (13 Tables).", "dim"))
    else:
        app.out.print(Text("Not in delta: there is no public list of these with prices to download.", "dim"))


def open_(sectors: dict[str, list[dict]], pick: str) -> None:
    """A sector, several, or one of the kinds that are not shares, by number or name."""
    if pick.strip().lower() in ABOUT:
        about(ABOUT[pick.strip().lower()])
        return
    first, _, rest = pick.strip().partition(" ")
    kinds = [k for k, _ in KINDS]
    names = {k.lower(): k for k in kinds}
    alias = {"fund": FUNDS, "funds": FUNDS, "mf": FUNDS, "mutual": FUNDS, "etf": "ETFs", "etfs": "ETFs", "bond": "Bonds and NCDs", "bonds": "Bonds and NCDs",
             "ncd": "Bonds and NCDs", "gsec": "Government securities", "g-sec": "Government securities", "gilt": "Government securities", "sdl": "State development loans",
             "tbill": "Treasury bills", "t-bill": "Treasury bills", "sgb": "Sovereign gold bonds", "gold": "Sovereign gold bonds", "reit": "REITs", "reits": "REITs",
             "invit": "InvITs", "invits": "InvITs"}
    with app.connect() as con:
        shown = [k for k, _ in others(con)]
    chosen = None
    if first.isdigit() and int(first) > len(sectors) and not rest:
        n = int(first) - len(sectors)
        if n > len(shown):
            raise app.Stop(f"Type a number from 1 to {len(sectors) + len(shown)}.")
        chosen = shown[n - 1]
    elif first.lower() in alias:
        chosen = alias[first.lower()]
    elif pick.lower() in names:
        chosen, rest = names[pick.lower()], ""
    if chosen == FUNDS:
        if first.lower() == "mutual" and rest.lower().startswith("fund"):
            rest = rest.partition(" ")[2]
        fund_pages(rest)
        return
    if chosen:
        with app.connect() as con:
            kind_page(con, chosen, dict(KINDS)[chosen])
        return
    th = theme([x for g in sectors.values() for x in g], pick)
    if th:
        sector(th[0], th[1], theme_of=True)
        app.out.print(Text("A theme, not an exchange sector: companies whose names say " + ", ".join(THEMES[pick.strip().lower()][1])
                           + (", and a few large ones whose names do not" if THEMES[pick.strip().lower()][2] else "") + ". Check what a company does before you rely on it.", "dim"))
        return
    for name in find(sectors, pick):
        sector(name, sectors[name])
