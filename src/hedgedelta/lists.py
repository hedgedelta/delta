"""Each user's own companies. A user sees data of the companies on their list only; root and the highest tier see everything.

The list is in the database of the accounts, table user_companies. Like the login, this guards the app, not the files."""
from __future__ import annotations

from . import app, auth


def _tickers(con, name: str) -> list[str]:
    return [t for (t,) in con.execute("SELECT ticker FROM user_companies WHERE user_id = ? ORDER BY added_at, ticker", [name]).fetchall()]


def of(name: str) -> tuple[list[str], bool]:
    """(tickers, locked by root?)"""
    with auth.table() as con:
        auth.extra(con)
        name, _ = auth.need(con, name)
        locked = con.execute("SELECT list_locked FROM users WHERE user_id = ?", [name]).fetchall()[0][0]
        return _tickers(con, name), bool(locked)


def mine() -> list[str] | None:
    """The tickers this user may open. None: all of them."""
    return None if auth.full() else own()


def own() -> list[str]:
    """The list of this user, whatever else they may open."""
    tickers = of(auth.user)[0]
    if not tickers or not app.db_path().exists():
        return tickers
    with app.connect() as con:  # a company may have got a new ticker since
        now = {t for (t,) in con.execute("SELECT ticker FROM companies WHERE ticker IN (SELECT unnest(?))", [tickers]).fetchall()}
        return list(dict.fromkeys(t if t in now else (app.by_id(con, t) or (t,))[0] for t in tickers))


LOCKED = "Your list is locked by root, so only root can change it."


def missing(ticker: str) -> bool:
    """True if this user may not open it yet."""
    return (have := mine()) is not None and ticker not in have


def guard(ticker: str, name: str) -> None:
    if missing(ticker):
        raise app.Stop(f"{name} ({ticker}) is not on your list. " + (LOCKED if of(auth.user)[1] else f"Add it to your list first: add {ticker}"))


def put(ticker: str, name: str) -> None:
    """Add one company to this user's own list."""
    _may_change(auth.user)
    with auth.table() as con:
        con.execute("INSERT INTO user_companies (user_id, ticker, added_by) VALUES (?, ?, ?) ON CONFLICT DO NOTHING", [auth.user, ticker, auth.user])
    app.out.print(f"{name} ({ticker}) added to your list.", style="green", highlight=False, markup=False)


def only(column: str = "ticker") -> tuple[str, list]:
    """A condition for queries over all companies, and its parameters."""
    have = mine()
    return ("", []) if have is None else (f" AND {column} IN (SELECT unnest(?::VARCHAR[]))", [have])


def find(words: list[str]) -> list[tuple]:
    """`TCS INFY` or `TCS, INFY` are two companies, `tata motors` is one."""
    text = " ".join(words)
    parts = [x.strip() for x in text.split(",") if x.strip()]
    app.need_db()
    with app.connect() as con:
        if len(parts) == 1 and len(words) > 1:
            each = [app.by_id(con, w) for w in words]
            if all(each) and not app.by_id(con, text):
                return list(dict.fromkeys(each))
        return list(dict.fromkeys(app.resolve(con, x, free=True) for x in parts))


def _may_change(name: str) -> None:
    if auth.role == "root":
        return
    if name != auth.user:
        raise app.Stop(auth.DENIED)
    if of(name)[1]:
        raise app.Stop(LOCKED)


def add(name: str, words: list[str]) -> None:
    with auth.table() as con:
        name, role = auth.need(con, name)
    if role == "root":
        raise app.Stop(f"{name} is root and sees every company. No list is needed." + (" To change another user's list: assign sagnik TCS" if name == auth.user else ""))
    _may_change(name)
    found, have = find(words), of(name)[0]
    with auth.table() as con:
        for t, _ in found:
            con.execute("INSERT INTO user_companies (user_id, ticker, added_by) VALUES (?, ?, ?) ON CONFLICT DO NOTHING", [name, t, auth.user])
    whose = "your list" if name == auth.user else f"the list of {name}"
    for t, full in found:
        app.out.print(f"{full} ({t}) " + (f"is already on {whose}." if t in have else f"added to {whose}."), highlight=False, markup=False)


def remove(name: str, words: list[str]) -> None:
    with auth.table() as con:
        name, _ = auth.need(con, name)
    _may_change(name)
    whose, have = "your list" if name == auth.user else f"the list of {name}", of(name)[0]
    gone = [w.strip(",").upper() for w in words]
    if not all(w in have for w in gone):
        gone = [t for t, _ in find(words)]
    for t in gone:
        with auth.table() as con:
            con.execute("DELETE FROM user_companies WHERE user_id = ? AND ticker = ?", [name, t])
        app.out.print(f"{t} removed from {whose}." if t in have else f"{t} is not on {whose}.", highlight=False, markup=False)


def lock(name: str, on: bool) -> None:
    with auth.table() as con:
        auth.extra(con)
        name, role = auth.need(con, name)
        if role == "root":
            raise app.Stop(f"{name} is root and sees every company.")
        con.execute("UPDATE users SET list_locked = ? WHERE user_id = ?", [on, name])
    app.out.print(f"The list of {name} is {'locked: only root can change it now' if on else 'open: ' + name + ' can change it again'}.", highlight=False)


def show(name: str) -> None:
    with auth.table() as con:
        name, role = auth.need(con, name)
    if role == "root":
        app.out.print(f"{name} is root and sees every company.", highlight=False)
        return
    tickers, locked = of(name)
    if not tickers:
        app.out.print(("Your list is empty." if name == auth.user else f"The list of {name} is empty.")
                      + (" Only root can add companies." if locked and auth.role != "root" else " Add a company: " + ("add TCS" if name == auth.user else f"assign {name} TCS")), highlight=False)
        return
    app.need_db()
    with app.connect() as con:
        rows = con.execute("SELECT ticker, company_name, instrument_type, exchange_name FROM companies WHERE ticker IN (SELECT unnest(?)) ORDER BY ticker", [tickers]).fetchall()
    app.show(["Ticker", "Name", "Type", "Exchange"], rows, end=f"{len(rows)} in {'your list' if name == auth.user else 'the list of ' + name}" + (", locked by root" if locked else ""))


def header() -> str:
    """For the first menu."""
    if auth.role == "root":
        return ""
    have = own()
    if auth.full():
        return "You can open every company." + (f" On your own list: {len(have)}." if have else "")
    if not have:
        return "Your companies: none yet. " + (LOCKED if of(auth.user)[1] else "Type 15 to add one.")
    return f"Your companies: {', '.join(have[:10])}" + (f" and {len(have) - 10} more" if len(have) > 10 else "") + f" ({len(have)})"
