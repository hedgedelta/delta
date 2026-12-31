"""Offline tests for the incremental update (no network)."""
from datetime import date

import pandas as pd

from hedgedelta import update
from hedgedelta.storage import Store


def test_merge_adds_only_new_rows(tmp_path):
    s = Store(tmp_path)
    s.write(pd.DataFrame({"seq_id": ["1", "2"], "t": ["a", None]}), "f/x", "TCS")
    new = pd.DataFrame({"seq_id": ["2", "3", "3"], "t": ["b", "c", "c"]})
    assert update.merge(s, new, "f/x", "TCS", ["seq_id"]) == 1
    assert update.merge(s, new, "f/x", "TCS", ["seq_id"]) == 0
    df = s.read("f/x")
    assert list(df.seq_id) == ["1", "2", "3"] and df.t.isna().sum() == 1
    assert s.exists("f/x", "TCS")


def test_new_company_stays_open_for_backfill(tmp_path):
    s = Store(tmp_path)
    update.merge(s, pd.DataFrame({"id": ["1"]}), "f/x", "NEW", ["id"])
    update.merge(s, pd.DataFrame({"id": ["2"]}), "f/x", "NEW", ["id"])
    assert len(s.read("f/x")) == 2 and not s.exists("f/x", "NEW")
    s.write(pd.DataFrame({"id": ["0", "1", "2"]}), "f/x", "NEW")
    assert s.exists("f/x", "NEW")


def test_market_rows_keep_genuine_repeats(tmp_path):
    s = Store(tmp_path)
    s.write(pd.DataFrame({"d": ["1"], "q": [5]}), "deals/x", "20260101_20260331")
    new = pd.DataFrame({"d": ["1", "1", "2"], "q": [5.0, 5.0, 7.0]})
    assert update.add_missing_rows(s, new, "deals/x", 2026) == 2
    assert update.add_missing_rows(s, new, "deals/x", 2026) == 0


def test_window(tmp_path):
    s, today = Store(tmp_path), date(2026, 12, 20)
    st = {"filings": {"last_success": "2026-12-15T19:30:00"}}
    assert update.window_start(s, {}, "filings", today, None) == date(2026, 12, 13)
    assert update.window_start(s, st, "filings", today, None) == date(2026, 12, 13)
    assert update.window_start(s, st, "filings", today, 1) == date(2026, 12, 15)


def test_does_nothing_while_the_full_download_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(update, "PROJECT", tmp_path.resolve())
    monkeypatch.setattr(update, "backfill_running", lambda: True)
    s = Store(tmp_path / "data")
    assert update.run(None, s)  # would fail on the missing client if it tried to fetch
    assert update.load_state(s) == {}


def _project(tmp_path, monkeypatch, log_end):
    root = tmp_path.resolve()
    (root / "logs").mkdir()
    (root / "logs" / "full_run.log").write_text(f"##### 2026-12-19 11:51:17 START universe\n{log_end}\n")
    monkeypatch.setattr(update, "PROJECT", root)
    monkeypatch.setattr(update, "backfill_running", lambda: False)
    calls = []
    monkeypatch.setattr(update, "RUN", {n: lambda *a, n=n: calls.append(n) or 0 for n in update.DATASETS})
    for m in ("prices", "actions", "deals", "financials", "filings"):
        monkeypatch.setattr(getattr(update, m), "collect", lambda *a, m=m: calls.append((m, a[-1])))
    monkeypatch.setattr("hedgedelta.db.sync", lambda s, rebuild=False: calls.append("db"))
    return Store(root / "data"), calls


def test_interrupted_download_blocks_updates(tmp_path, monkeypatch):
    s, calls = _project(tmp_path, monkeypatch, "NSE bhavcopy: 47%")
    assert update.run(None, s) and calls == []


def test_first_full_run_retries_once_then_builds_database(tmp_path, monkeypatch):
    s, calls = _project(tmp_path, monkeypatch, "##### 2026-12-21 20:00:00 ALL STEPS FINISHED")
    update.run(None, s, only=["filings", "deals"])  # the 30-minute job does not retry
    assert calls == ["filings", "deals", "db"]
    calls.clear()
    update.run(None, s)
    assert calls[-1] == "db" and calls[-6] == ("prices", date(2026, 12, 19)) and len(calls) == len(update.DATASETS) + 6
    calls.clear()
    update.run(None, s)
    assert calls == [*update.DATASETS, "db"]


def test_only_one_update_at_a_time(tmp_path):
    s = Store(tmp_path)
    held = update._lock(s)
    assert held and update._lock(s, wait=-1) is None
    held.close()
    assert update._lock(s)


class _Feed:
    """Stands in for both exchanges: 120 BSE rows, newest first, 50 a page."""

    def __init__(self):
        self.nse = self.bse = self
        self.ids, self.pages, self.fail = list(range(120, 0, -1)), 0, False

    def announcements(self, index=None, page_no=None, **kw):
        if index:
            return [{"seq_id": "n1", "symbol": "AAA"}] if index == "equities" else []
        self.pages += 1
        if self.fail:
            return {}
        rows = [{"NEWSID": f"b{i}", "SCRIP_CD": 500001, "ATTACHMENTNAME": None} for i in self.ids[(page_no - 1) * 50:page_no * 50]]
        return {"Table": rows, "Table1": [{"ROWCNT": len(self.ids)}]}


def test_quick_run_stops_at_known_rows(tmp_path):
    s, f = Store(tmp_path), _Feed()
    today = date.today()
    assert update._announcements(f, s, today, today, {}) == 121 and f.pages == 3
    f.pages = 0
    assert update._announcements(f, s, today, today, {}) == 0 and f.pages == 1
    f.ids, f.pages = [123, 122, 121, *f.ids], 0
    assert update._announcements(f, s, today, today, {}) == 3 and f.pages == 2
    f.fail = True
    assert not update.run_quick(f, s)  # an empty reply is an error, not "no news"
    assert "announcements" not in update.load_state(s)


def test_quick_run_does_not_wait(tmp_path):
    s = Store(tmp_path)
    held = update._lock(s)
    assert update.run_quick(None, s)
    held.close()
