"""The NSE filing pages and the BSE pages of a company."""
from datetime import date

import pandas as pd
import pytest

from hedgedelta import app, db, more, offers, sections, shell
from hedgedelta.storage import Store

CO = {"nse": "TCS", "bse": "532540", "isin": "INE467B01029", "name": "Tata"}


def test_bse_failure_is_not_none(monkeypatch):
    """BSE says {} when it failed and an empty table when there is nothing: only the second means none."""
    class Web:
        api_url, answers = "https://bse.example", iter([{}, {"Table": []}, {}, {}, {}])

        def __init__(self):
            self.session = self

        def get(self, *a, **k):
            return type("R", (), {"raise_for_status": lambda s: None, "json": lambda s, x=next(self.answers): x})()

    monkeypatch.setattr(more.time, "sleep", lambda s: None)
    c = type("C", (), {"bse": Web()})()
    assert more.table(more.bse(c, "Pledges")) == []  # the second try answered: none
    with pytest.raises(more.NoAnswer):
        more.bse(c, "Pledges")
    assert more.together(lambda: [{"x": 1}], lambda: [{"x": 2}]) == [{"x": 1}, {"x": 2}]

    def bad():
        raise more.NoAnswer("BSE did not answer", [{"x": 3}])

    with pytest.raises(more.NoAnswer) as e:
        more.together(lambda: [{"x": 1}], bad, lambda: [{"x": 2}])
    assert [r["x"] for r in e.value.rows] == [1, 3, 2]  # what did come is kept


def test_saving_twice_adds_nothing(tmp_path):
    s = Store(tmp_path)
    row = {"id": "a1", "symbol": "TCS", "bse": "532540", "summary": "Said by NSE", "announced_at": pd.Timestamp("2026-12-18 10:00")}
    assert more.save(s, "announcement_summaries", [row], "co_01") == 1
    assert more.save(s, "announcement_summaries", [dict(row)], "co_01") == 0
    assert len(s.read("more/announcement_summaries", "co_01.parquet")) == 1


def test_failed_answer_keeps_what_came(tmp_path, monkeypatch):
    def half(c, co, today):
        raise more.NoAnswer("BSE did not answer", [{"id": "p1", "bse": co["bse"], "report": "Annual report"}])

    k = more.KINDS["bse_reports"]
    monkeypatch.setitem(more.KINDS, "bse_reports", k._replace(one=[("BSE", "bse", half)]) if hasattr(k, "_replace") else __import__("dataclasses").replace(k, one=[("BSE", "bse", half)]))
    with pytest.raises(more.NoAnswer):
        more.fetch_one(None, Store(tmp_path), "bse_reports", CO, date(2026, 12, 19))
    files = list((tmp_path / "more" / "bse_reports").glob("*.parquet"))
    assert len(files) == 1 and len(pd.read_parquet(files[0])) == 1


def test_no_personal_columns():
    for name, k in more.KINDS.items():
        if name != "company_details":
            assert not {"pan", "address", "phone", "din", "email"} & {c.split()[0].lower() for c in k.cols.split(",") if c.strip()}, name


def test_every_kind_has_a_table_and_a_screen(tmp_path):
    d = db.Database(Store(tmp_path))
    d.con.execute("INSERT INTO companies (ticker, company_name, bse_code, nse_symbol) VALUES ('TCS', 'Tata', '532540', 'TCS')")
    for key, (label, live, sql, when, _) in {**sections.ALL, **sections.BSE}.items():
        if live in more.KINDS:
            got = d.con.execute(sql.replace("@T", app.TIMES if hasattr(app, "TIMES") else sections.TIMES), ["TCS"])
            assert when in [c[0] for c in got.description], key
    for t in (*more.KINDS, "offer_documents", "offer_document_text"):
        assert t in app.TABLES and d.con.execute(f"SELECT count(*) FROM {t}").fetchall() == [(0,)]
    d.con.close()


def test_bse_menu_and_offer_words(monkeypatch):
    shown = [n for _, ns in shell.BSE_GROUPS for n in ns]
    assert sorted(shown) == sorted(shell.BSE)
    assert sorted(n for _, ns in shell.PAPER_GROUPS for n in ns) == sorted(shell.PAPERS)
    monkeypatch.setattr(shell.State, "ticker", "SWIGGY")
    assert shell.offer_words("read 2 35") == ["filings", "SWIGGY", "--type", "offer", "--read", "2", "--page", "35"]
    assert shell.offer_words('search "risk factors"')[-2:] == ["--find", "risk factors"]
    assert shell.offer_words("4 all") is None
    p = app.parser()
    assert p.parse_args(["bse", "TCS", "--type", "pledges"]).type == "pledges"
    assert p.parse_args(["filings", "TCS", "--type", "calendar"]).type == "calendar"


def test_zip_bomb_is_refused(monkeypatch):
    import io
    import zipfile

    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a.pdf", b"0" * 1000)
    assert offers.pdfs(b.getvalue()) == [b"0" * 1000]
    monkeypatch.setattr(offers, "UNPACKED", 10)
    with pytest.raises(offers.Unreadable):
        offers.pdfs(b.getvalue())
    with pytest.raises(offers.Unreadable):
        offers.pages(b"not a pdf")


def test_offer_text_into_the_database_once(tmp_path):
    s = Store(tmp_path)
    s.write(pd.DataFrame({"doc_id": "d1", "page": [1, 2], "text": ["risk", "factors"], "ticker": "SWIGGY"}), "offers", "d1")
    d = db.Database(s)
    offers.load(d)
    offers.load(d)
    assert d.con.execute("SELECT count(*) FROM offer_document_text").fetchall() == [(2,)]
    d.con.close()


def test_names_and_the_line_of_the_ai_summary():
    for key in sections.BSE:
        assert sections.bse_kind(key) == key
    for key in sections.ALL:
        assert sections.kind(key) == key
    app.LINKS.clear()
    got = next(iter(app.items([("2026-12-18", "NSE", "Updates", "Signed a\ncontract\nAI summary by NSE: It signed", "https://x.example/a.pdf")])))
    assert "Signed a contract\nAI summary by NSE: It signed" in str(got.renderables[1].renderable)
