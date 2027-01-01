from datetime import datetime

from hedgedelta import connectors, services
from hedgedelta.connectors import worldbank


PAYLOAD = [{"page": 1, "lastupdated": "2026-12-16"},
           [{"date": "2025", "value": 7.8}, {"date": "2024", "value": 7.2}, {"date": "x", "value": 1}]]


def test_registry_lists_the_world_bank_without_a_key():
    names = {n: ready for n, _, ready in connectors.listing()}
    assert names["worldbank"] == "no key needed"


def test_parse_gives_point_in_time_rows():
    now = datetime(2027, 1, 1, 10)
    rows = worldbank.parse("NY.GDP.MKTP.KD.ZG", "IND", PAYLOAD, now)
    assert [(r.as_of_date.year, r.value) for r in rows] == [(2025, 7.8), (2024, 7.2)]
    assert rows[0].published_at == datetime(2026, 12, 16) and rows[0].ingested_at == now
    assert worldbank.parse("X", "IND", [{"message": "bad"}]) == []


def test_keep_adds_only_changes_and_as_of_sees_the_past(tmp_path):
    f = tmp_path / "c.duckdb"
    first = worldbank.parse("NY.GDP.MKTP.KD.ZG", "IND", PAYLOAD, datetime(2027, 1, 1))
    assert connectors.keep(first, f) == 2
    assert connectors.keep(worldbank.parse("NY.GDP.MKTP.KD.ZG", "IND", PAYLOAD, datetime(2027, 1, 2)), f) == 0
    revised = [PAYLOAD[0] | {"lastupdated": "2027-02-01"}, [{"date": "2025", "value": 8.1}]]
    assert connectors.keep(worldbank.parse("NY.GDP.MKTP.KD.ZG", "IND", revised, datetime(2027, 2, 2)), f) == 1
    before = {r[2].year: r[3] for r in connectors.as_of("worldbank", "IND", datetime(2027, 1, 15), f)}
    after = {r[2].year: r[3] for r in connectors.as_of("worldbank", "IND", datetime(2027, 3, 1), f)}
    assert before[2025] == 7.8 and after[2025] == 8.1 and after[2024] == 7.2


def test_area_codes():
    assert worldbank.area_code("India") == "IND" and worldbank.area_code("sgp") == "SGP" and worldbank.area_code("nowhere") == ""


def test_services_down_are_reported_not_raised(monkeypatch):
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("NEO4J_HTTP", "http://127.0.0.1:1")
    monkeypatch.setenv("KAFKA_BOOTSTRAP", "127.0.0.1:1")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:secret@127.0.0.1:1/db")
    got = {n: (s, w) for n, s, w in services.check()}
    assert all(s == "down" for s, _ in got.values())
    assert "secret" not in got["PostgreSQL"][1]
