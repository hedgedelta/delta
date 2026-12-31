"""Futures, options, indices and public issues on the screen. The data comes with the extra packs (extra.py)."""
from __future__ import annotations

from rich.text import Text

from . import app
from .db import TIMES, with_times

NOT_YET = "Not downloaded yet: {} comes with pack {}, after the full download. See delta status."


def _show(a, con_sql: str, params: list, title: str, what: str, pack: str, table: str, said: str | None = None) -> None:
    p = app.target(a.csv, a.force) if a.csv else None
    res = app.Found(*app.query(app.db_path(), con_sql, params), None, app.db_path())
    if not res.rows:
        _, have = app.query(app.db_path(), f"SELECT 1 FROM {table} LIMIT 1", [])
        empty = "None found." if have else NOT_YET.format(what, pack)
        if p:
            raise app.Stop(empty)
        return app.emit([Text(title, "bold"), *([Text(said, "dim")] if said else []), Text(empty)])
    if p:
        with app.connect() as con:
            app.save(con, con_sql, params, p)
        return
    app.emit(app._then(app.section(title, res, ""), f"{app.num(len(res.rows))} in total\n{res.fetched}" + (f"\n{said}" if said else "")))


def _symbols(t: str) -> list[str]:
    """Every symbol the company had: options keep the one of their day."""
    return [s for (s,) in app.query(app.db_path(), "SELECT id FROM company_ids WHERE id_type = 'nse_symbol' AND ticker = ?", [t])[1]]


def recent_contracts() -> str | None:
    """While the history of futures and options has not come, this month's from NSE's daily files, once. What to say of it, or None."""
    from datetime import date, timedelta

    from . import db, extra, live, waiting
    from .clients import Clients
    from .storage import Store

    today = date.today()
    _, have = app.query(app.db_path(), "SELECT max(date) FROM futures", [])
    if have and have[0][0] and (today - have[0][0]).days <= 7:
        return None
    store = Store(app.data())
    keys = [f"{today:%Y%m}"] + ([f"{(today.replace(day=1) - timedelta(days=1)):%Y%m}"] if today.day <= 7 else [])  # early in a month, the last one too
    with app.loading(), live._visitor(live.store_at(app.data())) as cookies:
        c = Clients(cookies)
        try:
            for i, key in enumerate(keys, 1):
                waiting.step(i, len(keys) + 1, f"futures and options of {key[4:]}/{key[:4]} from NSE")
                extra.month(c, store, "fno", key)
        except Exception as e:  # noqa: BLE001 - the screen says so
            return f"NSE did not send this month's futures and options just now ({type(e).__name__}). Try again in a few minutes."
        finally:
            c.close()
        waiting.step(len(keys) + 1, len(keys) + 1, "putting it into the database")
        if db._sync_part(store, "futures", lambda d: (d.load_markets(), d.option_view())) is None:
            return "This month's futures and options are fetched; they come into the database with the next load (refresh)."
    return "This month only, fetched now from NSE's daily files. The history since 2000 comes with pack B."


def contract(a, table: str) -> None:
    app.need_db()
    said = recent_contracts()
    if a.ticker.upper() in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"):  # contracts on an index belong to no company
        t, symbols = a.ticker.upper(), [a.ticker.upper()]
    else:
        with app.connect() as con:
            t = app.resolve(con, a.ticker)[0]
        symbols = _symbols(t)
    where, params = "symbol IN (SELECT unnest(?))", [symbols]
    if a.expiry:
        where += " AND expiry = ?"
        params.append(a.expiry)
    last = not (a.start or a.end)
    for x, op in ((a.start, ">="), (a.end, "<=")):
        if x:
            where += f" AND date {op} ?"
            params.append(x)
    if last and (table == "options" or not a.expiry):  # the latest day; a contract of futures shows all its days
        where += f" AND date = (SELECT max(date) FROM {table} WHERE {where})"
        params += params
    extra = 'kind AS "Type", strike AS "Strike", ' if table == "options" else ""
    if table == "options":
        for x, c in ((a.kind, "kind"), (a.strike, "strike")):
            if x:
                where += f" AND {c} = ?"
                params.append(x)
    sql = f"""SELECT date AS "Date", expiry AS "Expiry", {extra}open AS "Open", high AS "High", low AS "Low", close AS "Close", settle AS "Settle", volume AS "Contracts",
        oi AS "Open interest", oi_change AS "OI change", {TIMES} FROM {with_times(table)} WHERE {where} ORDER BY date DESC, expiry{", kind, strike" if extra else ""}"""
    _show(a, sql, params, f"{table.capitalize()}: {t}" + (", latest day" if last and (table == "options" or not a.expiry) else ""), f"{table} since {'2000' if table == 'futures' else '2001'}", "B", table, said)


def index(a) -> None:
    app.need_db()
    name = " ".join(a.name)
    if not name:
        return _show(a, """SELECT index_name AS "Index", max(date) AS "Date", arg_max(close, date) AS "Close", arg_max(pe, date) AS "P/E", arg_max(pb, date) AS "P/B", min(date) AS "Since"
            FROM index_prices GROUP BY 1 ORDER BY max(date) < (SELECT max(date) - 10 FROM index_prices), 1""", [], "Indices", "index history since 2012", "A", "index_prices")
    plain = lambda x: f"lower(replace({x}, ' ', ''))"  # noqa: E731
    _, hits = app.query(app.db_path(), f"""SELECT index_name FROM index_prices WHERE contains({plain('index_name')}, {plain('?')}) GROUP BY 1
        ORDER BY {plain('index_name')} NOT IN ({plain('?')}, 'nifty' || {plain('?')}), max(date) DESC, length(index_name)""", [name, name, name])
    if not hits and app.query(app.db_path(), "SELECT 1 FROM index_prices LIMIT 1", [])[1]:
        raise app.Stop(f"No index matches '{name}'. Type index for the list.")
    one = hits[0][0] if hits else name
    where, params = "index_name = ?", [one]
    for x, op in ((a.start, ">="), (a.end, "<=")):
        if x:
            where += f" AND date {op} ?"
            params.append(x)
    _show(a, f"""SELECT date AS "Date", open AS "Open", high AS "High", low AS "Low", close AS "Close", 100 * (close / lag(close) OVER (ORDER BY date) - 1) AS "Day %", pe AS "P/E", pb AS "P/B",
        div_yield AS "Dividend %", {TIMES} FROM index_prices WHERE {where} ORDER BY date DESC""" + (f" LIMIT {a.rows}" if a.rows else ""), params, one, "index history since 2012", "A", "index_prices")


def ipos(a) -> None:
    app.need_db()
    where, params = ("WHERE year(opened) = ?", [a.year]) if a.year else ("", [])
    _show(a, f"""SELECT opened AS "Opened", closed AS "Closed", listed AS "Listed", company AS "Company", coalesce(ticker, symbol) AS "Ticker", security_type AS "Type", issue_price AS "Price", price_range AS "Range", {TIMES}
        FROM ipos {where} ORDER BY opened DESC""", params, "Public issues" + (f" of {a.year}" if a.year else ""), "the list since 2016", "A", "ipos")
