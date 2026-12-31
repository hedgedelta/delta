"""News and deals on the screen: what was asked, what came back, and what to make of it."""
from __future__ import annotations

import json
import re
import sys
import threading
from datetime import date, datetime, time, timedelta
from time import monotonic, sleep

import duckdb
from rich.padding import Padding
from rich.table import Table
from rich.text import Text

from . import app, auth, files, headlines, lists, investor_names as spelled, press, system, watcher
from .db import TIME_NAMES, TIMES
from .text import num

NEWS = "SELECT published_at, ticker, source, title, link, " + TIMES + " FROM news WHERE published_at >= ? AND ticker = ? ORDER BY published_at DESC"
DEALS = """SELECT deal_date AS "Date", ticker AS "Ticker", deal_type AS "Type", side AS "Side", client_name AS "Client", quantity AS "Quantity", price AS "Price",
    quantity * price / 1e7 AS "₹ crore", exchange AS "Exchange",
    CASE WHEN min(deal_type) OVER same <> max(deal_type) OVER same THEN if(deal_type = 'bulk', 'block', 'bulk') END AS "Also reported as", """ + TIMES + """
    FROM deals WHERE deal_date >= ?{} WINDOW same AS (PARTITION BY ticker, exchange, deal_date, client_name, side, quantity) ORDER BY deal_date DESC, quantity * price DESC, deal_type"""


def para(text: str, style: str = "") -> Padding:
    """A line of words: broken between words if the window is narrow."""
    return Padding(Text(text, style), 0)


def asked(a, kind: str):
    """(ticker or None, name, message about the source). Says on its own why a security has none."""
    app.need_db()
    if not a.ticker:
        said = app.live_data([kind], "", app.since(a.days)).get(kind) if kind == "deals" and not app.ready() else None
        return None, "", said
    with app.connect() as con:
        t, name = app.resolve(con, a.ticker)
        why = app.not_for(con, t)
        fund = con.execute("SELECT security_type = 'Fund' FROM companies WHERE ticker = ?", [t]).fetchall()[0][0]
    ask = "company_deals" if kind == "deals" else kind  # of one company the exchanges give every year, of all only the last
    return t, name, None if why and not fund else app.live_data([ask], t, app.since(a.days)).get(ask)


def rows_of(a, sql: str, t: str | None, said: str | None) -> app.Found:
    own, have = (" AND ticker = ?", [t]) if t else lists.only()
    if have == [[]]:
        raise app.Stop("Your list is empty. Add a company first, for example: add TCS")
    return app.lookup(sql.format(own) + (f" LIMIT {int(a.limit)}" if a.limit else ""), [app.since(a.days), *have], said,
                      None if t else [app.since(min(a.days, 365)), *have])  # older live rows are only of companies that someone opened


def source(said: str | None) -> Text:
    return Text(said or app.loaded_at(), "#d8c39a" if said and ("Could not" in said or "did not answer" in said) else "green" if said else "dim")


# --------------------------------------------------------------------------- news
READING = "This list is for reading. What the news feeds brought can be saved as a table: news table {0} --csv news.csv. What the company itself told the exchanges: filings {0} --csv filings.csv"
WORDS = ("live", "table", "sources", "check", "status", "on", "off")  # `news live` and so on; anything else is a company
ROOT_WORDS = ("check", "on", "off")


def read(t: str, start: date, said: str | None) -> app.Found:
    """Headlines looked up for one company. They are only in the live copy, for showing them again, not in the database for research."""
    db = app.data() / "live" / "market.duckdb"
    return app.Found(*(app.query(db, NEWS, [start, t]) if db.exists() else ([], [])), said, db)


def news(a) -> None:
    what, rest = (a.ticker[0].lower() if a.ticker else ""), a.ticker[1:]
    if what in WORDS:
        if a.csv and what != "table":
            raise app.Stop(READING.format("TCS"))
        if what in ROOT_WORDS and auth.role != "root":
            raise app.Stop(auth.DENIED)
        {"live": news_live, "table": news_table, "sources": news_sources, "status": news_sources, "check": news_check, "on": news_switch, "off": news_switch}[what](a, rest)
        return
    a.ticker, a.days = " ".join(a.ticker), a.days or 30
    if not a.ticker:
        raise app.Stop("Say which company, for example: news TCS. Everything, as it comes in: news live")
    if a.csv:
        raise app.Stop(READING.format(a.ticker))
    t, name, said = asked(a, "news")
    new_stories()
    res = read(t, app.since(a.days), said)
    stories, *left = headlines.tidy(res.rows, {t: name}, a.all)
    stories = headlines.join(stories, press.of_company(app.data(), t, datetime.combine(app.since(a.days), time())), {t: name})
    app.emit(news_parts(a, t, res, stories[:a.limit], *left, said))


def new_stories(force: bool = False) -> tuple[int, list[str]]:
    """Ask the feeds that are due. Trouble there never stops the rest."""
    try:
        if not force and watcher.alive(app.data()):  # it has stored everything already
            return 0, []
        with app.loading():
            return press.poll(app.data(), force)
    except Exception as e:  # noqa: BLE001
        return 0, [f"the news feeds could not be read ({type(e).__name__})"]


def on_list() -> list[str] | None:
    """The tickers this user may see, None for all."""
    if (have := lists.mine()) == []:
        raise app.Stop("Your list is empty. Add a company first, for example: add TCS")
    return have


def one(rest: list[str]) -> str | None:
    if not rest:
        return None
    with app.connect() as con:
        return app.resolve(con, " ".join(rest))[0]


EVERY = 1  # second between two looks at what the watcher has stored


def live_line(v: dict) -> Table:
    at = v["at"] if v["at"] and v["has_time"] else None
    when = f"{at:%H:%M:%S}" if at and at.date() == press.ist().date() else f"{at:%d %b %H:%M}" if at else f"{v['at']:%d %b %Y}" if v["at"] else f"{v['came']:%H:%M:%S}"
    t = Table.grid(padding=(0, 2, 0, 0))
    t.add_column(width=12, no_wrap=True)
    t.add_column(width=14, no_wrap=True)
    t.add_column(width=12, no_wrap=True)
    t.add_column(ratio=1)
    more = len(v["tickers"]) - 1
    t.add_row(*(Text(x, f"bold {app.LIME}" if v["tickers"] else "") for x in (when, v["source"], (v["tickers"][0][:8 if more else 12] + (f" +{more}" if more else "")) if v["tickers"] else "-", v["title"])))
    return t


def stopped(seconds: float) -> bool:
    """Wait. True if q and Enter were typed meanwhile (or the input ended)."""
    if not sys.stdin.isatty():
        sleep(seconds)
        return False
    if system.WINDOWS:
        import msvcrt

        for _ in range(int(seconds * 10)):
            while msvcrt.kbhit():
                ch = msvcrt.getwch().lower()
                if ch in ("q", "b", "\x1b"):
                    return True
                if ch == "\x0e":  # Ctrl+N
                    from . import tabs

                    try:
                        tabs.new("", None, False)
                    except (app.Stop, OSError):
                        pass
            sleep(0.1)
        return False
    import os
    import select

    if not select.select([sys.stdin], [], [], seconds)[0]:
        return False
    typed = os.read(sys.stdin.fileno(), 1000).decode(errors="replace")
    return not typed or typed.strip().lower() in ("q", "b", "quit", "exit", "back")



def news_live(a, rest: list[str]) -> None:
    """The newest stories, then every new one the moment it is in the database."""
    app.need_db()
    root, t = app.data(), one(rest)
    have = [t] if t else on_list()
    if not press.path(root).exists():
        new_stories(force=True)
    end = threading.Event()

    def look():  # no watcher: this window asks the feeds itself
        while not end.wait(5):
            if not watcher.alive(root):
                try:
                    press.poll(root)
                except Exception:  # noqa: BLE001 - the next round tries again
                    pass

    say = lambda text, style="": app.out.print(para(text, style))  # noqa: E731
    say("\nLive news" + (f": {t}" if t else "" if have is None else ": the companies on your list"), f"bold {app.LIME}")
    say(f"Every {'minute' if press.pace() == 60 else '5 minutes'} from {len({x[0] for x in press.FEEDS})} sources. Times are IST. Lime: names a company. q and Enter, or Ctrl+C, goes back.", "dim")
    app.out.print()
    began = press.ist() - timedelta(minutes=2)
    old = press.stream(root, have, limit=a.limit or 20)
    seen = {v["id"] for v in [*old, *press.stream(root, have, began)]}
    for v in old:
        app.out.print(live_line(v))
    if not old:
        say("Nothing yet." if have is None else f"Nothing yet for {t or 'the companies on your list'}.")
    say("--- new ones appear below ---", "dim")
    threading.Thread(target=look, daemon=True).start()
    changed = read_ = 0.0
    try:
        while not stopped(EVERY):
            now = press.path(root).stat().st_mtime_ns
            if now == changed and monotonic() - read_ < 10:
                continue
            changed, read_ = now, monotonic()
            try:
                new = [v for v in press.stream(root, have, began) if v["id"] not in seen]
            except duckdb.Error:  # busy: in a second
                changed = 0.0
                continue
            for v in new:
                seen.add(v["id"])
                app.out.print(live_line(v))
    except KeyboardInterrupt:
        app.out.print()
    finally:
        end.set()


def news_table(a, rest: list[str]) -> None:
    """company_name, company_ticker, company_news ...: one row for each company a story names."""
    app.need_db()
    have, t = on_list(), one(rest)
    new_stories()
    tests = [f"company_ticker = '{t.replace(chr(39), chr(39) * 2)}'"] if t else []
    if a.days:
        tests.append(f"published_at >= DATE '{app.since(a.days)}'")
    tail = " FROM company_news" + (" WHERE " + " AND ".join(tests) if tests else "") + " ORDER BY published_at DESC NULLS LAST, company_ticker"
    if a.csv:
        app.run_query("SELECT *" + tail + (f" LIMIT {int(a.limit)}" if a.limit else ""), a.csv, None, a.force)
        return
    most = a.limit or 200
    with app.connect() as con:
        app.with_extras(con, "company_news")
        total, = con.execute("SELECT count(*)" + tail.split(" ORDER BY")[0]).fetchone()
        cur = con.execute("SELECT company_name, company_ticker, company_news, strftime(published_at, '%Y-%m-%d %H:%M:%S') AS published_ist, source" + tail + f" LIMIT {int(most)}")
        cols, rows = [d[0] for d in cur.description], cur.fetchall()
    if not rows:
        app.out.print(para(f"No rows{f' for {t}' if t else '' if have is None else ' for the companies on your list'}{' in these days' if a.days else ''}. A row comes when a story or a filing names a company of NSE or BSE."))
        return
    shown = f"{num(total)} row{'' if total == 1 else 's'}" if total <= most else f"The newest {num(most)} of {num(total)} rows; more with --limit {min(total, most * 5)}"
    app.show(cols, rows, f"Company news{f': {t}' if t else ''}", f"{shown}. Save all with links and summaries: s, or news table{f' {t}' if t else ''} --csv news.csv")


def news_sources(a, rest: list[str]) -> None:
    on, rows = watcher.alive(app.data()), press.summary(app.data())
    ist = lambda t: f"{t + timedelta(minutes=330):%d %b %H:%M:%S}" if t else "not yet"  # noqa: E731
    app.out.print(Text("\nNews sources", "bold"))
    app.out.print(Text.assemble("Watcher: ", ("running in the background, " + ("every minute now" if press.pace() == 60 else "every 5 minutes now, every minute on weekdays 08:30 to 20:30"), "green") if on
                                else ("off. " + ("Turn it on: news on" if auth.role == "root" else "News is fetched when you open a list."), "#d8c39a")))
    app.out.print()
    table = app.table("Source", "About", "Today", "Stored", "Name a company", "Last asked", "Delay", "State", right=(2, 3, 4, 6), wrap=(1, 7))
    for x in rows:
        table.add_row(x["source"], Text(x["about"]), num(x["today"]), num(x["total"]), num(x["named"]), ist(x["last_ok"]), f"{x['delay']:.0f} min" if x["measured"] and x["delay"] is not None else "–", Text(x["error"] or "works" if x["last_ok"] or x["error"] else "not asked yet", "red" if x["error"] else ""))
    app.out.print(table)
    app.out.print(para("Today: published today. Delay: from the paper's own time until it was here, for what came since the feeds were first asked.", "dim"))
    app.out.print(para("Not used: " + "; ".join(f"{s}, {why}" for s, why in press.LEFT_OUT) + ".", "dim"))


def news_check(a, rest: list[str]) -> None:
    new, wrong = new_stories(force=True)
    app.out.print(Text(f"{num(new)} new. See them: news live", "green"))
    for w in wrong:
        app.err.print(Text(w, "red"))


def news_switch(a, rest: list[str]) -> None:
    if system.WINDOWS:
        raise app.Stop("The watcher is for Macs. On Windows the automatic updates look every 5 minutes: schedule on")
    on = a.ticker[0].lower() == "on"
    if bad := watcher.switch(on, app.data()):
        raise app.Stop(bad)
    for _ in range(40):  # until it shows itself
        if not on or watcher.alive(app.data()):
            break
        sleep(0.25)
    news_sources(a, [])


def news_parts(a, t, res, stories, rounds, other, repeats, said):
    links = app.number_links([s.link for s in stories])
    yield Text("")
    yield para(f"News: {t}, {app.period(a.days)}", "bold")
    if stories:
        oldest, newest = min(s.when for s in stories), max(s.when for s in stories)
        yield para(f"{num(len(stories))} stor{'y' if len(stories) == 1 else 'ies'}, from {oldest:%d %b %Y} to {newest:%d %b %Y}.")
        left = [f"{num(n)} {what}" for n, what in ((rounds, "market round-ups"), (repeats, "repeats of the same story"), (other, "that do not name the company")) if n]
        if left:
            yield para(f"Left out: {', '.join(left)}. To see them: news {t} --all", "dim")
        if a.days != app.ALL and (oldest.date() - app.since(a.days)).days > 14:
            yield para(f"Nothing older was found, so this is not the full {a.days} days. The exchanges have everything official: filings {t}, deals {t}", "#d8c39a")
    yield Padding(source(said), 0)
    if not stories:
        if said and "Could not" in said:
            yield para("Nothing is saved from before either, so there may be news that I cannot show. Try again in a few minutes.")
        else:
            yield para("None found." if a.days == app.ALL else f"None in the {app.period(a.days)}. Ask for more days, or all, to look further back.")
        return
    yield Text("")
    for s, n in zip(stories, links):
        yield app.item(n, [s.at, s.source, *([f"+{len(s.also)} similar"] if s.also else [])], s.title, s.link if a.links else None)
    yield para(f"\nTimes are IST. open {links[0]} opens a story in your browser. As it comes in: news live {t}", "dim")


# --------------------------------------------------------------------------- deals
def gather(a) -> tuple:
    """(ticker or None, the deals, where they come from)"""
    t, _, said = asked(a, "deals")
    res = rows_of(a, DEALS, t, said)
    return t, res, res.why or said


EARLIER = 20  # how many of the older deals stand in place of an empty list


def widened(a) -> tuple:
    """gather, and if the company has no deal in those days, its earlier ones: (…, the days that were needed)"""
    import argparse

    got = (*gather(a), a.days)
    for days in (5 * 365, app.ALL):
        if got[1].rows or not got[0] or a.days >= days:
            continue
        got = (*gather(argparse.Namespace(**{**vars(a), "days": days, "limit": None})), days)
    if got[1].rows:  # each client under one name, however the exchanges write it
        book = spelled.book()
        got[1].rows = [(*r[:4], book.standard(r[4]), *r[5:]) for r in got[1].rows]
    return got


RARE = ("Who buys and sells is published only for block deals (large trades agreed in a window of their own) and for bulk deals (one client trading more than 0.5% of all shares of the company in a day). "
        "In a very large company that is rare. Other trades are published without names.")


def counted(rows: list[tuple]) -> tuple[list[tuple], set[int], bool]:
    """The deals without those listed twice, the places of the ones that are in both lists, and whether the two lists disagreed.

    A bulk deal is what one client bought or sold of one share on one day, so it holds the block deals of that day too, one or several."""
    groups: dict[tuple, dict[str, list[int]]] = {}
    for i, r in enumerate(rows):
        groups.setdefault((r[0], r[1], r[8], r[4], r[3]), {"block": [], "bulk": []})[r[2]].append(i)
    drop, both, differ = set(), set(), False
    for g in groups.values():
        if g["block"] and g["bulk"]:
            block, bulk = (sum(rows[i][5] or 0 for i in g[k]) for k in ("block", "bulk"))
            drop |= set(g["block"] if bulk > block else g["bulk"])
            both |= {*g["block"], *g["bulk"]}
            differ = differ or bulk != block
    return [r for i, r in enumerate(rows) if i not in drop], both, differ


TWICE = "Block and bulk figures differ for some days. The larger one is counted, because a bulk deal is the client's total for the day."


def clients(rows: list[tuple]) -> list[str]:
    """Everyone in these deals, the largest first."""
    worth: dict[str, float] = {}
    for r in counted(rows)[0]:
        worth[r[4]] = worth.get(r[4], 0) + (r[7] or 0)
    return sorted(worth, key=lambda n: (-worth[n], n))


def find_clients(rows: list[tuple], text: str) -> list[str]:
    """The client with exactly this name, else all whose name has every one of these words or parts of words."""
    have, k, parts = clients(rows), spelled.key(text), spelled.words(text)
    return [n for n in have if spelled.key(n) == k] or [n for n in have if all(w in spelled.key(n) or w in n.upper() for w in parts)]


def spread(once: list[tuple], t: str | None):
    """Smallest, largest, average and range of price, quantity and value, for buys and for sells."""
    for x in sorted({r[1] for r in once}):
        for side, word in (("BUY", "Bought"), ("SELL", "Sold")):
            some = [r for r in once if r[1] == x and r[3] == side and r[5] and r[6] is not None]
            for what, k in (("Price ₹", 6), ("Quantity", 5), ("₹ crore", 7)) if some else ():
                have = [r[k] for r in some]
                mean = sum(r[5] * r[6] for r in some) / sum(r[5] for r in some) if k == 6 else sum(have) / len(have)
                tell = (lambda v: num(v)) if k == 5 else (lambda v: num(v, 2))
                yield (*([] if t else [x]), word, len(some), what, *(tell(v) for v in (min(have), max(have), mean, max(have) - min(have))))


def client_parts(names: list[str], rows: list[tuple], t: str | None, said: str | None, days: int, fetched: str = ""):
    """What one client, or several with a similar name, bought and sold."""
    once, both, differ = counted(rows)
    yield Text("")
    yield para(f"{names[0] if len(names) == 1 else f'{len(names)} clients'}{f' in {t}' if t else ''}, {app.period(days)}", "bold")
    yield Padding(source(said), 0)
    yield Text("")
    body = []
    for name in names:
        for x in sorted({r[1] for r in once if r[4] == name}):
            for side, word in (("BUY", "Bought"), ("SELL", "Sold")):
                some = [r for r in once if r[4] == name and r[1] == x and r[3] == side]
                if not some and (len(names) > 1 or not t):
                    continue
                at = sorted({r[8] for r in some}, reverse=True)
                for on in [*([" + ".join(at)] if len(at) != 1 else []), *at]:
                    part = [r for r in some if r[8] == on] if on in at else some
                    n, worth = sum(r[5] or 0 for r in part), sum(r[7] or 0 for r in part)
                    body.append((*([name] if len(names) > 1 else []), *([] if t else [x]), word, n, worth * 1e7 / n if n else None, worth, on or "–"))
    cols = [*(["Client"] if len(names) > 1 else []), *([] if t else ["Ticker"]), "Deal", "Quantity", "Average price", "₹ crore", "On"]
    yield from app.grid(cols, body, narrow=14, paint={"Deal": deal_style})[1]
    yield Text("")
    table, heads = list(spread(once, t)), ["Min", "Max", "Average", "Range"]
    wide = [max(len(h), *(len(r[k - 4]) for r in table)) if table else 0 for k, h in enumerate(heads)]
    table, heads = [(*r[:-4], *(v.rjust(w) for v, w in zip(r[-4:], wide))) for r in table], [h.rjust(w) for h, w in zip(heads, wide)]
    yield from app.grid([*([] if t else ["Ticker"]), "Deal", "Deals", "Of each deal", *heads], table, narrow=14, paint={"Deal": deal_style})[1]
    yield para("The average price counts each share once, so large deals weigh more. Range is max minus min.", "dim")
    yield Text("")
    total = {s: [sum(r[k] or 0 for r in once if r[3] == s) for k in (5, 7)] for s in ("BUY", "SELL")}
    shares, worth = (total["BUY"][k] - total["SELL"][k] for k in (0, 1))
    if t and len(names) > 1:
        yield para(f"Together: bought {num(total['BUY'][0])} shares for ₹{num(total['BUY'][1], 2)} crore, sold {num(total['SELL'][0])} for ₹{num(total['SELL'][1], 2)} crore.")
    if t:
        yield para(f"Net: {'bought' if shares > 0 else 'sold'} {num(abs(shares))} shares more than {'sold' if shares > 0 else 'bought'}." if shares else "Net: bought as many shares as sold.")
    else:
        yield para(f"All companies together: bought ₹{num(total['BUY'][1], 2)} crore, sold ₹{num(total['SELL'][1], 2)} crore, net {'bought' if worth >= 0 else 'sold'} ₹{num(abs(worth), 2)} crore.")
    yield para("The deals in these totals", "bold")
    cols = ["Date", *([] if t else ["Ticker"]), "Deal", *(["Client"] if len(names) > 1 else []), "Quantity", "Price", "₹ crore", "On"]
    yield from app.grid(cols, [(r[0], *([] if t else [r[1]]), f"{r[2]} {r[3].lower()}{' *' if i in both else ''}".capitalize(), *([r[4]] if len(names) > 1 else []), *r[5:9]) for i, r in enumerate(rows)],
                        narrow=14, paint={"Deal": deal_style})[1]
    yield Text("")
    if both:
        yield para("*  In the list of block deals and in that of bulk deals. The totals count it once." + (" " + TWICE if differ else ""), "#d8c39a")
    yield para("Only block and bulk deals: smaller trades are not published with a name." + (" " + fetched if fetched else ""), "dim")


def deals(a) -> None:
    a.ticker = a.symbol or a.ticker
    p = files.target(a.csv, a.force) if a.csv else None
    if a.client:
        a.limit = None  # totals need every deal
    t, res, said, days = widened(a)
    earlier = days != a.days and bool(res.rows)
    if p and earlier:
        raise app.Stop(f"Nothing to save: {t} has no deals in the {app.period(a.days)}. The latest was on {res.rows[0][0]:%d %b %Y}; give more days, or all.")
    if earlier and a.client:
        a.days = days
    who, as_of = promoters(t) if t and res.rows else ([], "")
    group = {t: who} if t else looked_up()  # a list of many companies uses what is known already
    rows = [(*r, "promoter group" if is_promoter(r[4], group.get(r[1], [])) else None) for r in res.rows]
    if a.client:
        names = find_clients(rows, a.client)
        if not names:
            import difflib

            near = difflib.get_close_matches(a.client.upper(), {r[4] for r in rows}, 3, 0.5)
            raise app.Stop(f"No client named like '{a.client}' in these deals{f' of {t}' if t else ''}, {app.period(a.days)}." + (f" Closest: {'; '.join(near)}." if near else "") + " More days may find one.")
        mine = [i for i, r in enumerate(rows) if r[4] in names]
        rows, res.times = [rows[i] for i in mine], [res.times[i] for i in mine]
    if p:
        if not rows:
            raise app.Stop("Nothing to save: there are no rows in this period.")
        files.save_rows([*res.cols, "Client is", *TIME_NAMES], [(*r, *x) for r, x in zip(rows, res.times)], p)
        return
    if a.client:
        app.emit(client_parts(names, rows, t, said, a.days, res.fetched))
        return
    if earlier:
        app.emit(earlier_parts(rows, t, said, as_of, a.days, res.fetched))
        return
    app.emit(deal_parts(f"Block and bulk deals{f': {t}' if t else ''}, {app.period(a.days)}", rows, t, said, as_of, a.days, bool(a.limit), res.fetched))


def deal_style(text: str) -> str:
    """Buys in one colour, sells in the other."""
    low = text.lower()
    return app.BUY if "buy" in low or "bought" in low else app.SELL if "sell" in low or "sold" in low else ""


def earlier_parts(rows: list[tuple], t: str, said: str | None, as_of: str, days: int, fetched: str):
    """In place of an empty list: what was before, and why there is so little."""
    yield Text("")
    yield para(f"{t} had no block or bulk deal in the {app.period(days)}. The latest was on {rows[0][0]:%d %b %Y}.", "bold #d8c39a")
    yield para(RARE, "dim")
    n = min(len(rows), EARLIER)
    yield from deal_parts(f"Earlier block and bulk deals: {t}" + (f", the latest {n}" if n < len(rows) else ""), rows[:n], t, said, as_of, None, n < len(rows), fetched)
    yield para(f"Every one of them, back to the first: deals {t} --days all. Who owns the company: shareholding {t}.", "dim")


def deal_parts(title: str, rows: list[tuple], t: str | None, said: str | None, as_of: str = "", days: int | None = None, limited: bool = False, fetched: str = ""):
    yield Text("")
    yield para(title, "bold")
    yield Padding(source(said), 0)
    if not rows:
        yield para("None found." if days in (None, app.ALL) or t else f"None in the {app.period(days)}. Ask for more days, or all, to look further back.")
        if t:
            yield para(RARE, "dim")
    else:
        once, twice, differ = counted(rows)
        starred = {id(rows[i]) for i in twice}
        mark = lambda r: ("*" if id(r) in starred else "") + ("+" if r[10] else "")  # noqa: E731
        both = len({r[8] for r in rows}) > 1
        cols = ["Date", *([] if t else ["Ticker"]), "Deal", "Client", "Quantity", "Price", "₹ crore", *(["On"] if both else [])]
        body = [(r[0], *([] if t else [r[1]]), f"{r[2]} {r[3].lower()} {mark(r)}".strip().capitalize(), r[4], r[5], r[6], r[7], *([r[8]] if both else [])) for r in rows]
        if app.out.is_terminal and app.out.width < 100 and not t:
            yield two_lines(rows, mark)
        else:
            yield from app.grid(cols, body, narrow=14, paint={"Deal": deal_style})[1]
        yield Text("")
        if twice:
            yield para("*  The same trade is listed as a block deal and as a bulk deal. Count it once." + (" " + TWICE if differ else ""), "#d8c39a")
        if any(r[10] for r in rows):
            yield para(f"+  The client is in the promoter group, by {f'the shareholding pattern of {as_of}' if as_of else 'its latest shareholding pattern'}.")
        for d, x in sorted({(r[0], r[1]) for r in rows}, reverse=True):
            day = [r for r in rows if r[:2] == (d, x)]
            if all(any(r[10] for r in day if r[3] == s) for s in ("BUY", "SELL")) and all(r[10] for r in day):
                yield para(f"   {d:%d %b %Y}, {x}: promoters on both sides, so most likely a transfer inside the group, not a sale to the market.", "#d8c39a")
        total = {s: sum(r[7] or 0 for r in once if r[3] == s) for s in ("BUY", "SELL")}
        yield para(f"Each trade counted once: bought ₹{num(total['BUY'], 2)} crore, sold ₹{num(total['SELL'], 2)} crore. Rows are rounded, so adding them up can differ by 0.01.")
    yield para(exchanges(rows, said, limited), "dim")
    if fetched:
        yield para("NSE and BSE publish deals with a date only, without a time. " + fetched, "dim")


def two_lines(rows: list[tuple], mark) -> Table:
    """Deals of the whole market in a narrow window: two lines for each, so that nothing is cut off."""
    table = app.framed()
    for name, right in (("Date", 0), ("Ticker", 0), ("Deal", 0), ("Client", 0), ("Quantity", 1), ("Price", 1), ("₹ crore", 1)):
        table.add_column(name, justify="right" if right else "left", overflow="fold", ratio=1 if name == "Client" else None)
    for r in rows:
        table.add_row(f"{r[0]:%d %b}\n{r[0]:%Y}", Text(f"{r[1]}\n{r[8]}"), Text(f"{r[2].capitalize()}\n{r[3].lower()} {mark(r)}", deal_style(r[3])), Text(r[4]), app.cell(r[5]), app.cell(r[6]), app.cell(r[7]))
    return table


def exchanges(rows: list[tuple], said: str | None, limited: bool = False) -> str:
    """How many came from each exchange, and whether both were asked."""
    n = {x: sum(r[8] == x for r in rows) for x in ("NSE", "BSE")}
    down = [x for x in n if said and (f"{x} did not answer" in said or "Could not" in said and x not in said)]
    told = ", ".join(f"{x} {'not checked, it did not answer' if x in down and not n[x] else num(n[x])}" for x in n)
    return f"{num(len(rows))} {'shown' if limited else 'in total'} ({told})." + ("" if down else " Both exchanges were checked.")


# --------------------------------------------------------------------------- promoters
SHORT = {"pvt": "private", "ltd": "limited", "&": "and", "co": "company"}
PROMOTER = re.compile(r'<[\w-]+:NameOfTheShareholder\b[^>]*contextRef="D_(?:IndividualsOrHUF|OthersIndianShareholders|OtherForeignShareholders|CentralGovernment\w*)_[^"]*"[^>]*>([^<]+)<')


def plain(name: str) -> str:
    return " ".join(SHORT.get(w, w) for w in re.findall(r"[a-z0-9]+|&", name.lower()) if w not in ("the", "m", "s"))


def is_promoter(client: str, names: list[str]) -> bool:
    return sorted(plain(client).split()) in [sorted(n.split()) for n in names]


def looked_up() -> dict[str, list[str]]:
    book = app.data() / "live" / "_cache" / "promoters.json"
    return {t: x["names"] for t, x in json.loads(book.read_text()).items()} if book.exists() else {}


def promoters(t: str) -> tuple[list[str], str]:
    """(the names in the promoter group, as of which day), from the company's latest shareholding pattern on NSE. Kept for a month."""
    import html

    book = app.data() / "live" / "_cache" / "promoters.json"
    seen = json.loads(book.read_text()) if book.exists() else {}
    if (old := seen.get(t)) and datetime.now() - datetime.fromisoformat(old["at"]) < timedelta(days=30):
        return old["names"], old["of"]
    symbol = app.query(app.db_path(), "SELECT nse_symbol FROM companies WHERE ticker = ?", [t])[1][0][0]
    if not symbol:
        return [], ""
    from .clients import Clients

    book.parent.mkdir(parents=True, exist_ok=True)
    c = Clients(book.parent)
    try:
        with app.loading():
            last = (c.nse.shareholding(symbol) or [{}])[0]
            text = c.nse._transport.request(last["xbrl"]).content.decode("utf-8", "replace") if str(last.get("xbrl", "")).endswith(".xml") else ""
    except Exception:  # noqa: BLE001 - only a remark next to the deals
        return (old["names"], old["of"]) if old else ([], "")
    finally:
        c.close()
    names = sorted({plain(html.unescape(x)) for x in PROMOTER.findall(text)})
    day = str(last.get("date") or "").title().replace("-", " ")
    seen[t] = {"names": names, "of": day, "at": datetime.now().isoformat(timespec="seconds")}
    tmp = book.with_suffix(".tmp")
    tmp.write_text(json.dumps(seen))
    tmp.replace(book)
    return names, day
