"""One investor across all companies, from the block and bulk deals: `delta investor goldman`, number 25, and every trade on its own line: `delta trades goldman`, number 29. Day by day: `delta daily goldman`, number 30.

The exchanges name a client only in these deals, so this is what can be seen of a portfolio, not all of it."""
from __future__ import annotations

import re
from datetime import date, timedelta

from rich.text import Text

from . import app, files, lists, investor_names as spelled, waiting
from .feeds import DEALS, TIME_NAMES, TWICE, counted, deal_style, para, source

NAME = "upper(regexp_replace(trim(client_name), '\\s+', ' ', 'g'))"  # the same investor in capitals or not, with one space or two
MOST = 300  # names that are added up together


def places(days: int) -> tuple[list[tuple], str | None, date]:
    """Where the deals are: [(database, from, before)], what to say of it, and the first day covered."""
    app.need_db()
    main, live, first = app.db_path(), app.data() / "live" / "market.duckdb", app.since(days)
    lo, hi = app.query(main, "SELECT min(deal_date), max(deal_date) FROM deals", [])[1][0]
    whole, end = app.ready() or lo is not None and lo.year < 2016, date(9999, 1, 1)
    if app.ready():
        return [(main, first, end)], None, max(first, lo or first)
    # Until the updates run, the last days come from the exchanges directly.
    start = hi - timedelta(days=3) if whole else date.today() - timedelta(days=365)
    start = max(start, date.today() - timedelta(days=365))
    said = app.live_data(["deals"], "", start).get("deals")
    if not whole:
        start = max(start, first)
        return ([(live, start, end)] if live.exists() else []), said, start
    if not live.exists() or not said or "not answer" in said or "Could not" in said:
        return [(main, first, end)], said, max(first, lo)
    return [(main, first, start), (live, max(start, first), end)], said, max(first, lo)


def search(text: str, days: int, where: list[tuple] | None = None) -> list[tuple[str, int, int]]:
    """Investors whose name has every one of these words or parts of words: (name, deals, companies), the largest first."""
    own, have = lists.only()
    if have == [[]]:
        raise app.Stop("Your list is empty. Add a company first, for example: add TCS")
    book, found = spelled.book(), {}
    some = book.spellings(book.find(text))
    sql = f"SELECT {NAME} AS n, count(*), list(DISTINCT ticker), sum(quantity * price) FROM deals WHERE deal_date >= ? AND deal_date < ?{own} AND n IN (SELECT unnest(?::VARCHAR[])) GROUP BY 1"
    for path, a, b in where if where is not None else places(days)[0]:
        for n, deals, tickers, worth in app.query(path, sql, [a, b, *have, some])[1]:
            had = found.setdefault(book.standard(n), [0, set(), 0.0])
            had[0], had[1], had[2] = had[0] + deals, had[1] | set(tickers), had[2] + (worth or 0)
    return [(n, x[0], len(x[1])) for n, x in sorted(found.items(), key=lambda x: (-x[1][2], x[0])) if n]


def near(text: str, where: list[tuple]) -> list[str]:
    """Names that look like this one, for a spelling mistake."""
    own, have = lists.only()
    best: dict[str, float] = {}
    for path, a, b in where:
        best |= dict(app.query(path, f"SELECT {NAME} AS n, jaro_winkler_similarity(n, ?) AS s FROM deals WHERE deal_date >= ? AND deal_date < ?{own} GROUP BY 1 HAVING s > 0.8 ORDER BY s DESC LIMIT 3",
                               [" ".join(text.upper().split()), a, b, *have])[1])
    return list(dict.fromkeys(spelled.book().standard(n) for n in sorted(best, key=lambda n: -best[n])))[:3]


def unknown(text: str, where: list[tuple]) -> str:
    like = near(text, where)
    return f"No investor named like '{text}' in the block and bulk deals." + (f" Closest: {'; '.join(like)}." if like else "")


def rows_of(names: list[str], where: list[tuple]) -> app.Found:
    """Every deal of these investors, the newest first."""
    own, have = lists.only()
    rows, cols, book = [], [], spelled.book()
    for path, a, b in reversed(where):
        cols, got = app.query(path, DEALS.format(f" AND deal_date < ?{own} AND {NAME} IN (SELECT unnest(?::VARCHAR[]))"), [a, b, *have, book.spellings(names)])
        rows += got
    res = app.Found(cols, rows, None, None)
    res.rows = [(*r[:4], book.standard(r[4]), *r[5:]) for r in res.rows]
    return res


class Holding:
    """One company of the investor, in shares as they are today: splits and bonus shares since a deal are counted in."""

    def __init__(self, ticker: str, deals: list[tuple], factors: dict, close: float | None):
        self.ticker, self.first, self.last, self.deals = ticker, min(r[0] for r in deals), max(r[0] for r in deals), len(deals)
        self.bought, self.sold = (float(sum(r[7] or 0 for r in deals if r[3] == s)) for s in ("BUY", "SELL"))
        shares = {s: sum((r[5] or 0) / factor(factors, r) for r in deals if r[3] == s) for s in ("BUY", "SELL")}
        raw = {s: sum(r[5] or 0 for r in deals if r[3] == s) for s in ("BUY", "SELL")}  # as traded that day
        # The prices paid and got, per share as traded; and how many shares one became since through splits and bonus shares.
        self.paid, self.got = (value * 1e7 / raw[s] if raw[s] else None for s, value in (("BUY", self.bought), ("SELL", self.sold)))
        grew = [shares[s] / raw[s] for s in ("BUY", "SELL") if raw[s]]
        self.since = max(grew) if grew else 1.0
        self.shares = round(shares["BUY"] - shares["SELL"])
        if abs(self.shares) < 1e-6 * max(shares.values()):  # what rounding leaves
            self.shares = 0
        # What one share cost and brought on average, in shares as they are today.
        self.buy, self.sell = (value * 1e7 / shares[s] if shares[s] else None for s, value in (("BUY", self.bought), ("SELL", self.sold)))
        self.net = self.sold - self.bought
        self.worth = self.shares * close / 1e7 if close and self.shares > 0 else None
        both = min(shares.values())  # bought and sold again in these deals
        made = both * (self.sell - self.buy) / 1e7 if both else 0.0
        if self.shares > 0:
            made = made + self.worth - self.shares * self.buy / 1e7 if self.worth is not None else None
        elif not both:
            made = None  # only sold: what the shares cost is not known
        self.profit = made


def factor(factors: dict, r: tuple) -> float:
    """What the price of that day is multiplied with to compare it with today's: 0.5 after one bonus share for each share."""
    later = [x for x in factors.get((r[1], r[8]), ()) if x[0] > r[0]]
    return min(later)[1] or 1.0 if later else 1.0


def holdings(once: list[tuple]) -> list[Holding]:
    by: dict[str, list[tuple]] = {}
    for r in once:
        by.setdefault(r[1], []).append(r)
    ask, factors = [list(by)], {}
    for t, x, day, f in app.query(app.db_path(), "SELECT ticker, exchange, ex_date, split_bonus_factor FROM price_adjustments WHERE ticker IN (SELECT unnest(?::VARCHAR[]))", ask)[1]:
        factors.setdefault((t, x), []).append((day, f))
    close = dict(app.query(app.db_path(), "SELECT ticker, close FROM latest WHERE ticker IN (SELECT unnest(?::VARCHAR[])) AND date > (SELECT max(date) FROM latest) - 15", ask)[1])
    return [Holding(t, deals, factors, close.get(t)) for t, deals in by.items()]


def gain(text: str) -> str:
    """Profit green, loss red."""
    return "" if text in ("–", "0", "0.00", "-0.00") else app.LOSS if text.startswith("-") else app.GAIN


PAINT = {"Bought": lambda v: app.BUY, "Sold": lambda v: app.SELL, "Invested": lambda v: app.BUY, "Withdrawn": lambda v: app.SELL, "Net": gain, "Profit/loss": gain, "Deal": deal_style}


def table(cols: list[str], rows: list[tuple]):
    """In full if the screen is wide enough; else with short dates, and then without the first one, which is in the list of deals too."""
    from rich.cells import cell_len

    def fits() -> bool:
        wide = [max(cell_len(c), *(cell_len(app.cell(r[i], c)) for r in rows)) for i, c in enumerate(cols)]
        return not app.out.is_terminal or sum(wide) + 2 * (len(cols) - 1) + 4 <= app.out.width

    if not fits():
        rows = [tuple(f"{v:%d-%m-%y}" if isinstance(v, date) else v for v in r) for r in rows]
    if not fits() and "First deal" in cols:
        i = cols.index("First deal")
        cols, rows = cols[:i] + cols[i + 1:], [r[:i] + r[i + 1:] for r in rows]
    return app.grid(cols, rows, narrow=14, paint=PAINT)[1]


def parts(title: str, names: list[str], rows: list[tuple], said: str | None, first: date, fetched: str = ""):
    once, both, differ = counted(rows)
    have = holdings(once)
    num = app.num
    yield Text("")
    yield para(title, "bold")
    if len(names) > 1:
        yield para(f"{num(len(names))} names together: " + "; ".join(names[:6]) + (f"; and {num(len(names) - 6)} more" if len(names) > 6 else ""), "dim")
    yield para(f"Block and bulk deals since {first:%d %b %Y}.", "dim")
    yield source(said)
    yield Text("")
    bought, sold = sum(h.bought for h in have), sum(h.sold for h in have)
    held, gone = [h for h in have if h.shares > 0], [h for h in have if h.shares <= 0]
    worth, known = sum(h.worth or 0 for h in held), [h.profit for h in have if h.profit is not None]
    yield para("29 shows every trade on its own line, 30 groups them by day and company with the price of the stock that day.", "dim")
    yield Text.assemble(("Entire portfolio", f"bold {app.LIME}"), ("   amounts in ₹ crore; ", "dim"), ("green: profit", app.SELL), (", ", "dim"), ("red: loss", app.BUY))
    yield from table(["Invested", "Withdrawn", "Net", "Worth now", "Profit/loss", "Companies", "Deals", "First deal", "Last deal"],
                     [(bought, sold, sold - bought, worth if any(h.worth for h in held) else None, sum(known) if known else None, len(have), len(once), min(h.first for h in have), max(h.last for h in have))])
    if len(known) < len(have):
        yield para(f"Profit/loss leaves out {num(len(have) - len(known))} compan{'ies' if len(have) - len(known) > 1 else 'y'}: the buying price, or the price now, is not known.", "dim")
    cols = ["Ticker", "Bought", "Avg buy ₹", "Sold", "Avg sell ₹", "Net", "Split/bonus"]
    row = lambda h: (h.ticker, h.bought, h.paid, h.sold, h.got, h.net, f"1 → {h.since:.4g}" if abs(h.since - 1) > 1e-6 else "")  # noqa: E731
    if held:
        yield Text("")
        yield Text.assemble((f"Bought more than sold, so probably still held: {num(len(held))}", f"bold {app.LIME}"), ("   ₹ crore, average prices in ₹", "dim"))
        yield from table([*cols, "Held shares", "Worth now", "Profit/loss", "First deal", "Last deal"], [(*row(h), h.shares, h.worth, h.profit, h.first, h.last)
                                                                                                  for h in sorted(held, key=lambda h: (-(h.worth or 0), -h.bought, h.ticker))])
    if any(abs(h.since - 1) > 1e-6 for h in have):
        yield para("Avg buy and Avg sell are the prices of the deals, per share as traded then. Split/bonus: 1 → 5 means one share then is five today, "
                   "so Held shares, Worth now and Profit/loss count today's shares at today's price.", "dim")
    if gone:
        yield Text("")
        yield Text.assemble((f"Sold as much as bought, or more: {num(len(gone))}", f"bold {app.LIME}"), ("   ₹ crore, average prices in ₹", "dim"))
        yield from table([*cols, "Profit/loss", "Net shares", "First deal", "Last deal"], [(*row(h), h.profit, h.shares, h.first, h.last) for h in sorted(gone, key=lambda h: (-max(h.sold, h.bought), h.ticker))])
    yield Text("")
    yield para("Every deal by date, the newest first", f"bold {app.LIME}")
    yield from app.grid(["Date", "Ticker", "Deal", *(["Investor"] if len(names) > 1 else []), "Quantity", "Price", "₹ crore", "On"],
                        [(r[0], r[1], f"{r[2]} {r[3].lower()}{' *' if i in both else ''}".capitalize(), *([r[4]] if len(names) > 1 else []), *r[5:9]) for i, r in enumerate(rows)], narrow=14, paint=PAINT)[1]
    yield Text("")
    if both:
        yield para("*  In the list of block deals and in that of bulk deals. The totals count it once." + (" " + TWICE if differ else ""), "#d8c39a")
    yield para("This is only what the exchanges publish with a name: block deals, and bulk deals above 0.5% of a company's shares in a day. Smaller trades, shares from a public issue and shares held before the first deal "
               "are missing, so the real portfolio can differ. Net is sold minus bought. Profit/loss compares the average prices: "
               "of the shares both bought and sold here, and of those still held at the last close. So Net is red while shares are held, and it can be green only because shares from before these deals were sold. "
               "– means not known. Average prices and share counts include splits and bonus shares since each deal; the prices in the list are those of the day.", "dim")
    if fetched:
        yield para(fetched, "dim")


def trades(title: str, names: list[str], rows: list[tuple], said: str | None, first: date, fetched: str = ""):
    """Nothing added up: one line for each deal, the newest day first. In a day a company's buys and sells stand together."""
    both, num = counted(rows)[1], app.num
    order = sorted(range(len(rows)), key=lambda i: (-rows[i][0].toordinal(), rows[i][1], rows[i][3], -(rows[i][7] or 0)))
    buys = sum(r[3] == "BUY" for r in rows)
    yield Text("")
    yield para(title, "bold")
    if len(names) > 1:
        yield para(f"{num(len(names))} names together: " + "; ".join(names[:6]) + (f"; and {num(len(names) - 6)} more" if len(names) > 6 else ""), "dim")
    yield source(said)
    yield Text.assemble((f"Every trade since {first:%d %b %Y}, the newest first: {num(len(rows))}", f"bold {app.LIME}"), ("   ", ""), (f"{num(buys)} bought", app.BUY), (", ", "dim"), (f"{num(len(rows) - buys)} sold", app.SELL))
    yield para("NSE and BSE publish a deal with its date only, without a time.", "dim")
    yield Text("")
    yield from app.grid(["Date", "Ticker", "Deal", *(["Investor"] if len(names) > 1 else []), "Quantity", "Price", "₹ crore", "On"],
                        [(r[0], r[1], f"{r[3]} {r[2].lower()}{' *' if i in both else ''}".capitalize(), *([r[4]] if len(names) > 1 else []), *r[5:9]) for i in order for r in (rows[i],)], narrow=14, paint=PAINT)[1]
    yield Text("")
    if both:
        yield para("*  The exchange lists this trade as a block deal and as a bulk deal. Count it once.", "#d8c39a")
    yield para("A bulk deal is what the investor traded in a company in the whole day, with the average price, as the exchange publishes it. Quantity and price are those of the day, before later splits and bonus shares.", "dim")
    if fetched:
        yield para(fetched, "dim")


AVERAGE = "bold color(214)"  # orange


def prices_of(once: list[tuple]) -> dict[tuple, tuple]:
    """{(day, ticker, exchange): (low, high, value traded, shares traded)} of the stock itself."""
    if not once:
        return {}
    asked = sorted({(r[0], r[1]) for r in once})  # only these days of these companies, not every price in between
    got = app.query(app.db_path(), """SELECT date, ticker, exchange, min(low) FILTER (low > 0), max(high) FILTER (high > 0), sum(turnover), sum(volume) FROM daily_prices
        SEMI JOIN (SELECT unnest(?::DATE[]) AS date, unnest(?::VARCHAR[]) AS ticker) USING (date, ticker) WHERE date BETWEEN ? AND ? GROUP BY ALL""", [[d for d, _ in asked], [t for _, t in asked], asked[0][0], asked[-1][0]])[1]
    return {r[:3]: r[3:] for r in got}


class Day:
    """What the investor did in one company on one day, on both exchanges together. Shares and prices are those of the day."""

    def __init__(self, day: date, ticker: str, deals: list[tuple], prices: dict):
        self.day, self.ticker = day, ticker
        self.bought, self.sold = (float(sum(r[7] or 0 for r in deals if r[3] == s)) for s in ("BUY", "SELL"))
        n = {s: sum(r[5] or 0 for r in deals if r[3] == s) for s in ("BUY", "SELL")}
        self.buy, self.sell = (value * 1e7 / n[s] if n[s] else None for s, value in (("BUY", self.bought), ("SELL", self.sold)))
        self.net, self.shares, self.n_bought, self.n_sold = self.sold - self.bought, int(n["BUY"] - n["SELL"]), int(n["BUY"]), int(n["SELL"])
        self.profit = min(n.values()) * (self.sell - self.buy) / 1e7 if all(n.values()) else None  # only what was both bought and sold that day
        of = [prices[k] for x in sorted({r[8] for r in deals}) if (k := (day, ticker, x)) in prices]
        self.low, self.high = (f((p[i] for p in of if p[i]), default=None) for i, f in ((0, min), (1, max)))
        value, shares = (float(sum(p[i] or 0 for p in of if p[2] and p[3])) for i in (2, 3))
        self.average = value / shares if shares else None


def by_day(once: list[tuple]) -> list[tuple[date, list[Day]]]:
    """The newest day first; in a day the largest deals first."""
    groups, prices = {}, prices_of(once)
    for r in once:
        groups.setdefault(r[0], {}).setdefault(r[1], []).append(r)
    out = []
    for i, d in enumerate(sorted(groups, reverse=True), 1):
        if i % 50 == 1:
            waiting.part(i, len(groups), "day")
        out.append((d, sorted((Day(d, t, x, prices) for t, x in groups[d].items()), key=lambda y: (-max(y.bought, y.sold), y.ticker))))
    return out


# (heading, what it shows, its colour: a style or a function of the text). In a wide window everything of a company stands in one line,
# else what was bought in one line and what was sold in the next.
PRICES = [("Low ₹", "low", app.BUY), ("High ₹", "high", app.SELL), ("Average ₹", "average", AVERAGE)]
RESULT = [("Net ₹ cr", "net", gain), ("Profit/loss", "profit", gain), ("Net shares", "shares", "")]
ONE = [("Date", "day", ""), ("Ticker", "ticker", ""), ("Bought ₹ cr", "bought", app.BUY), ("Shares bought", "n_bought", app.BUY), ("Exp purchase price ₹", "buy", ""), ("Sold ₹ cr", "sold", app.SELL), ("Shares sold", "n_sold", app.SELL),
       ("Exp selling price ₹", "sell", ""), *RESULT, *PRICES]
TWO = [("Date", "day", ""), ("Ticker", "ticker", ""), ("", "Bought", app.BUY), ("Shares", "n_bought", app.BUY), ("Avg price ₹", "buy", ""), ("₹ crore", "bought", app.BUY), *RESULT, *PRICES]
BELOW = {"Bought": ("Sold", app.SELL), "n_bought": ("n_sold", app.SELL), "buy": ("sell", ""), "bought": ("sold", app.SELL)}
SHORT = {"Profit/loss": "P/L", "Average ₹": "Avg ₹", "Avg price ₹": "Price ₹", "Exp purchase price ₹": "Exp buy ₹", "Exp selling price ₹": "Exp sell ₹"}


def day_table(days: list[tuple[date, list[Day]]]):
    """A line or two for each day and company, the date in front, and under days with several companies their total."""
    from rich.cells import cell_len

    edge = app.out.is_terminal

    seen: dict = {}

    def shown(x, key: str, style) -> tuple[str, str]:
        """The cell, worked out once even when several layouts are tried."""
        k = (id(x), key, style if isinstance(style, str) else id(style))
        if k not in seen:
            seen[k] = _shown(x, key, style)
        return seen[k]

    def _shown(x, key: str, style) -> tuple[str, str]:
        if key in ("", "Bought", "Sold"):
            return key, style
        v = getattr(x, key, "") if isinstance(x, Day) else x.get(key, "")
        if key == "day":
            return f"{v:%d %b %Y}", ""
        s = "0.00" if isinstance(v, float) and abs(v) < 0.005 else f"{v:.2f}" if isinstance(v, float) and abs(v) < 0.01 else app.cell(v)
        return s, "" if s in ("", "–") else style(s) if callable(style) else style

    entries = []  # made once and kept: the cells above are remembered by each entry's id, which a thrown-away total would pass on
    for d, xs in days:
        entries.append(list(xs))
        if len(xs) > 1:
            known = [x.profit for x in xs if x.profit is not None]
            entries[-1].append({"day": d, "ticker": "Day total", "profit": sum(known) if known else None, **{k: sum(getattr(x, k) for x in xs) for k in ("bought", "sold", "net")}})

    def laid_out(cols: list[tuple], two: bool):
        """(headings, the lines of each company, widths)"""
        body = []
        for many in entries:
            for x in many:
                lines = [[shown(x, k, style) for _, k, style in cols]]
                if two:
                    lines.append([shown(x, *BELOW.get(k, ("", ""))) for _, k, _ in cols])
                body.append(lines)
        return [n for n, _, _ in cols], body, [max(cell_len(n), *(cell_len(r[i][0]) for lines in body for r in lines)) for i, (n, _, _) in enumerate(cols)]

    brief = lambda cols: [(SHORT.get(n, n), k, s) for n, k, s in cols]  # noqa: E731
    without = lambda cols, *keys: [x for x in cols if x[1] not in keys]  # noqa: E731
    choices = [(ONE, False), (brief(ONE), False), (TWO, True), (brief(TWO), True), (without(brief(TWO), "shares"), True), (without(brief(TWO), "shares", "low", "high"), True), (without(brief(TWO), "shares", "low", "high", "average"), True), (without(brief(TWO), "shares", "low", "high", "average", "profit"), True)]
    for cols, two in choices if edge else choices[:1]:
        names, body, wide = laid_out(cols, two)
        gap = app.spaced(app.out.width - 4 - sum(wide), len(wide)) if edge else 2  # the spaces between the columns grow with the window
        room = sum(wide) + gap * (len(wide) - 1)
        if room + 4 <= app.out.width:
            break
    left = 3 if two else 2  # columns of words; numbers stand at the right

    def line(r: list[tuple[str, str]], bold: bool = False) -> Text:
        t = Text("= " if edge else "", app.LIME, end="")
        for i, ((v, style), w) in enumerate(zip(r, wide)):
            pad = " " * (w - cell_len(v))
            t.append((" " * gap if i else "") + ("" if i < left else pad), "default")
            t.append(v, "bold" if bold else style or "default")
            t.append(pad if i < left else "", "default")
        return t.append(" =" if edge else "", app.LIME)

    rule = [Text("=" * (room + 4), app.LIME)] if edge else []
    yield from rule
    yield line([(n, "") for n in names], True)
    between = Text.assemble(("= ", app.LIME), ("-" * room, "dim"), (" =", app.LIME)) if edge and two else None  # where each entry takes two lines
    for i, lines in enumerate(body):
        if between and i:
            yield between
        yield Text("\n").join(line(r) for r in lines)
    yield from rule


def daily(title: str, names: list[str], rows: list[tuple], said: str | None, first: date, fetched: str = ""):
    """Grouped by day and company, with the price of the stock that day beside it."""
    num, (once, both, _) = app.num, counted(rows)
    days = by_day(once)
    yield Text("")
    yield para(title, "bold")
    if len(names) > 1:
        yield para(f"{num(len(names))} names together: " + "; ".join(names[:6]) + (f"; and {num(len(names) - 6)} more" if len(names) > 6 else ""), "dim")
    yield source(said)
    yield Text.assemble((f"Day by day since {first:%d %b %Y}, the newest first: {num(len(days))} day{'s' * (len(days) != 1)}", f"bold {app.LIME}"), ("   amounts in ₹ crore, prices in ₹", "dim"))
    yield Text.assemble(("Price of the stock that day: ", "dim"), ("low", app.BUY), (", ", "dim"), ("high", app.SELL), (", ", "dim"), ("average", AVERAGE))
    yield Text("")
    flat = [(n, k) for n, k, _ in ONE]  # sort and SQL see the table flat: one row a day and company, every column
    spec = {"cols": [n for n, _ in flat], "rows": [tuple(getattr(x, k, None) for _, k in flat) for _, xs in days for x in xs],
            "title": None, "narrow": 20, "paint": None, "ids": set()}
    yield from app._known(spec, day_table(days))
    yield Text("")
    yield para("Net is sold minus bought. Profit/loss is only for the shares both bought and sold on that day; Net shares is shares bought minus shares sold, so a minus means that more were sold. The average of the day is the value traded divided by the shares "
               "traded in the stock, on the exchange of the deal. – means not known. Prices are those of the day, before later splits and bonus shares." + (" A trade listed as a block deal and as a bulk deal counts once." if both else ""), "dim")
    if fetched:
        yield para(fetched, "dim")


def show(a) -> None:
    text = " ".join(a.name).strip()
    picked = list(dict.fromkeys(getattr(a, "exact", None) or []))
    if not text and not picked:
        raise app.Stop("Say which investor, for example: investor goldman sachs")
    p = files.target(a.csv, a.force) if a.csv else None
    where, said, first = places(a.days)
    if picked:  # chosen from a list, one by one
        names, text = picked, " + ".join(picked)
    else:
        names = [x[0] for x in search(text, a.days, where)]
        if not names:
            raise app.Stop(unknown(text, where))
        plain = spelled.book().standard(text)  # also with the words in another order
        if plain in names and not a.all:
            names = [plain]
    if len(names) > MOST:
        raise app.Stop(f"{app.num(len(names))} investors have '{text}' in their name. Type more of it.")
    with app.loading():
        res = rows_of(names, where)
    if p:
        files.save_rows([*res.cols, *TIME_NAMES], [(*r, *x) for r, x in zip(res.rows, res.times)], p)
        return
    from itertools import chain, islice

    with app.loading():  # the first screens are worked out before the first line shows, the rest while they are read
        made = {"trades": trades, "daily": daily}.get(getattr(a, "view", ""), parts)(names[0] if len(names) == 1 else f"{len(names)} investors together" if picked else f"Investors named like '{text}'", names, res.rows, said, first, re.sub(r"(:\d\d)\.\d+", r"\1", res.fetched))  # to the second; a saved list has the whole time
        body = list(islice(made, 200))
    app.emit(chain(body, made))
