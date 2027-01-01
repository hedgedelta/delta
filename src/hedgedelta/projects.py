"""Infrastructure projects (News and events): government and private projects in India, upcoming, ongoing and done.

Nik, 1 Jan 2027: "add all Government and Private projects like infrastructure, constructions, plants Up coming and ongoing and
already done under Infrastructure Project under News and Events".

The projects are those of the Infrastructure database (number 28): MoSPI's project reports, World Bank projects and contracts, and
the order filings of listed companies on BSE and NSE. This screen lists them by stage and by who owns them; 28 stays the place for
one project or one company in full.

Government or private is read from the owner: a ministry, authority, department, board, state body or a company the state owns
(the list below) is government; another owner is private. Without an owner it is "not known". A rule, not a register.
"""
from __future__ import annotations

import re

from rich.text import Text

from . import app

STAGES = {"upcoming": "Upcoming", "planned": "Upcoming", "ongoing": "Ongoing", "running": "Ongoing", "under construction": "Ongoing",
          "completed": "Completed", "done": "Completed", "finished": "Completed", "cancelled": "Cancelled", "unknown": "Not known now"}
GOV_WORDS = r"ministry|authority|department|dept\y|board|government|govt|nigam|municipal|corporation of india|\ymor\y|railway|republic of india|^india$|" \
            r"state of |commission|council|directorate|nagar|mahanagar|zilla|panchayat|cpwd|pwd|\ynhai\y|nhidcl|\yaai\y|development authority|mission|" \
            r"\ycao\y|rail vikas|irc|metro rail corporation|port trust|port authority|smart city|irrigation|division|coach factory|metro rail|national highways|rail limited|\y(n|s|e|w|c|ne|nw|ecor|scor|se|sw|ec|wc|sc|nf|nc|sec)r\y|\ypce\y|\yicf\y|agency|locomotive works|generation corporation|distribution company|\ynicdc\y|mmrda|standing committee|renewable energy corporation|city transport|ultra mega solar|bridge corporation|industrial corridor|power management company|\ymocoal\y|^m\.p$|undertaking|university|institute|police|army|navy|air force|\ycpsu\y|\ypsu\y"
PSU = r"ntpc|nhpc|sjvn|power grid|powergrid|ongc|indian oil|bharat petroleum|hindustan petroleum|gail|oil india|coal india|coalfields|nlc india|\ysail\y|" \
      r"steel authority|bhel|bharat heavy|rvnl|ircon|rites|konkan railway|dfccil|dedicated freight|nbcc|hudco|engineers india|cochin shipyard|mazagon|" \
      r"numaligarh|mangalore refinery|chennai petroleum|state insurance|national mineral|\yrec\y|singareni|vij company|national industrial corridor|national aluminium|bharat coking|garden reach|\yhal\y|hindustan aeronautics|\ybel\y|bharat electronics|nmdc|moil|hindustan copper|bsnl|mtnl|railtel|ntpc green|neepco|thdc|" \
      r"damodar valley|transmission corporation|electricity|discom|vidyut|urja|power corporation|power transmission|jal|water supply|" \
      r"state electricity|energy transmission|infrastructure development corporation|kerala state|tamil nadu|maharashtra state|gujarat state|" \
      r"rajasthan rajya|uttar pradesh|madhya pradesh|andhra pradesh|telangana state|karnataka|west bengal|odisha|bihar state|punjab state|haryana"
SECTORS = ["Roads", "Energy", "Railways", "Water", "Urban", "Oil and gas", "Coal and mining", "Digital", "Social", "Ports and waterways", "Airports", "Industrial", "Other"]
STATES = ["Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala",
          "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana",
          "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Delhi", "Jammu and Kashmir", "Ladakh", "Puducherry", "Chandigarh"]
OWNER = f"""CASE WHEN coalesce(o.owner, p.project_owner, p.implementing_authority) IS NULL THEN 'Not known'
  WHEN o.kind IN ('Government body', 'Government company') OR lower(coalesce(o.owner, p.project_owner, p.implementing_authority)) ~ '{GOV_WORDS}|{PSU}'
    OR p.funding_model = 'World Bank loan' THEN 'Government' ELSE 'Private' END"""


def _want(words: list[str]) -> dict:
    text = " ".join(words).lower()
    w = {"stage": None, "owner": None, "sector": None, "state": None, "text": "", "delayed": False, "finance": False}
    for k, v in sorted(STAGES.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{k}\b", text):
            w["stage"], text = v, re.sub(rf"\b{k}\b", " ", text)
            break
    for k, v in (("government", "Government"), ("govt", "Government"), ("public", "Government"), ("private", "Private")):
        if re.search(rf"\b{k}\b", text):
            w["owner"], text = v, re.sub(rf"\b{k}\b", " ", text)
    for s in sorted(SECTORS, key=len, reverse=True):
        for k in {s.lower(), s.lower().rstrip("s"), {"Energy": "power", "Oil and gas": "oil", "Coal and mining": "mining", "Ports and waterways": "ports",
                                                     "Railways": "rail", "Digital": "telecom", "Industrial": "plants"}.get(s, s.lower())}:
            if re.search(rf"\b{re.escape(k)}\b", text):
                w["sector"], text = s, re.sub(rf"\b{re.escape(k)}\b", " ", text)
                break
        if w["sector"]:
            break
    for s in sorted(STATES, key=len, reverse=True):
        if s.lower() in text:
            w["state"], text = s, text.replace(s.lower(), " ")
            break
    w["finance"] = bool(re.search(r"\b(financ\w*|funding|funded|money|cost|costs)\b", text))
    text = re.sub(r"\b(financ\w*|funding|funded|money|cost|costs)\b", " ", text)
    if re.search(r"\bdelayed\b", text):
        w["delayed"], text = True, re.sub(r"\bdelayed\b", " ", text)
    w["text"] = " ".join(text.replace("all", " ").replace("projects", " ").split())
    return w


BASE = f"""FROM infrastructure_projects p JOIN project_state s USING (project_id)
  LEFT JOIN LATERAL (SELECT c.official_company_name AS owner, c.company_type AS kind FROM project_company_relationships r JOIN companies c USING (company_id)
                     WHERE r.project_id = p.project_id AND r.company_role IN ('Project owner', 'Project developer') ORDER BY r.company_role LIMIT 1) o ON TRUE"""


def _where(w: dict) -> tuple[str, list]:
    on, args = ["TRUE"], []
    if w["stage"]:
        on.append("s.phase = %s"); args.append(w["stage"])
    if w["owner"]:
        on.append(f"({OWNER}) = %s"); args.append(w["owner"])
    if w["sector"]:
        on.append("p.sector = %s"); args.append(w["sector"])
    if w["state"]:
        on.append("(p.state = %s OR p.location ILIKE %s)"); args += [w["state"], f"%{w['state']}%"]
    if w["delayed"]:
        on.append("s.delayed")
    if w["text"]:
        on.append("(p.search @@ websearch_to_tsquery('english', %s) OR lower(p.official_project_name) LIKE %s OR lower(coalesce(o.owner, p.project_owner, '')) LIKE %s)")
        args += [w["text"], f"%{w['text']}%", f"%{w['text']}%"]
    return " AND ".join(on), args


# Financing (Nik, 1 Jan 2027: "add Infrastructure Project financing details, along expected"): who pays, the cost when approved, the cost
# expected now, what is spent and what is left, money in contracts, and when it was due against when it is expected now.
# MoSPI reports cost, revised cost and spending for the central projects it follows (the owner pays, from its budget or its own
# funds; MoSPI does not split loans from equity); the World Bank gives its loan; filings give the value of contracts won.
R = "CASE WHEN p.currency = 'USD' THEN 85 ELSE 1 END"
FUNDED = """CASE WHEN p.funding_model IS NOT NULL THEN p.funding_model WHEN p.expenditure IS NOT NULL THEN 'Owner (central project)'
  WHEN EXISTS (SELECT 1 FROM project_company_relationships r WHERE r.project_id = p.project_id AND r.company_role = 'Financing institution') THEN 'Lender named' ELSE 'Not published' END"""
AWARDED = f"""(SELECT sum(r.contract_value * CASE WHEN r.contract_currency = 'USD' THEN 85 ELSE 1 END) FROM project_company_relationships r
  WHERE r.project_id = p.project_id AND r.company_role NOT IN ('Project owner', 'Project developer', 'Financing institution')
    AND r.relationship_status NOT IN ('Replaced', 'Terminated', 'Lowest bidder'))"""


def months(a, b) -> str:
    if not a or not b:
        return "–"
    m = (b.year - a.year) * 12 + b.month - a.month
    return "on time" if m <= 0 else f"{m}"


def crore(v, cur) -> str:
    if v is None:
        return "–"
    v = float(v) * (85 if cur == "USD" else 1)  # dollars only to put them in one column; the project page shows the source's own amount
    return f"{v / 1e7:,.0f}" if v >= 1e9 else f"{v / 1e7:,.2f}"


def show(a) -> None:
    from .infra import server

    w = _want(list(a.words or []))
    where, args = _where(w)
    with app.loading():
        with server.connect() as con:
            grid = con.execute(f"SELECT s.phase, {OWNER} AS who, count(*), sum(CASE WHEN p.currency = 'USD' THEN 85 ELSE 1 END * coalesce(p.revised_project_cost, p.original_project_cost, p.total_investment)) "
                               f"{BASE} WHERE {where} GROUP BY 1, 2", args).fetchall()
            by_sector = con.execute(f"SELECT p.sector, count(*) FILTER (WHERE s.phase = 'Upcoming'), count(*) FILTER (WHERE s.phase = 'Ongoing'), count(*) FILTER (WHERE s.phase = 'Completed'), count(*) "
                                    f"{BASE} WHERE {where} GROUP BY 1 ORDER BY 5 DESC", args).fetchall()
            money = con.execute(f"""SELECT s.phase, count(*), count(coalesce(p.original_project_cost, p.total_investment)),
                  sum({R} * coalesce(p.original_project_cost, p.total_investment)), sum({R} * coalesce(p.revised_project_cost, p.original_project_cost, p.total_investment)),
                  sum(p.expenditure), sum(coalesce(p.revised_project_cost, p.original_project_cost)) FILTER (WHERE p.expenditure IS NOT NULL),
                  count(*) FILTER (WHERE p.funding_model IS NOT NULL), sum({R} * p.total_investment) FILTER (WHERE p.funding_model IS NOT NULL),
                  sum({AWARDED}), count(*) FILTER (WHERE p.revised_project_cost > p.original_project_cost)
                {BASE} WHERE {where} GROUP BY 1""", args).fetchall()
            if w["finance"]:
                fin = con.execute(f"""SELECT p.official_project_name, p.sector, coalesce(p.state, p.location), s.phase, {FUNDED},
                      {R} * coalesce(p.original_project_cost, p.total_investment), {R} * coalesce(p.revised_project_cost, p.original_project_cost, p.total_investment),
                      p.expenditure, p.financial_progress, p.physical_progress, {AWARDED}, p.expected_completion_date,
                      coalesce(p.actual_completion_date, p.revised_completion_date, p.expected_completion_date)
                    {BASE} WHERE {where} AND coalesce(p.revised_project_cost, p.original_project_cost, p.total_investment) IS NOT NULL
                    ORDER BY {R} * coalesce(p.revised_project_cost, p.original_project_cost, p.total_investment) DESC LIMIT %s""", [*args, a.rows or 300]).fetchall()
            rows = con.execute(f"""SELECT p.official_project_name, p.sector, coalesce(p.state, p.location), coalesce(o.owner, p.project_owner, p.implementing_authority), {OWNER},
                  s.phase, p.project_status, s.delayed, p.physical_progress, coalesce(p.revised_project_cost, p.original_project_cost, p.total_investment), p.currency,
                  coalesce(p.actual_start_date, p.award_date, p.approval_date), coalesce(p.actual_completion_date, p.revised_completion_date, p.expected_completion_date),
                  (SELECT string_agg(DISTINCT c.official_company_name, ', ') FROM project_company_relationships r JOIN companies c USING (company_id)
                     WHERE r.project_id = p.project_id AND r.company_role NOT IN ('Project owner', 'Project developer', 'Financing institution')
                       AND r.relationship_status NOT IN ('Replaced', 'Terminated', 'Lowest bidder')), {FUNDED}, p.expenditure
                {BASE} WHERE {where}
                ORDER BY CASE s.phase WHEN 'Upcoming' THEN 0 WHEN 'Ongoing' THEN 1 WHEN 'Completed' THEN 2 ELSE 3 END,
                  coalesce(p.actual_completion_date, p.revised_completion_date, p.expected_completion_date, p.award_date, p.approval_date) DESC NULLS LAST LIMIT %s""",
                               [*args, a.rows or 300]).fetchall()
    total = sum(r[2] for r in grid)
    said = ", ".join(x for x in (w["stage"] and w["stage"].lower(), w["owner"] and w["owner"].lower(), w["sector"], w["state"], w["delayed"] and "delayed", w["text"] and f"'{w['text']}'") if x)
    app.out.print(Text.assemble(("Infrastructure projects", f"bold {app.LIME}"), (f"   {total:,} projects" + (f" ({said})" if said else "") + ", government and private, in India", "#d8c39a")))
    stages, whos = ["Upcoming", "Ongoing", "Completed", "Cancelled", "Not known now"], ["Government", "Private", "Not known"]
    cell = {(r[0], r[1]): (r[2], r[3]) for r in grid}
    app.show(["Stage", *whos, "All", "Value ₹ cr"],
             [(st, *[f"{cell.get((st, h), (0, 0))[0]:,}" for h in whos], f"{sum(cell.get((st, h), (0, 0))[0] for h in whos):,}",
               f"{sum(float(cell.get((st, h), (0, None))[1] or 0) for h in whos) / 1e7:,.0f}") for st in stages if any((st, h) in cell for h in whos)],
             title="By stage and owner")
    app.show(["Sector", "Upcoming", "Ongoing", "Completed", "All"], [(s, f"{u:,}", f"{o:,}", f"{c:,}", f"{n:,}") for s, u, o, c, n in by_sector], title="By sector")
    cr = lambda v: "–" if not v else f"{float(v) / 1e7:,.0f}"
    order = {st: i for i, st in enumerate(stages)}
    app.show(["Stage", "Projects", "With a cost", "Cost when approved ₹ cr", "Expected cost now ₹ cr", "Over the first cost", "Projects costing more",
              "Spent ₹ cr", "Still to spend ₹ cr", "World Bank loans", "World Bank ₹ cr", "In contracts won ₹ cr"],
             [(st, f"{n:,}", f"{k:,}", cr(c0), cr(c1), "–" if not c0 else f"{(float(c1) / float(c0) - 1) * 100:+.1f}%", f"{more:,}", cr(spent),
               cr(float(base) - float(spent)) if spent and base else "–", f"{wbn:,}", cr(wb), cr(aw))
              for st, n, k, c0, c1, spent, base, wbn, wb, aw, more in sorted(money, key=lambda r: order.get(r[0], 9))],
             title="Financing: cost when approved, expected now, spent and left",
             end="Spent and still to spend: only the central projects MoSPI follows report spending. World Bank: its loan. Dollars at ₹85 only to add them up.")
    if w["finance"]:
        app.show(["Project", "Sector", "Where", "Stage", "Funded by", "Cost when approved ₹ cr", "Expected cost ₹ cr", "Over", "Spent ₹ cr", "Still to spend ₹ cr",
                  "Money spent", "Built", "In contracts ₹ cr", "Due when approved", "Expected now", "Late by (months)"],
                 [(name[:60], sec, (wh or "–")[:22], ph, fund, cr(c0), cr(c1), "–" if not c0 or not c1 else f"{(float(c1) / float(c0) - 1) * 100:+.0f}%", cr(sp),
                   ("spent " + cr(float(sp) - float(c1)) + " more" if float(sp) > float(c1) else cr(float(c1) - float(sp))) if sp is not None and c1 else "–", "–" if fp is None else f"{float(fp):.0f}%", "–" if pp is None else f"{float(pp):.0f}%",
                   cr(aw), str(due or "–"), str(now or "–"), months(due, now)) for name, sec, wh, ph, fund, c0, c1, sp, fp, pp, aw, due, now in fin],
                 title="Financing, project by project, the largest first")
        return
    out = []
    for name, sec, where_, owner, who, phase, status, late, prog, cost, cur, start, end, builders, fund, spent in rows:
        out.append((name[:70], sec, (where_ or "–")[:28], (owner or "–")[:40], who, phase + (", delayed" if late else ""), status or "–",
                    "–" if prog is None else f"{float(prog):.0f}%", crore(cost, cur), crore(spent, "INR"), fund, str(start or "–"), str(end or "–"), (builders or "–")[:60]))
    app.show(["Project", "Sector", "Where", "Owner", "Government or private", "Stage", "Status", "Built", "Expected cost ₹ cr", "Spent ₹ cr", "Funded by",
              "Started or awarded", "Done or due", "Built by"], out,
             title="Projects, upcoming first, then ongoing, then done",
             end="Filter: projects upcoming | ongoing | completed, government | private, a sector (roads, power, railways, ports, airports, plants ...),\n"
                 "a state, delayed, financing (cost, spending and delay project by project), or any word. One project in full: number 28. Sources: MoSPI, World Bank, BSE and NSE order filings.\n"
                 "Government or private is read from the owner's name and kind: a rule, not a register.")
