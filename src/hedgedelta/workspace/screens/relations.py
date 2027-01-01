"""Relationship Map: a company and who it is tied to, from filings, deals and the news: the research graph around it."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import _con, _dates, _index_rows, _moved, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, DOWN, UP, area, bars, heat, money, panel, pct, spark, table  # noqa: F401


_G = {}


def graph():
    from ... import app
    from ...research import graph as gr
    if "g" not in _G:
        _G["g"] = gr.Graph(app.data())
    return _G["g"]


@add("relations", "Relationship Map", "a company and who it is tied to: group, deals, loans, payments, directors, insiders, news;  ws relations TCS")
def relations(text, w, h):
    from rich.tree import Tree

    from ... import app
    t_ = text.strip() or "TCS"
    with _con() as con:
        t, name = app.resolve(con, t_)
    g = graph()
    i = g.at.get("c:" + t)
    if i is None:
        raise app.Stop(f"{t} is not in the research graph yet. 31 builds it.")
    kinds: dict = {}
    for o, j in g.near[i]:
        kinds.setdefault(g.edges[j][2], []).append((g.weight(j), o, j))
    says = {"group": "Same group", "trade": "Buys and sells with", "deal": "Big deals", "pay": "Pays or is paid by", "loan": "Lends or borrows", "director": "Directors",
            "insider": "Insiders", "mentions": "In the news with", "invest": "Invests in", "guarantee": "Guarantees", "meeting": "Meetings", "order": "Orders", "builds": "Builds for", "other": "Other ties"}
    order = sorted(kinds, key=lambda k: -sum(x[0] for x in kinds[k]))
    per = max(2, (h - 8) // max(1, min(len(order), 8)) - 1)
    tree = Tree(Text.assemble((name, f"bold {COPPER}"), (f"  {t}  ·  {len(g.near[i]):,} ties", DIM)), guide_style="#8a6f45")
    for k in order[:8]:
        items = sorted(kinds[k], reverse=True)
        br = tree.add(Text.assemble((says.get(k, k), f"bold {CHALK}"), (f"  {len(items)}", DIM)))
        for _, o, j in items[:per]:
            br.add(Text(g.line(j)[: w // 2 - 12], CHALK))
    near = [g.node(o) for _, o, _ in sorted((x for v in kinds.values() for x in v), reverse=True)]
    seen, companies = set(), []
    for n in near:
        if n.get("kind") == "company" and n.get("ticker") and n["ticker"] not in seen:
            seen.add(n["ticker"])
            companies.append(n)
    tops = panel("Closest companies", table(["Share", "Company", "Sector"], [[n["ticker"], n["name"][:28], ((n.get("about") or {}).get("sector") or "")[:20]] for n in companies[:max(8, h - 12)]], right=set()), "31 research")
    leads = [x for x in g.leads if i in x["nodes"]][:6]
    ld = panel("Leads on it", Group(*[Text.assemble(("• ", COPPER), (x["title"][: w // 3], CHALK)) for x in leads]) if leads else Text("none", DIM), "research leads")
    return [(1, [(3, panel("Ties", tree, "from filings, deals and the news")), (2, Group(tops, ld))])], f"relations  ·  {t}", str(g.meta.get("made", ""))[:16]
