"""Economics: a country from the World Bank, with India VIX."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import *  # noqa: F403  the shared readers: _con, _index_rows, _movers, _news ...
from ..data import _con, _dates, _has, _index_rows, _moved, _movers, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, area, bars, heat, money, panel, pct, spark, table  # noqa: F401


@add("economics", "Economics", "a country's economy from the World Bank, India's bond yields and VIX;  ws economics us")
def economics(text, w, h):
    from ...connectors import as_of, fetched, get, keep
    from ...connectors.worldbank import INDICATORS, area_code
    from datetime import datetime, timedelta

    area_ = area_code(text or "india") or "IND"
    last = fetched("worldbank", area_)
    if not last or datetime.now() - last > timedelta(days=7):
        try:
            keep(get("worldbank").fetch(area_))
        except Exception:
            pass
    rows = as_of("worldbank", area_)
    by = {}
    for sid, name, d, v, unit, pub, ing in rows:
        by.setdefault(sid, []).append((d.year, v))
    years = sorted({d.year for _, _, d, v, *_ in rows if v is not None})[-6:]
    tbl = table(["Indicator", "Unit", *map(str, years), "Trend"],
                [[INDICATORS[s][0], INDICATORS[s][1], *[money(dict(by.get(s, [])).get(y)) for y in years], spark([v for _, v in sorted(by.get(s, [])) if v is not None])]
                 for s in INDICATORS if any(v is not None for _, v in by.get(s, []))])
    growth = [(str(y), v) for y, v in sorted(by.get("NY.GDP.MKTP.KD.ZG", [])) if v is not None][-12:]
    infl = [(str(y), v) for y, v in sorted(by.get("FP.CPI.TOTL.ZG", [])) if v is not None][-12:]
    with _con() as con:
        vix = con.execute("SELECT date, close FROM index_prices WHERE index_name = 'India VIX' AND close > 0 ORDER BY date DESC LIMIT ?", [period()[1]]).fetchall()[::-1]
        bond = con.execute("SELECT date, close FROM index_prices WHERE index_name ILIKE '%10 yr%' OR index_name ILIKE '%G-Sec%' ORDER BY date DESC LIMIT 1").fetchall()
    half = w // 2
    out = [(6, [(1, panel(f"{area_}, yearly", tbl, "macro, World Bank"))]),
           (5, [(1, panel("GDP growth, % a year", bars(growth, half - 6, lambda v: f"{v:.1f}%"))),
                (1, panel("Inflation, % a year", bars(infl, half - 6, lambda v: f"{v:.1f}%")))]),
           (4, [(1, panel(f"India VIX · {period()[0]}", area([c for _, c in vix], w - 4, max(4, (h - 2) * 4 // 15 - 4), _dates(vix)), _moved(vix), lit=True))])]
    pub = max((r[5] for r in rows if r[5]), default=None)
    return out, f"economics  ·  {area_}", f"World Bank {pub:%d %b %Y}" if pub else ""
