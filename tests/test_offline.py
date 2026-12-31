"""Offline tests for parsers (no network). Run: python -m pytest tests"""
import textwrap

import pandas as pd

from hedgedelta.actions import adjusted_prices, parse_subject
from hedgedelta.financials import parse_xbrl, statement
from hedgedelta.prices import _nse_legacy, _udiff


def test_parse_subject():
    assert parse_subject("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share") == {"split": 0.2}
    assert parse_subject("Bonus 1:1") == {"bonus": 0.5}
    assert parse_subject("Bonus 3:2")["bonus"] == 2 / 5
    assert parse_subject("Interim Dividend - Rs 8.50 Per Share") == {"dividend": 8.5}
    assert parse_subject("Final Dividend - Rs 5 Per Share / Special Dividend - Rs 3 Per Share") == {"dividend": 8.0}
    assert parse_subject("Annual General Meeting") == {}


def test_adjust():
    px = pd.DataFrame({"symbol": "X", "date": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
                       "open": 100.0, "high": 100.0, "low": 100.0, "close": [100.0, 100.0, 20.0], "volume": [10, 10, 50]})
    ev = pd.DataFrame({"symbol": ["X"], "ex_date": pd.to_datetime(["2024-01-03"]), "kind": ["split"], "value": [0.2]})
    out = adjusted_prices(px, ev)
    assert list(out["adj_close"]) == [20.0, 20.0, 20.0]
    assert list(out["adj_volume"]) == [50, 50, 50]


def test_udiff_and_legacy():
    u = pd.DataFrame([{"TradDt": "2024-07-08", "FinInstrmTp": "STK", "TckrSymb": "TCS", "FinInstrmId": 11536, "ISIN": "INE467B01029",
                       "SctySrs": "EQ", "OpnPric": 1, "HghPric": 2, "LwPric": 0.5, "ClsPric": 1.5, "LastPric": 1.5, "PrvsClsgPric": 1,
                       "TtlTradgVol": 100, "TtlTrfVal": 150, "TtlNbOfTxsExctd": 9}])
    assert _udiff(u, "NSE").iloc[0]["close"] == 1.5
    l = pd.DataFrame([{"SYMBOL": "TCS", "SERIES": "EQ", "OPEN": 1, "HIGH": 2, "LOW": 0.5, "CLOSE": 1.5, "LAST": 1.5, "PREVCLOSE": 1,
                       "TOTTRDQTY": 100, "TOTTRDVAL": 150, "TIMESTAMP": "02-JAN-2023", "TOTALTRADES": 9, "ISIN": "INE467B01029", " ": None}])
    assert str(_nse_legacy(l).iloc[0]["date"]) == "2023-01-02"


def test_xbrl(tmp_path):
    xml = textwrap.dedent("""\
        <xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:in-bse-fin="http://www.bseindia.com/xbrl/fin/2020-03-31/in-bse-fin"
                    xmlns:xbrldi="http://xbrl.org/2006/xbrldi">
          <xbrli:context id="OneD"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier></xbrli:entity>
            <xbrli:period><xbrli:startDate>2024-04-01</xbrli:startDate><xbrli:endDate>2024-06-30</xbrli:endDate></xbrli:period></xbrli:context>
          <xbrli:context id="Seg"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier>
            <xbrli:segment><xbrldi:explicitMember dimension="in-bse-fin:SegmentsAxis">in-bse-fin:A</xbrldi:explicitMember></xbrli:segment></xbrli:entity>
            <xbrli:period><xbrli:startDate>2024-04-01</xbrli:startDate><xbrli:endDate>2024-06-30</xbrli:endDate></xbrli:period></xbrli:context>
          <in-bse-fin:RevenueFromOperations contextRef="OneD" unitRef="INR" decimals="-5">1000000</in-bse-fin:RevenueFromOperations>
          <in-bse-fin:RevenueFromOperations contextRef="Seg" unitRef="INR" decimals="-5">400000</in-bse-fin:RevenueFromOperations>
          <in-bse-fin:ProfitLossForPeriod contextRef="OneD" unitRef="INR" decimals="-5">200000</in-bse-fin:ProfitLossForPeriod>
        </xbrli:xbrl>""")
    f = tmp_path / "x.xml"
    f.write_text(xml)
    df = parse_xbrl(f)
    assert len(df) == 3 and df["dimensions"].notna().sum() == 1
    df["symbol"] = "X"
    wide = statement(df)
    assert wide.iloc[0]["RevenueFromOperations"] == 1000000
