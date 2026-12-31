"""delta's own PostgreSQL: the programs that are installed on this computer, with a data folder and a port of its own.

It only answers on this computer, and has nothing to do with any other PostgreSQL that runs here."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from .. import app, system

PORT = 5439
DB = "delta_infra"
USER = "delta"
_ready: set[str] = set()  # databases whose tables were looked at in this window


def folder() -> Path:
    return app.data() / "infra"


def cluster() -> Path:
    return folder() / "pg"


def programs() -> Path:
    """The folder with initdb and pg_ctl: of the newest PostgreSQL here."""
    exe = ".exe" if system.WINDOWS else ""
    found = []
    if os.environ.get("DELTA_PG_BIN"):
        found.append(Path(os.environ["DELTA_PG_BIN"]))
    if system.WINDOWS:
        have = [p for p in Path(os.environ.get("ProgramFiles", "C:/Program Files"), "PostgreSQL").glob("*/bin")]
        found += sorted(have, key=lambda p: -float(re.sub(r"[^\d.]", "", p.parent.name) or 0))
    if on_path := shutil.which("initdb"):
        found.append(Path(on_path).parent)
    found += [Path(p) for p in ("/opt/homebrew/opt/postgresql@18/bin", "/opt/homebrew/opt/postgresql@17/bin", "/usr/lib/postgresql/18/bin", "/usr/lib/postgresql/17/bin")]
    for p in found:
        if (p / f"initdb{exe}").exists():
            return p
    raise app.Stop("PostgreSQL is not installed on this computer. Install it from https://www.postgresql.org/download/ and open this again.")


def _settings() -> dict:
    return json.loads((folder() / "server.json").read_text(encoding="utf-8"))


def _run(*cmd, wait: float = 90) -> subprocess.CompletedProcess:
    flags = {"creationflags": 0x08000000} if system.WINDOWS else {}
    return subprocess.run([str(x) for x in cmd], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", timeout=wait, **flags)


def create() -> None:
    """Make the data folder. The password is drawn here and stays in data/infra; nobody types it."""
    folder().mkdir(parents=True, exist_ok=True)
    word = secrets.token_urlsafe(24)
    pw = folder() / "pw.tmp"
    pw.write_text(word, encoding="ascii")
    try:
        r = _run(programs() / "initdb", "-D", cluster(), "-U", USER, "--pwfile", pw, "-A", "scram-sha-256", "-E", "UTF8", "--locale-provider=builtin", "--builtin-locale=C.UTF-8", "--locale=C")
    finally:
        pw.unlink(missing_ok=True)
    if r.returncode:
        shutil.rmtree(cluster(), ignore_errors=True)  # only what this attempt made: create() runs when there was none
        raise app.Stop(f"The infrastructure database could not be made: {r.stdout.strip()[-400:]}")
    with (cluster() / "postgresql.conf").open("a", encoding="utf-8") as f:
        f.write(f"\n# delta\nlisten_addresses = '127.0.0.1'\nport = {PORT}\nmax_connections = 40\nshared_buffers = 512MB\nwork_mem = 32MB\nmaintenance_work_mem = 256MB\nrandom_page_cost = 1.1\n"
                "logging_collector = on\nlog_directory = 'log'\nlog_rotation_size = 10MB\n")
    (folder() / "server.json").write_text(json.dumps({"port": PORT, "user": USER, "password": word}), encoding="utf-8")


def running() -> bool:
    return (cluster() / "PG_VERSION").exists() and _run(programs() / "pg_ctl", "status", "-D", cluster()).returncode == 0


def start() -> None:
    """Start the server if it is not running. It stays on when delta closes, so the next start is instant."""
    folder().mkdir(parents=True, exist_ok=True)
    with (folder() / "starting").open("w") as f:  # two tabs at once
        system.lock(f, wait=True)
        if not (folder() / "server.json").exists() or not (cluster() / "PG_VERSION").exists():
            if cluster().exists():
                raise app.Stop(f"{cluster()} is not complete. Nothing was changed; move that folder away to start with an empty database.")
            app.note("Making the infrastructure database, once ...")
            create()
        if running():
            return
        own = {"creationflags": 0x00000200 | 0x08000000} if system.WINDOWS else {"start_new_session": True}
        with open(os.devnull, "r+") as null:
            subprocess.run([str(programs() / "pg_ctl"), "start", "-w", "-t", "60", "-D", str(cluster()), "-l", str(folder() / "start.log")], stdin=null, stdout=null, stderr=null, timeout=90, **own)
        if not running():
            raise app.Stop(f"The infrastructure database did not start. See {folder() / 'start.log'}")


def stop() -> None:
    if running():
        _run(programs() / "pg_ctl", "stop", "-m", "fast", "-w", "-D", cluster())


def _open(db: str, **more):
    import psycopg

    s = _settings()
    return psycopg.connect(host="127.0.0.1", port=s["port"], user=s["user"], password=s["password"], dbname=db, connect_timeout=5, application_name="delta", **more)


def connect(db: str | None = None, **more):
    """A connection; starts the server and makes the tables when needed."""
    import psycopg

    db = db or DB
    try:
        con = _open(db, **more) if (folder() / "server.json").exists() else None
    except psycopg.OperationalError:
        con = None
    if con is None:
        start()
        with _open("postgres", autocommit=True) as c:
            if not c.execute("SELECT 1 FROM pg_database WHERE datname = %s", [db]).fetchone():
                try:
                    c.execute(f'CREATE DATABASE "{db}"')
                except psycopg.errors.DuplicateDatabase:
                    pass
        for i in range(20):
            try:
                con = _open(db, **more)
                break
            except psycopg.OperationalError:
                if i == 19:
                    raise
                time.sleep(0.2)
    if db not in _ready:
        migrate(con)
        _ready.add(db)
    return con


def migrate(con) -> None:
    """Make what is missing. schema.sql can run again and again; it deletes no data."""
    import hashlib

    sql = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")
    mark = hashlib.sha256(sql.encode()).hexdigest()
    have = con.execute("SELECT to_regclass('infra_meta')").fetchone()[0] and con.execute("SELECT value FROM infra_meta WHERE key = 'schema'").fetchone()
    if have and have[0] == mark:
        con.rollback() if not con.autocommit else None
        return
    with con.transaction():
        con.execute("SELECT pg_advisory_xact_lock(728)")
        con.execute(sql)
        con.execute("INSERT INTO infra_meta VALUES ('schema', %s) ON CONFLICT (key) DO UPDATE SET value = excluded.value", [mark])
    if not con.autocommit:
        con.commit()


@contextmanager
def reading(db: str | None = None):
    """For questions: cannot change anything."""
    con = connect(db, autocommit=True)
    try:
        con.execute("SET default_transaction_read_only = on")
        con.execute("SET pg_trgm.similarity_threshold = 0.45")
        yield con
    finally:
        con.close()
