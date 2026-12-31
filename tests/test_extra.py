from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from hedgedelta import extra, update
from hedgedelta.storage import Store


def test_month_fetches_only_missing_days(tmp_path, monkeypatch):
    store, asked = Store(tmp_path), []

    def day(c, d):
        asked.append(d)
        if d.day == 2:
            raise extra.NoFile("holiday")
        return pd.DataFrame({"symbol": ["A", "A"], "kind": ["FUT", "CE"], "expiry": d, "strike": [0.0, 5.0], "date": d})

    monkeypatch.setitem(extra.MARKETS, "fno", (day, date(2000, 6, 1), ["symbol", "date"]))
    n = extra.month(None, store, "fno", "202401")
    assert n == 2 * (len(asked) - 1) and all(d.weekday() < 5 for d in asked)
    for k, kind in (("futures", "FUT"), ("options", "CE")):
        df = pd.read_parquet(tmp_path / "fno" / k / "2024" / "202401.parquet")
        assert set(df["kind"]) == {kind} and len(df) == len(asked) - 1
    asked.clear()
    assert extra.month(None, store, "fno", "202401") == 0 and not asked


def test_old_symbols_follow_renames(tmp_path, monkeypatch):
    store = Store(tmp_path)
    old = [("INFOSYSTCH", "2005-01-03"), ("INFOSYSTCH", "2011-06-20"), ("GONE", "2001-01-03"), ("BACK", "2000-01-03"), ("MOVED", "2003-01-03"), ("TAKEN", "2002-01-03")]
    store.write(pd.DataFrame(old, columns=["symbol", "date"]), "prices/nse_old/2005", "x")
    store.write(pd.DataFrame([("INFY", "INE009A01021", "2011-07-01"), ("BACK", "INE111A01011", "2012-01-02"), ("TAKEN", "INE222A01011", "2012-01-02")], columns=["symbol", "isin", "date"]), "prices/nse/2011", "x")
    monkeypatch.setattr(extra, "_get", lambda c, u: b"Infosys Ltd,INFOSYSTCH,INFY,29-JUN-2011\nMoved Ltd,MOVED,NEWNAME,10-JAN-2003\nTaken Ltd,TAKEN,TOOK,10-JAN-2002\nOther,X,TOOK,10-JAN-2001\n")
    extra.old_symbols(None, store, "all")
    r = {s: (i, u) for s, i, u in pd.read_parquet(tmp_path / "universe" / "old_symbols.parquet")[["symbol", "isin", "use"]].astype(object).where(lambda x: x.notna(), None).itertuples(index=False)}
    assert r["INFOSYSTCH"] == ("INE009A01021", "INFY")
    assert r["BACK"][0] == "INE111A01011"  # came back after years
    assert r["GONE"] == (None, "GONE") and r["MOVED"] == (None, "NEWNAME")
    assert r["TAKEN"] == (None, "TOOK")  # not the company that has TAKEN today


def test_queue_resumes_and_retries(tmp_path, monkeypatch):
    store, calls = Store(tmp_path), []
    for k in ("load", "evening"):
        monkeypatch.setattr(extra, k, lambda *a, **k: None)
    monkeypatch.setattr(extra.time, "sleep", lambda s: None)

    def one(c, s, key):
        calls.append(key)
        if key == "b" and calls.count("b") < 2:
            raise ConnectionError("no answer")
        if key == "c":
            raise extra.NoFile(key)

    tasks = [("A", "t", "Task", lambda s: ["a", "b", "c"], one, 1)]
    q = extra.Queue(store)
    assert extra.work(None, store, q, tasks) and calls == ["a", "b", "c", "b"]
    assert q.state["tasks"]["t"]["done"] == 3
    assert extra.work(None, store, extra.Queue(store), tasks) and len(calls) == 4  # nothing again


def test_low_disk_pauses(tmp_path, monkeypatch):
    q, seen, free = extra.Queue(Store(tmp_path)), [], iter([2e9, 2e9, 2e9, 2e9, 9e9, 9e9, 9e9])
    monkeypatch.setattr(extra, "free", lambda: next(free))
    monkeypatch.setattr(extra.time, "sleep", lambda s: seen.append(q.state["paused"]))
    extra.enough_space(q)
    assert seen and "2.0 GB" in seen[0] and q.state["paused"] is None


def test_scheduled_updates_stand_aside(tmp_path):
    store = Store(tmp_path)
    assert not extra.busy(store)
    f = extra._flock(store)
    assert extra.busy(store)
    assert update.run(SimpleNamespace(), store) is True  # would fail on the empty clients otherwise
    f.close()
    assert not extra.busy(store)


def test_sebi_archive_pages_until_a_short_page(monkeypatch):
    from datetime import date

    from hedgedelta import upcoming

    row = "<tr><td>{d}</td><td><a href='https://www.sebi.gov.in/filings/public-issues/x/{n}.html' title='t'>Firm {n} Limited - DRHP</a></td></tr>"
    pages = ["".join(row.format(d="Oct 01, 2025", n=i) for i in range(25)), "".join(row.format(d="Oct 02, 2025", n=25 + i) for i in range(3))]

    class R:
        def __init__(self, text): self.text = text
        def raise_for_status(self): pass

    class S:
        headers = {}
        def get(self, *a, **k): return R("")
        def post(self, url, data, **k): return R(pages[0] if data["next"] == "s" else pages[1] if data["doDirect"] == "1" else "")

    import requests
    monkeypatch.setattr(requests, "Session", S)
    got = upcoming.sebi_archive(upcoming.DRAFTS, date(2025, 10, 1), date(2025, 10, 31), wait=0)
    assert len(got) == 28 and got[0]["date"] == "2025-10-01" and got[-1]["title"] == "Firm 27 Limited - DRHP"
    assert upcoming.company_of(got[0]["title"]) == "Firm 0 Limited"


def test_a_company_that_applied_to_list_is_found_by_name():
    import duckdb

    from hedgedelta import db, upcoming

    c = duckdb.connect()
    c.execute([s for s in db.SCHEMA.split(";") if "ipo_filings" in s][0])
    c.execute("INSERT INTO ipo_filings (filed, company, title, document, page) VALUES ('2025-10-01', 'Oswal Cables', 'Oswal Cables - DRHP', 'Draft', 'p1'), ('2025-10-02', 'Other Firm', 'x', 'Draft', 'p2')")
    assert [r["page"] for r in upcoming.filed(c, "oswal cables limited")] == ["p1"]
    assert upcoming.filed(c, "nothing like it") == [] and upcoming.filed(duckdb.connect(), "oswal") == []  # no table yet: nothing, not an error
