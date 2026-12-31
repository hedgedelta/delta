"""When each row arrived, to 7 decimals of a second."""
import os
import re

import pandas as pd
from test_app import project  # noqa: F401

from hedgedelta import app, corp, db, update
from hedgedelta.storage import Store, read_rows

OLD = 1797663618769697200  # 2026-12-19 12:30:18.7696972 IST; Windows keeps file times to 100 nanoseconds


def test_rows_keep_the_time_they_arrived(tmp_path):
    s = Store(tmp_path)
    s.write(pd.DataFrame({"a": ["1"]}), "x", "k")
    p = s.path("x", "k")
    pd.DataFrame({"a": ["1"]}).to_parquet(p)  # as the running full download writes it: without a time
    os.utime(p, ns=(OLD, OLD))
    assert update.merge(s, pd.DataFrame({"a": ["1", "2"]}), "x", "k", ["a"]) == 1
    one, two = read_rows(p).itertuples()
    assert one.fetched_at.value == OLD and one.fetched_approx and two.fetched_at.value > OLD and not two.fetched_approx
    assert update.merge(s, pd.DataFrame({"a": ["3"]}), "x", "k", ["a"]) == 1
    again = read_rows(p)
    assert again.fetched_at[0].value == OLD and again.fetched_at[1] == two.fetched_at and again.fetched_approx.tolist() == [True, False, False]


def test_a_filing_gets_a_new_time_only_when_it_changes(tmp_path):
    s = Store(tmp_path)
    row = lambda i, title: {**dict.fromkeys(corp.COLS), "category": next(iter(corp.FOLDERS)), "filing_id": i, "filed_at": "2026-01-02 10:00:00", "title": title}  # noqa: E731
    corp.save(s, [row("1", "a"), row("2", "b")])
    p = next(tmp_path.rglob("2026.parquet"))
    before = read_rows(p).set_index("filing_id").fetched_at
    corp.save(s, [row("1", "a"), row("2", "changed"), row("3", "c")])
    after = read_rows(p).set_index("filing_id").fetched_at
    assert after["1"] == before["1"] and after["2"] > before["2"] and len(after) == 3


def test_times_in_the_database_and_on_the_screen(project, capsys):  # noqa: F811
    s = Store(project / "data")
    deal = {"BD_DT_DATE": ["18-DEC-2026"], "BD_SYMBOL": ["TCS"], "BD_SCRIP_NAME": ["Tata"], "BD_CLIENT_NAME": ["FUND"], "BD_BUY_SELL": ["BUY"], "BD_QTY_TRD": [8600000], "BD_TP_WATP": [10.0]}
    p = s.path("deals/nse_block_deals", "a")
    pd.DataFrame(deal).to_parquet(p)
    os.utime(p, ns=(OLD, OLD))
    s.write(pd.DataFrame({"symbol": ["TCS"], "isin": ["INE467B01029"], "series": ["EQ"], "exchange": ["NSE"], "date": ["2026-12-18"], **{k: [1.0] for k in ("open", "high", "low", "close", "volume")}}), "prices/nse/2026", "20261218")
    db.sync(s)
    assert app.main(["sql", "SELECT epoch_ns(fetched_at)::VARCHAR AS t, fetched_approx, typeof(fetched_at) AS k FROM deals"]) == 0
    text = capsys.readouterr().out
    assert str(OLD) in text and "TIMESTAMP_NS" in text and "yes" in text
    assert app.main(["export", "deals"]) == 0 and "2026-12-19 12:30:18.7696972 IST" in capsys.readouterr().out
    assert app.main(["export", "daily_prices", "--columns", "close,fetched_at,fetched_approx"]) == 0
    text = capsys.readouterr().out
    assert re.search(r"20\d\d-\d\d-\d\d \d\d:\d\d:\d\d\.\d{7} IST +no", text)
    res = app.lookup("SELECT client_name, " + db.TIMES + " FROM deals", [])
    assert res.cols == ["client_name"] and res.rows == [("FUND",)] and res.fetched.startswith("Fetched 2026-12-19 12:30:18.7696972 IST. Approximate")
    with app.connect() as con:
        assert con.execute("SELECT count(*) FROM fetch_times WHERE part = 'NSE 2026-12-18'").fetchall() == [(1,)]
    d = db.Database(s)
    assert all(dup == 0 for _, dup, _ in d.check().values())
    d.con.close()


def test_headlines_stay_out_of_research(project, monkeypatch, capsys):  # noqa: F811
    from hedgedelta import live, shell, tables

    monkeypatch.setattr(live.news, "fetch", lambda q: pd.DataFrame({"title": ["Tata Consultancy wins"], "link": ["http://x/1"], "published": [pd.Timestamp.now(tz="UTC")], "source": ["Paper"]}))
    assert app.main(["news", "TCS"]) == 0
    text = capsys.readouterr().out
    assert "Tata Consultancy wins" in text and "Google" not in text and "for reading only" not in text
    assert app.main(["news", "TCS", "--csv", "n.csv"]) == 1 and "This list is for reading" in capsys.readouterr().err
    assert app.main(["news"]) == 1
    assert "news" not in tables.ALL and "news" not in update.DATASETS and "news" not in update.RUN and not shell.savable(["news", "TCS"])
    s = Store(project / "data")
    s.write(pd.DataFrame({"symbol": ["TCS"], "title": ["old"], "link": ["l"], "published": [pd.Timestamp.now(tz="UTC")], "source": ["P"]}), "news/google", "TCS")  # from the last step of the full download
    db.sync(s)
    with app.connect() as con:
        assert not con.execute("SELECT 1 FROM duckdb_tables() WHERE table_name = 'news'").fetchall()
        assert not con.execute("SELECT 1 FROM events WHERE kind = 'news'").fetchall()
