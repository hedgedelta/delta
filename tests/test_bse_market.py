"""BSE as a whole: what one day or month becomes, nothing twice, and the tables."""
import io
import zipfile
from datetime import date

import pytest

from hedgedelta import app, bse_market as m, db, extra, tables
from hedgedelta.storage import Store

FO = "TradDt,BizDt,Sgmt,TckrSymb,XpryDt,StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd\n" \
     "2026-12-17,2026-12-17,FO,SENSEX,2026-12-31,88400.00,CE,SENSEX26DEC88400CE,1,2,0.5,1.5,83586,1.5,200,20,40,1000.5,3\n" \
     "2026-12-17,2026-12-17,FO,SENSEX,2026-12-31,99000.00,CE,SENSEX26DEC99000CE,0,0,0,9.5,83586,9.5,0,0,0,0,0\n"
OLD = "Market Summary Date,Session ID,Series ID,Series Code,Product Type,Product Code,Asset Code,Expiry Date,Strike Price,Option Type (Call/Put),Previous Close Price,Open Price,High Price,Low Price,Close Price,Total Traded Quantity," \
      "Total Traded Value (in Thousands)(absolute),Average Traded Price,No. of Trades,Filler1,Filler2,Open Interest,Underlying Asset Close Price\n15 Jan 2018,0,834139,LUPLJAN2018,SF,LUPLFUT,LUPL,25 Jan 2018,0.00,,921.15,0,0,0,918.10,0,0.00,0,0,0,0,1200,916.55\n"


def zipped(text):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("a.txt", text)
    return b.getvalue()


@pytest.fixture
def site(monkeypatch):
    files = {"/BSEDATA/gross/2026/SCBSEALL1712.zip": zipped("DATE|SCRIP CODE|DELIVERY QTY|DELIVERY VAL|DAY'S VOLUME|DAY'S TURNOVER|DELV. PER.\n17122026|532540|000000050|0000000100|0000000100|0000000200|050.00\n"),
             "/downloads/Margin/MarginTrading_17122026.csv": b"SEBI REPORT\n\nName,ISIN,Qty,Amt\nTCS,INE467B01029,100,2.5\nTotal,,100,2.5\n",
             "/download/BhavCopy/Derivative/BhavCopy_BSE_FO_0_0_0_20261217_F_0000.CSV": FO.encode(), "/download/BhavCopy/Derivative/MS_20180115-01.csv": OLD.encode()}

    def get(c, path):
        if path not in files:
            raise extra.NoFile(path)
        return files[path]

    monkeypatch.setattr(m, "_get", get)


def test_days(site):
    d = m.delivery_day(None, date(2026, 12, 17)).iloc[0]
    assert (d["code"], d["delivered"], d["traded"], d["delivered_pct"]) == ("532540", 50, 100, 50)
    g = m.margin_day(None, date(2026, 12, 17))
    assert list(g["isin"]) == ["INE467B01029"] and g.iloc[0]["financed_lakh"] == 2.5
    f = m.derivatives_day(None, date(2026, 12, 17))
    assert list(f["strike"]) == [88400] and f.iloc[0]["turnover"] == 1000.5 and f.iloc[0]["kind"] == "CE"  # the one nobody holds or trades is left out
    o = m.derivatives_day(None, date(2018, 1, 15)).iloc[0]
    assert (o["kind"], o["symbol"], str(o["expiry"].date()), o["oi"]) == ("FUT", "LUPL", "2018-01-25", 1200)
    with pytest.raises(extra.NoFile):
        m.derivatives_day(None, date(2018, 1, 16))


def test_notices_stay_in_their_month_and_come_once(tmp_path, monkeypatch):
    rows = [{"Notice_No": "20261130-1", "Notice_Date": "2026-11-30T00:00:00", "Subject": "A", "Maker": "someone"}, {"Notice_No": "20261201-1", "Notice_Date": "2026-12-01T00:00:00", "Subject": "B"}]
    monkeypatch.setattr(m, "bse", lambda c, path, **q: {"Table": rows})
    s = Store(tmp_path)
    assert m.notices(None, s, "202611") == 2 and m.notices(None, s, "202612") == 0
    assert sorted(p.name for p in (tmp_path / "bse_notices").rglob("*.parquet")) == ["202611.parquet", "202612.parquet"]
    d = db.Database(s)
    m.load_all(d)
    m.load_all(d)
    assert d.con.execute("SELECT id, subject FROM bse_notices ORDER BY id").fetchall() == [("20261130-1", "A"), ("20261201-1", "B")]
    d.con.close()


def test_tables_and_queue():
    assert all(x[0] in app.TABLES and x[0] in tables.ALL for x in m.TABLES.values())
    names = [n for p, n, *_ in extra.TASKS if p == "E"]
    assert names == ["bse_delivery", "bse_notices", "bse_margin", "bse_short", "bse_indices", "bse_bonds", "bse_derivatives", "bse_filings", "bse_results"]
    assert "".join(dict.fromkeys(p for p, *_ in extra.TASKS)) == "ABECD"


def test_files_with_another_first_line(monkeypatch):
    """28 June 2023 has no names of columns, and 25 April 2024 writes them with another apostrophe."""
    from datetime import date

    rows = ("28 JUN 2023,0,1,SENSEX23JUN62500PE,IO,BSXOPT,BSX,30 JUN 2023,62500.0000,PE,13.8,13.35,13.35,3.0,5.1,21370,1335741.52,62505.45,569,0.0,0.0,9150,63915.42\r\n"
            "28 JUN 2023,0,2,BANKEX23JUN49900PE,IO,BKXOPT,BKX,30 JUN 2023,49900.0000,PE,395.45,139.1,139.1,103.25,103.25,45,2251.19,50026.45,3,0.0,0.0,15,50107.1\r\n").encode()
    none = lambda p: (_ for _ in ()).throw(extra.NoFile(p))  # noqa: E731
    monkeypatch.setattr(m, "_get", lambda c, p: rows if "/MS_" in p else none(p))
    r = m.derivatives_day(None, date(2023, 6, 28))
    assert r["contract"].tolist() == ["SENSEX23JUN62500PE", "BANKEX23JUN49900PE"] and r["volume"].tolist() == [21370, 45] and r["turnover"].iloc[0] == 1335741520
    monkeypatch.setattr(m, "_get", lambda c, p: b"DATE|SCRIP CODE|DELIVERY QTY|DELIVERY VAL|DAY`S VOLUME|DAY`S TURNOVER|DELV. PER.\n25042024|500002|2891|18604886|9993|64168579|028.93\n")
    r = m.delivery_day(None, date(2024, 4, 25))
    assert r["traded"].tolist() == [9993] and r["delivered"].tolist() == [2891]
