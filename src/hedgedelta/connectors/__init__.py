"""One registry for delta's outside data sources, and one place their rows are kept.

Each connector is a small class with a name, whether it needs a key (and the environment variable that holds it), and
fetch(), which returns rows in one shape. Rows are kept in data/connectors.duckdb, table `series`, with the dates that
keep a backtest honest:
    as_of_date    the period the value is for (a year, a month, a day)
    published_at  when the source says it published or last revised it, where it says
    ingested_at   when delta fetched it
as_of() reads only what delta had on a given day, so a test run on old dates never sees a later revision.

The idea of a registry of small connectors follows other terminals; the code here is delta's own, written from each
source's public documentation.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime

SCHEMA = """CREATE TABLE IF NOT EXISTS series (
  source VARCHAR, series_id VARCHAR, name VARCHAR, area VARCHAR, as_of_date DATE, value DOUBLE, unit VARCHAR,
  published_at TIMESTAMP, ingested_at TIMESTAMP,
  PRIMARY KEY (source, series_id, area, as_of_date, ingested_at))"""


@dataclass
class Row:
    source: str
    series_id: str
    name: str
    area: str
    as_of_date: date
    value: float | None
    unit: str = ""
    published_at: datetime | None = None
    ingested_at: datetime = field(default_factory=lambda: datetime.now().replace(microsecond=0))


class Connector:
    name = ""          # short word, used in commands
    title = ""         # what it is, in a few words
    key_env = ""       # the environment variable holding its key; empty when it needs none
    site = ""          # where its terms are

    def ready(self) -> tuple[bool, str]:
        if self.key_env and not os.environ.get(self.key_env):
            return False, f"needs {self.key_env}"
        return True, "no key needed" if not self.key_env else "key set"

    def fetch(self, area: str) -> list[Row]:
        raise NotImplementedError


REGISTRY: dict[str, Connector] = {}


def register(cls):
    """Used on a connector class: keeps one of it in the registry."""
    REGISTRY[cls.name] = cls()
    return cls


def get(name: str) -> Connector:
    _load()
    return REGISTRY[name]


def _load() -> None:
    from . import worldbank  # noqa: F401  each connector registers itself when imported


def listing() -> list[tuple[str, str, str]]:
    _load()
    return [(c.name, c.title, c.ready()[1]) for c in REGISTRY.values()]


def path():
    from .. import app
    return app.data() / "connectors.duckdb"


def connect(file=None):
    import duckdb
    con = duckdb.connect(str(file or path()))
    con.execute(SCHEMA)
    return con


def keep(rows: list[Row], file=None) -> int:
    """Adds rows. A value already kept unchanged is not added again; a changed one is, with its own ingested_at."""
    if not rows:
        return 0
    added = 0
    with connect(file) as con:
        for r in rows:
            last = con.execute("""SELECT value FROM series WHERE source = ? AND series_id = ? AND area = ? AND as_of_date = ?
                                  ORDER BY ingested_at DESC LIMIT 1""", [r.source, r.series_id, r.area, r.as_of_date]).fetchone()
            if last is not None and (last[0] == r.value or (last[0] is None and r.value is None)):
                continue
            con.execute("INSERT OR IGNORE INTO series VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        [r.source, r.series_id, r.name, r.area, r.as_of_date, r.value, r.unit, r.published_at, r.ingested_at])
            added += 1
    return added


def as_of(source: str, area: str, on: datetime | None = None, file=None) -> list[tuple]:
    """The newest value of each series and period that delta had fetched by `on` (now when not given)."""
    on = on or datetime.now()
    with connect(file) as con:
        return con.execute("""SELECT series_id, name, as_of_date, value, unit, published_at, ingested_at FROM series
                              WHERE source = ? AND area = ? AND ingested_at <= ?
                              QUALIFY row_number() OVER (PARTITION BY series_id, as_of_date ORDER BY ingested_at DESC) = 1
                              ORDER BY series_id, as_of_date""", [source, area, on]).fetchall()


def fetched(source: str, area: str, file=None) -> datetime | None:
    with connect(file) as con:
        return con.execute("SELECT max(ingested_at) FROM series WHERE source = ? AND area = ?", [source, area]).fetchone()[0]
