"""Number 28 of delta: search a company, see every known project, open a project, see everybody in it and the papers that say so.

`delta infra` opens its own prompt; `delta infra larsen toubro` or `delta infra "show metro projects where Siemens is a technology provider"` goes there at once."""
from __future__ import annotations

import re
import sys
from datetime import date

from rich.text import Text

from .. import app, auth, columns, files, tabs
from ..text import ask as ask_line, num
from . import ask, server

ROWS = 25
EXCEL = 200_000
LIME = app.LIME


# --------------------------------------------------------------------------- how things are written
def amount(v, cur: str | None) -> str:
    """₹ in crore, dollars in million, as the source gave it: nothing is converted."""
    if v is None:
        return "–"
    v = float(v)
    if cur == "INR":
        return f"₹ {num(v / 1e7, 0 if v >= 1e10 else 2)} cr"
    if cur == "USD":
        return f"US$ {num(v / 1e6, 2 if v >= 1e4 else 4)} m"
    return f"{num(v, 0)} {cur or ''}".strip()


def both(inr, usd) -> str:
    return " + ".join(amount(v, c) for v, c in ((inr, "INR"), (usd, "USD")) if v) or "not disclosed"


def head(text: str) -> Text:
    return Text(text, f"bold {LIME}")


def facts(pairs: list[tuple]) -> list[Text]:
    """Name and value in two columns; what is not known is left out."""
    pairs = [(k, v) for k, v in pairs if v not in (None, "", "–")]
    wide = max((len(k) for k, _ in pairs), default=0)
    return [Text.assemble((f"{k:<{wide}}  ", "dim"), app.cell(v)) for k, v in pairs]


def status(p: dict) -> str:
    s = p["status"] if "status" in p else p["project_status"]
    s = "Awarded, no news since" if s == "Awarded" and p["phase"] == "Not known now" else s
    return s + (", delayed" if p.get("delayed") else "")


STATUS = {"Status": lambda v: "#d8c39a" if "delayed" in v else app.SELL if v.startswith(("Completed", "Commissioned")) else ""}


def short(s, n: int = 110) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


# --------------------------------------------------------------------------- views: each can be shown, paged, opened by number and saved
class View:
    """One list or page. `items`: what its numbers open, as (kind, id)."""

    title, size = "", ROWS

    def __init__(self):
        self.page, self.items, self.total = 0, [], 0

    def parts(self, con):
        raise NotImplementedError

    def more(self) -> bool:
        return (self.page + 1) * self.size < self.total

    def foot(self, what: str):
        if self.total > self.size:
            a = self.page * self.size
            yield Text(f"{num(a + 1)} to {num(min(a + self.size, self.total))} of {num(self.total)} {what}." + (" n: next page." if self.more() else "") + (" p: page before." if self.page else ""), "dim")

    def sheets(self, con) -> list[tuple[str, list[str], list[tuple]]]:
        raise app.Stop("This page cannot be saved. Open a company, a project or a list first.")


def project_columns(mine: bool):
    cols = ["#", "Project", "Sector", "State", "District", *(["Role", "Contract value", "Awarded"] if mine else ["Awarded to", "Owner"]), "Project value", "Started", "Expected end", "Status", "Source"]
    return [c for c in cols if c != "Source"] if not mine else cols


def winners(p: dict, n: int = 2) -> str:
    """Who got the work, builders before suppliers and consultants. Sources often name only the owner, and then the list says so."""
    got = p["winners"] or []
    return "; ".join(short(x, 60) for x in got[:n]) + (f"; and {num(len(got) - n)} more" if len(got) > n else "") if got else "not named"


def project_row(n, p: dict, mine: bool) -> tuple:
    return (n, short(p["project"]), p["subsector"] or p["sector"], p["state"], p["district"], *((p["role"], both(p["inr"], p["usd"]) + (f" ({p['contracts']} contracts)" if p["contracts"] > 1 else ""), p["award_date"]) if mine else (winners(p), short(p["owner"], 45))),
            amount(p["project_value"], p["currency"]), p["actual_start_date"], p["expected_completion"], status(p), *((p["verified"],) if mine else ()))


class Projects(View):
    def __init__(self, want: ask.Want, title: str = ""):
        super().__init__()
        self.want, self.title = want, title or f"Projects: {want.said()}"

    def parts(self, con):
        self.total, got = ask.projects(con, self.want, ROWS, self.page * ROWS)
        first, mine = self.page * ROWS, bool(self.want.companies)
        self.items = {first + i: ("project", p["project_id"]) for i, p in enumerate(got, 1)}
        yield Text(f"{self.title}", "bold")
        if not got:
            yield Text("No such project is in the database." + (" It knows contractors only from World Bank records and from what listed companies report." if mine else ""), "#d8c39a")
            for told, want in ask.wider(self.want):  # what is there when one condition is dropped
                if n := ask.projects(con, want, 1)[0]:
                    yield Text(f"Without '{told}': {num(n)} project{'s' * (n != 1)} ({want.said()}).", "dim")
            return
        cols = project_columns(mine)
        table = [project_row(first + i, p, mine) for i, p in enumerate(got, 1)]
        empty = {i for i, c in enumerate(cols) if c in ("District", "Started") and all(r[i] is None for r in table)}  # a column of dashes says nothing
        cols, table = [c for i, c in enumerate(cols) if i not in empty], [tuple(v for i, v in enumerate(r) if i not in empty) for r in table]
        yield from app.grid(cols, table, narrow=14, paint=STATUS)[1]
        yield from self.foot("projects")
        if mine:
            yield Text("Contract value is this company's own part, as disclosed; project value is the cost of the whole project.", "dim")

    def sheets(self, con):
        _, got = ask.projects(con, self.want, EXCEL)
        return [project_sheet("Projects", got)]


class Contracts(View):
    def __init__(self, title: str, **what):
        super().__init__()
        self.title, self.what = title, what

    def parts(self, con):
        self.total, got = ask.contracts(con, **self.what, limit=ROWS, offset=self.page * ROWS)
        first, of_project = self.page * ROWS, "project" in self.what
        self.items = {first + i: ("company", c["company_id"]) if of_project else ("project", c["project_id"]) for i, c in enumerate(got, 1) if (c["company_id"] if of_project else c["project_id"])}
        yield Text(self.title, "bold")
        if not got:
            yield Text("No contract is known.", "#d8c39a")
            return
        yield from app.grid(["#", "Awarded", "Contract", "Winner" if of_project else "Awarded by", "Value", "Due", "Status", "Source"],
                            [(first + i, c["award_date"], short(c["name"]), short(c["company"], 60) if of_project else short(c["authority"] or c["project"], 60), amount(c["value"], c["currency"]) + (f" ({c['part'].lower()})" if c["part"] else ""), c["due"], c["status"] + (", abroad" if (c["type"] or "").startswith("Order abroad") else ""), c["source"])
                             for i, c in enumerate(got, 1)], narrow=14)[1]
        yield from self.foot("contracts")

    def sheets(self, con):
        return [contract_sheet(ask.contracts(con, **self.what, limit=EXCEL)[1])]


class Sources(View):
    """The papers behind each company and project. `open 3` shows one in the browser."""

    size = 10

    def __init__(self, title: str, **what):
        super().__init__()
        self.title, self.what = title, what

    def parts(self, con):
        self.total, got = ask.evidence(con, **self.what, limit=self.size, offset=self.page * self.size)
        first = self.page * self.size
        self.items = {first + i: ("link", e["url"]) for i, e in enumerate(got, 1)}
        yield Text(self.title, "bold")
        for i, e in enumerate(got, first + 1):
            yield from [Text.assemble((f"{i:>4}  ", f"bold {LIME}"), (e["company"], "bold"), f"  {e['role']}  ", (f"{e['verified']}, confidence {e['confidence'].lower()}", "dim")),
                        Text(f"      {short(e['project'], 160)}"), Text(f"      {e['source']}, {app.cell(e['published'])}: {short(e['excerpt'], 420)}", "dim"), Text(f"      {e['url'] or 'no link'}", "dim", no_wrap=True, overflow="ignore")]
        yield from self.foot("sources")
        yield Text("Type a number to open that source in the browser.", "dim")

    def sheets(self, con):
        return [source_sheet(ask.evidence(con, **self.what, limit=EXCEL)[1])]


class History(View):
    size = 40

    def __init__(self, pid, name):
        super().__init__()
        self.pid, self.title = pid, f"History: {short(name, 90)}"

    def parts(self, con):
        self.total, got = ask.history(con, self.pid, self.size, self.page * self.size)
        yield Text(self.title, "bold")
        if not got:
            yield Text("Nothing has changed since this project was first saved.", "dim")
            return
        yield from app.grid(["Date", "What", "Before", "After", "Why"], [(h["date"], h["field"].replace("_", " "), self.value(h["field"], h["before"]), self.value(h["field"], h["after"]), h["reason"]) for h in got], narrow=14)[1]
        yield from self.foot("changes")

    @staticmethod
    def value(name, v):
        return f"{num(float(v), 0)}" if v and ("cost" in name or name in ("expenditure", "total_investment", "contract contract_value")) and re.fullmatch(r"-?[\d.]+", v) else short(v, 160) or None


class Company(View):
    def __init__(self, cid, group: bool = False):
        super().__init__()
        self.cid, self.group = cid, group

    def parts(self, con):
        d = self.data = ask.profile(con, self.cid, self.group)
        c, k = d["company"], d["counts"]
        self.ids, self.name = d["ids"], c["official_company_name"]
        self.want = ask.Want(companies=self.ids, who=self.name)
        self.title = self.name
        self.items = {}
        yield Text("")
        yield Text(self.name + (f"  ({c['brand_name']})" if c["brand_name"] and c["brand_name"] != self.name else ""), "bold")
        if d["group"]:
            yield Text(f"This page adds up {len(self.ids)} companies of the group.", "#d8c39a")
        yield from facts([("Type", c["company_type"]), ("Parent", c["parent"]), ("Headquarters", c["headquarters"]), ("Country", c["country"]), ("Business", c["business_sector"]), ("Listed", " / ".join(x for x in (c["nse_symbol"] and f"NSE {c['nse_symbol']}", c["bse_symbol"] and f"BSE {c['bse_symbol']}") if x)),
                          ("ISIN", c["isin"]), ("CIN", c["cin"]), ("LEI", c["lei"]), ("Website", c["website"]), ("Also written", short("; ".join(c["alternative_names"]), 200)), ("Members", "; ".join(m["name"] for m in d["members"]))])
        for title, what in (("Subsidiaries and companies of the group", d["children"]), ("Joint ventures", d["ventures"])):
            if what:
                yield Text(f"{title}: " + "; ".join(f"{x['name']} ({num(x['projects'])} project{'s' * (x['projects'] != 1)})" for x in what[:12]) + (f"; and {len(what) - 12} more" if len(what) > 12 else ""), "dim")
        yield Text("")
        yield from app.grid(["Projects", "Ongoing", "Completed", "Upcoming", "Delayed", "No recent news", "Contracts won", "Disclosed contract value"],
                            [(k["projects"], k["ongoing"], k["completed"], k["upcoming"], k["delayed"], k["unknown"], d["contracts"], both(d["value"]["INR"], d["value"]["USD"]))], title=None, narrow=10)[1]
        yield Text(f"Value disclosed for {num(d['valued'])} of {num(d['contracts'])} contracts." + (f" {num(d['without_project'])} of them do not name a project." if d["without_project"] else "") + (f" Lowest bidder, not yet awarded, in {num(d['lowest'])} more." if d["lowest"] else "") + (f" {num(d['abroad'])} orders from abroad are listed but not counted." if d["abroad"] else "")
                   + ("  Average size of its projects: " + " and ".join(f"{amount(v, cur)} ({num(n)})" for cur, (v, n) in d["sizes"].items()) + "." if d["sizes"] else ""), "dim")
        for title, what in (("sectors", d["sectors"]), ("states", d["states"])):
            if what:
                yield Text("")
                yield head(f"By {title[:-1]}")
                yield from app.grid([title[:-1].capitalize(), "Projects", "Contracts", "Contract value"], [(x[title[:-1]], x["projects"], x["contracts"], both(x["inr"], x["usd"])) for x in what[:10]], narrow=14)[1]
        if d["years"]:
            yield Text("")
            yield head("Contracts by year")
            yield from app.grid(["Year", "Contracts", "Disclosed value"], [(y["year"], y["contracts"], both(y["INR"], y["USD"])) for y in d["years"][:12]], narrow=14)[1]
        for title, what in (("Largest contracts", d["largest"]), ("Latest contracts", d["recent"])):
            if what:
                yield Text("")
                yield head(title)
                yield from app.grid(["Awarded", "Contract", "Value", "State", "Status"], [(x["award_date"], short(x["name"], 100), amount(x["value"], x["currency"]), x["state"], x["status"]) for x in what], narrow=14)[1]
        if d["history"]:
            yield Text("")
            yield head("Changes of the company")
            yield from app.grid(["Date", "What", "Before", "After", "Why"], [(h["date"], h["what"], h["before"], h["after"], h["why"]) for h in d["history"]], narrow=14)[1]
        if k["projects"]:
            yield Text("")
            inner = Projects(self.want, "All projects, the latest first")
            inner.page = self.page
            yield from inner.parts(con)
            self.items, self.total = inner.items, inner.total
        else:
            yield Text("No project of this company is known yet.", "#d8c39a")

    def sheets(self, con):
        d = ask.profile(con, self.cid, self.group)
        c, k = d["company"], d["counts"]
        over = [("Company", c["official_company_name"]), ("Parent", c["parent"]), ("Companies added up", len(d["ids"])), ("NSE", c["nse_symbol"]), ("BSE", c["bse_symbol"]), ("ISIN", c["isin"]), ("Projects", k["projects"]), ("Ongoing", k["ongoing"]), ("Completed", k["completed"]),
                ("Upcoming", k["upcoming"]), ("Delayed", k["delayed"]), ("No recent news", k["unknown"]), ("Contracts won", d["contracts"]), ("Contracts with a disclosed value", d["valued"]), ("Disclosed contract value, ₹ crore", round(d["value"]["INR"] / 1e7, 2)),
                ("Disclosed contract value, US$ million", round(d["value"]["USD"] / 1e6, 2)), ("Saved on", date.today())]
        want = ask.Want(companies=d["ids"], who=c["official_company_name"])
        return [("Summary", ["What", "Value"], over), project_sheet("Projects", ask.projects(con, want, EXCEL)[1]), contract_sheet(ask.contracts(con, companies=d["ids"], limit=EXCEL)[1]), source_sheet(ask.evidence(con, company=d["ids"], limit=EXCEL)[1]),
                ("By year", ["Year", "Contracts", "₹ crore", "US$ million"], [(y["year"], y["contracts"], round(y["INR"] / 1e7, 2), round(y["USD"] / 1e6, 2)) for y in d["years"]]),
                *((f"By {n}", [n.capitalize(), "Projects", "Contracts", "₹ crore", "US$ million"], [(x[n], x["projects"], x["contracts"], crore(x["inr"]), million(x["usd"])) for x in d[n + "s"]]) for n in ("sector", "state"))]


class Project(View):
    size = 30

    def __init__(self, pid):
        super().__init__()
        self.pid = pid

    def parts(self, con):
        p = self.data = ask.project(con, self.pid)
        self.title = self.name = p["official_project_name"]
        cur = p["currency"]
        yield Text("")
        yield Text(self.name, "bold")
        yield from facts([("Sector", " / ".join(dict.fromkeys(x for x in (p["sector"], p["subsector"]) if x))), ("Where", ", ".join(x for x in (p["city"], p["district"], p["state"], p["location"]) if x)), ("Status", status(p)), ("Size", p["project_size_category"]), ("Owner", p["project_owner"]),
                          ("Implemented by", p["implementing_authority"] if p["implementing_authority"] != p["project_owner"] else None), ("Funding", p["funding_model"]), ("Known as", "; ".join(p["alternative_names"])),
                          ("Numbers", "; ".join(f"{i['source_system']} {i['external_id']}" for i in p["ids"]))])
        yield Text("")
        money = [(n, amount(p[k], cur)) for n, k in (("Original cost", "original_project_cost"), ("Revised cost", "revised_project_cost"), ("Total investment", "total_investment"), ("Spent so far", "expenditure")) if p[k] is not None]
        done = [(n, f"{float(p[k]):g}%") for n, k in (("Physical progress", "physical_progress"), ("Money spent", "financial_progress")) if p[k] is not None]
        if money or done:
            yield from app.grid([n for n, _ in money + done], [tuple(v for _, v in money + done)], narrow=12)[1]
        days = [(n, p[k]) for n, k in (("Announced", "announcement_date"), ("Approved", "approval_date"), ("Tender", "tender_date"), ("Awarded", "award_date"), ("Started", "actual_start_date"), ("Planned end", "expected_completion_date"), ("Revised end", "revised_completion_date"),
                                        ("Completed", "actual_completion_date"), ("Commissioned", "commissioning_date")) if p[k]]
        if days:
            yield from app.grid([n for n, _ in days], [tuple(v for _, v in days)], narrow=11)[1]
        yield Text("")
        yield head("Companies in this project")
        got = p["companies"]
        self.total = len(got)
        part = got[self.page * self.size:(self.page + 1) * self.size]
        first = self.page * self.size
        self.items = {first + i: ("company", c["company_id"]) for i, c in enumerate(part, 1)}
        if got:
            yield from app.grid(["#", "Company", "Role", "Contracts", "Contract value", "Awarded", "Status", "Source"],
                                [(first + i, c["company"] + (f" (of {c['parent_company']})" if c["parent_company"] else ""), c["roles"], c["contracts"], both(c["inr"], c["usd"]) if c["contracts"] else None, c["last_award"], c["status"], c["verified"]) for i, c in enumerate(part, 1)], narrow=14)[1]
            yield from self.foot("companies")
        if not any(set(c["roles"].split(", ")) & set(ask.CONTRACTOR) for c in got):
            yield Text("The contractor is not identified in any source that was read.", "#d8c39a")
        yield Text("")
        if p["description"]:
            yield Text(short(p["description"], 700), "dim")
        yield Text(f"contracts: {num(p['n_contracts'])}   tenders: {num(p['n_tenders'])}   sources: {num(p['n_sources'])}   history: {num(p['n_history'])} changes" + (f"   Last checked {p['last_verified_at']:%d %b %Y}" if p["last_verified_at"] else ""), LIME)

    def sheets(self, con):
        p = ask.project(con, self.pid)
        plain = [(k.replace("_", " ").capitalize(), "; ".join(v) if isinstance(v, list) else v) for k, v in p.items() if k not in ("companies", "ids", "search", "name_key", "project_id", "created_at", "updated_at") and not k.startswith("n_") and v not in (None, [])]
        return [("Project", ["What", "Value"], plain), ("Companies", ["Company", "Parent", "Roles", "Contracts", "₹ crore", "US$ million", "First award", "Last award", "Status", "Source"],
                 [(c["company"], c["parent_company"], c["roles"], c["contracts"], crore(c["inr"]), million(c["usd"]), c["first_award"], c["last_award"], c["status"], c["verified"]) for c in p["companies"]]),
                contract_sheet(ask.contracts(con, project=self.pid, limit=EXCEL)[1]), source_sheet(ask.evidence(con, project=self.pid, limit=EXCEL)[1]),
                ("History", ["Date", "What", "Before", "After", "Why"], [(h["date"], h["field"], h["before"], h["after"], h["reason"]) for h in ask.history(con, self.pid, EXCEL)[1]])]


class Table(View):
    """A list made by a function: `rows(con)` gives (columns, rows, what the numbers open)."""

    def __init__(self, title, make, note=""):
        super().__init__()
        self.title, self.make, self.note = title, make, note

    def parts(self, con):
        cols, table, self.items = self.make(con)
        self.total = len(table)
        yield Text(self.title, "bold")
        if not table:
            yield Text("Nothing found.", "#d8c39a")
            return
        yield from app.grid(cols, table, narrow=16)[1]
        if self.note:
            yield Text(self.note, "dim")

    def sheets(self, con):
        cols, table, _ = self.make(con)
        return [("List", cols, table)]


class Overview(View):
    title = "What is in the database"

    def parts(self, con):
        o = ask.overview(con)
        yield Text("")
        yield Text("India Infrastructure Intelligence", "bold")
        yield from app.grid(["Projects", "Companies", "Contracts", "Tenders", "Company in project", "Sources", "Changes kept", "Contractor not known"], [(o["projects"], o["companies"], o["contracts"], o["tenders"], o["relations"], o["sources"], o["changes"], o["nobody"])], narrow=10)[1]
        for title, cols, table in (("Status", ["Status", "Projects", "Delayed"], [({"Not known now": "Awarded, no later news"}.get(x["phase"], x["phase"]), x["projects"], x["delayed"]) for x in o["phases"]]),
                                   ("Sectors", ["Sector", "Projects", "Ongoing", "Cost of the ongoing ones in ₹"], [(x["sector"], x["projects"], x["ongoing"], amount(x["inr"], "INR")) for x in o["sectors"]]),
                                   ("States with the most projects", ["State", "Projects", "Ongoing"], [(x["state"], x["projects"], x["ongoing"]) for x in o["states"]]),
                                   ("Last collected", ["Source", "When", "Result", "Read", "New projects", "New contracts", "Changes", "Message"], [(r["source"], r["finished_at"] and r["finished_at"].replace(tzinfo=None, microsecond=0), r["status"], r["records_read"], r["projects_new"], r["contracts_new"], r["changes"], short(r["message"], 120) or None) for r in o["runs"]])):
            yield Text("")
            yield head(title)
            yield from app.grid(cols, table, narrow=14)[1] if table else [Text("Nothing yet.", "dim")]


def compare(a: tuple, b: tuple) -> Table:
    def make(con):
        x, y = (ask.profile(con, c) for c, _ in (a, b))
        line = [("Projects", lambda d: num(d["counts"]["projects"])), ("Ongoing", lambda d: num(d["counts"]["ongoing"])), ("Completed", lambda d: num(d["counts"]["completed"])), ("Upcoming", lambda d: num(d["counts"]["upcoming"])), ("Delayed", lambda d: num(d["counts"]["delayed"])),
                ("Contracts won", lambda d: num(d["contracts"])), ("Disclosed contract value", lambda d: both(d["value"]["INR"], d["value"]["USD"])), ("Contracts with a value", lambda d: num(d["valued"])),
                ("Average project size", lambda d: " and ".join(amount(v, cur) for cur, (v, _) in d["sizes"].items()) or "–"), ("Largest contract", lambda d: next((f"{amount(c['value'], c['currency'])}: {short(c['name'], 70)}" for c in d["largest"] if c["value"]), "–")),
                ("Main roles", lambda d: ", ".join(r["role"] for r in d["roles"][:3]) or "–"), ("Main sectors", lambda d: ", ".join(f"{s['sector']} ({s['projects']})" for s in d["sectors"][:4]) or "–"), ("Main states", lambda d: ", ".join(f"{s['state']} ({s['projects']})" for s in d["states"][:4]) or "–")]
        both_in = ask.rows(con, "SELECT count(*) AS n FROM (SELECT project_id FROM project_company_relationships WHERE company_id = ANY(%s) INTERSECT SELECT project_id FROM project_company_relationships WHERE company_id = ANY(%s)) q", [x["ids"], y["ids"]])[0]["n"]
        return ["#", "", a[1], b[1]], [*((None, n, f(x), f(y)) for n, f in line), (None, "Projects with both", num(both_in), num(both_in))], {1: ("company", a[0]), 2: ("company", b[0])}

    return Table(f"{a[1]} and {b[1]}", lambda con: (lambda c, t, i: (c[1:], [r[1:] for r in t], i))(*make(con)), "Rupees and dollars are kept apart, as disclosed. 1 opens the first company, 2 the second.")


def partners(ids: list, name: str) -> Table:
    def make(con):
        got = ask.partners(con, ids)
        return ["#", "Company", "Projects together", "Roles there", "For example"], [(i, x["company"], x["shared"], x["roles"], short(x["example"], 80)) for i, x in enumerate(got, 1)], {i: ("company", x["company_id"]) for i, x in enumerate(got, 1)}

    return Table(f"In the same projects as {name}", make)


def together() -> Table:
    def make(con):
        got = ask.together(con)
        return ["#", "Project", "Sector", "State", "Companies", "Who"], [(i, short(x["project"], 90), x["sector"], x["state"], x["companies"], short(x["who"], 160)) for i, x in enumerate(got, 1)], {i: ("project", x["project_id"]) for i, x in enumerate(got, 1)}

    return Table("Projects in which several companies work", make)


def found_companies(text: str, got: list[dict]) -> Table:
    def make(con):
        return (["#", "Company", "Part of", "Type", "Ticker", "Projects", "Contracts"], [(i, x["name"] + (f" ({x['brand']})" if x["brand"] and x["brand"] not in x["name"] else ""), x["parent"], x["type"], x["nse"], x["projects"], x["contracts"]) for i, x in enumerate(got, 1)],
                {i: ("company", x["company_id"]) for i, x in enumerate(got, 1)})

    return Table(("Nothing is called exactly so. Closest to" if got and got[0]["rank"] == 4 else "Companies like") + f" '{text}'", make, "Type a number to open one.")


# --------------------------------------------------------------------------- Excel
def crore(v):
    return None if v is None else round(float(v) / 1e7, 2)


def million(v):
    return None if v is None else round(float(v) / 1e6, 3)


def project_sheet(name: str, got: list[dict]):
    return name, ["Project", "Sector", "Subsector", "State", "District", "Company role", "Project value, ₹ crore", "Project value, US$ million", "Contract value, ₹ crore", "Contract value, US$ million", "Contracts", "Award date", "Actual start date", "Expected completion", "Current status",
                  "Delayed", "Physical progress %", "Awarded to", "Owner", "Source verification", "Confidence"], [
        (p["project"], p["sector"], p["subsector"], p["state"], p["district"], p["role"], crore(p["project_value"]) if p["currency"] == "INR" else None, million(p["project_value"]) if p["currency"] == "USD" else None, crore(p["inr"]), million(p["usd"]), p["contracts"],
         p["award_date"], p["actual_start_date"], p["expected_completion"], p["status"] if p["phase"] != "Not known now" else f"{p['status']}, no news since", "yes" if p["delayed"] else "no", p["progress"], "; ".join((p["winners"] or [])[:50]) or None, p["owner"], p["verified"], p["confidence"]) for p in got]


def contract_sheet(got: list[dict]):
    return "Contracts", ["Award date", "Contract", "Package", "Winner", "Consortium", "Awarded by", "Value, ₹ crore", "Value, US$ million", "Own part as", "Due", "Status", "Project", "Sector", "State", "Tender", "Source", "Verification", "Link"], [
        (c["award_date"], c["name"], c["package"], c["company"], c["consortium"], c["authority"], crore(c["value"]) if c["currency"] == "INR" else None, million(c["value"]) if c["currency"] == "USD" else None, c["part"], c["due"], c["status"], c["project"], c["sector"], c["state"], c["tender"],
         c["source"], c["verified"], c["url"]) for c in got]


def source_sheet(got: list[dict]):
    return "Sources", ["Company", "Role", "Project", "Award date", "Source", "Document", "Published", "Confidence", "Verification", "What it says", "Link"], [
        (e["company"], e["role"], e["project"], e["award_date"], e["source"], e["title"], e["published"], e["confidence"], e["verified"], e["excerpt"], e["url"]) for e in got]


def save_book(sheets: list[tuple], p) -> None:
    """An Excel file with a sheet for each list; for .csv and .parquet the main list only."""
    if p.suffix.lower() != ".xlsx":
        main = next((s for s in sheets if s[0] == "Projects"), sheets[0])
        files.save_rows(main[1], [tuple(float(v) if hasattr(v, "as_tuple") else v for v in r) for r in main[2]], p)
        return
    import openpyxl
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    from .. import system

    book = openpyxl.Workbook(write_only=True)
    total = 0
    for name, cols, table in sheets:
        ws = book.create_sheet(name[:31])
        ws.freeze_panes = "A2"
        for i, c in enumerate(cols, 1):
            longest = max([len(str(c)), *(len(str(r[i - 1])) for r in table[:300] if r[i - 1] is not None)])
            ws.column_dimensions[get_column_letter(i)].width = min(60, longest + 2)
        top = []
        for c in cols:
            x = WriteOnlyCell(ws, c)
            x.font = Font(bold=True)
            top.append(x)
        ws.append(top)
        for r in table[:files.EXCEL_ROWS]:
            line = []
            for v in r:
                v = float(v) if hasattr(v, "as_tuple") else v.replace(tzinfo=None) if getattr(v, "tzinfo", None) else v if v is None or isinstance(v, (int, float, bool)) or hasattr(v, "year") else re.sub(r"[\x00-\x08\x0b-\x1f]", " ", str(v))[:32000]
                x = WriteOnlyCell(ws, v)
                if isinstance(v, str):
                    x.data_type = "s"  # a name that begins with = is not a formula
                    if v.startswith("https://") and len(v) < 2000 and " " not in v:
                        x.hyperlink = v
                line.append(x)
            ws.append(line)
        if table:
            ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{len(table) + 1}"
        total += len(table)
    tmp = p.with_name(f".{p.name}.part")
    try:
        book.save(tmp)
        system.replace(tmp, p, 0)
    except PermissionError:
        raise app.Stop(f"{p.name} is open in another program. Close it there and try again.") from None
    finally:
        tmp.unlink(missing_ok=True)
    app.out.print(f"Saved {num(total)} rows on {len(sheets)} sheets to {p}", soft_wrap=True, markup=False)


# --------------------------------------------------------------------------- asking, with a list that appears while typing
def typing() -> bool:
    return bool(sys.stdin and sys.stdin.isatty() and app.out.is_terminal)


_session = None


def ask_company(prompt: str, completing: bool = True) -> str:
    """A line; while it is typed, the companies that fit are listed below it. Arrow keys choose one."""
    if not typing():
        return ask_line(prompt)
    global _session
    try:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.completion import Completer, Completion, ThreadedCompleter
        from prompt_toolkit.formatted_text import ANSI
        from prompt_toolkit.styles import Style
    except ImportError:
        return ask_line(prompt)

    class Names(Completer):
        def get_completions(self, document, event):
            text = document.text_before_cursor.strip()
            if len(text) < 2 or text.isdigit() or not completing or text.lower() in WORDS or len(text.split()) > 6:
                return
            try:
                with server.reading() as con:
                    got = ask.suggest(con, text)
            except Exception:  # noqa: BLE001 - the list must never break typing
                return
            for x in got:
                yield Completion(x["name"], start_position=-len(document.text_before_cursor), display=x["name"], display_meta=f"{num(x['projects'])} projects" + (f", of {x['parent']}" if x["parent"] else ""))

    if _session is None:
        from prompt_toolkit.key_binding import KeyBindings

        keys = KeyBindings()

        @keys.add("escape", eager=True)
        def _(event) -> None:  # one step back; with something typed it only clears that
            typed = event.current_buffer.text.strip()
            event.current_buffer.reset()
            if not typed:
                event.app.exit(result="b")

        _session = PromptSession(key_bindings=keys, style=Style.from_dict({"completion-menu.completion": "bg:#13161c #e0b46a", "completion-menu.completion.current": "bg:#e0b46a #0c0e12", "completion-menu.meta.completion": "bg:#1c1c1c #c8b890", "completion-menu.meta.completion.current": "bg:#e0b46a #0c0e12"}))
    return _session.prompt(ANSI(f"\x1b[1;38;2;224;180;106m{prompt}\x1b[0m"), completer=ThreadedCompleter(Names()), complete_while_typing=True, reserve_space_for_menu=8)


# --------------------------------------------------------------------------- the prompt
MENU = [("Search", [("1", "Search Company / Contractor", "any name or ticker"), ("2", "Search projects", "words of the name")]),
        ("Lists", [("3", "Under construction now", ""), ("4", "Company, state, sector", "all at once"), ("5", "Contractor not identified", "")]),
        ("Companies together", [("6", "Compare two companies", ""), ("7", "In the same project", "")]),
        ("Database", [("8", "What is in it", "and how fresh"), ("9", "Collect new data", "root")])]
KEYS = [("b", "Back"), ("s", "Save to Excel"), ("t", "Open in a new tab"), ("0", "Show this menu"), ("q", "Leave Infrastructure")]
COMPANY_WORDS = {"projects": "its projects", "ongoing": "", "completed": "", "upcoming": "", "delayed": "", "contracts": "contracts 2026: one year", "sources": "the papers behind it", "partners": "who else is in its projects", "group": "with its subsidiaries"}
PROJECT_WORDS = {"contracts": "", "tenders": "", "sources": "the papers behind it", "history": "what changed, and when"}
WORDS = {*COMPANY_WORDS, *PROJECT_WORDS, "menu", "back", "save", "quit", "exit", "update", "status", "open", "help", "info", "n", "p", "next"}
EXAMPLES = ["Show every infrastructure project awarded to L&T", "metro projects where Siemens is a technology provider", "highway projects where Afcons is the EPC contractor", "projects of KEC in Northeast India", "contracts awarded to NCC during 2026", "compare L&T and Tata Projects"]


class State:
    stack: list[View] = []


def trail() -> str:
    v = State.stack[-1] if State.stack else None
    return f"delta({auth.user})>>infra>>" + (f"{short(v.title, 40)}>>" if v else "") + " "


def menu() -> None:
    from .. import columns as c

    app.out.print()
    with server.reading() as con:
        n = con.execute("SELECT (SELECT count(*) FROM infrastructure_projects), (SELECT count(*) FROM companies), (SELECT count(*) FROM contracts)").fetchone()
    app.out.print(Text(f"India Infrastructure: {num(n[0])} projects, {num(n[1])} companies, {num(n[2])} contracts", "bold"))
    app.out.print()
    own = [(t, [x for x in items if x[0] != "9" or auth.role == "root"]) for t, items in MENU]
    for x in c.menu([*own, ("Keys", KEYS)]):
        app.out.print(x)
    app.out.print()
    app.out.print(Text("Type a number, a company, or a question, for example: " + EXAMPLES[1], "#d8c39a"), soft_wrap=True)


def show(v: View, fresh: bool = True) -> None:
    if fresh:
        State.stack.append(v)
        del State.stack[:-30]
    with app.loading() if app.out.is_terminal else _nothing(), server.reading() as con:
        parts = list(v.parts(con))
    app.emit(parts)
    if typing():
        hint = {Company: COMPANY_WORDS, Project: PROJECT_WORDS}.get(type(v))
        app.out.print(Text((("A number opens that line.   " if v.items else "") + ("Type: " + ", ".join(hint) + "   " if hint else "") + ("n next page   " if v.more() else "") + "s save to Excel   b back   0 menu").strip(), "dim"), soft_wrap=True)


class _nothing:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None


def open_item(kind: str, x) -> None:
    if kind == "link":
        open_link(x)
    else:
        show(Company(x) if kind == "company" else Project(x))


def open_link(url: str | None) -> None:
    import webbrowser

    if not url or not re.match(r"https?://[\w.-]+/", url):
        raise app.Stop("This source has no link.")
    if not typing() or not webbrowser.open(url):
        app.out.print(f"The link: {url}", soft_wrap=True, markup=False)
    else:
        app.out.print(f"Opened in your browser: {url}", soft_wrap=True, markup=False)


def find(text: str) -> None:
    """A company if the text is one, otherwise a question, otherwise words in the names of projects."""
    text = text.strip().strip("\"'")
    with server.reading() as con:
        got = ask.companies(con, text, 20)
        exact = [x for x in got if x["rank"] == 0]
        q = None if exact or got and got[0]["rank"] < 3 and len(text.split()) < 4 else ask.understand(con, text)
        if q and q.kind == "projects" and len(text.split()) < 3 and not q.want.companies and got and got[0]["rank"] < 3:
            q = None
        words = 0 if exact or q else ask.projects(con, ask.Want(text=text), 1)[0]
    if len(exact) == 1:
        return show(Company(exact[0]["company_id"]))
    if q:
        return answer(q)
    if got and (got[0]["rank"] < 4 or not words):
        return show(Company(got[0]["company_id"]) if len(got) == 1 and got[0]["rank"] < 4 else found_companies(text, got))
    if words:
        return show(Projects(ask.Want(text=text)))
    raise app.Stop(f"No company and no project is called '{text}'.")


def answer(q: ask.Question) -> None:
    w = q.want
    if q.kind == "compare":
        return show(compare(*q.others))
    if q.kind == "partners":
        return show(partners(w.companies, w.who))
    if q.kind == "together":
        return show(together())
    if q.kind == "contracts":
        return show(Contracts(f"Contracts of {w.who}" + (f" awarded in {w.year}" if w.year else ""), companies=w.companies, year=w.year))
    show(Projects(w))


def tenders(pid, name) -> Table:
    def make(con):
        got = ask.rows(con, "SELECT t.*, c.official_company_name AS winner FROM tenders t LEFT JOIN companies c ON c.company_id = t.awarded_company_id WHERE project_id = %s ORDER BY coalesce(publication_date, submission_deadline, award_date) DESC NULLS LAST LIMIT 500", [pid])
        return ["#", "Published", "Reference", "Tender", "Deadline", "Status", "Won by"], [(i, t["publication_date"], t["tender_reference_number"], short(t["tender_title"], 110), t["submission_deadline"], t["tender_status"], t["winner"]) for i, t in enumerate(got, 1)], {i: ("link", t["source_url"]) for i, t in enumerate(got, 1)}

    return Table(f"Tenders of {short(name, 80)}", make, "A number opens that tender in the browser.")


def inside(v: View, word: str, rest: str) -> bool:
    """The words that belong to the open company or project. False if this is none of them."""
    if isinstance(v, Company):
        w = ask.Want(companies=v.ids, who=v.name)
        if word in ("ongoing", "completed", "upcoming"):
            w.phase = word.capitalize()
            show(Projects(w))
        elif word == "delayed":
            w.delayed = True
            show(Projects(w))
        elif word == "projects":
            show(Projects(w))
        elif word == "contracts" and (not rest or re.fullmatch(r"(19|20)\d\d", rest)):
            show(Contracts(f"Contracts of {v.name}" + (f" awarded in {rest}" if rest else ""), companies=v.ids, year=int(rest) if rest else None))
        elif word == "sources":
            show(Sources(f"Sources for {v.name}", company=v.ids))
        elif word == "partners":
            show(partners(v.ids, v.name))
        elif word == "group":
            show(Company(v.cid, group=True))
        else:
            return False
        return True
    if isinstance(v, Project):
        if word == "contracts":
            show(Contracts(f"Contracts of {short(v.name, 90)}", project=v.pid))
        elif word == "tenders":
            show(tenders(v.pid, v.name))
        elif word == "sources":
            show(Sources(f"Sources for {short(v.name, 90)}", project=v.pid))
        elif word == "history":
            show(History(v.pid, v.name))
        else:
            return False
        return True
    return False


def save(v: View | None, name: str = "", force: bool = False) -> None:
    if not v:
        raise app.Stop("Open a company, a project or a list first; then s saves it.")
    if not name:
        stem = re.sub(r"\W+", "_", v.title or "infrastructure").strip("_")[:50] or "infrastructure"
        name, n = f"{stem}.xlsx", 1
        while (files.folder() / name).exists():
            n += 1
            name = f"{stem}_{n}.xlsx"
    p = files.target(name, force)
    with server.reading() as con:
        sheets = v.sheets(con)
    save_book(sheets, p)


def combined() -> None:
    """Number 4: company, state, sector, status and year together; Enter leaves one out."""
    w = ask.Want()
    with server.reading() as con:
        if (s := ask_company("  Company (Enter for all): ").strip()) and s.lower() != "all":  # all: the same as Enter
            got = ask.companies(con, s, 1)
            if not got or got[0]["rank"] == 4:
                raise app.Stop(f"No company is called '{s}'.")
            w.companies, w.who = ask.whole(con, got[0]["company_id"]), got[0]["name"]
        for q in ("State, or northeast", "Sector, for example highways, metro, solar", "Status: ongoing, completed, upcoming or delayed", "Award year"):
            s = ask_line(f"  {q} (Enter for all): ").strip()
            if s.lower() in ("q", "b"):
                return
            s = "" if s.lower() == "all" else s
            if s:
                x = ask.understand(con, s)
                if not x:
                    raise app.Stop(f"'{s}' is not known here.")
                for k in ("state", "northeast", "sector", "subsector", "phase", "delayed", "year"):
                    if v := getattr(x.want, k):
                        setattr(w, k, v)
    show(Projects(w))


def collect(which: list[str]) -> None:
    if auth.role != "root":
        raise app.Stop(auth.DENIED)
    from . import sources

    bad = [w for w in which if w not in sources.ALL]
    if bad:
        raise app.Stop(f"Choose from {', '.join(sources.ALL)}.")
    app.out.print(Text("Collecting from MoSPI, the World Bank, BSE and NSE. Ctrl+C stops it; the next time it goes on from there.", "dim"))
    try:
        out = sources.collect(which or None, lambda m: app.out.print(Text(m, "dim"), soft_wrap=True))
    except RuntimeError as e:
        raise app.Stop(str(e)) from None
    for name, x in out.items():
        app.out.print(Text(f"{sources.ALL[name][0]}: " + (x["error"] if "error" in x else f"{num(x['projects_new'])} new projects, {num(x['contracts_new'])} new contracts, {num(x['changes'])} changes"), "red" if "error" in x else "green"), soft_wrap=True)


def typed(line: str) -> bool:
    """Run one line. False to leave."""
    low = line.lower()
    v = State.stack[-1] if State.stack else None
    word, _, rest = low.partition(" ")
    if low in ("q", "quit", "exit"):
        return False
    if low in ("0", "menu"):
        State.stack.clear()
        menu()
    elif low in ("b", "back", ".."):
        if not State.stack:
            return False
        State.stack.pop()
        show(State.stack[-1], fresh=False) if State.stack else menu()
    elif low in ("n", "next", "p") and v:
        if low == "p" and not v.page or low != "p" and not v.more():
            raise app.Stop("There is no page before this." if low == "p" else "This is the last page.")
        v.page += -1 if low == "p" else 1
        show(v, fresh=False)
    elif word in ("s", "save") and not (rest and "." not in rest):
        save(v, line.partition(" ")[2].strip().strip("\"'"))
    elif word in ("info", "help", "?", "h", "i"):
        for x in [head("What can be typed here"), *facts([("a number", "opens that line of the list, or a point of the menu"), ("a company", "its profile and every project"), ("a question", "; ".join(EXAMPLES)), ("company page", ", ".join(COMPANY_WORDS)), ("project page", ", ".join(PROJECT_WORDS)),
                                                                 ("s, s file.xlsx", "save what is shown, with all its pages"), ("t 3, t larsen", "the same in a new tab"), ("b, 0, q", "back, menu, leave")])]:
            app.out.print(x, soft_wrap=True)
    elif v and v.items and (several := app.numbers(re.sub(r"^open\s+", "", low), max(v.items), spaces=False)) and len(several) > 1:
        missing = [n for n in several if n not in v.items]  # 1,3 or 2-4: each opened, the last one stays on the screen
        if missing:
            raise app.Stop(f"Not in this list: {', '.join(map(str, missing))}. 0 shows the menu.")
        for n in several:
            open_item(*v.items[n])
    elif m := re.fullmatch(r"(?:open\s+)?(\d{1,6})", low):
        n = int(m[1])
        if v and v.items:
            if n not in v.items:
                raise app.Stop("Type a number of this list. 0 shows the menu.")
            open_item(*v.items[n])
        else:
            choose(n)
    elif v and inside(v, word, rest):
        pass
    elif word == "update" and (not rest or all(x in ("mospi", "world", "orders") for x in rest.split())):
        collect(rest.split())
    elif low in ("status", "overview"):
        show(Overview())
    else:
        find(line)
    return True


def choose(n: int) -> None:
    if n == 1:
        if s := ask_company("  Search Company / Contractor: ").strip():
            with server.reading() as con:
                got = ask.companies(con, s, 20)
            if not got:
                raise app.Stop(f"No company is called '{s}'.")
            exact = [x for x in got if x["rank"] == 0]
            show(Company((exact or got)[0]["company_id"]) if len(exact) == 1 or len(got) == 1 and got[0]["rank"] < 4 else found_companies(s, got))
    elif n == 2:
        if s := ask_line("  Words of the project's name, place or owner: ").strip():
            show(Projects(ask.Want(text=s)))
    elif n == 3:
        show(Projects(ask.Want(phase="Ongoing"), "Projects under construction now"))
    elif n == 4:
        combined()
    elif n == 5:
        show(Projects(ask.Want(nobody=True), "Projects whose contractor is not identified yet"))
    elif n == 6:
        a, b = (ask_company(f"  {x} company: ").strip() for x in ("First", "Second"))
        with server.reading() as con:
            got = [ask.companies(con, x, 1) if x else [] for x in (a, b)]
        if not all(got) or any(g[0]["rank"] == 4 for g in got):
            raise app.Stop("Type two companies that are in the database.")
        show(compare(*((g[0]["company_id"], g[0]["name"]) for g in got)))
    elif n == 7:
        s = ask_company("  Company (Enter for the projects with the most companies): ").strip()
        if not s:
            return show(together())
        with server.reading() as con:
            got = ask.companies(con, s, 1)
            if not got or got[0]["rank"] == 4:
                raise app.Stop(f"No company is called '{s}'.")
            ids = ask.whole(con, got[0]["company_id"])
        show(partners(ids, got[0]["name"]))
    elif n == 8:
        show(Overview())
    elif n == 9:
        collect([])
    else:
        raise app.Stop("Type a number from the menu, 0 to 9.")


def new_tab(rest: str) -> None:
    """The same thing in a tab of its own. t 1,3: each in a tab."""
    v = State.stack[-1] if State.stack else None
    if v and v.items and (several := app.numbers(rest, max(v.items))) and len(several) > 1:
        for n in several:
            if n in v.items:
                new_tab(str(n))
        return
    if rest.isdigit() and v and int(rest) in v.items:
        kind, x = v.items[int(rest)]
        if kind == "link":
            return open_link(x)
        rest = f"@{kind}:{x}"
    elif not rest and v and isinstance(v, (Company, Project)):
        rest = f"@company:{v.cid}" if isinstance(v, Company) else f"@project:{v.pid}"
    tabs.new(f"infra {rest}".strip(), None, False)
    app.out.print(Text("Opened in a new tab.", "green"))


def first(line: str) -> None:
    """What was typed together with `infra`."""
    if m := re.fullmatch(r"@(company|project):([0-9a-f-]{36})", line):
        open_item(m[1], m[2])
    else:
        typed(line)


def session(line: str = "") -> None:
    """delta(root)>>infra>> until q or b. For a file or a pipe only the one line."""
    import psycopg

    State.stack = []
    if not typing():
        if line:
            first(line)
        else:
            menu()
        return
    if not line:
        menu()
    while True:
        try:
            if line:
                given, line = line, ""
                first(given)
                app.out.print()
            s = ask_company(trail()).strip()
            if not s:
                continue
            if m := re.fullmatch(r"(?:t|tab)(?:\s+(.+))?", s, re.I):
                new_tab((m[1] or "").strip())
                continue
            if tabs.ended():
                return
            if not typed(s):
                return
            app.out.print()
        except EOFError:
            return
        except KeyboardInterrupt:
            print("\n(b to go back, q to leave Infrastructure)")
        except (app.Stop, OSError) as e:
            app.err.print(Text(str(e), "red"), soft_wrap=True)
        except psycopg.Error as e:
            app.err.print(Text(f"The infrastructure database: {str(e).splitlines()[0]}", "red"), soft_wrap=True)


def main(a) -> None:
    """`delta infra ...`"""
    try:
        import psycopg
    except ImportError:
        raise app.Stop("Number 28 needs two more packages. Run setup_windows.bat again, or: pip install -r requirements.txt") from None

    line = " ".join(a.words).strip()
    try:
        if a.csv:
            if not line:
                raise app.Stop("Say what to save, for example: infra larsen --csv lt.xlsx")
            global show
            keep, State.stack = show, []
            show = lambda v, fresh=True: State.stack.append(v)  # noqa: E731 - find it, do not print it
            try:
                first(line)
            finally:
                show = keep
            save(State.stack[-1] if State.stack else None, a.csv, a.force)
        else:
            session(line)
    except psycopg.Error as e:
        raise app.Stop(f"The infrastructure database: {str(e).splitlines()[0]}") from None
