"""Paid tiers: 199, 299 and 599 rupees. Which user has which is in the database of the accounts, data/users.duckdb:

tiers          what there is: price, what it opens
user_tiers     who has which now: since when, until when, payment reference
tier_changes   every change, kept also when a tier or an account is gone

delta takes no payments. Root gives a tier by hand. Root and tier 599 open every company and SQL; what 199 and 299 open is not
decided yet, so they open the same as an account without a tier: the companies on the user's own list."""
from __future__ import annotations

import json
from datetime import date, datetime

import duckdb

from . import app, auth
from .text import IST

FULL = 599
PENDING = "pending confirmation"
SEED = [(199, "Tier 199", 199, "Not decided yet", None, json.dumps([PENDING])),
        (299, "Tier 299", 299, "Not decided yet", None, json.dumps([PENDING])),
        (599, "Tier 599", 599, "Every company, every table, SQL", None, json.dumps(["all companies", "all tables", "sql"]))]


def tables(con) -> None:
    if len(con.execute("SELECT 1 FROM duckdb_tables() WHERE table_name IN ('tiers', 'user_tiers', 'tier_changes')").fetchall()) == 3:
        return
    con.execute("BEGIN")
    con.execute("""CREATE TABLE IF NOT EXISTS tiers (tier_id INTEGER PRIMARY KEY, name VARCHAR NOT NULL, price_inr INTEGER NOT NULL, description VARCHAR,
        max_companies INTEGER, features VARCHAR NOT NULL)""")
    # user_id is that of the table users. A foreign key there would keep DuckDB from ever changing the table users again, so delta checks it.
    con.execute("""CREATE TABLE IF NOT EXISTS user_tiers (user_id VARCHAR PRIMARY KEY, tier_id INTEGER NOT NULL REFERENCES tiers (tier_id), assigned_by VARCHAR NOT NULL,
        assigned_at TIMESTAMP_NS NOT NULL, valid_until DATE, payment_ref VARCHAR, note VARCHAR)""")
    con.execute("""CREATE TABLE IF NOT EXISTS tier_changes (user_id VARCHAR NOT NULL, old_tier INTEGER, new_tier INTEGER, changed_by VARCHAR NOT NULL,
        changed_at TIMESTAMP_NS NOT NULL, valid_until DATE, payment_ref VARCHAR, note VARCHAR)""")
    con.executemany("INSERT INTO tiers VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING", SEED)
    con.execute("COMMIT")


def today() -> date:
    return datetime.now(IST).date()


def of(name: str) -> tuple[int, date | None] | None:
    """(tier, last day) as stored, also when it has ended."""
    with auth.table() as con:
        tables(con)
        return con.execute("SELECT tier_id, valid_until FROM user_tiers WHERE user_id = ?", [name]).fetchone()


def valid(t: tuple[int, date | None] | None) -> int | None:
    """The tier that counts today. The last day still counts."""
    return t[0] if t and (t[1] is None or t[1] >= today()) else None


def words(t: tuple[int, date | None] | None, role: str = "user") -> str:
    if role == "root":
        return "root, everything"
    if not t:
        return "no tier"
    if not valid(t):
        return f"no tier ({t[0]} ended {t[1]:%d %b %Y})"
    return f"tier {t[0]}" + (f" · until {t[1]:%d %b %Y}" if t[1] else "")


def mine() -> str:
    return f"{auth.user} · {words(auth.tier, auth.role)}"


def show_mine() -> None:
    app.out.print(mine(), highlight=False, markup=False)
    if auth.role != "root":
        app.out.print("You can open every company." if auth.full() else "You can open the companies on your list (type mylist). Only root can give a tier.", style="dim")


def show() -> None:
    """The tiers, and how many have each today."""
    with auth.table() as con:
        tables(con)
        rows = con.execute("""SELECT tier_id, price_inr, description, (SELECT count(*) FROM user_tiers u WHERE u.tier_id = t.tier_id AND coalesce(valid_until >= ?, true))
            FROM tiers t ORDER BY tier_id""", [today()]).fetchall()
    app.show(["Tier", "Price (₹)", "Opens", "Users now"], rows, end="Give one: tier ravi 299 --until 2027-03-31   Who has which: users")


def history(name: str) -> None:
    with auth.table() as con:
        name, role = auth.need(con, name)
        tables(con)
        rows = con.execute("""SELECT strftime(changed_at::TIMESTAMP + INTERVAL 330 MINUTE, '%Y-%m-%d %H:%M'), coalesce(old_tier::VARCHAR, 'none'), coalesce(new_tier::VARCHAR, 'none'),
            valid_until, changed_by, payment_ref, note FROM tier_changes WHERE user_id = ? ORDER BY changed_at DESC""", [name]).fetchall()
    app.out.print(f"{name} · {words(of(name), role)}", highlight=False, markup=False)
    if rows:
        app.show(["When (IST)", "From", "To", "Until", "By", "Payment", "Note"], rows)


def give(name: str, tier: str, until: date | None = None, ref: str | None = None, note: str | None = None) -> None:
    """Set or take away a tier (root only)."""
    if auth.role != "root":
        raise app.Stop(auth.DENIED)
    off = tier.lower() in ("none", "0")
    if off and until:
        raise app.Stop("none takes no --until.")
    if until and until < today():
        raise app.Stop(f"{until} is in the past. Give a later day, or leave --until out for no end.")
    with auth.table() as con:
        name, role = auth.need(con, name)
        if role == "root":
            raise app.Stop(f"{name} is root and can do everything. No tier is needed.")
        tables(con)
        have = [x for (x,) in con.execute("SELECT tier_id FROM tiers ORDER BY 1").fetchall()]
        if not off and (not tier.isdigit() or int(tier) not in have):
            raise app.Stop(f"There is no tier '{tier}'. Choose {', '.join(map(str, have))}, or none.")
        old = con.execute("SELECT tier_id FROM user_tiers WHERE user_id = ?", [name]).fetchone()
        if off and not old:
            raise app.Stop(f"{name} has no tier.")
        con.execute("BEGIN")
        con.execute("DELETE FROM user_tiers WHERE user_id = ?", [name])  # replaced, in DuckDB and PostgreSQL alike
        if not off:
            con.execute("INSERT INTO user_tiers VALUES (?, ?, ?, (now() AT TIME ZONE 'UTC')::TIMESTAMP_NS, ?, ?, ?)", [name, int(tier), auth.user, until, ref, note])
        log(con, name, old and old[0], None if off else int(tier), until, ref, note)
        con.execute("COMMIT")
    app.out.print(f"{name} now has {words(None if off else (int(tier), until))}." + ("" if off or until else " It has no end date; set one with --until."), style="green", highlight=False, markup=False)
    if not off and int(tier) != FULL:
        app.out.print(f"What {tier} opens is not decided yet. Until then {name} can open the companies on their list, as before.", style="#d8c39a", highlight=False)


def log(con, name: str, old: int | None, new: int | None, until=None, ref=None, note=None) -> None:
    con.execute("INSERT INTO tier_changes VALUES (?, ?, ?, ?, (now() AT TIME ZONE 'UTC')::TIMESTAMP_NS, ?, ?, ?)", [name, old, new, auth.user, until, ref, note])


def forget(con, name: str) -> None:
    """When an account is deleted: the next person with this ID must not get the tier."""
    tables(con)
    if old := con.execute("SELECT tier_id FROM user_tiers WHERE user_id = ?", [name]).fetchone():
        con.execute("DELETE FROM user_tiers WHERE user_id = ?", [name])
        log(con, name, old[0], None, note="account deleted")


def lock_down(con, sql: str, *files) -> None:
    """Before a query anyone typed, root too (Nik, 30 Dec 2026: root follows the same rules): one SELECT, and only the market data.
    Without this, SQL could read any file of this computer, the accounts too, or write one."""
    if [s.type for s in con.extract_statements(sql)] != [duckdb.StatementType.SELECT]:
        raise app.Stop("Only a single SELECT query is possible here.")
    quoted = [str(p).replace("'", "''") for p in files]
    con.execute("SET python_enable_replacements = false")
    con.execute(f"SET allowed_directories = ['{str(app.data() / 'fno' / 'options').replace(chr(39), chr(39) * 2)}']")  # the view `options` reads these files
    con.execute("SET allowed_paths = [" + ", ".join(f"'{q}'" for q in quoted) + "]")
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")
