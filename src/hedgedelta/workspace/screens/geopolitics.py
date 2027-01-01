"""Geopolitics: sea chokepoints, roads and border crossings, and the markets that feel them first."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import _con, _dates, _index_rows, _moved, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, DOWN, UP, area, bars, heat, money, panel, pct, spark, table  # noqa: F401



def _kept(name: str):
    import json

    from ... import blockages
    p = blockages.home() / f"{name}.json"
    try:
        k = json.loads(p.read_text(encoding="utf-8"))
        return k.get("rows") or [], k.get("at", "")
    except (OSError, ValueError):
        return [], ""


@add("geopolitics", "Geopolitics", "ships through the sea chokepoints against usual, roads and border crossings shut, and the markets that feel it first")
def geopolitics(text, w, h):
    from ... import blockages
    cp, asof = blockages.chokepoints()
    tint = {"closed in effect": DOWN, "slowed": "#d8c39a", "busier": UP, "open": CHALK}
    sea = panel("Sea chokepoints, ships a day", table(["Chokepoint", "Last week", "Tankers", "Usual", "vs usual", "State"],
                [[r["chokepoint"][:22], money(r["ships_a_day"], 1), money(r["tankers_a_day"], 1), money(r["a_year_before"] if r["a_year_before"] else r["last_3_months"], 1),
                  Text(f"{r['vs_usual_pct']}%" if r["vs_usual_pct"] is not None else "–", tint.get(r["status"], CHALK)), Text(r["status"], tint.get(r["status"], CHALK))]
                 for r in (cp.to_dict("records") if cp is not None else [])[:max(8, h // 2 - 4)]], right={1, 2, 3, 4}) if cp is not None else Text("not read yet: blockages reads it", DIM),
                f"to {asof}, IMF PortWatch" if asof else "blockages sea")
    roads, r_at = _kept("roads")
    borders, b_at = _kept("borders")
    news, n_at = _kept("sea_news")
    rd = panel("Roads shut", table(["When", "State", "Cause", "What"], [[x.get("when", ""), (x.get("state") or "")[:16], (x.get("cause") or "")[:10], (x.get("headline") or "")[: w // 3]] for x in roads[:max(6, h // 3)]], right=set()) if roads else Text("none kept", DIM), "blockages roads")
    bd = panel("Border crossings", table(["Crossing", "With", "State", "When"], [[x.get("crossing", ""), x.get("with", ""), Text(x.get("status", ""), DOWN if x.get("status") == "shut" else UP), x.get("when", "")] for x in borders[:10]], right=set()) if borders else Text("none kept", DIM), "blockages borders")
    items = news.items() if isinstance(news, dict) else []
    nw = panel("At sea, in the news", Group(*[Text.assemble((f"{k[:20]:<21}", COPPER), (str(v)[: w // 2 - 26], CHALK)) for k, v in list(items)[:8]]) if items else Text("none kept", DIM))
    with _con() as con:
        idx = _index_rows(con, ["Nifty Oil & Gas", "Nifty Energy", "Nifty Metal", "Nifty Commodities", "Nifty Auto", "India VIX"])
    mk = panel("Markets that feel it first", table(["Index", "Last", "1d", "1m", "60 days"], [[_short(n), money(c), pct(a), pct(b), spark(s[-20:])] for n, _, c, a, b, _, s in idx]), "4 prices")
    return [(1, [(3, sea), (2, Group(bd, mk))]), (1, [(3, rd), (2, nw)])], "geopolitics", asof
