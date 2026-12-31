"""Saving what a source says: find or create, update what changed, keep what was there before, and never save the same thing twice.

Everything goes through `Saver`. One record (a project with its companies, contracts and evidence) is one transaction."""
from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager
from datetime import date
from decimal import Decimal

from . import names
from .known import FORMER, KNOWN

PROJECT = ("official_project_name", "description", "sector", "subsector", "state", "district", "city", "location", "latitude", "longitude", "project_owner", "implementing_authority", "original_project_cost", "revised_project_cost",
           "total_investment", "expenditure", "currency", "funding_model", "announcement_date", "approval_date", "tender_date", "award_date", "appointed_date", "actual_start_date", "expected_completion_date", "revised_completion_date",
           "actual_completion_date", "commissioning_date", "project_status", "physical_progress", "financial_progress")
CONTRACT = ("contract_name", "package_number", "awarding_authority", "consortium_details", "contract_value", "contract_currency", "contract_type", "award_date", "commencement_date", "contractual_completion_date", "revised_completion_date",
            "actual_completion_date", "contract_status")
TENDER = ("tender_reference_number", "issuing_authority", "tender_title", "tender_value", "tender_currency", "publication_date", "submission_deadline", "award_date", "tender_status", "source_url")
OF_CONTRACT = {"Awarded": "Active", "In progress": "Active", "Completed": "Completed", "Lowest bidder": "Lowest bidder", "Terminated": "Terminated", "Replaced": "Replaced", "Unknown": "Unknown"}


def digest(*parts) -> str:
    return hashlib.sha256("|".join(str(p or "") for p in parts).encode()).hexdigest()[:40]


def safe(v):
    """Text without control characters: PostgreSQL refuses some, and a terminal obeys others."""
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", " ", v) if isinstance(v, str) else v


def same(a, b) -> bool:
    if isinstance(a, (int, float, Decimal)) and isinstance(b, (int, float, Decimal)):
        return abs(float(a) - float(b)) < 0.006
    return a == b


class Saver:
    def __init__(self, con, system: str, listed: dict | None = None):
        self.con, self.system, self.listed = con, system, listed or {}
        self.aliases: dict[str, str] = {}
        self.count = dict(records_read=0, projects_new=0, companies_new=0, contracts_new=0, changes=0, skipped=0)

    # ------------------------------------------------------------------------- runs
    @contextmanager
    def run(self):
        """One collection: counted, with its time, also when it fails."""
        row = self.con.execute("INSERT INTO ingestion_runs (source_system) VALUES (%s) RETURNING run_id", [self.system]).fetchone()
        self.con.commit()
        said, status = None, "done"
        try:
            yield self
        except BaseException as e:
            self.con.rollback()
            said, status = f"{type(e).__name__}: {e}"[:500], "failed"
            raise
        finally:
            self.con.execute("UPDATE ingestion_runs SET finished_at = clock_timestamp(), status = %s, message = %s, " + ", ".join(f"{k} = %s" for k in self.count) + " WHERE run_id = %s", [status, said, *self.count.values(), row[0]])
            self.con.commit()

    def done(self, part: str) -> bool:
        return bool(self.con.execute("SELECT 1 FROM ingestion_parts WHERE source_system = %s AND part = %s", [self.system, part]).fetchone())

    def finish(self, part: str, records: int) -> None:
        """This part of the source (a month, a page) was read to its end."""
        self.con.execute("INSERT INTO ingestion_parts VALUES (%s, %s, %s) ON CONFLICT (source_system, part) DO UPDATE SET records = excluded.records, finished_at = now()", [self.system, part, records])
        self.con.commit()

    # ------------------------------------------------------------------------- companies
    def company(self, name: str, *, kind: str | None = None, country: str | None = None, nse: str | None = None, source: str | None = None, **more) -> str | None:
        """The id of the company with this name, in any spelling. A new one is made only when no spelling is known."""
        name = safe(name or "")
        k = names.key(name)
        if len(k) < 2 or k in names.BARE or names.person(name):
            return None
        cid = self.aliases.get(k)
        if not cid:
            row = self.con.execute("SELECT company_id FROM company_aliases WHERE alias_key = %s", [k]).fetchone()
            if not row and nse:
                row = self.con.execute("SELECT company_id FROM companies WHERE nse_symbol = %s", [nse]).fetchone()
            if row:
                cid = row[0]
                self.con.execute("INSERT INTO company_aliases (alias_key, alias, company_id) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", [k, names.tidy(name), cid])
            else:
                cid = self._new_company(k, name, kind, country, nse, more)
        return cid

    def _new_company(self, k, name, kind, country, nse, more) -> str:
        known = self.listed.get(k) or {}
        row = self.con.execute("""INSERT INTO companies (official_company_name, name_key, company_type, country, nse_symbol, bse_symbol, isin, business_sector, listed_status, headquarters, website)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (name_key) DO NOTHING RETURNING company_id""",
                               [known.get("name") or names.tidy(name), k, kind or ("Public company" if known else "Company"), country, nse or known.get("nse"), known.get("bse"), known.get("isin"), more.get("business_sector") or known.get("sector"),
                                "Listed" if known or nse else None, more.get("headquarters"), more.get("website")]).fetchone()
        if row:
            self.count["companies_new"] += 1
        else:
            row = self.con.execute("SELECT company_id FROM companies WHERE name_key = %s", [k]).fetchone()
        self.con.execute("INSERT INTO company_aliases (alias_key, alias, company_id, kind) VALUES (%s,%s,%s,'official') ON CONFLICT DO NOTHING", [k, names.tidy(name), row[0]])
        return row[0]

    def spelled(self, cid: str, name: str) -> None:
        """Show this spelling among the other names."""
        t = names.tidy(name)
        self.con.execute("UPDATE companies SET alternative_names = array_append(alternative_names, %s), updated_at = now() WHERE company_id = %s AND NOT (%s = ANY(alternative_names)) AND official_company_name <> %s AND cardinality(alternative_names) < 12",
                         [t, cid, t, t])

    def venture(self, name: str) -> tuple[str | None, list[str]]:
        """(the company or joint venture, its members)"""
        joint, who = names.members(name)
        if not joint:
            return self.company(name), []
        cid = self.company(name, kind="Joint venture")
        ids = [i for i in dict.fromkeys(self.company(m) for m in who) if i and i != cid]
        for i in ids if cid else ():
            self.con.execute("INSERT INTO company_links (parent_id, child_id, kind) VALUES (%s,%s,'joint venture member') ON CONFLICT DO NOTHING", [i, cid])
        return cid, ids

    def parent(self, cid: str, parent: str | None, when: date | None = None, why: str = "", source: str | None = None) -> bool:
        """Set the parent company; what it was before stays in the history."""
        old = self.con.execute("SELECT parent_company_id FROM companies WHERE company_id = %s FOR UPDATE", [cid]).fetchone()[0]
        if old == parent:
            return False
        self.con.execute("UPDATE companies SET parent_company_id = %s, updated_at = now() WHERE company_id = %s", [parent, cid])
        title = lambda i: self.con.execute("SELECT official_company_name FROM companies WHERE company_id = %s", [i]).fetchone()[0] if i else None  # noqa: E731
        self.con.execute("INSERT INTO company_history (company_id, change_type, field_name, previous_value, new_value, related_company_id, effective_date, source_id, change_reason) VALUES (%s,%s,'parent_company_id',%s,%s,%s,%s,%s,%s)",
                         [cid, "Parent change" if old else "Subsidiary", title(old), title(parent), parent, when, source, why])
        return True

    def rename(self, cid: str, name: str, when: date | None = None, why: str = "Name change", source: str | None = None) -> None:
        """A new official name. The old one still finds the company."""
        old = self.con.execute("SELECT official_company_name FROM companies WHERE company_id = %s FOR UPDATE", [cid]).fetchone()[0]
        if old == name:
            return
        self.spelled(cid, old)
        self.con.execute("UPDATE companies SET official_company_name = %s, alternative_names = array_remove(array_append(array_remove(alternative_names, %s), %s), %s), updated_at = now() WHERE company_id = %s", [name, old, old, name, cid])
        self.con.execute("UPDATE company_aliases SET kind = 'former' WHERE alias_key = %s AND company_id = %s", [names.key(old), cid])
        self.con.execute("INSERT INTO company_aliases (alias_key, alias, company_id, kind) VALUES (%s,%s,%s,'official') ON CONFLICT DO NOTHING", [names.key(name), name, cid])
        self.con.execute("INSERT INTO company_history (company_id, change_type, field_name, previous_value, new_value, effective_date, source_id, change_reason) VALUES (%s,'Name change','official_company_name',%s,%s,%s,%s,%s)", [cid, old, name, when, source, why])

    def seed(self) -> None:
        """The well known groups: brands, former names, parents, tickers."""
        by_nse = {v["nse"]: v for v in self.listed.values() if v.get("nse")}
        ids = {}
        for name, brand, others, parent, kind, nse, where in KNOWN:
            cid = self.company(name, kind=kind, nse=nse if nse in by_nse or not by_nse else None)
            ids[name] = cid
            at = by_nse.get(nse) or {}
            self.con.execute("""UPDATE companies SET official_company_name = %s, brand_name = coalesce(%s, brand_name), company_type = %s, headquarters = coalesce(headquarters, %s), country = coalesce(country, %s), bse_symbol = coalesce(bse_symbol, %s),
                isin = coalesce(isin, %s), business_sector = coalesce(business_sector, %s), listed_status = coalesce(listed_status, %s) WHERE company_id = %s""",
                             [name, brand, kind, where, None if kind in ("Foreign company", "Development bank") else "India", at.get("bse"), at.get("isin"), at.get("sector"), "Listed" if at else "Not listed", cid])
            for other, what in [(name, "official"), (brand, "brand"), *((o, "former" if o in FORMER else "spelling") for o in others)]:
                if other:
                    self.con.execute("INSERT INTO company_aliases (alias_key, alias, company_id, kind) VALUES (%s,%s,%s,%s) ON CONFLICT (alias_key) DO UPDATE SET company_id = excluded.company_id, kind = excluded.kind", [names.key(other), other, cid, what])
                    if other not in (name, brand):
                        self.spelled(cid, other)
        for name, _, _, parent, *_ in KNOWN:
            if parent and self.con.execute("SELECT parent_company_id IS NULL FROM companies WHERE company_id = %s", [ids[name]]).fetchone()[0]:
                self.parent(ids[name], ids[parent], why="Known group, as of 2026")
        self.con.commit()

    # ------------------------------------------------------------------------- evidence
    def source(self, *, name: str, url: str | None, title: str | None, published: date | None, kind: str, excerpt: str | None, confidence: str, status: str, key: str, project: str | None = None, company: str | None = None) -> tuple[str, bool]:
        """(id, is it new?). The same entry of the same document is kept once."""
        row = self.con.execute("""INSERT INTO project_sources (project_id, company_id, source_name, source_url, document_title, publication_date, source_type, evidence_excerpt, source_confidence, verification_status, source_key)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (source_key) DO UPDATE SET last_seen_at = now(), project_id = coalesce(project_sources.project_id, excluded.project_id) RETURNING source_id, (xmax = 0)""",
                               [project, company, name, safe(url), safe(title or "")[:500] or None, published, kind, safe(excerpt or "")[:4000] or None, confidence, status, digest(self.system, key)]).fetchone()
        return row[0], row[1]

    # ------------------------------------------------------------------------- projects
    def find_project(self, ids: list[tuple[str, str]], name: str, state: str | None) -> str | None:
        """Known by its number on a portal, or by the same name in the same state."""
        for system, x in ids:
            if row := self.con.execute("SELECT project_id FROM project_identifiers WHERE source_system = %s AND external_id = %s", [system, x]).fetchone():
                return row[0]
        k = names.project_key(name)
        if len(k) < 12:  # too little to be sure
            return None
        rows = self.con.execute("SELECT project_id, state FROM infrastructure_projects WHERE name_key = %s", [k]).fetchall()
        rows = [r for r in rows if not (r[1] and state and r[1] != state)]
        if len(rows) == 1:
            # two numbers of one portal are two projects, even with one name
            mine = {s for s, _ in ids if s}
            if mine and self.con.execute("SELECT 1 FROM project_identifiers WHERE project_id = %s AND source_system = ANY(%s)", [rows[0][0], list(mine)]).fetchone():
                return None
            return rows[0][0]
        return None

    def project(self, facts: dict, ids: list[tuple[str, str]] = (), as_of: date | None = None, source=None, why: str = "New figures in the source") -> str:
        """Find or create, then update. `source(project_id)` gives the id of the evidence. Older reports only fill gaps."""
        facts = {k: safe(v) for k, v in facts.items() if v is not None}
        assert set(facts) <= set(PROJECT), set(facts) - set(PROJECT)
        name, as_of = facts["official_project_name"], as_of or date.today()
        pid = self.find_project(list(ids), name, facts.get("state"))
        if not pid:
            cost = facts.get("revised_project_cost") or facts.get("original_project_cost") or facts.get("total_investment")
            cols = [*facts, "name_key", "data_as_of", "last_verified_at", "project_size_category"]
            vals = [*facts.values(), names.project_key(name), as_of, as_of, names.size(cost, facts.get("currency"))]
            pid = self.con.execute(f"INSERT INTO infrastructure_projects ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING project_id", vals).fetchone()[0]
            self.count["projects_new"] += 1
            src = source(pid) if source else None
        else:
            src = source(pid) if source else None
            self.update_project(pid, facts, as_of, src, why)
        for system, x in ids:
            self.con.execute("INSERT INTO project_identifiers (source_system, external_id, project_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING", [system, x, pid])
        return pid

    def update_project(self, pid: str, facts: dict, as_of: date, src: str | None, why: str = "New figures in the source") -> int:
        have = self.con.execute(f"SELECT data_as_of, alternative_names, {', '.join(PROJECT)} FROM infrastructure_projects WHERE project_id = %s FOR UPDATE", [pid]).fetchone()
        now, others, old = have[0], have[1], dict(zip(PROJECT, have[2:]))
        newer, change = now is None or as_of >= now, {}
        if facts.get("project_status") == "Unknown":
            facts = {k: v for k, v in facts.items() if k != "project_status"}
        for k, v in facts.items():
            if k == "official_project_name":
                if v != old[k] and v not in others and len(others) < 12:
                    self.con.execute("UPDATE infrastructure_projects SET alternative_names = array_append(alternative_names, %s) WHERE project_id = %s", [v, pid])
                continue
            if old[k] is None or old[k] == "Unknown" or newer and not same(old[k], v):
                change[k] = v
        for k, v in change.items():
            self.con.execute("INSERT INTO project_history (project_id, field_name, previous_value, new_value, effective_date, source_id, change_reason) VALUES (%s,%s,%s,%s,%s,%s,%s)", [pid, k, None if old[k] is None else str(old[k]), str(v), as_of, src, why])
        self.count["changes"] += len(change)
        cost = {**old, **change}
        sets = {**change, "project_size_category": names.size(cost["revised_project_cost"] or cost["original_project_cost"] or cost["total_investment"], cost["currency"])}
        self.con.execute(f"UPDATE infrastructure_projects SET {', '.join(f'{k} = %s' for k in sets)}, data_as_of = greatest(data_as_of, %s), last_verified_at = greatest(last_verified_at, %s::timestamptz)" + (", updated_at = now()" if change else "")
                         + " WHERE project_id = %s", [*sets.values(), as_of, as_of, pid])
        return len(change)

    # ------------------------------------------------------------------------- contracts, tenders, who does what
    def tender(self, key: str, project: str | None, awarded: str | None = None, **facts) -> str:
        facts = {k: safe(v) for k, v in facts.items() if v is not None}
        assert set(facts) <= set(TENDER)
        cols = ["tender_key", "project_id", "awarded_company_id", *facts]
        keep = ", ".join(f"{c} = coalesce(excluded.{c}, tenders.{c})" for c in cols[1:])
        return self.con.execute(f"INSERT INTO tenders ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) ON CONFLICT (tender_key) DO UPDATE SET {keep}, updated_at = now() RETURNING tender_id",
                                [digest(self.system, key), project, awarded, *facts.values()]).fetchone()[0]

    def contract(self, key: str, project: str | None, company: str | None, source: str | None, tender: str | None = None, as_of: date | None = None, **facts) -> tuple[str, bool]:
        """(id, is it new?). Changes of a contract that is known go to the history of its project."""
        facts = {k: safe(v) for k, v in facts.items() if v is not None}
        assert set(facts) <= set(CONTRACT), set(facts) - set(CONTRACT)
        k = digest(self.system, key)
        have = self.con.execute(f"SELECT contract_id, project_id, winning_company_id, {', '.join(CONTRACT)} FROM contracts WHERE contract_key = %s FOR UPDATE", [k]).fetchone()
        if not have:
            cols = ["contract_key", "project_id", "winning_company_id", "source_document_id", "tender_id", *facts]
            self.count["contracts_new"] += 1
            return self.con.execute(f"INSERT INTO contracts ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING contract_id", [k, project, company, source, tender, *facts.values()]).fetchone()[0], True
        cid, pid, winner, old = have[0], have[1], have[2], dict(zip(CONTRACT, have[3:]))
        change = {c: v for c, v in facts.items() if not same(old[c], v)}
        for c, v in change.items():
            if pid:
                self.con.execute("INSERT INTO project_history (project_id, field_name, previous_value, new_value, effective_date, source_id, change_reason) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                                 [pid, f"contract {c}", None if old[c] is None else str(old[c]), str(v), as_of or date.today(), source, f"Contract: {facts.get('contract_name') or old['contract_name'] or cid}"[:300]])
        later = pid and self.con.execute("SELECT 1 FROM project_history WHERE project_id = %s AND field_name = 'contractor' AND effective_date >= %s AND new_value = (SELECT official_company_name FROM companies WHERE company_id = %s)",
                                         [pid, as_of or date.today(), winner]).fetchone()  # a later change is not undone by an older paper
        if company and winner and company != winner and not later:
            self.replace_contractor(cid, company, as_of or date.today(), source, "The source names another company now")
        if change or tender:
            self.con.execute(f"UPDATE contracts SET {''.join(f'{c} = %s, ' for c in change)}tender_id = coalesce(tender_id, %s), updated_at = now() WHERE contract_id = %s", [*change.values(), tender, cid])
        self.count["changes"] += len(change)
        return cid, False

    def won(self, contract: str, when: date, source: str | None) -> None:
        """The lowest bidder of before got the order now."""
        pid, old = self.con.execute("SELECT project_id, contract_status FROM contracts WHERE contract_id = %s FOR UPDATE", [contract]).fetchone()
        self.con.execute("UPDATE contracts SET contract_status = 'Awarded', award_date = %s, updated_at = now() WHERE contract_id = %s", [when, contract])
        self.con.execute("UPDATE project_company_relationships SET relationship_status = 'Active', contract_award_date = %s, updated_at = now() WHERE contract_id = %s AND relationship_status = 'Lowest bidder'", [when, contract])
        if pid:
            self.con.execute("INSERT INTO project_history (project_id, field_name, previous_value, new_value, effective_date, source_id, change_reason) VALUES (%s,'contract contract_status',%s,'Awarded',%s,%s,'The lowest bidder received the order')", [pid, old, when, source])
            self.update_project(pid, {"project_status": "Awarded", "award_date": when, "official_project_name": self.con.execute("SELECT official_project_name FROM infrastructure_projects WHERE project_id = %s", [pid]).fetchone()[0]}, when, source, "The lowest bidder received the order") \
                if self.con.execute("SELECT project_status = 'Tender' FROM infrastructure_projects WHERE project_id = %s", [pid]).fetchone()[0] else None
        self.count["changes"] += 1

    def relate(self, project: str, company: str, role: str, source: str, confidence: str, status: str, contract: str | None = None, **facts) -> bool:
        """This company has this role in this project, and here is the evidence. True if that is new."""
        allowed = ("package_name", "contract_value", "contract_currency", "contract_award_date", "contract_start_date", "contract_completion_date", "relationship_status", "consortium_percentage")
        facts = {k: safe(v) for k, v in facts.items() if v is not None}
        assert set(facts) <= set(allowed), facts
        cols = ["project_id", "company_id", "company_role", "contract_id", "evidence_source_id", "confidence_level", "verification_status", *facts]
        sets = "".join(f", {c} = excluded.{c}" for c in facts)
        row = self.con.execute(f"""INSERT INTO project_company_relationships AS r ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})
            ON CONFLICT (project_id, company_id, company_role, coalesce(contract_id, '00000000-0000-0000-0000-000000000000'::uuid)) DO UPDATE SET updated_at = now(){sets} RETURNING relationship_id, (xmax = 0)""",
                               [project, company, role, contract, source, confidence, status, *facts.values()]).fetchone()
        return row[1]

    def replace_contractor(self, contract: str, company: str, when: date, source: str | None, why: str) -> None:
        """Another company takes over a contract. The old one stays, marked as replaced, and both histories say so."""
        pid, old = self.con.execute("SELECT project_id, winning_company_id FROM contracts WHERE contract_id = %s FOR UPDATE", [contract]).fetchone()
        if old == company:
            return
        rel = self.con.execute("""SELECT company_role, package_name, contract_value, contract_currency, contract_award_date, contract_start_date, contract_completion_date, evidence_source_id, confidence_level, verification_status
            FROM project_company_relationships WHERE contract_id = %s AND company_id = %s LIMIT 1""", [contract, old]).fetchone()
        self.con.execute("UPDATE project_company_relationships SET relationship_status = 'Replaced', updated_at = now() WHERE contract_id = %s AND relationship_status <> 'Replaced'", [contract])
        self.con.execute("UPDATE contracts SET winning_company_id = %s, updated_at = now() WHERE contract_id = %s", [company, contract])
        if pid and rel:
            self.relate(pid, company, rel[0], source or rel[7], rel[8], rel[9], contract, package_name=rel[1], contract_value=rel[2], contract_currency=rel[3], contract_award_date=when, contract_start_date=rel[5], contract_completion_date=rel[6], relationship_status="Active")
        name = dict(self.con.execute("SELECT company_id, official_company_name FROM companies WHERE company_id = ANY(%s)", [[x for x in (old, company) if x]]).fetchall())
        if pid:
            self.con.execute("INSERT INTO project_history (project_id, field_name, previous_value, new_value, effective_date, source_id, change_reason) VALUES (%s,'contractor',%s,%s,%s,%s,%s)", [pid, name.get(old), name[company], when, source, why])
        for c, other in ((old, company), (company, old)):
            if c:
                self.con.execute("INSERT INTO company_history (company_id, change_type, field_name, previous_value, new_value, related_company_id, project_id, effective_date, source_id, change_reason) VALUES (%s,'Project association','contractor',%s,%s,%s,%s,%s,%s,%s)",
                                 [c, name.get(old), name[company], other, pid, when, source, why])
        self.count["changes"] += 1


def refresh(con) -> None:
    """Renew what is kept ready for the search box."""
    con.commit()
    con.execute("REFRESH MATERIALIZED VIEW company_summary")
    con.commit()
    auto = con.autocommit
    con.autocommit = True
    for t in ("infrastructure_projects", "companies", "company_aliases", "contracts", "project_company_relationships", "project_sources", "tenders", "company_summary"):
        con.execute(f"ANALYZE {t}")
    con.autocommit = auto
