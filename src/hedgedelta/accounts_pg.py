"""The accounts in delta's own PostgreSQL (data/infra/pg, port 5439, only on this computer), in a database of their own.

auth.table() hands out a connection from here once data/accounts.json says so (see `delta-admin accounts-to-postgres`).
The queries of auth, tiers and lists were written for DuckDB; `Con` turns the few words that differ into PostgreSQL's,
so that one set of queries serves both. Every value still goes in as a parameter, never into the text of a query."""
from __future__ import annotations

import json
import re
from pathlib import Path

import duckdb

from . import app

DB = "delta_accounts"
TABLES = ["users", "password_resets", "login_failures", "user_companies", "tiers", "user_tiers", "tier_changes"]

_WORDS = [
    (re.compile(r"current_localtimestamp\(\)"), "LOCALTIMESTAMP"),
    (re.compile(r"::TIMESTAMP_NS\b"), "::TIMESTAMP"),
    (re.compile(r"\bTIMESTAMP_NS\b"), "TIMESTAMP"),
    (re.compile(r"\bDOUBLE\b(?! PRECISION)"), "DOUBLE PRECISION"),
    (re.compile(r"\bduckdb_tables\(\)"), "information_schema.tables"),
    (re.compile(r"strftime\((.+?), '%Y-%m-%d %H:%M'\)"), r"to_char(\1, 'YYYY-MM-DD HH24:MI')"),
    (re.compile(r"INTERVAL (\d+) MINUTE"), r"INTERVAL '\1 minutes'"),
]


def setting() -> Path:
    return app.data() / "accounts.json"


def on() -> bool:
    p = setting()
    return p.exists() and json.loads(p.read_text(encoding="utf-8")).get("backend") == "postgres"


def translate(sql: str, with_params: bool) -> str:
    for pattern, new in _WORDS:
        sql = pattern.sub(new, sql)
    if with_params:
        sql = sql.replace("%", "%%").replace("?", "%s")
    return sql


class Con:
    """Looks like a DuckDB connection to the code that uses it."""

    def __init__(self, raw):
        self.raw = raw

    def execute(self, sql: str, params=None):
        import psycopg

        try:
            return self.raw.execute(translate(sql, params is not None), params)
        except psycopg.errors.UniqueViolation as e:
            raise duckdb.ConstraintException(str(e)) from None

    def executemany(self, sql: str, rows) -> None:
        with self.raw.cursor() as cur:
            cur.executemany(translate(sql, True), rows)

    def close(self) -> None:
        self.raw.close()


def connect(db: str = DB) -> Con:
    """Starts delta's PostgreSQL when it is not running, and makes the database once."""
    import psycopg

    from . import auth
    from .infra import server

    auth.protect(server.folder())  # the server's files, its password among them, for this Windows account only
    try:
        raw = server._open(db, autocommit=True)
    except (psycopg.OperationalError, FileNotFoundError):
        server.start()
        with server._open("postgres", autocommit=True) as c:
            if not c.execute("SELECT 1 FROM pg_database WHERE datname = %s", [db]).fetchone():
                try:
                    c.execute(f'CREATE DATABASE "{db}"')
                except psycopg.errors.DuplicateDatabase:
                    pass
        raw = server._open(db, autocommit=True)
    return Con(raw)


def copy_from(duck: Path, db: str = DB) -> dict[str, int]:
    """Every table of the DuckDB file of accounts into PostgreSQL, in one transaction. The tables are made with the queries delta uses."""
    from . import auth, tiers

    con = connect(db)
    try:
        con.execute("BEGIN")
        con.execute("""CREATE TABLE IF NOT EXISTS users (user_id VARCHAR PRIMARY KEY, user_pass VARCHAR NOT NULL,
            role VARCHAR NOT NULL CHECK (role IN ('root', 'user')), created_at TIMESTAMP NOT NULL DEFAULT current_localtimestamp(), last_login TIMESTAMP)""")
        auth.extra(con)
        con.execute("COMMIT")
        tiers.tables(con)
        counts = {}
        with duckdb.connect(str(duck), read_only=True) as src:
            have = {t for (t,) in src.execute("SELECT table_name FROM duckdb_tables()").fetchall()}
            con.execute("BEGIN")
            for t in [t for t in TABLES if t in have]:
                if t == "tiers":
                    continue  # made with its rows by tiers.tables
                cols = [c for (c,) in src.execute(f"SELECT column_name FROM duckdb_columns() WHERE table_name = '{t}' ORDER BY column_index").fetchall()]
                rows = src.execute(f"SELECT {', '.join(cols)} FROM {t}").fetchall()
                con.execute(f"DELETE FROM {t}")
                if rows:
                    con.executemany(f"INSERT INTO {t} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", rows)
                counts[t] = len(rows)
            con.execute("COMMIT")
        return counts
    finally:
        con.close()
