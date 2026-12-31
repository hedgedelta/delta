"""The tables of the database in plain words: the numbered list, and the questions for showing or saving one."""
from __future__ import annotations

from rich.text import Text

from . import app, auth, bse_market, lists, more
from .db import ist, with_times

# name: (what one row is, the column with its date)
GROUPS = [
    ("Start here: ready for research, fast", {
        "returns": ("daily returns, whole market", "date"),
        "latest": ("one row per share: size, P/E ...", None),
        "prices": ("adjusted daily prices", "date"),
        "fundamentals": ("results, consolidated first", "period_end"),
        "events": ("deals, filings, dividends by time", "event_time"),
        "trading_calendar": ("days the exchanges were open", "date"),
    }),
    ("Companies", {
        "companies": ("every share, ETF and bond", "listing_date"),
        "company_ids": ("symbols, BSE codes, ISINs", None),
    }),
    ("Prices", {
        "daily_prices": ("daily prices, volume, delivery", "date"),
        "daily_prices_adjusted": ("the same, adjusted for splits", "date"),
        "corporate_actions": ("dividends, splits and bonuses", "ex_date"),
        "price_adjustments": ("the factors used for adjusting", "ex_date"),
    }),
    ("Markets", {
        "index_prices": ("NIFTY and other indices, with P/E", "date"),
        "futures": ("futures, every contract and day", "date"),
        "options": ("options; fastest by symbol", "date"),
        "ipos": ("public issues", "opened"),
        "bond_trades": ("corporate bond trades and yields", "date"),
        "securities_lending": ("shares lent and the fee", "date"),
        "gold_receipts": ("electronic gold receipts", "date"),
    }),
    ("Deals", {
        "deals": ("block and bulk deals", "deal_date"),
        "short_selling": ("shares sold short, per day", "date"),
    }),
    ("Financials", {
        "financial_statements": ("results by quarter and year", "period_end"),
        "results_summary": ("latest results in brief", None),
        "shareholding": ("promoter and public holding", "period_date"),
        "financial_facts": ("every line of every result", "period_end"),
        "financial_filings": ("list of the result files", "period_end"),
    }),
    ("Filings", {
        "announcements": ("company filings, with links", "announced_at"),
        "board_meetings": ("board meetings and their purpose", "meeting_date"),
        "corporate_filings": ("governance, offers, schemes, SDD", "filed_at"),
        "annual_reports": ("links to annual reports", "published_at"),
        **{n: (k.what, k.date) for n, k in more.KINDS.items() if k.group == "NSE"},
        "offer_documents": ("prospectuses and other offers", "filed_at"),
        "offer_document_text": ("their text, page by page", None),
    }),
    ("BSE", {n: (k.what, k.date) for n, k in more.KINDS.items() if k.group == "BSE"}),
    ("BSE as a whole", {x[0]: (x[3], x[5]) for x in bse_market.TABLES.values()}),
    ("About the data", {
        "fetch_times": ("when prices and reports arrived", None),
    }),
    ("News", {
        "company_news": ("news and filings by company", "published_at"),
    }),
    ("NSE as a company", {
        "nse_ir_announcements": ("NSE's own investor announcements", "announcement_date"),
    }),
    ("From the live feeds", {
        "news_items": ("every story, with its summary", "published_at"),
        "ticks": ("live prices as they came in", "ts"),
        "bars_1s": ("the same, one row per second", "second"),
    }),
    ("News GNN", {
        "gnn_results": ("how well it guessed, by year", None),
        "gnn_predictions": ("its guess for each share and day", "date"),
    }),
]
ALL = {name: x for _, tables in GROUPS for name, x in tables.items()}
USERS = "users"


def short(n: float) -> str:
    return app.num(n)


WHOLE = {"bse_notices", "bse_index_prices", "fetch_times", "index_prices", "gold_receipts", "trading_calendar", "gnn_results"}  # about the market, not about a company


def key(table: str) -> str:
    return "company_ticker" if table == "company_news" else "ticker"


def names() -> list[str]:
    """In the order of the list; the last one is in the separate database of the accounts, for root only."""
    return [*ALL, USERS] if auth.role == "root" else list(ALL)


def listing():
    """Every table with its number, rows, size and meaning. For a user: the rows of the companies on their list."""
    rows, size, have, root = {}, {}, lists.mine(), auth.role == "root"
    with app.connect() as con:
        app.with_extras(con, " ".join(app.EXTRAS))
        if have is None:
            block = con.execute("SELECT block_size FROM pragma_database_size()").fetchall()[0][0]
            real = {t for (t,) in con.execute("SELECT table_name FROM duckdb_tables()").fetchall()}
            for t in ALL:
                rows[t] = con.execute(f"SELECT count(*) FROM {t}").fetchall()[0][0] if t not in ("daily_prices_adjusted", "prices") else None
                if t in real:
                    size[t] = block * con.execute(f"SELECT count(DISTINCT block_id) FROM pragma_storage_info('{t}') WHERE persistent AND block_id >= 0").fetchall()[0][0]
        else:
            for t in ALL:
                if t not in ("daily_prices_adjusted", "prices", "options"):
                    rows[t] = con.execute(f"SELECT count(*) FROM {t}" + ("" if t in WHOLE or t in app.EXTRAS else f" WHERE {key(t)} IN (SELECT unnest(?))"), [] if t in WHOLE or t in app.EXTRAS else [have]).fetchall()[0][0]
    rows["daily_prices_adjusted"] = rows["prices"] = rows["daily_prices"]
    if root:
        with auth.table() as con:
            rows[USERS] = con.execute("SELECT count(*) FROM users").fetchall()[0][0]
    elif have is not None:
        yield Text("Rows are those of the companies on your list.", "dim")
        if not app.ready():
            yield Text("Where it says 0, the full download has not got there yet.", "dim")
    yield Text(f"{'':4}{'Table':22}{'Rows':>12}" + (f"{'Size':>8}" if have is None else "") + "  What is in it", "bold")
    k = 0
    for group, tables in [*GROUPS, *([("Accounts", {USERS: ("who can log in and their tier, no passwords", None)})] if root else [])]:
        yield Text(group, f"bold {app.LIME}")
        for t, (what, _) in tables.items():
            k += 1
            mb = "" if t not in size else "< 1 MB" if size[t] < 1e6 else f"{size[t] / 1e6:,.0f} MB"
            yield Text.assemble((f"{k:>3} ", f"bold {app.LIME}"), f"{t:22}{short(rows[t]) if t in rows else '–':>12}" + (f"{mb:>8}" if have is None else "") + f"  {what}")


def pick(text: str) -> str:
    """The table for a number from the list, or a name."""
    s = text.strip().lower().replace(" ", "_")
    if s == USERS and auth.role != "root":
        raise app.Stop(auth.DENIED)
    if s.isdigit() and 1 <= int(s) <= len(names()):
        return names()[int(s) - 1]
    if s in names():
        return s
    hits = [t for t in names() if s and s in t]
    if len(hits) == 1:
        return hits[0]
    raise ValueError(f"Type a number from 1 to {len(names())}, or a name from the list.")


def columns(table: str) -> list[str]:
    with app.connect() as con:
        app.with_extras(con, table)
        return [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {with_times(table)}").fetchall()]


def wanted(table: str, text: str) -> list[str]:
    """The columns typed as `date, close`, checked."""
    have = {c.lower(): c for c in columns(table)}
    out = []
    for x in text.replace(",", " ").split():
        if x.lower() not in have:
            raise ValueError(f"There is no column '{x}'. Choose from: {', '.join(have.values())}")
        out.append(have[x.lower()])
    return out


def select(table: str, ticker: str | None = None, start=None, end=None, cols: str | None = None, where: str | None = None, limit: int | None = None) -> str:
    """The query for these choices: newest first when only some rows are asked for."""
    date, tests = ALL[table][1], []
    if ticker:
        name = "'" + ticker.replace("'", "''") + "'"
        tests.append(f"list_contains(string_split(tickers, ', '), {name})" if table == "news_items" else f"{key(table)} = {name}")
    if (start or end) and not date:
        raise app.Stop(f"The rows of {table} have no date.")
    if start:
        tests.append(f"{date} >= DATE '{start}'")
    if end:
        tests.append(f"{date} < DATE '{end}' + 1")
    if where:
        tests.append(f"({where})")
    try:
        names_ = wanted(table, cols) if cols else columns(table)  # times are stored in UTC, and shown in IST like all others
        chosen = ", ".join(f"{ist(c)} || ' IST' AS {c}" if c == "fetched_at" else f'"{c}"' for c in names_) if "fetched_at" in names_ or cols else "*"
    except ValueError as e:
        raise app.Stop(str(e)) from None
    if (have := lists.mine()) is not None and table not in WHOLE and table not in app.EXTRAS:  # a user gets the companies on their list, whatever else is asked
        tests.append(key(table) + " IN (" + ", ".join("'" + t.replace("'", "''") + "'" for t in have) + ")")
    sql = f"SELECT {chosen} FROM {with_times(table)}" + (f" WHERE {' AND '.join(tests)}" if tests else "")
    if date and (ticker or start or end or limit):
        sql += f" ORDER BY {date} DESC NULLS LAST"
    return sql + (f" LIMIT {int(limit)}" if limit else "")
