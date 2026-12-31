"""What NSE answers in place of a list of filings does not stop the full download."""
from datetime import date

import pytest

from hedgedelta import filings
from hedgedelta.storage import Store


class NSE:
    def __init__(self, answers):
        self.answers = answers

    def announcements(self, **k):
        x = self.answers.pop(0)
        if isinstance(x, Exception):
            raise x
        return x

    board_meetings = announcements

    def annual_reports(self, **k):
        return {"data": []}


class C:
    def __init__(self, answers):
        self.nse = NSE(answers)


def test_odd_answers(tmp_path):
    store = Store(tmp_path)
    assert filings.listed({"msg": "No record found"}) == [] and filings.listed([{"a": 1}, "x"]) == [{"a": 1}]
    with pytest.raises(ValueError):
        filings.listed("error")
    filings._nse(C([[{"seq_id": 1, "desc": "x"}], {"msg": "No record found"}]), store, "ABC", date(2018, 1, 1), date(2026, 12, 21), False)
    assert store.exists("filings/nse_announcements", "ABC") and not store.exists("filings/nse_board_meetings", "ABC")


def test_one_company_going_wrong_leaves_the_others(tmp_path, monkeypatch):
    import pandas as pd

    store, seen = Store(tmp_path), []
    monkeypatch.setattr(filings, "_nse", lambda c, s, sym, *a: seen.append(sym) or (1 / 0 if sym == "BAD" else None))
    filings.collect(None, store, pd.DataFrame({"nse_symbol": ["BAD", "GOOD"], "bse_code": [None, None]}), date(2018, 1, 1), date(2026, 12, 21), ("NSE",))
    assert seen == ["BAD", "GOOD"]


def test_this_months_contracts_come_while_the_history_has_not(tmp_path, monkeypatch):
    from hedgedelta import app, db, extra, live, markets

    asked = []
    monkeypatch.setattr(app, "PROJECT", tmp_path)
    monkeypatch.setattr(app, "query", lambda path, sql, params: ([], [(None,)]))
    monkeypatch.setattr(live, "_visitor", lambda store: __import__("contextlib").nullcontext(tmp_path))
    monkeypatch.setattr(extra, "month", lambda c, store, name, key: asked.append((name, key)))
    monkeypatch.setattr(db, "_sync_part", lambda store, table, load: 1)
    assert "This month only" in markets.recent_contracts() and asked and asked[0] == ("fno", f"{date.today():%Y%m}")
    monkeypatch.setattr(app, "query", lambda path, sql, params: ([], [(date.today(),)]))
    assert markets.recent_contracts() is None and len(asked) <= 2  # there already: nothing is fetched


def test_start_fetches_again_only_the_steps_that_failed(monkeypatch, tmp_path):
    from argparse import Namespace

    from hedgedelta import app, system

    log = "##### 2026-12-21 00:00:00 START universe\n##### 2026-12-21 00:01:00 END universe exit=0\n##### 2026-12-21 08:27:23 START filings --from 2018-01-01\n" \
          "##### 2026-12-21 08:39:38 END filings exit=1\n##### 2026-12-21 08:39:38 ALL STEPS FINISHED\n"
    ran = []
    monkeypatch.setattr(app, "read_log", lambda: log)
    monkeypatch.setattr(app, "download_pids", lambda: [])
    monkeypatch.setattr(app, "update_running", lambda: False)
    monkeypatch.setattr(app, "PROJECT", tmp_path)
    monkeypatch.setattr(app.time, "sleep", lambda s: None)
    monkeypatch.setattr(system, "background", lambda cmd, where, *a: ran.append(cmd) or type("P", (), {"poll": lambda self: None})())
    app.cmd_download(Namespace(action="start", yes=True))
    assert ran and ran[0][-2:] == ["hedgedelta.full", "filings"]
