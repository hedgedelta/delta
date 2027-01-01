"""World Bank indicators for a country (api.worldbank.org, v2), free and without a key.

Annual values; the API gives the date it last updated the source, kept as published_at.
Terms: https://www.worldbank.org/en/about/legal/terms-of-use-for-datasets (CC BY 4.0 for most indicators).
"""
from __future__ import annotations

import json
import urllib.request
from datetime import date, datetime

from . import Connector, Row, register

INDICATORS = {
    "NY.GDP.MKTP.KD.ZG": ("GDP growth", "% a year"),
    "FP.CPI.TOTL.ZG": ("Inflation, consumer prices", "% a year"),
    "NY.GDP.MKTP.CD": ("GDP", "US$ bn"),
    "NY.GDP.PCAP.CD": ("GDP per person", "US$"),
    "BN.CAB.XOKA.GD.ZS": ("Current account balance", "% of GDP"),
    "GC.DOD.TOTL.GD.ZS": ("Central government debt", "% of GDP"),
    "FR.INR.LEND": ("Lending interest rate", "%"),
    "PA.NUS.FCRF": ("Rupees a US dollar, average", "per US$"),
    "SL.UEM.TOTL.ZS": ("Unemployment", "% of labour force"),
    "NE.EXP.GNFS.ZS": ("Exports of goods and services", "% of GDP"),
    "BX.KLT.DINV.WD.GD.ZS": ("Foreign direct investment, in", "% of GDP"),
    "FI.RES.TOTL.CD": ("Reserves including gold", "US$ bn"),
}
AREAS = {"india": "IND", "in": "IND", "ind": "IND", "us": "USA", "usa": "USA", "china": "CHN", "uk": "GBR", "japan": "JPN",
         "world": "WLD", "germany": "DEU", "brazil": "BRA", "indonesia": "IDN", "bangladesh": "BGD", "pakistan": "PAK", "sri lanka": "LKA"}
BASE = "https://api.worldbank.org/v2/country/{area}/indicator/{code}?format=json&per_page=20&mrv=15"


def area_code(text: str) -> str:
    t = (text or "india").strip().lower()
    return AREAS.get(t, t.upper() if len(t) == 3 and t.isalpha() else "")


def parse(code: str, area: str, payload, now: datetime | None = None) -> list[Row]:
    """The API's [meta, rows] answer as delta's rows."""
    now = now or datetime.now().replace(microsecond=0)
    if not isinstance(payload, list) or len(payload) < 2 or not payload[1]:
        return []
    meta = payload[0] or {}
    try:
        published = datetime.fromisoformat(meta.get("lastupdated", ""))
    except ValueError:
        published = None
    name, unit = INDICATORS.get(code, (code, ""))
    rows = []
    for r in payload[1]:
        try:
            year = int(r["date"])
        except (KeyError, ValueError, TypeError):
            continue
        v = r.get("value")
        if v is not None and unit == "US$ bn":
            v = v / 1e9
        rows.append(Row("worldbank", code, name, area, date(year, 12, 31), v, unit, published, now))
    return rows


@register
class WorldBank(Connector):
    name = "worldbank"
    title = "World Bank: growth, inflation, debt, trade, for any country"
    site = "https://www.worldbank.org/en/about/legal/terms-of-use-for-datasets"

    def fetch(self, area: str) -> list[Row]:
        from concurrent.futures import ThreadPoolExecutor

        def one(code):
            req = urllib.request.Request(BASE.format(area=area, code=code), headers={"User-Agent": "HedgeDelta/1.0"})
            try:
                with urllib.request.urlopen(req, timeout=20) as f:
                    return parse(code, area, json.load(f))
            except Exception:
                return []
        with ThreadPoolExecutor(6) as pool:
            return [r for got in pool.map(one, INDICATORS) for r in got]
