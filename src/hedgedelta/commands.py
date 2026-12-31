"""Every command of delta, as one table: what to type, what it does, its options, examples and notes, and who may use it.

It is built from delta itself (the commands and their options, the menu numbers, the info screen), so it is never out of date.
`commands` shows it; in SQL it is the table `commands`, for example  select * from commands where command like '%deal%'."""

from __future__ import annotations

import argparse
import re

COLUMNS = ["topic", "kind", "section", "command", "menu number", "what it does", "options", "examples", "notes", "who"]

# what the commands themselves cannot say: each way to search, each step of downloads and updates, SQL, help. (topic, command, what it does,
# examples, notes, who)
GUIDE = [
    # search
    ("search", "INFY", "open a company by its NSE ticker", "INFY | TCS | M&M", "the same in every menu; 2 asks for it step by step", "everyone"),
    ("search", "500209", "open a company by its BSE code", "500209 | 532540", "", "everyone"),
    ("search", "INE009A01021", "open a company by its ISIN", "INE009A01021", "the ISIN is the same on NSE and BSE", "everyone"),
    ("search", "SILLVERTON.NS", "a ticker as Yahoo, Google or TradingView write it: .NS, .BO, NSE:, BSE: are understood", "TCS.NS | INFY.BO | NSE:RELIANCE | BSE:500325", "", "everyone"),
    ("search", "tata motors", "open a company by its name or part of it; with several, a numbered list to pick from", "tata motors | state bank | hdfc", "a misspelt name gets look-alike names", "everyone"),
    ("search", "search tata", "list every company, bond, fund ... that has these words", "search tata | search gold --type sgb | search --type etf",
     "types: equity, etf, mf, reit, invit, sgb, gsec, sdl, tbill, bond, warrant, rights and more", "everyone"),
    ("search", "a company not found", "what delta says when a company is missing", "",
     "listed after the database was loaded: its NSE listing date and ISIN; downloaded but not loaded: type refresh; neither: look-alike names", "everyone"),
    ("search", "investor goldman", "find an investor in the block and bulk deals by part of the name", "investor goldman | trades graviton | daily svf", "all spellings of a name together", "everyone"),
    ("search", "c goldman", "after a list of deals: one client of it", "c | c goldman", "", "everyone"),
    ("search", "weather umswali, shillong", "a place for Weather: town, village, state, country, ISO code, PIN code or coordinates",
     "weather pune | weather shillong, IN-ML | weather IN | weather 25.57, 91.88 | weather 793001", "a village not on any map falls back to the next place in the search", "everyone"),
    # downloading
    ("download", "download start", "start the full download of every year: company list, prices, splits and dividends, deals, financials, filings", "download start",
     "steps in order: " + "; ".join(["Company list", "Daily prices", "Splits, bonuses, dividends", "Block and bulk deals", "Financial statements", "Filings"]) + ". It goes on after a restart", "root"),
    ("download", "download stop", "stop the full download; it asks first", "download stop | download stop --yes", "download resume carries on where it stopped", "root"),
    ("download", "download resume", "carry on with a stopped full download", "download resume", "", "root"),
    ("download", "download log", "follow the full download line by line", "download log", "", "root"),
    ("download", "download bse", "only what BSE has, also next to the full download", "download bse | download bse-stop", "", "root"),
    ("download", "downloads", "what is being downloaded now, with bars and percentages; number 24", "downloads | downloads --once", "", "root"),
    ("download", "status", "what is running, how far the download is, the schedule and the database; number 1 for root", "status", "", "root"),
    ("download", "dashboard", "status that keeps itself up to date, with the latest filings", "dashboard | dashboard --every 10", "", "root"),
    ("download", "refresh", "load what was downloaded into the database; number 20. Needed before new companies and rows show",
     "refresh | refresh --rebuild", "works while the download runs; --rebuild builds the database again from scratch", "root"),
    ("download", "listings", "companies new on NSE or BSE: delta finds them and fetches everything of each at once", "listings | listings --now",
     "it looks every 30 minutes while delta is open, and as the job com.imc.listings after schedule on; prices come with the evening update", "root"),
    ("download", "collect", "the collector's own commands, for one dataset and dates", "collect prices --from 2024-01-01", "", "root"),
    # updates
    ("update", "update", "fetch what is new since the last update: company list, sectors, prices, actions, deals, filings, financials; number 19",
     "update | update --days 3 | update --quick", "only after the full download has finished; until then it refuses, so two never run at once", "root"),
    ("update", "update --only universe", "fetch a fresh company list from NSE and BSE, then type refresh", "update --only universe", "new listings come with it", "root"),
    ("update", "update --only deals,filings", "only some of what an update fetches", "update --only prices | update --only deals,filings | update --only financials",
     "names: universe, sectors, prices, actions, deals, filings, financials", "root"),
    ("update", "update --quick", "only the new announcements", "update --quick", "", "root"),
    ("update", "schedule on", "update by itself every working day", "schedule | schedule on | schedule off", "schedule alone shows when it runs next", "root"),
    ("update", "cache clear", "throw away what is kept to make delta quick", "cache | cache clear", "", "root"),
    ("update", "newsfeed", "the news as it comes, from many sources; number 21", "newsfeed", "", "everyone"),
    ("update", "live TCS", "live price while the market trades; number 22", "live TCS", "", "everyone"),
    # SQL
    ("sql", "sql", "SQL mode: every line after it is SQL, on the tables of this page and the database, until exit or q", "sql",
     "it lists the tables first; works in every tab and at a list's page prompt", "everyone"),
    ("sql", "select * from here", "one query on the last list, at the page prompt or delta>>", "select * from here where Ticker = 'TCS' | select Investor, sum(\"₹ crore\") from here group by 1",
     "here is the last list the screen showed; every list has a name over it, t1, t2 ...", "everyone"),
    ("sql", "select * from t1", "a list shown earlier, by the name over it", "select * from t2 where \"Net ₹ cr\" > 100", "", "everyone"),
    ("sql", "join with the database", "the tables of the page and of the database in one query",
     "select h.Ticker, c.company_name, c.isin from here h join companies c on c.ticker = h.Ticker", "", "root, and tier 599"),
    ("sql", "select * from commands", "this table: every command of delta", "select command, examples from commands where topic = 'download'", "", "everyone"),
    ("sql", ".tables", "in SQL mode: the tables you can ask", ".tables", "", "everyone"),
    ("sql", ".schema here", "in SQL mode: the columns of a table", ".schema here | .schema deals", "", "everyone"),
    ("sql", "a query over several lines", "in SQL mode a query runs once it is whole, at a ; or an empty line", "select Ticker\nfrom here\nwhere \"₹ crore\" > 10;", "", "everyone"),
    ("sql", "misspelt column", "a column name typed wrong is taken as the nearest, and \"text\" in double quotes that is no column as text; the answer says so",
     "select * from here where Tickr = \"TCS\"", "a column that is a SQL word, like On, needs double quotes: \"On\"", "everyone"),
    ("sql", "sql \"SELECT ...\"", "one query on the database from the prompt or the Terminal; --csv saves it", "sql \"SELECT * FROM deals WHERE ticker = 'TCS'\" --csv tcs.csv", "read-only", "root, and tier 599"),
    ("sql", "db", "the database's SQL prompt: queries end with ;", "db | db --check", ".tables, .schema TABLE, .quit inside it; read-only", "root, and tier 599"),
    ("sql", "sort dec -column", "sort the last list by a column", "sort dec -worth now | sort asc -last deal | sort asc -2", "numbers high to low, dates newest first, names A to Z; empty cells last", "everyone"),
    ("sql", "export deals", "show a table, or save it to a file", "export deals deals.csv | export daily_prices --ticker TCS --from 2024-01-01", "", "everyone"),
    # help
    ("help", "info", "all commands on one screen; i does the same", "info | i", "", "everyone"),
    ("help", "info news", "the details of one command: what it does, its options, examples, notes", "info news | info deals | info 5", "a menu number works too", "everyone"),
    ("help", "help prices", "the same as info, also with a misspelt name", "help | help prces | h prices", "", "everyone"),
    ("help", "commands", "every command as one table, to sort, search and ask in SQL", "commands | commands deal | commands download", "", "everyone"),
    ("help", "0", "the menu again", "0", "", "everyone"),
    ("help", "/", "the main menu on a clean screen", "/", "", "everyone"),
    ("help", "clear", "clear the screen and stay where you are", "clear", "", "everyone"),
    ("help", "b", "back one step", "b", "", "everyone"),
    ("help", "t", "a new tab at this place; t 5 or t INFY opens that in it", "t | t 5 | t INFY | Ctrl+N", "", "everyone"),
    ("help", "whoami", "who is logged in, and the tier", "whoami | mytier", "", "everyone"),
    ("help", "q", "quit; it asks first", "q", "logout ends the login in every tab", "everyone"),
]

TOPIC = {"search": "search", "upcoming": "search", "sectors": "search", "company": "search", "investor": "search", "trades": "search", "daily": "search", "mylist": "search", "add": "search", "remove": "search",
         "download": "download", "downloads": "download", "status": "download", "dashboard": "download", "refresh": "download", "collect": "download",
         "update": "update", "schedule": "update", "listings": "download", "institutions": "search", "investments": "search", "portfolio": "search", "blockages": "search", "optdesk": "search", "cache": "update", "sql": "sql", "db": "sql", "export": "sql", "tables": "sql", "files": "sql",
         "info": "help", "help": "help", "commands": "help", "whoami": "help", "passwd": "help", "email": "help", "logout": "help"}


def _who(cmd: str) -> str:
    from . import auth

    if cmd in auth.FOR_FULL:
        return "root, and tier 599"
    if cmd in auth.ROOT_ONLY:
        return "root"
    return "everyone"


def _options(sub: argparse.ArgumentParser) -> str:
    said = []
    for x in sub._actions:
        if isinstance(x, argparse._HelpAction) or x.dest in ("fn", "help"):
            continue
        name = ", ".join(x.option_strings) or (x.metavar if isinstance(x.metavar, str) else x.dest)
        if x.choices and not x.option_strings:
            name = f"{name} ({'|'.join(map(str, x.choices))})"
        elif x.option_strings and x.nargs != 0:
            name += f" {x.metavar if isinstance(x.metavar, str) else x.dest.upper()}"
        said.append(name + (f": {x.help}" if x.help and x.help != argparse.SUPPRESS else ""))
    return "; ".join(said)


def rows() -> list[tuple]:
    from . import app, info, shell

    out: list[tuple] = []
    numbers = {}
    for n, whose in shell.MENU.items():
        for who, (cmd, name, *_rest) in whose.items():
            numbers.setdefault(cmd, (n, name, set()))[2].add(who)
    p = app.parser()
    sub = next(a for a in p._actions if isinstance(a, argparse._SubParsersAction))
    helps = {c.dest: c.help for c in sub._choices_actions}
    for cmd, s in sorted(sub.choices.items()):
        n = numbers.get(cmd)
        out.append((TOPIC.get(cmd, "data"), "command", "Commands", cmd, n[0] if n else None, helps.get(cmd) or s.description or "", _options(s),
                    " | ".join(info.EXAMPLES.get(cmd, [])), " ".join(info.NOTES.get(cmd, [])), _who(cmd)))
    for cmd, (n, name, whose) in sorted(numbers.items(), key=lambda x: x[1][0]):
        if cmd not in sub.choices:
            out.append((TOPIC.get(cmd, "data"), "menu", "Menu", cmd, n, name, "", "", "", "root" if whose == {"root"} else "users" if whose == {"user"} else "everyone"))
    sections = [*info.MAIN, *info.COMPANY, info.SAVE, info.LOGIN, info.ACCOUNTS, info.MINE, info.LISTS, info.KEYS]
    for title, items in sections:
        for typed, what, *_ in items:
            typed = typed.replace("{T}", "TCS").replace("{other}", "INFY").replace("{save}", "s tcs.xlsx")
            first = typed.split()[0].lower() if typed.split() else ""
            kind = "key" if title in (info.LISTS[0], info.KEYS[0]) else "menu" if typed.isdigit() else "typed"
            by_number = shell.MENU.get(int(typed), {}) if typed.isdigit() else {}
            who = ("root" if set(by_number) == {"root"} else "users" if set(by_number) == {"user"} else "everyone") if by_number else \
                "root" if title == info.ACCOUNTS[0] else _who(first) if first in sub.choices else "everyone"
            out.append(("help" if kind == "key" else TOPIC.get(first, "data"), kind, title.replace("{T}", "a company"), typed, int(typed) if typed.isdigit() else None, what, "", "", "", who))
    for typed, what, eg in (("sort asc -column", "sort the last list, A to Z or low to high", "sort dec -worth now | sort asc -2"),
                            ("sql", "SQL mode: every line after it is SQL, on the tables of the page and the database, until exit", "select * from here where Ticker = 'TCS'"),
                            ("select ... from here", "one SQL query on the last list, at the page prompt or delta>>", "select * from here where Tickr = \"SILLVERTON.NS\""),
                            ("h or ?", "at -- more --: the keys of a long list (Enter, sort, sql, b, q, /, t)", ""),
                            ("/", "the main menu, on a clean screen", ""), ("clear", "clear the screen and stay here", ""), ("commands", "this table of every command", "commands deal")):
        out.append(("sql" if typed.startswith(("sql", "select", "sort")) else "help", "key", "Keys", typed, None, what, "", eg, "", "everyone"))
    for topic, typed, what, eg, notes, who in GUIDE:
        out.append((topic, "guide", topic.title() if topic != "sql" else "SQL", typed, None, what, "", eg, notes, who))
    seen, unique = set(), []
    for r in out:  # the same line under two headings once
        k = (r[1], r[3], r[5])
        if k not in seen:
            seen.add(k)
            unique.append(r)
    return unique


def frame():
    import pandas as pd

    return pd.DataFrame(rows(), columns=COLUMNS)


def register(con) -> None:
    """The table `commands` in this connection."""
    try:
        con.register("commands", frame())
    except Exception:  # noqa: BLE001 - SQL works without it
        pass


def show(a=None) -> None:
    from . import app

    order = {k: i for i, k in enumerate(("search", "download", "update", "sql", "help", "data"))}
    r = sorted(rows(), key=lambda x: (order.get(x[0], 9), x[1] != "guide", x[3]))
    if a is not None and getattr(a, "text", None):
        words = [w.lower() for w in a.text]
        r = [x for x in r if all(any(w in str(v).lower() for v in x) for w in words)]
    app.out.print(re.sub(r"\s+", " ", f"Every command of delta: {len(r)} lines. Ask it in SQL too: select * from commands where command like '%deal%'"))
    app.emit(app.grid(COLUMNS, r)[1])
