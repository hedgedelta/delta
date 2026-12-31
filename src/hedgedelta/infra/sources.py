"""Where the data comes from. Each collector can stop at any moment and goes on where it was; running it twice saves nothing twice.

mospi   the government's monthly Flash Report of central projects of ₹150 crore and more (MoSPI, portal PAIMANA): owner, cost, dates, progress. It names no contractors.
world   World Bank: its infrastructure projects in India, every contract with the company that won it, and the tenders. Licence CC BY 4.0.
orders  what listed companies tell BSE and NSE about orders they won. Free text, read by rules: marked "Read by program"."""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

from . import known, names, server
from .store import Saver, refresh

HEAD = {"User-Agent": "Mozilla/5.0 (research script)"}


def get(url: str, tries: int = 4, **params):
    """A page, with a few tries when the line or the site is slow."""
    import requests

    for i in range(tries):
        try:
            r = requests.get(url, params=params or None, headers=HEAD, timeout=(10, 60))
            if r.status_code < 500 and r.status_code != 429:
                return r
        except requests.RequestException:
            if i == tries - 1:
                raise
        time.sleep(2 * 2 ** i)
    return r


def listed() -> dict:
    """Listed companies from delta's own database: {key of the name: symbols and industry}."""
    from .. import app

    if not app.db_path().exists():
        return {}
    with app.connect() as con:
        rows = con.execute("SELECT company_name, nse_symbol, bse_code, isin, coalesce(industry, sector) FROM companies WHERE instrument_type = 'Equity' ORDER BY currently_listed, ticker").fetchall()
    return {names.key(n): {"name": names.tidy(n), "nse": s, "bse": b, "isin": i, "sector": x} for n, s, b, i, x in rows if n}


# --------------------------------------------------------------------------- MoSPI
REPORT = "https://paimana-proj.mospi.gov.in/Content/AutoGenratedReport/FlashReport_{}.pdf"
FIRST_REPORT = date(2025, 7, 1)  # the one of June 2025 has other columns
MOSPI_SECTOR = {"aviation": ("Airports", None), "roads": ("Roads", None), "railways": ("Railways", "Railways"), "urban public": ("Railways", "Metro rail"), "transmission": ("Energy", "Power transmission"), "electricity gen": ("Energy", None),
                "energy storage": ("Energy", "Battery storage"), "coal": ("Coal and mining", "Coal and mining"), "metals": ("Coal and mining", "Metals and mining"), "oil": ("Oil and gas", "Oil and gas"), "shipping": ("Ports and waterways", None),
                "waste": ("Water", None), "water": ("Water", None), "telecom": ("Digital", "Telecom"), "education": ("Social", "Education"), "healthcare": ("Social", "Healthcare"), "sports": ("Social", "Sports"),
                "real estate": ("Urban", "Urban and buildings"), "construction": ("Urban", "Urban and buildings"), "logistics": ("Industrial", "Logistics")}


def _page(a: tuple) -> str:
    from pypdf import PdfReader

    return PdfReader(a[0]).pages[a[1]].extract_text(extraction_mode="layout", layout_mode_space_vertically=False)


def pdf_pages(p: Path) -> list[str]:
    from pypdf import PdfReader

    n = len(PdfReader(p).pages)
    with ProcessPoolExecutor(4) as ex:
        return list(ex.map(_page, [(str(p), i) for i in range(n)], chunksize=8))


def _month(s: str, last: bool = False) -> date | None:
    m = re.fullmatch(r"\(?(\d\d)/(\d{4})\)?", s)
    if not m or not 1 <= int(m[1]) <= 12:
        return None
    d = date(int(m[2]), int(m[1]), 1)
    return names.add_months(d, 1) - timedelta(days=1) if last else d


def _crore(s: str) -> float | None:
    s = s.strip("() ").replace(",", "")
    return round(float(s) * 1e7, 2) if re.fullmatch(r"\d+(?:\.\d+)?", s) else None


TABLE = re.compile(r"^\s*(All Ongoing Projects|Completed Projects During Month|Newly Added Projects)\b")
CODE = re.compile(r"\(?(\d{5,7})\)?")


def read_report(pages: list[str]) -> list[dict]:
    """The projects of one Flash Report: every row of the tables of ongoing, completed and new projects."""
    found, rec, ministry, sector, expect = [], None, None, None, "ministry"

    def fresh():
        return {"name": [], "state": [], "dates": [], "par": [], "nums": [], "pnums": [], "code": None, "ids": []}

    def close():
        nonlocal rec
        if rec and rec["code"] and rec["name"]:
            found.append({**rec, "table": table, "ministry": ministry, "sector": sector})
        rec = fresh()

    table = None
    for text in pages:
        lines = text.splitlines()
        at = next((m[1] for x in lines[:3] if (m := TABLE.match(x))), None)
        if not at:
            continue
        if at != table:
            rec, table, expect = fresh(), at, "ministry"
        head = next((i for i, x in enumerate(lines) if "Sl.No" in x), None)
        if head is None:
            continue
        right = lines[head].index("State") - 18
        body = next((i for i, x in enumerate(lines) if "MM/YYYY" in x), head) + 1
        date_x = lines[body - 1].index("MM/YYYY") - 14 if "MM/YYYY" in lines[body - 1] else right + 40
        for line in lines[body:]:
            if not line.strip() or "Infrastructure Monitoring and Analytics" in line or "(PAIMANA)" in line:
                continue
            if re.match(r"^\s*(Note:|\d\.\s+Projects with Revised)", line):
                break
            if re.search(r"\bTotal \(\d+\)", line):
                close()
                expect = "total"
                continue
            chunks = [(m.start(), m[0].strip()) for m in re.finditer(r"\S+(?: {1,2}\S+)*", line)]
            if expect == "total":  # the line below a total has its revised cost
                expect = "either"
                if all(re.fullmatch(r"\(?[\d,.\- ]+\)?", c) for _, c in chunks):
                    continue
            alone = len(chunks) == 1 and chunks[0][0] < right
            if expect in ("ministry", "either") and alone and re.match(r"(Ministry|Department) (of|for) ", chunks[0][1]):
                ministry, expect = chunks[0][1], "sector"
                continue
            if expect in ("sector", "either") and alone and len(chunks[0][1]) < 60:
                sector, expect = chunks[0][1], ""
                continue
            expect = ""
            name_part = [c for x, c in chunks if x < right and not (x < 9 and re.fullmatch(r"\d{1,4}", c))]
            joined = " ".join(name_part).strip()
            after = rec["code"] is not None
            if joined and after and not re.fullmatch(r"\([\w/ .:-]*\)(?: ?\([\w/ .:-]*\))?", joined):  # text after the code of the last one: the next project begins
                close()
                after = False
            # the number of a row never starts a new project by itself: it stands in the middle of the row
            if joined:
                if not after and (m := CODE.fullmatch(joined)):
                    rec["code"] = m[1]
                elif after:
                    rec["ids"] += re.findall(r"\(([^)]*)\)", joined)
                else:
                    rec["name"].append(joined)
            for x, c in chunks:
                if x < right:
                    continue
                if re.fullmatch(r"\d\d/\d{4}", c):
                    rec["dates"].append((x, c))
                elif re.fullmatch(r"\((?:\d\d/\d{4}|-)\)", c):
                    rec["par"].append((x, c))
                elif re.fullmatch(r"\([\d,]+(?:\.\d+)?\)", c):
                    rec["pnums"].append((x, c))
                elif re.fullmatch(r"-?[\d,]+(?:\.\d+)?|-", c):
                    rec["nums"].append((x, c))
                elif x < date_x and re.search(r"[A-Za-z]{3}", c):
                    rec["state"].append(c)
    close()
    out = []
    for r in found:
        if not r["nums"] and not r["dates"]:  # a name that was cut in two by the end of a page
            continue
        agency = None
        text = r["name"]
        for i in range(len(text) - 1, 0, -1):  # the agency stands in brackets below the name, sometimes over two lines
            if text[i].startswith("(") and " ".join(text[i:]).endswith(")"):
                agency, text = " ".join(text[i:])[1:-1].strip(), text[:i]
                break
        nums = [c for _, c in sorted(r["nums"])]
        dates = [c for _, c in sorted(r["dates"])]
        xs = sorted(r["par"])
        first = dates[0] if dates else None
        second = dates[1] if len(dates) > 1 else None
        base = min((x for x, _ in r["dates"]), default=date_x)
        start = next((c for x, c in xs if x < base + 12), None)
        later = [c for x, c in r["par"] if x >= base + 12 and c != "(-)"] or [None]
        state = re.sub(r"\s+", " ", " ".join(r["state"]))
        out.append({"table": r["table"], "ministry": r["ministry"], "sector": r["sector"], "name": re.sub(r"\s+", " ", " ".join(text)).strip(), "agency": agency, "code": r["code"], "state": state or None, "approval": _month(first or ""),
                    "due": _month(second or "", True), "start": _month(start or ""), "revised": _month(later[-1] or "", True), "target": _month(later[0] or "", True) if len(later) > 1 else None, "cost": _crore(nums[0]) if nums else None,
                    "revised_cost": _crore(r["pnums"][0][1]) if r["pnums"] else None, "spent": _crore(nums[1]) if len(nums) > 1 else None, "progress": float(nums[2].replace(",", "")) if len(nums) > 2 and nums[2] != "-" else None,
                    "legacy": [i for i in r["ids"] if i.strip() not in ("", "-")]})
    return out


def one_state(s: str | None) -> tuple[str | None, str | None]:
    """(state, where). MoSPI writes `Multi-States (Madhya Pradesh, Uttar Pradesh)`."""
    if not s:
        return None, None
    if s.lower().startswith("multi"):
        return "Multi-State", s
    st = names.place(s)[0]
    return st, None if st else s


def agency_name(a: str) -> str:
    """`Mahanadi Coalfields Limited [MCL]` and `MCL - CIL` are both Mahanadi Coalfields."""
    a = re.sub(r"\s*\[[^\]]*\]?\s*$", "", a).strip()
    if m := re.fullmatch(r"([A-Z]{2,8}) - ([A-Z]{2,8})", a):
        a = m[1]
    return a


def save_report(s: Saver, month: date, rows: list[dict], url: str) -> int:
    as_of = names.add_months(month, 1) - timedelta(days=1)
    order = {"All Ongoing Projects": 0, "Newly Added Projects": 1, "Completed Projects During Month": 2}
    seen = set()
    for i, r in enumerate(sorted(rows, key=lambda r: order[r["table"]])):
        done = r["table"].startswith("Completed")
        if r["table"].startswith("Newly") and r["code"] in seen:
            continue  # also among the ongoing ones, with more figures
        seen.add(r["code"])
        s.count["records_read"] += 1
        sec, sub = next((v for k, v in MOSPI_SECTOR.items() if (r["sector"] or "").lower().startswith(k)), (None, None))
        mine = names.sector(r["name"])
        if not sec:
            sec, sub = mine if mine[0] else ("Other", r["sector"])
        elif not sub:
            sub = mine[1] if mine[0] == sec else {"Energy": "Power generation", "Roads": "Roads and highways", "Water": "Water supply and sewerage"}.get(sec, sec)
        state, where = one_state(r["state"])
        city = names.place(r["name"])[1]
        agency = agency_name(r["agency"]) if r["agency"] else None
        cid = s.company(agency) if agency else None
        shown = s.con.execute("SELECT official_company_name FROM companies WHERE company_id = %s", [cid]).fetchone()[0] if cid else agency
        cost = r["revised_cost"] or r["cost"]
        facts = dict(official_project_name=r["name"], description=f"Central project under the {r['ministry']}." if r["ministry"] else None, sector=sec, subsector=sub, state=state, location=where,
                     city=city if city and names.CITIES[city] == state else None, project_owner=shown, implementing_authority=shown, original_project_cost=r["cost"], revised_project_cost=r["revised_cost"], expenditure=r["spent"], currency="INR",
                     approval_date=r["approval"], actual_start_date=r["start"], physical_progress=None if r["progress"] is None or r["progress"] > 999 else r["progress"],
                     financial_progress=round(100 * r["spent"] / cost, 2) if r["spent"] is not None and cost else None)
        if facts["financial_progress"] and facts["financial_progress"] > 9999:
            facts["financial_progress"] = None
        if done:
            facts |= dict(project_status="Completed", actual_completion_date=r["due"], expected_completion_date=r["target"], physical_progress=100)
        else:
            facts |= dict(project_status="Under construction" if r["start"] or r["spent"] or r["progress"] else "Approved", expected_completion_date=r["due"], revised_completion_date=r["revised"])
        fig = [("state", r["state"]), ("approved", r["approval"]), ("started", r["start"]), ("completed" if done else "original target", r["due"]), ("revised target", r["revised"]), ("original cost ₹ crore", r["cost"] and r["cost"] / 1e7),
               ("revised cost ₹ crore", r["revised_cost"] and r["revised_cost"] / 1e7), ("spent ₹ crore", r["spent"] and r["spent"] / 1e7), ("physical progress %", r["progress"])]
        said = f"{r['name']} ({r['agency'] or 'no agency'}) (project code {r['code']}). " + "; ".join(f"{k}: {v}" for k, v in fig if v is not None)

        def evidence(pid, r=r, said=said):
            return s.source(name="MoSPI Flash Report", url=url, title=f"Flash Report on Central Sector Projects, {month:%B %Y}: {r['table'].lower()}", published=as_of, kind="Government report", excerpt=said, confidence="High", status="Official source",
                            key=f"{month:%Y-%m}|{r['table'][:9]}|{r['code']}", project=pid)[0]

        src = []
        pid = s.project(facts, [("MoSPI", r["code"])], as_of, lambda p: src.append(evidence(p)) or src[0], f"Flash Report of {month:%B %Y}")
        if cid:
            old = s.con.execute("SELECT 1 FROM project_company_relationships WHERE project_id = %s AND company_id = %s AND company_role = 'Project owner'", [pid, cid]).fetchone()
            s.relate(pid, cid, "Project owner", src[0], "High", "Official source") if not old else None
        if i % 200 == 199:
            s.con.commit()
    s.con.commit()
    return len(rows)


def months(first: date, last: date) -> list[date]:
    out, d = [], first.replace(day=1)
    while d <= last:
        out.append(d)
        d = names.add_months(d, 1)
    return out


def mospi(s: Saver, say, again: bool = False) -> None:
    want = [m for m in months(FIRST_REPORT, date.today()) if again or not s.done(f"{m:%Y-%m}")]
    keep = server.folder() / "reports"
    keep.mkdir(parents=True, exist_ok=True)

    def fetch(m: date) -> Path | None:
        p = keep / f"FlashReport_{m:%Y-%m}.pdf"
        if not p.exists() or p.stat().st_size < 10_000:
            r = get(REPORT.format(f"{m:%B_%Y}"))
            if r.status_code != 200 or r.content[:4] != b"%PDF":
                return None
            p.write_bytes(r.content)
        return p

    with ThreadPoolExecutor(3) as ex:
        files = list(zip(want, ex.map(fetch, want)))
    for m, p in files:  # the oldest first, so that the history runs forward
        if not p:
            continue
        rows = read_report(pdf_pages(p))
        if len(rows) < 100:
            raise RuntimeError(f"The report of {m:%B %Y} could not be read: only {len(rows)} projects found. Its layout may have changed.")
        s.finish(f"{m:%Y-%m}", save_report(s, m, rows, REPORT.format(f"{m:%B_%Y}")))
        say(f"MoSPI {m:%B %Y}: {len(rows)} rows")


# --------------------------------------------------------------------------- World Bank
WB = "https://search.worldbank.org/api/"
WB_SECTOR = [(re.compile(p, re.I), a, b) for p, a, b in [
    (r"rail", "Railways", "Railways"), (r"urban transport", "Railways", "Metro rail"), (r"road|highway", "Roads", "Roads and highways"), (r"aviation|airport", "Airports", "Airports"), (r"ports|waterway|shipping", "Ports and waterways", "Ports"),
    (r"transportation", "Roads", "Transport"), (r"transmission|distribution", "Energy", "Power transmission"), (r"solar", "Energy", "Solar"), (r"wind", "Energy", "Wind"), (r"hydro", "Energy", "Hydro power"), (r"thermal|coal", "Energy", "Thermal power"),
    (r"oil and gas", "Oil and gas", "Oil and gas"), (r"\bpower\b|renewable|energy", "Energy", "Power"), (r"irrigation|flood|drainage", "Water", "Irrigation and dams"), (r"water|sanitation|sewer|waste", "Water", "Water supply and sewerage"),
    (r"ict infra|telecom", "Digital", "Telecom"), (r"housing construction|urban (?:dev|manag|env)", "Urban", "Urban and buildings")]]
WB_STATUS = {"Active": "Under construction", "Closed": "Completed", "Dropped": "Cancelled", "Pipeline": "Announced"}


def _d(s) -> date | None:
    s = (s or "")[:11]
    for f in ("%Y-%m-%d", "%d-%b-%Y"):
        try:
            return datetime.strptime(s[:10] if f[1] == "Y" else s, f).date()
        except ValueError:
            pass
    return None


def _f(x) -> float | None:
    try:
        v = float(str(x).replace(",", ""))
        return round(v, 2) if v > 0 else None
    except (TypeError, ValueError):
        return None


def wb_sector(p: dict) -> tuple[str | None, str | None]:
    """The infrastructure sector with the largest share. None if the project is something else, such as health or farming."""
    secs = [x.get("major_sector", {}).get("sectors", []) for x in p.get("major_sectors") or [] if isinstance(x, dict)]
    parts = [(float(y.get("sector_percent") or 0), y.get("sector_name") or "") for x in secs for y in x] or [(0, x) for x in str(p.get("sector_name") or "").split(",")]
    best = None
    for share, n in sorted(parts, key=lambda x: -x[0]):
        if re.search(r"public admin|agricult(?!.*irrig)|education|health(?!.*water)|social", n, re.I):
            continue
        if hit := next(((a, b) for r, a, b in WB_SECTOR if r.search(n)), None):
            best = best or hit
    name = p.get("project_name") or ""
    mine = names.sector(name)
    if mine[0] and (best or not p.get("sector_name")):  # its own name is closer than the bank's list
        return mine
    return best or (None, None)


def world(s: Saver, say, again: bool = False) -> None:
    """Projects first, then tenders, then contracts, which point to both."""
    old = again or not s.done("contracts")
    projects = {}
    for start in range(0, 100_000, 500):
        got = get(WB + "v3/projects", format="json", countrycode_exact="IN", rows=500, os=start, fl="id,project_name,boardapprovaldate,closingdate,status,lendprojectcost,curr_project_cost,totalamt,impagency,borrower,sector_name,major_sectors,"
                  "pdo,project_abstract,geo_locations,loan_effective_date,public_disclosure_date,proj_last_upd_date,projectfinancialtype").json().get("projects") or {}
        projects |= {k: v for k, v in got.items() if isinstance(v, dict) and v.get("project_name")}
        if len(got) < 500:
            break
    bank = s.company("World Bank")
    pids = {}
    for n, (code, p) in enumerate(projects.items()):
        s.count["records_read"] += 1
        sec, sub = wb_sector(p)
        if not sec:
            s.count["skipped"] += 1
            continue
        pids[code] = _wb_project(s, code, p, sec, sub, bank)
        if n % 100 == 99:
            s.con.commit()
    s.con.commit()
    say(f"World Bank: {len(pids)} infrastructure projects of {len(projects)}")
    _wb_tenders(s, pids, old)
    say("World Bank: tenders saved")
    _wb_contracts(s, pids, old)
    s.finish("contracts", s.count["contracts_new"])


def _wb_project(s: Saver, code: str, p: dict, sec: str, sub: str, bank) -> str:
    name = names.tidy(p["project_name"]) if p["project_name"].isupper() else p["project_name"].strip()
    text = re.sub(r"\s+", " ", str(p.get("project_abstract") or p.get("pdo") or "")).strip()
    state = names.place(name)[0] or names.place(p.get("impagency") or "")[0]
    geo = p.get("geo_locations") or []
    geo = geo[0] if len(geo) == 1 else {}
    approved, closes, status = _d(p.get("boardapprovaldate")), _d(p.get("closingdate")), WB_STATUS.get(p.get("status"), "Unknown")
    agency = names.tidy((p.get("impagency") or "").strip()[:200]) or None
    cost = _f(p.get("lendprojectcost"))
    newer = _f(p.get("curr_project_cost"))
    facts = dict(official_project_name=name, description=text[:3000] or None, sector=sec, subsector=sub, state=state, latitude=_geo(geo.get("geo_latitude_nbr")), longitude=_geo(geo.get("geo_longitude_nbr")), implementing_authority=agency,
                 project_owner=names.tidy((p.get("borrower") or "").strip()[:200]) or agency, original_project_cost=cost, revised_project_cost=newer if newer and newer != cost else None, total_investment=newer or cost, currency="USD", funding_model="World Bank loan",
                 announcement_date=_d(p.get("public_disclosure_date")), approval_date=approved if status != "Announced" else None, actual_start_date=_d(p.get("loan_effective_date")),
                 expected_completion_date=closes, actual_completion_date=closes if status == "Completed" else None, project_status=status)
    url = f"https://projects.worldbank.org/en/projects-operations/project-detail/{code}"
    said = f"{name} ({code}), status {p.get('status')}. Implementing agency: {agency or 'not given'}. Approved {approved or '–'}, closing {closes or '–'}. Project cost US$ {cost or '–'}. {text[:700]}"
    src = []
    pid = s.project(facts, [("World Bank", code)], date.today(), lambda i: src.append(s.source(name="World Bank projects", url=url, title=name, published=_d(p.get("proj_last_upd_date")) or approved, kind="Development bank record", excerpt=said, confidence="High",
                                                                                         status="Official source", key=f"project|{code}", project=i)[0]) or src[0], "World Bank project record")
    if bank:
        s.relate(pid, bank, "Financing institution", src[0], "High", "Official source")
    if agency and len(agency) > 4 and re.search(r"\b(ltd|limited|corporation|authority|company|nigam|board|railways?)\b", agency, re.I) and not re.search(r"[;,/]| and .*(?:department|govt|government)", agency, re.I) and (cid := s.company(agency)):
        s.relate(pid, cid, "Project owner", src[0], "High", "Official source")
    return pid


def _geo(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _pages(path: str, field: str, total: int | None, rows: int, newest: int | None, **params):
    """Every page of a list, three at a time; `newest`: only that many entries, the latest first."""
    first = get(WB + path, format="json", rows=rows, os=0, **params).json()
    n = min(int(first["total"]), newest or 10 ** 9)
    yield first.get(field) or []
    with ThreadPoolExecutor(3) as ex:
        yield from ex.map(lambda o: get(WB + path, format="json", rows=rows, os=o, **params).json().get(field) or [], range(rows, n, rows))


def _wb_tenders(s: Saver, pids: dict, everything: bool) -> None:
    for page in _pages("v2/procnotices", "procnotices", None, 1000, None if everything else 2000, project_ctry_name_exact="India", srt="noticedate" if not everything else "id", order="desc" if not everything else "asc",
                       fl="id,notice_type,noticedate,bid_reference_no,bid_description,project_id,submission_deadline_date,contact_organization"):
        for t in page:
            s.count["records_read"] += 1
            pid, kind = pids.get(t.get("project_id")), t.get("notice_type") or ""
            ref = (t.get("bid_reference_no") or "").strip()
            if not pid or not ref or kind == "General Procurement Notice":
                s.count["skipped"] += 1
                continue
            due = _d(t.get("submission_deadline_date"))
            award = "award" in kind.lower()
            s.tender(f"{t['project_id']}|{ref}", pid, tender_reference_number=ref, tender_title=re.sub(r"\s+", " ", t.get("bid_description") or "")[:600] or None, issuing_authority=(t.get("contact_organization") or "").strip()[:200] or None,
                     publication_date=None if award else _d(t.get("noticedate")), submission_deadline=due, tender_status="Awarded" if award else None if not due else "Open" if due >= date.today() else "Closed",
                     source_url=f"https://projects.worldbank.org/en/projects-operations/procurement-detail/{t['id']}")
        s.con.commit()


def _wb_contracts(s: Saver, pids: dict, everything: bool) -> None:
    n = 0
    for page in _pages("contractdata", "contract", None, 1000, None if everything else 3000, countryshortname_exact="India", srt="contr_id" if everything else "contr_sgn_date", order="asc" if everything else "desc"):
        for c in page:
            s.count["records_read"] += 1
            pid = pids.get(c.get("projectid"))
            who = [x for x in c.get("suppinfo") or [] if (x.get("name") or "").strip()]
            hired = re.search(r"individual", c.get("procu_meth_text") or "", re.I) or who and all(names.person(x["name"]) for x in who)
            if not pid or not who or hired:
                s.count["skipped"] += 1
                continue
            _wb_contract(s, pid, c, who)
            n += 1
            if n % 500 == 0:
                s.con.commit()
        s.con.commit()


def _wb_contract(s: Saver, pid: str, c: dict, who: list[dict]) -> None:
    code, text = c["contr_id"], re.sub(r"\s+", " ", c.get("contr_desc") or "").strip()
    signed, total, group = _d(c.get("contr_sgn_date")), _f(c.get("total_contr_amnt")), c.get("procurement_group") or ""
    url = f"{WB}contractdata?format=json&contr_id={code}"
    said = f"Contract {code}: {text}. Supplier: {'; '.join(x['name'] for x in who)}. Signed {signed or '–'}, US$ {total or '–'}. Reference {c.get('contr_refnum') or '–'}. {c.get('procurement_group_desc') or ''}. Project {c['projectid']}, {c.get('project_name') or ''}."
    lead, parts = s.venture(who[0]["name"])
    if not lead:
        s.count["skipped"] += 1
        return
    src, new = s.source(name="World Bank contract awards", url=url, title=text[:200] or f"Contract {code}", published=_d(c.get("contr_no_obj_dat")) or signed, kind="Development bank record", excerpt=said, confidence="High", status="Official source",
                        key=f"contract|{code}", project=pid, company=lead)
    ref = (c.get("contr_refnum") or "").strip()
    tid = s.con.execute("SELECT tender_id FROM tenders WHERE tender_key = %s", [_key(s, f"{c['projectid']}|{ref}")]).fetchone() if ref else None
    if tid:
        s.con.execute("UPDATE tenders SET awarded_company_id = %s, award_date = coalesce(award_date, %s), tender_status = 'Awarded', updated_at = now() WHERE tender_id = %s AND awarded_company_id IS DISTINCT FROM %s", [lead, signed, tid[0], lead])
    place = names.role(text)
    role = {"GO": place if place in ("EPC contractor", "Technology provider", "Electrical contractor") else "Equipment supplier", "CS": "Consultant"}.get(group) or (place if place not in ("Contractor", "Consultant", "Equipment supplier") else "Civil contractor" if group == "CW" else place)
    cid, _ = s.contract(f"contract|{code}", pid, lead, src, tid[0] if tid else None, signed, contract_name=text[:500] or None, package_number=ref or None, consortium_details="; ".join(x["name"] for x in who) if len(who) > 1 or parts else None,
                        contract_value=total, contract_currency="USD", contract_type=c.get("procurement_group_desc"), award_date=signed)
    s.relate(pid, lead, role, src, "High", "Official source", cid, package_name=ref or None, contract_value=_f(who[0].get("supplier_contr_amount")) if len(who) > 1 else total, contract_currency="USD", contract_award_date=signed)
    for m in parts:
        s.relate(pid, m, "Joint venture partner", src, "Medium", "Read by program", cid, package_name=ref or None, contract_award_date=signed)
    for x in who[1:]:
        other, _ = s.venture(x["name"])
        if other and other != lead:
            s.relate(pid, other, "Consortium member", src, "High", "Official source", cid, package_name=ref or None, contract_value=_f(x.get("supplier_contr_amount")), contract_currency="USD", contract_award_date=signed)


def _key(s: Saver, key: str) -> str:
    from .store import digest

    return digest(s.system, key)


# --------------------------------------------------------------------------- orders that listed companies report
BSE_PDF = "https://www.bseindia.com/xml-data/corpfiling/{}/{}"
JOINT = re.compile(r"\b(?:in the name of (?:M/s\.? ?)?|(?:joint venture|JV|consortium)(?: partners?)?,? (?:with|between|of) (?:M/s\.? ?)?)([A-Z][\w&.,'() /–-]{3,140}?)(?=,? (?:has|have|for|from|received|is|was|worth|in which|wherein|with|to)\b|[;:]|\. )")
BAGGED = re.compile(r"(?:bagging|receiving|award\w*|termination) (?:/receiving )?of (?:order|contract)|award of order", re.I)
NSE_KINDS = ("Bagging/Receiving of orders/contracts", "Awarding of order(s)/contract(s)")
BUILDERS = re.compile(r"construct|civil|infra|engineer|buildcon|builders|power|electric|cable|\brail|transformer|telecom|energy|projects|switchgear|\bwater\b", re.I)
MAIN = {names.key(x) for x in known.BUILDERS}


def paper(url: str) -> str:
    """The text of a filing, from its first pages. Only the text is kept on this computer, so every paper is fetched once."""
    import hashlib
    import io
    import logging

    h = hashlib.sha256(url.encode()).hexdigest()
    p = server.folder() / "papers" / h[:2] / f"{h}.txt"
    if p.exists():
        return p.read_text(encoding="utf-8")
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)
    other = url.replace("AttachLive", "AttachHis") if "AttachLive" in url else url.replace("AttachHis", "AttachLive")  # BSE moves a paper after some time
    text = ""
    for u in dict.fromkeys((url, other)):
        try:
            r = get(u, 3)
            if r.content[:1024].lstrip()[:4] == b"%PDF" and len(r.content) < 40_000_000:
                from pypdf import PdfReader

                text = "\n".join(x.extract_text() or "" for x in PdfReader(io.BytesIO(r.content)).pages[:5])[:20_000]
                break
            if r.status_code not in (200, 404):
                return ""  # the site does not answer now: ask again next time
        except Exception as e:  # noqa: BLE001 - a broken paper is no reason to stop
            if "equests" in type(e).__module__:
                return ""
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(re.sub(r"[\x00-\x08\x0b-\x1f\ud800-\udfff]", " ", text), encoding="utf-8")
    return text


def patient(ask, tries: int = 6, **how):
    """An exchange that does not answer is asked again, after a longer pause each time: years of filings are not given up for one slow page."""
    for n in range(tries):
        try:
            return ask(**how)
        except (OSError, ValueError):  # timeouts, refused connections, an error page instead of JSON
            if n == tries - 1:
                raise
            time.sleep(min(60, 4 * 2**n))


def orders(s: Saver, say, again: bool = False, first: date = date(2012, 1, 1)) -> None:
    """BSE month by month, then what NSE adds: since December 2026 it gives a summary of every filing."""
    from ..clients import Clients

    s.owner_by_symbol = {}
    cl = Clients(server.folder() / "_cache")
    pool = ProcessPoolExecutor(5)
    try:
        today = date.today()
        for m in reversed(months(first, today)):
            part, end = f"bse|{m:%Y-%m}", min(names.add_months(m, 1) - timedelta(days=1), today)
            if s.done(part) and end < today - timedelta(days=5) and not again:
                continue
            rows, page = [], 1
            while True:
                got = patient(cl.bse.announcements, page_no=page, from_date=datetime(m.year, m.month, 1), to_date=datetime(end.year, end.month, end.day), category="Company Update", subcategory="Award of Order / Receipt of Order")
                rows += got.get("Table") or []
                total = (got.get("Table1") or [{}])[0].get("ROWCNT") or 0
                if not got.get("Table") or len(rows) >= total or page > 60:
                    break
                page += 1
            if m >= date(2026, 10, 1):  # since then BSE leaves that field empty, and only the title says what a filing is
                for page in range(1, 60):
                    got = patient(cl.bse.announcements, page_no=page, from_date=datetime(m.year, m.month, 1), to_date=datetime(end.year, end.month, end.day), category="Others").get("Table") or []
                    rows += [x for x in got if BAGGED.search(x.get("NEWSSUB") or "")]
                    if not got:
                        break
            rows = list({x["NEWSID"]: x for x in rows}.values())
            link = lambda x: BSE_PDF.format("AttachLive" if (today - datetime.fromisoformat(x["NEWS_DT"][:19]).date()).days < 45 else "AttachHis", x["ATTACHMENTNAME"]) if x.get("ATTACHMENTNAME") else x.get("NSURL")  # noqa: E731
            papers = dict(zip([x["NEWSID"] for x in rows], pool.map(paper, [link(x) or "" for x in rows], chunksize=2)))
            for x in sorted(rows, key=lambda x: x["NEWS_DT"]):
                when = datetime.fromisoformat(x["NEWS_DT"][:19]).date()
                text = x.get("MORE") or x.get("HEADLINE") or ""
                save_order(s, company=x["SLONGNAME"], nse=None, when=when, text=text, title=x.get("NEWSSUB") or x.get("HEADLINE") or "", url=link(x), key=f"bse|{x['NEWSID']}", name="BSE filing", full=papers[x["NEWSID"]])
            s.finish(part, len(rows))
            say(f"BSE orders {m:%B %Y}: {len(rows)} filings")
        for m in reversed(months(date(2026, 10, 1), today)):
            part, end = f"nse|{m:%Y-%m}", min(names.add_months(m, 1) - timedelta(days=1), today)
            if s.done(part) and end < today - timedelta(days=5) and not again:
                continue
            got = [x for x in patient(cl.nse.announcements, from_date=datetime(m.year, m.month, 1), to_date=datetime(end.year, end.month, end.day)) if x["desc"] in NSE_KINDS]
            papers = dict(zip([x["seq_id"] for x in got], pool.map(paper, [x["attchmntFile"] or "" for x in got], chunksize=2)))
            for x in reversed(got):
                text = x.get("voiceSummary") or x.get("attchmntText") or ""
                save_order(s, company=x["sm_name"], nse=x["symbol"], when=datetime.strptime(x["sort_date"][:10], "%Y-%m-%d").date(), text=text, title=x["desc"], url=x["attchmntFile"], key=f"nse|{x['seq_id']}", name="NSE filing", full=papers[x["seq_id"]])
            s.finish(part, len(got))
            say(f"NSE orders {m:%B %Y}: {len(got)} filings")
    finally:
        pool.shutdown(cancel_futures=True)
        cl.close()


def read_order(company: str, text: str, title: str, full: str) -> dict:
    """What one filing says: its headline first, then the table that SEBI prescribes, then the letter or press release."""
    head = names.clean(text) or names.clean(title)
    bare = len(head) < 70 or bool(re.search(r"Award_of_Order|enclos(?:e|ed|ing) (?:a |herewith|the )?", head))
    full = re.sub(r"&#[\d\s]{2,8};", " ", full)
    table, letter = names.order_table(full), names.body(full) if full else ""
    letter = re.sub(r"^.{0,700}?(?=In addition to the (?:aforementioned|above|said))", "", letter)  # a monthly total that comes on top of an order told before
    asked = " ".join(table.get(k, "") for k in ("nature", "terms"))
    sec, sub = names.sector(names.scope(head) or "")
    what = names.scope(head)
    if table:
        for k in ("nature", "terms"):  # the answer itself is the name of the work
            a = re.sub(r"^\W+", "", table.get(k, ""))
            if 15 <= len(a) <= 400 and names.sector(a)[0] and (not what or not names.place(what)[0] and names.place(a)[0]):
                what = a
        what = what or names.scope(asked)
    what = what or names.scope(letter)
    if what and (m := re.match(r"(.{40,}?[a-z)])\.\s+(?=[A-Z])", what)):
        what = m[1]
    what = what and re.sub(r"^.{0,160}?(?:order|contract|LOA|award) to .{0,90}? (?:for|towards) (?:the )?|^Scope of Work\W+(?:The Company is responsible for )?", "", what)
    if what and re.search(r"work order to|been awarded by|has granted", what):
        what = None
    said = f"{head}. {asked}" if asked else f"{head}. {letter}"
    if not sec:
        sec, sub = next((x for x in (names.sector(what or ""), names.sector(head), names.sector(asked), names.sector(letter[:700]), names.sector(names.giver(table.get("giver")) or "")) if x[0]), (None, None))
    size = table.get("size", "")
    foreign = table.get("where", "") + " " + table.get("whom", "")
    abroad = bool(re.match(r"\W*international", table.get("where", ""), re.I) or re.match(r"\W*(?:by )?(?:an? )?international", table.get("whom", ""), re.I)) if foreign.strip() else bool(names.ABROAD.search(said)) and not re.search(r"\b(domestic|in india)\b", said, re.I)
    called = next((a for k in ("nature", "terms") if len(a := re.sub(r"^\W+", "", table.get(k, ""))) > 14), None)
    if (m := re.search(r"\((Significant|Large|Major|Mega|Ultra-?Mega)\s*\*?\)", f"{head} {full[:3000]}", re.I)) and (m2 := re.search(r"Value in .{0,12}?Cr\W*((?:(?:\d[\d,]*\s*to\s*|>\s*)[\d,]+\s*){3,5})", full)):  # L&T gives a class with every order, not a sum
        kinds = re.findall(r"Significant|Large|Major|Ultra-?\s?Mega|Mega", re.split(r"Value in", full)[0][-120:], re.I)
        limits = re.findall(r"\d[\d,]*\s*to\s*[\d,]+|>\s*[\d,]+", m2[1])
        rank = [k.lower().replace("-", "") for k in kinds].index(m[1].lower().replace("-", "")) if m[1].lower().replace("-", "") in [k.lower().replace("-", "") for k in kinds] else 99
        band = f"order class {m[1]}: ₹ {limits[rank].replace('>', 'more than')} crore" if len(kinds) == len(limits) and rank < len(limits) else None
    else:
        band = None
    parts = [f"{n}: {table[k][:700]}" for n, k in (("Awarded by", "giver"), ("Nature", "nature"), ("Terms", "terms"), ("Domestic or international", "where"), ("To be executed", "time"), ("Size", "size")) if table.get(k)]
    return {"head": head, "what": what, "sector": sec, "subsector": sub, "said": said, "abroad": abroad, "table": bool(table), "giver": names.giver(table.get("giver")) or names.awarded_by(head, company) or (None if table else names.awarded_by(letter, company)),
            "value": names.money(size) or names.plain_rupees(size) or names.money(head) or names.money(letter[:900] if not table else asked), "time": table.get("time"), "joint": JOINT.search(said), "called": called, "band": band,
            "evidence": (head + ("  |  " + " | ".join(parts) if parts else "  |  " + letter if letter and bare else ""))[:3900]}


def save_order(s: Saver, *, company: str, nse: str | None, when: date, text: str, title: str, url: str | None, key: str, name: str, full: str = "") -> str | None:
    """One filing about an order. What is not infrastructure is left out. A project is only made when the text says what is built, and for whom or where."""
    s.count["records_read"] += 1
    r = read_order(company, text, title, full)
    sec, sub, what, giver, value, said, abroad = (r[k] for k in ("sector", "subsector", "what", "giver", "value", "said", "abroad"))
    if names.NO_ORDER.search(r["head"]) or re.search(r"\btribunal|\bcourt\b", giver or "", re.I) or not sec and not (BUILDERS.search(company) or names.key(company) in MAIN):
        s.count["skipped"] += 1
        return None
    cid = s.company(company, nse=nse)
    if not cid:
        s.count["skipped"] += 1
        return None
    text = r["evidence"]
    if giver and (names.key(giver) == names.key(company) or s.con.execute("SELECT company_id FROM company_aliases WHERE alias_key = %s", [names.key(giver)]).fetchone() == (cid,)):
        giver = None
    lowest, ended = bool(names.LOWEST.search(said)) and not re.search(r"letter of (?:award|acceptance|intent)|\bLO[AI]\b|work order", said, re.I), bool(names.ENDED.search(r["head"]))
    state, city = names.place(what or "")
    if not state and what:
        state, city = names.place(re.sub(re.escape(company), "", said, flags=re.I))
        if not state and giver:
            state, city = names.place(giver)
    due = names.finish(f"to be completed within {r['time']}" if r["time"] else said, when) or (names.a_date(m[1]) if r["time"] and (m := re.search(names._D, r["time"], re.I)) else None)
    due = due if due and due > when else None
    sure = "Medium" if value and giver and what else "Low"
    known = s.con.execute("SELECT project_id FROM project_sources WHERE source_key = %s", [_key(s, key)]).fetchone()
    if known:
        s.source(name=name, url=url, title=title, published=when, kind="Exchange filing", excerpt=text, confidence=sure, status="Read by program", key=key, company=cid)
        return known[0]
    # the same order, told to the other exchange or told again: the same amount within days, or the same work within months (first as the lowest bidder, then with the letter of award)
    called = names.short(what) if what else names.short(r["called"]) if r["called"] else "Order, details in the filing" if re.search(r"Award_of_Order|Regulation 30|enclos|^.{0,24}$", r["head"]) else names.short(r["head"], 160)
    if r["band"]:
        called = f"{called} ({r['band']})"
    twin = s.con.execute("""SELECT contract_id, project_id, contract_status, award_date FROM contracts WHERE winning_company_id = %(c)s AND contract_type LIKE 'Order%%' AND contract_status <> 'Terminated' AND NOT %(ended)s AND (
        award_date BETWEEN %(d)s::date - 5 AND %(d)s::date + 5 AND (contract_value = %(v)s OR contract_name = %(n)s AND (contract_value IS NULL OR %(v)s::numeric IS NULL))
        OR award_date BETWEEN %(d)s::date - 200 AND %(d)s::date + 200 AND %(w)s AND contract_name = %(n)s AND coalesce(contract_value, -1) = coalesce(%(v)s::numeric, -1)) ORDER BY abs(award_date - %(d)s::date) LIMIT 1""",
                         {"c": cid, "d": when, "v": value, "n": called, "w": bool(what), "ended": ended}).fetchone()
    if twin:
        src, _ = s.source(name=name, url=url, title=title, published=when, kind="Exchange filing", excerpt=text, confidence=sure, status="Read by program", key=key, project=twin[1], company=cid)
        if twin[2] == "Lowest bidder" and not lowest:
            s.won(twin[0], when, src)
        return twin[1]
    pid = None
    role = names.role((what or "") + ". " + said[:600])
    gives = giver and (names.key(giver) in MAIN or (s.listed.get(names.key(giver)) and BUILDERS.search(giver)))  # a contractor that passes on a part of its work
    if gives and role not in ("Equipment supplier", "Consultant"):
        role = "Subcontractor"
    if what and "•" not in what and sec and (state or giver and role != "Equipment supplier") and not abroad and not ended:  # goods for an unknown place are an order, not a project
        wsec, wsub = names.sector(what)
        oname = names.short(what)
        ids = s.find_project([], oname, state)
        src, _ = s.source(name=name, url=url, title=title, published=when, kind="Exchange filing", excerpt=text, confidence=sure, status="Read by program", key=key, company=cid)
        if ids and s.con.execute("SELECT 1 FROM project_identifiers WHERE project_id = %s", [ids]).fetchone():
            pid = ids  # a project of MoSPI or the World Bank: its own figures stay
        else:
            pid = s.project(dict(official_project_name=oname, sector=wsec or sec, subsector=wsub or sub, state=state, city=city, project_owner=None if gives else giver, implementing_authority=None if gives else giver, award_date=None if lowest else when, expected_completion_date=due,
                                 description=text[:3000], project_status="Tender" if lowest else "Awarded"), [], when, lambda p: src, "Order reported to the exchange")
        s.con.execute("UPDATE project_sources SET project_id = %s WHERE source_id = %s", [pid, src])
    else:
        src, _ = s.source(name=name, url=url, title=title, published=when, kind="Exchange filing", excerpt=text, confidence=sure, status="Read by program", key=key, company=cid)
    status = "Terminated" if ended else "Lowest bidder" if lowest else "Awarded"
    kid, _ = s.contract(f"order|{key}", pid, cid, src, None, when, contract_name=called, consortium_details=r["joint"] and names.short(r["joint"][0], 200), awarding_authority=giver, contract_value=value, contract_currency="INR" if value else None, contract_type="Order abroad, reported to the exchange" if abroad else "Order reported to the exchange",
                        award_date=when, contractual_completion_date=due, contract_status=status)
    if pid:
        s.relate(pid, cid, role, src, sure, "Read by program", kid, contract_value=value, contract_currency="INR" if value else None, contract_award_date=when, contract_completion_date=due,
                 relationship_status="Lowest bidder" if lowest else "Active")
        for m in names.members(r["joint"][1] + " JV")[1] or [r["joint"][1]] if r["joint"] else ():  # only partners that are known by name: the text is free
            row = s.con.execute("SELECT company_id FROM company_aliases WHERE alias_key = %s", [names.key(m)]).fetchone()
            if row and row[0] != cid:
                s.relate(pid, row[0], "Joint venture partner", src, "Low", "Read by program", kid, contract_award_date=when)
        if giver and (s.con.execute("SELECT 1 FROM company_aliases WHERE alias_key = %s", [names.key(giver)]).fetchone() or re.search(r"\b(Limited|LLP|Authority|Corporation|Railways?|Department|Board|Ministry|Nigam|Company|Municipal)\b", giver)):
            if (owner := s.company(giver)) and owner != cid:
                s.relate(pid, owner, "Contractor" if gives else "Project owner", src, sure, "Read by program")
    if s.count["records_read"] % 200 == 0:
        s.con.commit()
    return pid


# --------------------------------------------------------------------------- everything
ALL = {"mospi": ("MoSPI", mospi), "world": ("World Bank", world), "orders": ("Exchanges", orders)}


def collect(which: list[str] | None = None, say=print, db: str | None = None, again: bool = False, **more) -> dict:
    """Run the collectors. One that fails does not stop the others. Returns {name: counts or what went wrong}."""
    from .. import system

    out = {}
    server.folder().mkdir(parents=True, exist_ok=True)
    with (server.folder() / f"collecting{'-' + db if db else ''}").open("w") as f:
        if not system.lock(f):
            raise RuntimeError("The infrastructure data is being collected already.")
        have = listed()
        con = server.connect(db)
        try:
            Saver(con, "seed", have).seed()
            for w in which or ALL:
                title, fn = ALL[w]
                s = Saver(con, title, have)
                try:
                    with s.run():
                        fn(s, say, again, **(more if w == "orders" else {}))
                    out[w] = dict(s.count)
                except Exception as e:  # noqa: BLE001 - the next source may work
                    out[w] = {**s.count, "error": f"{type(e).__name__}: {e}"}
                say(f"{title}: {json.dumps(out[w])}")
                refresh(con)
        finally:
            con.close()
    return out
