from datetime import date, datetime

import duckdb
import pytest

from hedgedelta import valuation as v


def test_dcf_matches_a_hand_worked_example():
    d = v.dcf(100, 0.10, 0.10, 2, 0.0, debt=200, cash=50, shares=10)
    assert d["flows"] == pytest.approx([110, 121])
    assert d["present"] == pytest.approx([100, 100])
    assert d["terminal"] == pytest.approx(1210)          # 121 x 1 / (0.10 - 0)
    assert d["terminal_present"] == pytest.approx(1000)  # 1210 / 1.1^2
    assert d["enterprise"] == pytest.approx(1200)
    assert d["equity"] == pytest.approx(1050)
    assert d["per_share"] == pytest.approx(105)


def test_wacc_and_cost_of_equity():
    assert v.cost_of_equity(0.07, 1.2, 0.05) == pytest.approx(0.13)
    assert v.wacc(600, 400, 0.12, 0.10, 0.25) == pytest.approx(0.102)
    with pytest.raises(ValueError):
        v.wacc(0, 0, 0.1, 0.1, 0.25)


def test_terminal_growth_must_stay_below_the_rate():
    with pytest.raises(ValueError):
        v.terminal_value(100, 0.05, 0.05)


def _db():
    con = duckdb.connect()
    con.execute("""CREATE TABLE financial_statements (ticker VARCHAR, nature VARCHAR, period_end DATE, months INT, source_file VARCHAR, filed_at TIMESTAMP,
                   operating_cash_flow DOUBLE, depreciation DOUBLE, borrowings_current DOUBLE, borrowings_noncurrent DOUBLE, cash DOUBLE, paid_up_equity DOUBLE)""")
    con.execute("CREATE TABLE companies (ticker VARCHAR, face_value DOUBLE)")
    con.execute("CREATE TABLE daily_prices (ticker VARCHAR, date DATE, close DOUBLE)")
    con.execute("INSERT INTO companies VALUES ('ABC', 10)")
    con.execute("INSERT INTO financial_statements VALUES ('ABC','Consolidated','2024-03-31',12,'a.xml','2024-05-10',120,20,50,50,30,1000)")
    con.execute("INSERT INTO financial_statements VALUES ('ABC','Consolidated','2025-03-31',12,'b.xml','2025-05-12',220,20,50,50,30,1000)")
    con.execute("INSERT INTO daily_prices VALUES ('ABC','2024-12-31',500), ('ABC','2025-12-31',800)")
    return con


def test_from_db_uses_only_what_was_filed_by_the_date():
    con = _db()
    early = v.from_db(con, "ABC", date(2025, 1, 15), wacc=0.12)
    late = v.from_db(con, "ABC", date(2026, 1, 15), wacc=0.12)
    assert early.fcf0 == 100 and late.fcf0 == 200        # operating cash flow less depreciation
    assert early.price == 500 and late.price == 800      # the last close by then
    assert early.assumptions["shares"] == 100            # paid-up equity 1000 / face value 10
    assert "filed 10 May 2024" in early.sources[0] and "a.xml" in early.sources[0]
    same = v.dcf(100, 0.12, v.DEFAULTS["growth"], 5, v.DEFAULTS["terminal_growth"], 100, 30, 100)
    assert early.per_share == pytest.approx(same["per_share"])


def test_from_db_refuses_before_any_filing():
    with pytest.raises(LookupError):
        v.from_db(_db(), "ABC", date(2024, 1, 1))
