"""Offline tests for the database loader (no network)."""
import os

import pandas as pd

from hedgedelta import db
from hedgedelta.storage import Store


def _price(symbol, isin, day, close, series="EQ"):
    return {"date": day, "exchange": "NSE", "symbol": symbol, "bse_code": None, "isin": isin, "series": series, "open": close, "high": close,
            "low": close, "close": close, "last": close, "prev_close": close, "volume": 10, "turnover": 1.0, "trades": 1}


def _store(tmp_path):
    s = Store(tmp_path)
    s.write(pd.DataFrame({"nse_symbol": ["AAA", None], "name": ["Aaa Ltd", None], "isin": ["INE000A01011", "INE000B01019"], "bse_code": ["500001", "500002"],
                          "bse_symbol": ["AAA", "AAA"], "bse_name": ["Aaa", "Bbb"], "face_value": [10.0, 5.0]}), "universe", "companies")
    s.write(pd.DataFrame([_price("AAA", "INE000A01011", "2026-01-01", 100.0), _price("AAA", "INE000A01011", "2026-01-01", 101.0, "BL"),
                          _price("OLD", "INE000C01017", "2026-01-01", 5.0), _price("SGBJUL28IV", "IN0020200146", "2026-01-01", 5.0, "GB"), _price("AAA", "INE000A07011", "2026-01-01", 1000.0, "N1"),
                          _price("AAA", "INE000A07029", "2026-01-01", 900.0, "N2"), _price("EMBASSY", "INE041025011", "2026-01-01", 400.0, "RR")]), "prices/nse/2026", "20260101")
    s.write(pd.DataFrame([_price("AAA", "INE000A01029", "2026-01-02", 50.0), _price("NEW", "INE000C01017", "2026-01-02", 6.0)]), "prices/nse/2026", "20260102")
    s.write(pd.DataFrame({"symbol": ["AAA"], "isin": ["INE000A01011"], "comp": ["Aaa Ltd"], "exDate": ["02-Jan-2026"], "recDate": ["02-Jan-2026"],
                          "subject": ["Bonus 1:1"]}), "actions/nse", "x")
    deal = {"BD_DT_DATE": "01-JAN-2026", "BD_SYMBOL": "AAA", "BD_SCRIP_NAME": "Aaa", "BD_CLIENT_NAME": "FUND", "BD_BUY_SELL": "BUY", "BD_QTY_TRD": 5, "BD_TP_WATP": 99.5, "BD_REMARKS": "-"}
    s.write(pd.DataFrame([deal, deal]), "deals/nse_block_deals", "x")
    return s


def test_load_is_idempotent_and_linked(tmp_path):
    s = _store(tmp_path)
    first = db.sync(s)
    assert first["daily_prices"] == 8 and first["deals"] == 1
    assert not any(db.sync(s).values())
    os.utime(s.path("prices/nse/2026", "20260101"))  # a changed file is replaced, not added again
    assert not any(db.sync(s).values())
    d = db.Database(s)
    assert all(dup == 0 and orphan == 0 for _, dup, orphan in d.check().values())
    q = lambda x: d.con.execute(x).fetchall()  # noqa: E731
    assert q("SELECT ticker FROM companies ORDER BY 1") == [("AAA",), ("AAA-N1",), ("AAA-N2",), ("AAA.BO",), ("EMBASSY",), ("NEW",), ("SGBJUL28IV",)]  # OLD was renamed to NEW
    assert q("SELECT instrument_type, issued, maturity FROM companies WHERE ticker = 'SGBJUL28IV'") == [("SGB", "2020-07", "2028-07")]
    assert q("SELECT instrument_type, issuer_ticker FROM companies WHERE ticker IN ('AAA', 'AAA-N1', 'EMBASSY') ORDER BY ticker") == [("Equity", None), ("Bond/NCD", "AAA"), ("REIT", None)]
    assert q("SELECT close FROM daily_prices WHERE ticker = 'AAA-N1'") == [(1000.0,)]  # a bond under the share's symbol keeps its own prices
    assert q("SELECT close FROM daily_prices WHERE ticker = 'AAA' ORDER BY date") == [(100.0,), (50.0,)]
    assert q("SELECT adj_close FROM daily_prices_adjusted WHERE ticker = 'AAA' ORDER BY date") == [(50.0,), (50.0,)]
    assert q("SELECT times_reported FROM deals") == [(2,)]


def test_new_ticker_moves_the_history(tmp_path):
    s = _store(tmp_path)
    db.sync(s)
    u = pd.read_parquet(s.path("universe", "companies"))
    u.loc[0, "nse_symbol"] = "AAANEW"
    s.write(u, "universe", "companies")
    db.sync(s)
    d = db.Database(s)
    assert d.con.execute("SELECT count(*) FROM daily_prices WHERE ticker = 'AAANEW'").fetchall() == [(2,)]
    assert d.con.execute("SELECT DISTINCT ticker FROM deals").fetchall() == [("AAANEW",)]


def test_special_windows_never_replace_the_main_price(tmp_path):
    s = _store(tmp_path)
    row = {**_price("Aaa", None, "2026-01-01", 100.0, "A"), "exchange": "BSE", "bse_code": "500001"}
    s.write(pd.DataFrame([row, {**row, "bse_code": "600001", "close": 130.0, "volume": 9999}]), "prices/bse/2026", "20260101")
    db.sync(s)
    d = db.Database(s)
    assert d.con.execute("SELECT ticker, close FROM daily_prices WHERE exchange = 'BSE'").fetchall() == [("AAA", 100.0)]


def test_terms_from_symbols():
    from hedgedelta.instruments import kind, terms

    assert terms("SGB", "SGBOC28VII", None)["maturity"] == "2028-10" and terms("SGB", "SGBDEC2513", None)["maturity"] == "2025-12"
    assert kind("INF204KB14I2", "EQ", "NIFTYBEES", None) == "ETF" and kind("INE053F07AB5", "N7", "IRFC", None) == "Bond/NCD"


def test_fast_tables_follow_the_prices(tmp_path):
    """Returns without false jumps on splits, mergers of shares and ETF splits, and the same after an update as after a rebuild."""
    import duckdb

    from hedgedelta.db import Database
    from hedgedelta.storage import Store

    store = Store(tmp_path / "data")
    store.write(pd.DataFrame({"nse_symbol": ["AAA", "BBB"], "bse_code": [None, None], "isin": ["INE001A01011", "INE002A01019"], "name": ["A", "B"], "bse_symbol": [None, None], "bse_name": [None, None]}), "universe", "companies")

    def day(d, a, b, e):
        rows = [(s, i, p) for s, i, p in (("AAA", "INE001A01011", a), ("BBB", "INE002A01019", b), ("EEE", "INF001A01019", e))]
        store.write(pd.DataFrame([{"date": d, "exchange": "NSE", "symbol": s, "bse_code": None, "isin": i, "series": "EQ", "open": p, "high": p, "low": p, "close": p, "last": p,
                                   "prev_close": p, "volume": 100, "turnover": p * 100, "trades": 1, "deliv_qty": 50, "deliv_pct": 50.0} for s, i, p in rows]), f"prices/nse/{d[:4]}", d.replace("-", ""))

    day("2024-01-01", 100.0, 5.0, 200.0)
    day("2024-01-02", 51.0, 50.0, 20.2)
    store.write(pd.DataFrame([{"symbol": "AAA", "subject": "Fv Splt Frm Rs 10 To Rs 5", "exDate": "02-Jan-2024", "isin": "INE001A01011", "comp": "A", "recDate": "-"},
                              {"symbol": "BBB", "subject": "Consolidation of Shares", "exDate": "02-Jan-2024", "isin": "INE002A01019", "comp": "B", "recDate": "-"}]), "actions/nse", "x")

    def rows(path=None):
        d = Database(store, path)
        d.load_all()
        out = d.con.execute("SELECT ticker, date, round(ret::DOUBLE, 3), gap_days FROM returns ORDER BY 1, 2").fetchall(), d.con.execute("SELECT * FROM latest ORDER BY ticker").fetchall()
        d.con.close()
        return out

    got, latest = rows()
    assert {r[0]: r[2] for r in got if r[2] is not None} == {"AAA": 0.02, "BBB": 0.0, "EEE": 0.01}
    assert len(latest) == 3
    day("2024-01-03", 52.0, 49.0, 20.0)
    assert len(rows()[0]) == 9
    assert rows() == rows(tmp_path / "again.duckdb")
