"""`macro india`, and the macro part of 44: a country's yearly figures from the World Bank, kept with their dates."""
from __future__ import annotations

from datetime import datetime, timedelta

from rich.text import Text

from . import as_of, fetched, get, keep
from .worldbank import AREAS, area_code

STALE = timedelta(days=7)


def show(text: str = "", fresh: bool = False, years: int = 6) -> None:
    from .. import app
    from ..ats import table

    words = (text or "").split()
    fresh = fresh or "--fresh" in words
    words = [w for w in words if w != "--fresh"]
    area = area_code(" ".join(words) or "india")
    if not area:
        app.out.print(Text(f"No country '{' '.join(words)}'. Try india, us, china, uk, japan, world, or a three-letter code such as SGP.", "#d8c39a"))
        return
    last = fetched("worldbank", area)
    if fresh or not last or datetime.now() - last > STALE:
        app.out.print(Text(f"  Fetching {area} from the World Bank...", "dim"))
        try:
            keep(get("worldbank").fetch(area))
        except Exception as e:
            app.out.print(Text(f"  The World Bank could not be reached ({type(e).__name__}); showing what delta kept before.", "#d8c39a"))
    rows = as_of("worldbank", area)
    app.out.print()
    app.out.print(Text.assemble((f"Macro  {area}", f"bold {app.LIME}"), ("   World Bank, yearly. Kept in connectors.duckdb, table series, with when each value was published and fetched.", "dim")))
    if not rows:
        app.out.print(Text("  Nothing kept yet, and nothing came back. Check the connection, then macro india --fresh.", "dim"))
        return
    yrs = sorted({r[2].year for r in rows if r[3] is not None})[-years:]
    by = {}
    for sid, name, d, v, unit, pub, ing in rows:
        by.setdefault((name, unit), {})[d.year] = v
    from .worldbank import INDICATORS
    order = {v: i for i, v in enumerate(INDICATORS.values())}
    out = [(name, unit, *[_num(vals.get(y), unit) for y in yrs]) for (name, unit), vals in sorted(by.items(), key=lambda x: order.get(x[0], 99))
           if any(vals.get(y) is not None for y in yrs)]
    table(["Indicator", "Unit", *map(str, yrs)], out)
    pub = max((r[5] for r in rows if r[5]), default=None)
    ing = max(r[6] for r in rows)
    app.out.print(Text(f"  Published by the World Bank {pub:%d %b %Y}; fetched {ing:%d %b %Y %H:%M}. macro {(' '.join(words) or 'india')} --fresh fetches again. "
                       f"Other countries: {', '.join(sorted(set(AREAS) - {'in', 'ind', 'usa'}))}." if pub else "", "dim"))


def _num(v, unit):
    if v is None:
        return "–"
    if unit in ("US$ bn", "US$"):
        return f"{v:,.0f}"
    return f"{v:,.2f}"
