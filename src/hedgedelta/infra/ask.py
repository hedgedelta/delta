"""Searches, profiles and questions. Everything here is read from the database, nothing from the internet."""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from functools import lru_cache

from . import names

PHASES = ("Ongoing", "Completed", "Upcoming")
CONTRACTOR = ("EPC contractor", "Civil contractor", "Electrical contractor", "Mechanical contractor", "Technology provider", "Equipment supplier", "Operator", "Concessionaire", "Joint venture partner", "Consortium member", "Subcontractor", "Consultant", "Contractor")
COST = "coalesce(p.revised_project_cost, p.original_project_cost, p.total_investment)"
RATE = 85  # only for putting amounts in rupees and dollars into one order, never shown


def rows(con, sql: str, args=()) -> list[dict]:
    cur = con.execute(sql, args)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def like(s: str) -> str:
    return re.sub(r"([\\%_])", r"\\\1", s)


# --------------------------------------------------------------------------- companies
def companies(con, text: str, limit: int = 15) -> list[dict]:
    """Companies by exact or partial name, brand, other name, ticker; also the subsidiaries of one that fits exactly. The best first."""
    k, t = names.key(text), text.strip()
    if not k:
        return []
    found = _companies(con, k, t, limit)
    if not found and len(k) > 3:  # perhaps misspelt
        found = rows(con, """SELECT c.company_id, c.official_company_name AS name, c.brand_name AS brand, pa.official_company_name AS parent, c.company_type AS type, c.nse_symbol AS nse, coalesce(s.projects, 0) AS projects, coalesce(s.contracts, 0) AS contracts, 4 AS rank
            FROM (SELECT company_id, max(similarity(alias_key, %s) + word_similarity(%s, alias_key)) AS near FROM company_aliases GROUP BY 1 HAVING max(similarity(alias_key, %s) + word_similarity(%s, alias_key)) > 0.8 ORDER BY 2 DESC LIMIT %s) h JOIN companies c USING (company_id) LEFT JOIN companies pa ON pa.company_id = c.parent_company_id
            LEFT JOIN company_summary s ON s.company_id = c.company_id ORDER BY near DESC, projects DESC""", [k, k, k, k, limit])
    return found


def _companies(con, k: str, t: str, limit: int) -> list[dict]:
    return rows(con, """WITH exact AS (SELECT company_id FROM company_aliases WHERE alias_key = %(k)s UNION SELECT company_id FROM companies WHERE nse_symbol = upper(%(t)s) OR bse_symbol = %(t)s),
        hit AS (SELECT company_id, 0 AS rank FROM exact
          UNION ALL (SELECT company_id, 1 FROM companies WHERE parent_company_id IN (SELECT company_id FROM exact))
          UNION ALL (SELECT child_id, 3 FROM company_links WHERE parent_id IN (SELECT company_id FROM exact) LIMIT 200)
          UNION ALL (SELECT company_id, 1 FROM company_aliases WHERE alias_key LIKE %(start)s LIMIT 400)
          UNION ALL (SELECT company_id, 2 FROM company_aliases WHERE length(%(k)s) > 2 AND alias_key LIKE %(inside)s LIMIT 400)),
        best AS (SELECT company_id, min(rank) AS rank FROM hit GROUP BY 1)
        SELECT c.company_id, c.official_company_name AS name, c.brand_name AS brand, pa.official_company_name AS parent, c.company_type AS type, c.nse_symbol AS nse, coalesce(s.projects, 0) AS projects, coalesce(s.contracts, 0) AS contracts, b.rank
        FROM best b JOIN companies c USING (company_id) LEFT JOIN companies pa ON pa.company_id = c.parent_company_id LEFT JOIN company_summary s ON s.company_id = c.company_id
        ORDER BY b.rank, coalesce(s.projects, 0) + coalesce(s.contracts, 0) DESC, c.official_company_name LIMIT %(n)s""", {"k": k, "t": t, "start": like(k) + "%", "inside": "% " + like(k) + "%", "n": limit})


def suggest(con, text: str, limit: int = 10) -> list[dict]:
    """For the list that appears while typing: no guesses at misspellings until four letters are there."""
    return companies(con, text, limit) if len(names.key(text)) > 1 else []


def company(con, cid) -> dict:
    return rows(con, "SELECT c.*, pa.official_company_name AS parent FROM companies c LEFT JOIN companies pa ON pa.company_id = c.parent_company_id WHERE c.company_id = %s", [cid])[0]


def family(con, cid) -> list:
    """The company and every company below it."""
    return [r[0] for r in con.execute("""WITH RECURSIVE f AS (SELECT %s::uuid AS id UNION SELECT c.company_id FROM companies c JOIN f ON c.parent_company_id = f.id) SELECT id FROM f""", [cid]).fetchall()]


def whole(con, cid) -> list:
    """For a group such as Adani or Tata everything below it; for a company only itself."""
    kind = con.execute("SELECT company_type FROM companies WHERE company_id = %s", [cid]).fetchone()[0]
    return family(con, cid) if kind in ("Business group", "Holding company") else [cid]


# --------------------------------------------------------------------------- projects
@dataclass
class Want:
    """What somebody is looking for; everything that is set has to fit."""

    companies: list = field(default_factory=list)  # ids
    who: str = ""  # their name, to say it
    role: str | None = None
    sector: str | None = None
    subsector: str | None = None
    state: str | None = None
    northeast: bool = False
    phase: str | None = None
    delayed: bool = False
    year: int | None = None
    text: str | None = None
    nobody: bool = False  # no contractor known
    won: bool = False  # only where the company works for somebody, not where it is the owner

    def said(self) -> str:
        parts = [self.who + (" as the contractor" if self.won and self.who else ""), self.role and self.role.lower(), self.subsector or self.sector, self.state, self.northeast and "Northeast India", self.phase and self.phase.lower(), self.delayed and "delayed", self.year and f"awarded in {self.year}",
                 self.nobody and "contractor not identified", self.text and f"'{self.text}'"]
        return ", ".join(x for x in parts if x) or "all projects"


def wider(w: Want) -> list[tuple[str, Want]]:
    """The same wish with one condition less, each time another one: for an answer when nothing fits."""
    out = []
    for told, less in ((w.role and w.role.lower(), {"role": None}), (w.phase and w.phase.lower(), {"phase": None}), (w.state or (w.northeast and "Northeast India"), {"state": None, "northeast": False}),
                       (w.subsector or w.sector, {"sector": None, "subsector": None}), (w.year and f"awarded in {w.year}", {"year": None}), (w.delayed and "delayed", {"delayed": False})):
        if told:
            out.append((told, replace(w, **less)))
    return out if len(out) > 1 or w.companies else []


def _where(w: Want) -> tuple[str, list]:
    on, args = ["TRUE"], []

    def add(sql, *a):
        on.append(sql)
        args.extend(a)

    if w.companies or w.role or w.year or w.won:
        inner, a = ["r.project_id = p.project_id"], []
        for sql, v in (("r.company_id = ANY(%s)", w.companies or None), ("r.company_role = %s", w.role), ("r.contract_award_date BETWEEN make_date(%s, 1, 1) AND make_date(%s, 12, 31)", w.year)):
            if v:
                inner.append(sql)
                a += [v, v] if sql.count("%s") == 2 else [v]
        if w.won:
            inner.append("r.company_role NOT IN ('Project owner','Project developer','Financing institution')")
        add(f"EXISTS (SELECT 1 FROM project_company_relationships r WHERE {' AND '.join(inner)})", *a)
    if w.subsector:
        add("p.subsector = %s", w.subsector)
    elif w.sector:
        add("p.sector = %s", w.sector)
    if w.state:
        add("(p.state = %s OR p.location LIKE %s)", w.state, f"%{like(w.state)}%")
    if w.northeast:
        add("(s.region = 'Northeast' OR p.location ~ %s)", "|".join(names.NORTHEAST))
    if w.phase:
        add("s.phase = %s", w.phase)
    if w.delayed:
        add("s.delayed")
    if w.text:
        add("(p.search @@ websearch_to_tsquery('english', %s) OR lower(p.official_project_name) LIKE %s)", w.text, f"%{like(w.text.lower())}%")
    if w.nobody:
        add("EXISTS (SELECT 1 FROM unidentified_project_contractors u WHERE u.project_id = p.project_id)")
    return " AND ".join(on), args


def projects(con, w: Want, limit: int | None = 25, offset: int = 0) -> tuple[int, list[dict]]:
    """(how many, one page of them). With a company: its roles, contract value and award date in each; the latest first."""
    where, args = _where(w)
    n = con.execute(f"SELECT count(*) FROM infrastructure_projects p JOIN project_state s USING (project_id) WHERE {where}", args).fetchone()[0]
    mine = w.companies or None
    got = rows(con, f"""WITH page AS (SELECT p.*, s.phase, s.delayed, x.last_award FROM infrastructure_projects p JOIN project_state s USING (project_id)
            LEFT JOIN LATERAL (SELECT max(r.contract_award_date) AS last_award FROM project_company_relationships r WHERE r.project_id = p.project_id AND (%s::uuid[] IS NULL OR r.company_id = ANY(%s))) x ON TRUE
            WHERE {where} ORDER BY coalesce(x.last_award, p.award_date, p.actual_start_date, p.approval_date) DESC NULLS LAST, p.project_id LIMIT %s OFFSET %s)
        SELECT p.project_id, p.official_project_name AS project, p.sector, p.subsector, p.state, p.district, p.location, {COST} AS project_value, p.currency, p.project_status AS status, p.phase, p.delayed, p.physical_progress AS progress,
          p.actual_start_date, coalesce(p.revised_completion_date, p.expected_completion_date) AS expected_completion, p.project_owner AS owner, r.*, w.winners
        FROM page p LEFT JOIN LATERAL (
          SELECT string_agg(DISTINCT r.company_role, ', ') FILTER (WHERE %s::uuid[] IS NOT NULL) AS role, sum(r.contract_value) FILTER (WHERE r.contract_currency = 'INR' AND r.relationship_status NOT IN ('Replaced','Lowest bidder')) AS inr,
            sum(r.contract_value) FILTER (WHERE r.contract_currency = 'USD' AND r.relationship_status NOT IN ('Replaced','Lowest bidder')) AS usd, count(DISTINCT r.contract_id) AS contracts, max(r.contract_award_date) AS award_date,
            (array_agg(r.verification_status ORDER BY r.confidence_level = 'High' DESC, r.contract_award_date DESC NULLS LAST))[1] AS verified, (array_agg(r.confidence_level ORDER BY r.confidence_level = 'High' DESC))[1] AS confidence
          FROM project_company_relationships r WHERE r.project_id = p.project_id AND (%s::uuid[] IS NULL OR r.company_id = ANY(%s)) AND (%s::text IS NULL OR r.company_role = %s)) r ON TRUE
        LEFT JOIN LATERAL (
          SELECT array_agg(x.name ORDER BY x.helper, x.last DESC NULLS LAST, x.name) AS winners FROM (
            SELECT c.official_company_name || CASE WHEN bool_and(r.relationship_status = 'Lowest bidder') THEN ' (lowest bidder)' ELSE '' END AS name,
              bool_and(r.company_role IN ('Equipment supplier','Consultant')) AS helper, max(r.contract_award_date) AS last
            FROM project_company_relationships r JOIN companies c USING (company_id)
            WHERE r.project_id = p.project_id AND r.company_role NOT IN ('Project owner','Project developer','Financing institution') AND r.relationship_status NOT IN ('Replaced','Terminated')
            GROUP BY c.company_id, c.official_company_name) x) w ON TRUE
        ORDER BY coalesce(p.last_award, p.award_date, p.actual_start_date, p.approval_date) DESC NULLS LAST, p.project_id""",
               [mine, mine, *args, limit, offset, mine, mine, mine, w.role, w.role])
    return n, got


def project(con, pid) -> dict:
    """Everything about one project."""
    p = rows(con, "SELECT p.*, s.phase, s.delayed, s.region FROM infrastructure_projects p JOIN project_state s USING (project_id) WHERE p.project_id = %s", [pid])[0]
    p["ids"] = rows(con, "SELECT source_system, external_id FROM project_identifiers WHERE project_id = %s ORDER BY 1, 2", [pid])
    p["companies"] = rows(con, """SELECT company_id, company, parent_company, string_agg(DISTINCT company_role, ', ') AS roles, count(DISTINCT contract_id) AS contracts, sum(contract_value) FILTER (WHERE contract_currency = 'INR') AS inr,
        sum(contract_value) FILTER (WHERE contract_currency = 'USD') AS usd, min(contract_award_date) AS first_award, max(contract_award_date) AS last_award, string_agg(DISTINCT relationship_status, ', ') AS status,
        (array_agg(verification_status ORDER BY confidence_level = 'High' DESC))[1] AS verified FROM project_all_companies WHERE project_id = %s GROUP BY 1, 2, 3
        ORDER BY bool_or(company_role IN ('Project owner','Project developer')) DESC, coalesce(sum(contract_value) FILTER (WHERE contract_currency = 'INR'), 0) / 85 + coalesce(sum(contract_value) FILTER (WHERE contract_currency = 'USD'), 0) DESC, 2""", [pid])
    p["n_contracts"], p["n_tenders"], p["n_sources"], p["n_history"] = con.execute("""SELECT (SELECT count(*) FROM contracts WHERE project_id = %(p)s), (SELECT count(*) FROM tenders WHERE project_id = %(p)s),
        (SELECT count(*) FROM project_sources WHERE project_id = %(p)s), (SELECT count(*) FROM project_history WHERE project_id = %(p)s)""", {"p": pid}).fetchone()
    return p


def contracts(con, *, project=None, companies=None, year: int | None = None, limit: int | None = 25, offset: int = 0, largest: bool = False) -> tuple[int, list[dict]]:
    """Contracts of a project, or that companies won (also as a member of a consortium, with their own part)."""
    if project:
        src, args = "SELECT k.contract_id, k.contract_value AS v, k.contract_currency AS cur, NULL::text AS part FROM contracts k WHERE k.project_id = %s", [project]
    else:
        src = """SELECT k.contract_id, coalesce(max(r.contract_value), k.contract_value) AS v, k.contract_currency AS cur, NULL::text AS part FROM contracts k LEFT JOIN project_company_relationships r ON r.contract_id = k.contract_id AND r.company_id = k.winning_company_id
              AND r.relationship_status <> 'Replaced' WHERE k.winning_company_id = ANY(%s) GROUP BY k.contract_id
            UNION ALL SELECT r.contract_id, max(r.contract_value), max(r.contract_currency), min(r.company_role) FROM project_company_relationships r JOIN contracts k USING (contract_id)
              WHERE r.company_id = ANY(%s) AND NOT k.winning_company_id = ANY(%s) GROUP BY r.contract_id"""
        args = [companies, companies, companies]
    when = " WHERE k.award_date BETWEEN make_date(%s, 1, 1) AND make_date(%s, 12, 31)" if year else ""
    args += [year, year] if year else []
    n = con.execute(f"WITH m AS ({src}) SELECT count(*) FROM m JOIN contracts k USING (contract_id){when}", args).fetchone()[0]
    order = f"(CASE WHEN k.contract_status IN ('Lowest bidder','Terminated') OR k.contract_type LIKE 'Order abroad%%' THEN NULL ELSE m.v * CASE m.cur WHEN 'USD' THEN {RATE} ELSE 1 END END) DESC NULLS LAST" if largest else "k.award_date DESC NULLS LAST"
    return n, rows(con, f"""WITH m AS ({src}) SELECT k.contract_id, k.contract_name AS name, k.package_number AS package, k.awarding_authority AS authority, c.official_company_name AS company, k.winning_company_id AS company_id, k.consortium_details AS consortium,
        m.v AS value, m.cur AS currency, m.part, k.contract_type AS type, k.award_date, coalesce(k.revised_completion_date, k.contractual_completion_date) AS due, k.contract_status AS status, k.project_id, p.official_project_name AS project, p.sector, p.state,
        t.tender_reference_number AS tender, x.source_name AS source, x.source_url AS url, x.verification_status AS verified
        FROM m JOIN contracts k USING (contract_id) LEFT JOIN companies c ON c.company_id = k.winning_company_id LEFT JOIN infrastructure_projects p ON p.project_id = k.project_id LEFT JOIN tenders t ON t.tender_id = k.tender_id
        LEFT JOIN project_sources x ON x.source_id = k.source_document_id{when} ORDER BY {order}, k.contract_id LIMIT %s OFFSET %s""", [*args, limit, offset])


def evidence(con, *, project=None, company=None, limit: int | None = 25, offset: int = 0) -> tuple[int, list[dict]]:
    """The source behind every role of a company, or of every company in a project."""
    where, args = [], []
    if project:
        where.append("r.project_id = %s")
        args.append(project)
    if company:
        where.append("r.company_id = ANY(%s)")
        args.append(company)
    on = " AND ".join(where)
    n = con.execute(f"SELECT count(*) FROM project_company_relationships r WHERE {on}", args).fetchone()[0]
    return n, rows(con, f"""SELECT c.official_company_name AS company, r.company_role AS role, p.official_project_name AS project, r.contract_award_date AS award_date, r.confidence_level AS confidence, r.verification_status AS verified, x.source_name AS source,
        x.document_title AS title, x.publication_date AS published, x.source_url AS url, x.evidence_excerpt AS excerpt, r.project_id, r.company_id
        FROM project_company_relationships r JOIN companies c USING (company_id) JOIN infrastructure_projects p USING (project_id) JOIN project_sources x ON x.source_id = r.evidence_source_id WHERE {on}
        ORDER BY r.contract_award_date DESC NULLS LAST, r.relationship_id LIMIT %s OFFSET %s""", [*args, limit, offset])


def history(con, pid, limit: int | None = 40, offset: int = 0) -> tuple[int, list[dict]]:
    n = con.execute("SELECT count(*) FROM project_history WHERE project_id = %s", [pid]).fetchone()[0]
    return n, rows(con, """SELECT h.effective_date AS date, h.field_name AS field, h.previous_value AS before, h.new_value AS after, h.change_reason AS reason, x.source_url AS url FROM project_history h LEFT JOIN project_sources x USING (source_id)
        WHERE h.project_id = %s ORDER BY h.effective_date DESC, h.history_id DESC LIMIT %s OFFSET %s""", [pid, limit, offset])


# --------------------------------------------------------------------------- one company
def _last_change(con) -> tuple:
    return con.execute("SELECT (SELECT max(finished_at) FROM ingestion_runs), (SELECT max(history_id) FROM company_history), current_date, current_database()").fetchone()


def profile(con, cid, group: bool = False) -> dict:
    """Overview and figures of a company. Kept until something is collected again."""
    return _profile(Held(con), str(cid), group, _last_change(con))


class Held:
    """A connection that does not count when two calls are compared."""

    def __init__(self, con):
        self.con = con

    def __hash__(self):
        return 0

    def __eq__(self, other):
        return isinstance(other, Held)


@lru_cache(maxsize=300)
def _profile(held: Held, cid: str, group: bool, _stamp) -> dict:
    con = held.con
    out = {"company": company(con, cid)}
    ids = family(con, cid) if group else whole(con, cid)
    out["ids"], out["group"] = ids, len(ids) > 1
    out["children"] = rows(con, "SELECT c.company_id, c.official_company_name AS name, c.company_type AS type, coalesce(s.projects, 0) AS projects, coalesce(s.contracts, 0) AS contracts FROM companies c LEFT JOIN company_summary s USING (company_id) WHERE parent_company_id = %s ORDER BY projects DESC, name", [cid])
    out["ventures"] = rows(con, """SELECT c.company_id, c.official_company_name AS name, coalesce(s.projects, 0) AS projects FROM company_links l JOIN companies c ON c.company_id = l.child_id LEFT JOIN company_summary s ON s.company_id = c.company_id
        WHERE l.parent_id = %s ORDER BY projects DESC, name LIMIT 30""", [cid])
    out["members"] = rows(con, "SELECT c.company_id, c.official_company_name AS name FROM company_links l JOIN companies c ON c.company_id = l.parent_id WHERE l.child_id = %s ORDER BY name", [cid])
    out["counts"] = rows(con, """SELECT count(DISTINCT project_id) AS projects, count(DISTINCT project_id) FILTER (WHERE phase = 'Ongoing') AS ongoing, count(DISTINCT project_id) FILTER (WHERE phase = 'Completed') AS completed,
        count(DISTINCT project_id) FILTER (WHERE phase = 'Upcoming') AS upcoming, count(DISTINCT project_id) FILTER (WHERE delayed) AS delayed, count(DISTINCT project_id) FILTER (WHERE phase NOT IN ('Ongoing','Completed','Upcoming')) AS unknown
        FROM company_all_projects WHERE company_id = ANY(%s)""", [ids])[0]
    n, all_ = contracts(con, companies=ids, limit=None)
    out["abroad"] = sum((c["type"] or "").startswith("Order abroad") for c in all_)
    won = [c for c in all_ if c["status"] not in ("Lowest bidder", "Terminated", "Replaced") and not (c["type"] or "").startswith("Order abroad")]
    out["contracts"], out["lowest"], out["without_project"] = len(won), sum(c["status"] == "Lowest bidder" for c in all_), sum(not c["project_id"] for c in won)
    out["value"] = {cur: sum(float(c["value"]) for c in won if c["value"] and c["currency"] == cur) for cur in ("INR", "USD")}
    out["valued"] = sum(c["value"] is not None for c in won)
    years: dict[int, dict] = {}
    for c in won:
        if c["award_date"]:
            y = years.setdefault(c["award_date"].year, {"year": c["award_date"].year, "contracts": 0, "INR": 0.0, "USD": 0.0})
            y["contracts"] += 1
            if c["value"]:
                y[c["currency"]] += float(c["value"])
    out["years"] = sorted(years.values(), key=lambda y: -y["year"])
    out["largest"] = contracts(con, companies=ids, limit=5, largest=True)[1]
    out["recent"] = contracts(con, companies=ids, limit=5)[1]
    out["sizes"] = {r["currency"]: (r["average"], r["n"]) for r in rows(con, f"""SELECT currency, avg({COST}) AS average, count(*) AS n FROM infrastructure_projects p WHERE {COST} > 0 AND currency IS NOT NULL
        AND EXISTS (SELECT 1 FROM project_company_relationships r WHERE r.project_id = p.project_id AND r.company_id = ANY(%s)) GROUP BY 1""", [ids])}
    for name, view, col in (("sectors", "company_sector_exposure", "sector"), ("states", "company_geographic_exposure", "state")):
        out[name] = rows(con, f"SELECT {col}, sum(projects)::int AS projects, sum(contracts)::int AS contracts, sum(contract_value_inr) AS inr, sum(contract_value_usd) AS usd FROM {view} WHERE company_id = ANY(%s) GROUP BY 1 ORDER BY 2 DESC, 1", [ids])
    out["roles"] = rows(con, "SELECT company_role AS role, count(DISTINCT project_id) AS projects FROM project_company_relationships WHERE company_id = ANY(%s) GROUP BY 1 ORDER BY 2 DESC", [ids])
    out["history"] = rows(con, "SELECT effective_date AS date, change_type AS what, previous_value AS before, new_value AS after, change_reason AS why FROM company_history WHERE company_id = %s ORDER BY recorded_at DESC LIMIT 10", [cid])
    return out


def partners(con, ids: list, limit: int = 40) -> list[dict]:
    """Companies in the same projects; banks and owners are told apart by their roles."""
    return rows(con, """SELECT c.company_id, c.official_company_name AS company, count(DISTINCT o.project_id) AS shared, string_agg(DISTINCT o.company_role, ', ') AS roles, (array_agg(DISTINCT p.official_project_name))[1] AS example
        FROM project_company_relationships o JOIN companies c USING (company_id) JOIN infrastructure_projects p ON p.project_id = o.project_id
        WHERE o.project_id IN (SELECT project_id FROM project_company_relationships WHERE company_id = ANY(%s)) AND NOT o.company_id = ANY(%s) AND o.company_role <> 'Financing institution' GROUP BY 1, 2 ORDER BY 3 DESC, 2 LIMIT %s""", [ids, ids, limit])


def together(con, limit: int = 40) -> list[dict]:
    """Projects with the most contractors at once."""
    return rows(con, """SELECT p.project_id, p.official_project_name AS project, p.sector, p.state, x.n AS companies, x.who FROM (SELECT project_id, count(DISTINCT company_id) AS n, left(string_agg(DISTINCT c.official_company_name, '; '), 300) AS who
        FROM project_company_relationships r JOIN companies c USING (company_id) WHERE company_role NOT IN ('Financing institution','Project owner') GROUP BY 1 HAVING count(DISTINCT company_id) > 1 ORDER BY 2 DESC LIMIT %s) x JOIN infrastructure_projects p USING (project_id) ORDER BY 5 DESC""", [limit])


def overview(con) -> dict:
    """What the database holds."""
    one = rows(con, """SELECT (SELECT count(*) FROM infrastructure_projects) AS projects, (SELECT count(*) FROM companies) AS companies, (SELECT count(*) FROM contracts) AS contracts, (SELECT count(*) FROM tenders) AS tenders,
        (SELECT count(*) FROM project_company_relationships) AS relations, (SELECT count(*) FROM project_sources) AS sources, (SELECT count(*) FROM project_history) AS changes, (SELECT count(*) FROM unidentified_project_contractors) AS nobody""")[0]
    one["phases"] = rows(con, "SELECT phase, count(*) AS projects, count(*) FILTER (WHERE delayed) AS delayed FROM project_state GROUP BY 1 ORDER BY 2 DESC")
    one["sectors"] = rows(con, f"""SELECT sector, count(*) AS projects, count(*) FILTER (WHERE phase = 'Ongoing') AS ongoing, sum({COST}) FILTER (WHERE currency = 'INR' AND phase = 'Ongoing') AS inr FROM infrastructure_projects p JOIN project_state s USING (project_id) GROUP BY 1 ORDER BY 2 DESC""")
    one["states"] = rows(con, "SELECT coalesce(state, 'Not known') AS state, count(*) AS projects, count(*) FILTER (WHERE phase = 'Ongoing') AS ongoing FROM infrastructure_projects JOIN project_state USING (project_id) GROUP BY 1 ORDER BY 2 DESC LIMIT 15")
    one["runs"] = rows(con, "SELECT DISTINCT ON (source_system) source_system AS source, finished_at, status, records_read, projects_new, contracts_new, changes, message FROM ingestion_runs ORDER BY source_system, run_id DESC")
    return one


# --------------------------------------------------------------------------- questions in words
@dataclass
class Question:
    kind: str  # projects, contracts, partners, together, compare, company
    want: Want
    others: list = field(default_factory=list)  # compare: [(id, name)]


ROLE_WORDS = [(r"technology (?:provider|partner|supplier)", "Technology provider"), (r"\bEPC\b", "EPC contractor"), (r"civil contractor", "Civil contractor"), (r"electrical contractor", "Electrical contractor"), (r"mechanical contractor", "Mechanical contractor"),
              (r"equipment suppl|\bsupplier", "Equipment supplier"), (r"\boperator", "Operator"), (r"concessionaire", "Concessionaire"), (r"(?:joint venture|\bjv\b) partner", "Joint venture partner"), (r"consortium member", "Consortium member"),
              (r"sub-?contractor", "Subcontractor"), (r"financ(?:ing|ier)|\blender", "Financing institution"), (r"consultant", "Consultant"), (r"project owner|\bowner\b|owned by", "Project owner"), (r"developer", "Project developer")]
SECTOR_WORDS = [(r"data[ -]?cent(?:re|er)s?", "Digital", "Data centres"), (r"metros?(?: rail)?", "Railways", "Metro rail"), (r"rail(?:way)?s?", "Railways", None), (r"tunnels?|bridges?", "Roads", "Tunnels and bridges"), (r"highways?|roads?|expressways?", "Roads", None),
                (r"airports?", "Airports", None), (r"ports?|waterways?", "Ports and waterways", None), (r"transmission", "Energy", "Power transmission"), (r"power distribution", "Energy", "Power distribution"), (r"solar", "Energy", "Solar"), (r"wind", "Energy", "Wind"),
                (r"hydro(?: ?power| ?electric)?", "Energy", "Hydro power"), (r"nuclear", "Energy", "Nuclear power"), (r"thermal(?: power)?", "Energy", "Thermal power"), (r"energy|electricity|power (?:projects?|sector|plants?)", "Energy", None), (r"oil(?: and gas)?|gas|refiner(?:y|ies)|pipelines?", "Oil and gas", None),
                (r"irrigation|dams?", "Water", "Irrigation and dams"), (r"water(?: supply)?|sewage|sewerage", "Water", None), (r"coal|mining|mines", "Coal and mining", None), (r"telecom", "Digital", "Telecom"), (r"hospitals?|healthcare", "Social", "Healthcare"), (r"urban|housing|buildings?", "Urban", None)]
PLAIN = set("show list find give display all every each the a an of for to by with in on at from where which that is are was were has have been being me projects project contracts contract companies company contractor contractors infrastructure india indian awarded executed "
            "executing associated particular same participating working currently now under construction completed ongoing upcoming delayed and or vs versus compare portfolio portfolios during year not yet identified unknown as what who won win it its state sector role no any "
            "involved involving related orders order northeast north east do does did how many much developer developers owner supplier suppliers operator provider technology".upper().split())


def named(con, text: str, most: int = 2) -> list[tuple]:
    """Companies that a question names: the longest words that are exactly a name, a brand or a ticker that is known. [(id, name, the words)]"""
    words = [w for w in re.findall(r"[^\s,;?!\"“”]+", re.sub(r"(?:'s|’s)\b", "", text))]
    found, used, n = [], set(), len(words)
    for size in range(min(8, n), 0, -1):
        for i in range(n - size + 1):
            if used & set(range(i, i + size)):
                continue
            part = " ".join(words[i:i + size]).strip(".")
            k = names.key(part)
            if len(k) < 2 or all(w in PLAIN for w in k.split()) or size == 1 and (part.islower() and len(part) < 4 or k in PLAIN):
                continue
            row = con.execute("SELECT c.company_id, c.official_company_name FROM company_aliases a JOIN companies c USING (company_id) WHERE a.alias_key = %s AND (a.kind <> 'spelling' OR %s > 1 OR length(a.alias_key) > 3)", [k, size]).fetchone()
            if not row and size == 1 and part.isupper() and len(part) > 2:
                row = con.execute("SELECT company_id, official_company_name FROM companies WHERE nse_symbol = %s", [part]).fetchone()
            if row:
                found.append((i, row[0], row[1], part))
                used |= set(range(i, i + size))
    return [(a, b, c) for _, a, b, c in sorted(found, key=lambda f: f[0])][:most]


def understand(con, text: str) -> Question | None:
    """Read a question by its words. None if nothing in it is known."""
    t = " ".join(text.split())
    low = t.lower()
    who = named(con, t, 6)
    rest = low
    for _, _, words in who:
        rest = rest.replace(words.lower(), " ")
    w = Want()
    if re.search(r"\bcompare\b|\bversus\b|\bvs\b", low) and len(who) > 1:
        return Question("compare", w, [(i, n) for i, n, _ in who[:2]])
    if re.search(r"north[ -]?east", rest):
        w.northeast, rest = True, re.sub(r"north[ -]?east(?:ern)?(?: india)?", " ", rest)
    state = names.place(rest)[0]
    if state:
        w.state, rest = state, names._PLACE.sub(" ", rest)
    if m := re.search(r"\b(19[5-9]\d|20[0-4]\d)\b", rest):
        w.year = int(m[1])
    for p, r in ROLE_WORDS:
        if re.search(p, rest, re.I):
            w.role, rest = r, re.sub(p, " ", rest, flags=re.I)
            break
    for p, a, b in SECTOR_WORDS:
        if re.search(rf"\b(?:{p})\b", rest):
            w.sector, w.subsector = a, b
            break
    if re.search(r"(?:contractor|company|builder)s?\b.{0,25}\b(?:not|un|yet)\b.{0,15}(?:identified|known|named|found)|\bunidentified\b|without (?:a )?contractor|no contractor", low):
        w.nobody, w.role = True, None
    if re.search(r"\bdelayed\b|\blate\b|\bbehind schedule", rest):
        w.delayed = True
    if re.search(r"\bunder construction|\bongoing\b|\bbeing (?:executed|built)|\bexecuting\b|\bcurrent(?:ly)?\b|\bin progress", rest):
        w.phase = "Ongoing"
    elif re.search(r"\bcompleted?\b|\bfinished\b|\bcommissioned", rest):
        w.phase = "Completed"
    elif re.search(r"\bupcoming\b|\bplanned\b|\bproposed\b", rest):
        w.phase = "Upcoming"
    if re.search(r"\bawarded to\b|\bexecuted by\b|\bwon by\b|\bbuilt by\b|\bexecuting\b|\bconstruct(?:ed|ion) by\b", low) and who and not w.role:
        w.won = True
    if who:
        w.companies, w.who = whole(con, who[0][0]), who[0][1]
    if re.search(r"same (?:infrastructure )?projects?\b|\bpartners?\b(?! of the)|work(?:ing|s)? (?:together|with)", low) and not w.role:
        return Question("partners" if who else "together", w)
    if re.search(r"\bcontracts?\b", rest) and who and not (w.sector or w.state or w.northeast or w.role or w.phase):
        return Question("contracts", w)
    asked = w.companies or w.role or w.sector or w.state or w.northeast or w.phase or w.delayed or w.year or w.nobody
    return Question("projects", w) if asked else None
