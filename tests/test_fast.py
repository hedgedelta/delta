"""What makes delta quick: libraries loaded late, data fetched ahead, counts kept."""
import json
import subprocess
import sys
from datetime import date, datetime, timedelta

from test_app import people, project  # noqa: F401

from hedgedelta import app, live, system, warm


def test_delta_opens_without_the_large_libraries():
    code = "import sys, hedgedelta.app, hedgedelta.shell; print([m for m in ('pandas', 'numpy', 'pyarrow', 'requests', 'feedparser', 'yfinance', 'pypdf', 'nse', 'bse') if m in sys.modules])"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=system.environment())
    assert r.stdout.strip() == "[]", r.stderr


def test_a_recent_copy_is_shown_without_asking(tmp_path):
    cache, day = tmp_path / "live" / "_cache", date.today() - timedelta(days=30)
    cache.mkdir(parents=True)
    book = {"filings/TCS": {"from": str(day), "at": (datetime.now() - timedelta(minutes=3)).isoformat()}, "headlines/TCS": {"from": str(day), "at": (datetime.now() - timedelta(hours=3)).isoformat()}}
    (cache / "fetched.json").write_text(json.dumps(book))
    assert live.fresh(tmp_path, ["filings"], "TCS", day) is None  # nothing to read it from
    (tmp_path / "live" / "market.duckdb").touch()
    assert "Saved copy" in live.fresh(tmp_path, ["filings"], "TCS", day)["filings"]
    assert all(live.fresh(tmp_path, k, t, d) is None for k, t, d in ((["filings", "news"], "TCS", day), (["filings"], "INFY", day), (["filings"], "TCS", day - timedelta(days=1))))


def test_fetched_ahead_for_the_open_company_only(tmp_path, monkeypatch):
    cache, done = tmp_path / "data" / "live" / "_cache", []
    cache.mkdir(parents=True)
    (cache / "warm.txt").write_text("TCS")
    monkeypatch.setattr(app, "PROJECT", tmp_path)
    monkeypatch.setattr(warm.os, "nice", lambda n: 0, raising=False)  # Windows has none

    def got(kinds, ticker, start):
        done.append((kinds[0], ticker))
        if len(done) == 2:
            (cache / "warm.txt").write_text("INFY")

    monkeypatch.setattr(app, "live_data", got)
    warm.main("TCS", tmp_path / "data")
    assert done == [("financials", "TCS"), ("filings", "TCS")]


def test_cache_command(people, project, capsys):  # noqa: F811
    home = project / "data" / "live"
    (home / "_cache" / "nse").mkdir(parents=True, exist_ok=True)
    (home / "x").mkdir(exist_ok=True)
    (home / "x" / "y.parquet").write_bytes(b"0" * 2_000_000)
    assert people("root", "test-root", argv=["cache"]) == 0 and "2.0 MB" in capsys.readouterr().out.replace("\n", " ")
    assert people("root", "test-root", argv=["cache", "clear"]) == 0 and not (home / "x").exists()
    assert people("sagnik", "test-sagnik", argv=["cache", "clear"]) == 1


def test_counts_are_kept_until_the_database_changes(project):  # noqa: F811
    app.load_files()
    with app.connect() as con:
        first = app.counts(con)
        p = app.data() / "_cache" / "status_counts.json"
        kept = json.loads(p.read_text())
        kept["rows"][0][1] = 777
        p.write_text(json.dumps(kept))
        assert app.counts(con)[0][0][1] == 777
        p.write_text(json.dumps({**kept, "of": [1, 2]}))
        assert app.counts(con)[0] == first[0]


def test_waiting_says_loading():
    """Every wait shows the same word, without naming a source."""
    import re
    from pathlib import Path

    from hedgedelta import app

    said = [x for f in Path(app.__file__).parent.glob("*.py") for x in re.findall(r"err\.status\((.*)", f.read_text())]
    assert said == ['"Loading…", spinner_style=LIME)']
    assert app.loading().status == "Loading…"


def test_waiting_says_how_far_it_is(tmp_path, monkeypatch):
    from hedgedelta import app, live, waiting

    waiting.step(1, 2, "nobody waits")
    assert waiting.text() == "Loading…"
    with app.loading() as a:
        waiting.step(2, 5, "filings")
        with app.loading():  # one inside the other goes on in the same line
            waiting.part(3, 26, "year")
        assert a.status == "Loading 2 of 5: filings  (year 3 of 26)"
        waiting.step(3, 5, "deals")
        assert a.status == "Loading 3 of 5: deals"
    assert waiting.text() == "Loading…"

    # every source counts once, and the database at the end; what does not apply to the company does not
    (tmp_path / "universe").mkdir()
    (tmp_path / "universe" / "companies.parquet").write_bytes(b"x")
    seen = []
    ask = lambda *x: seen.append(waiting.text())  # noqa: E731
    monkeypatch.setattr(live, "SOURCES", {"filings": [("NSE", "nse", ask), ("BSE", "bse", ask)], "deals": [("BSE", None, ask)]})
    monkeypatch.setattr(live.db, "sync", lambda store: seen.append(waiting.text()) or {})
    with app.loading():
        live.get(tmp_path, ["filings", "deals"], "X", {"name": "X", "nse": None, "bse": "500001"}, live.date.today())
    assert seen == ["Loading 1 of 3: filings", "Loading 2 of 3: deals of the market", "Loading 3 of 3: putting it into the database"]


def test_screens_say_how_far_the_download_is(tmp_path, monkeypatch):
    from hedgedelta import app

    monkeypatch.setattr(app, "PROJECT", tmp_path)
    (tmp_path / "data" / "_cache").mkdir(parents=True)
    monkeypatch.setattr(app, "download_pids", lambda: [1])
    monkeypatch.setattr(app, "read_log", lambda: "##### 2026-12-20 00:00:00 START universe\n##### 2026-12-20 00:01:00 END universe exit=0\n##### 2026-12-20 00:02:34 START financials --from 2018-01-01\nfinancials:  17%|#7        | 920/5300 [11:16:14<12:13:26, 10.05s/co]")
    assert app.still_coming() == "financial statements, step 5 of 6: 920 of 5,300"
    monkeypatch.setattr(app, "ready", lambda: False)
    assert "Not here yet. Still downloading: financial statements" in "".join(str(x) for x in app.section("Results", app.Found(["A"], [], None, tmp_path / "x"), "None found."))
    monkeypatch.setattr(app, "download_pids", lambda: [])
    assert app.still_coming() == ""
