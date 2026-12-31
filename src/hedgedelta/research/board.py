"""Who sits on which board, when the board met, who came, and what it decided: from the reports that companies file with BSE.

report    the governance report of each quarter: directors, committees, meetings with attendance, disputes, stakes bought in unlisted companies
outcome   what a board meeting decided, with its times
The files are read and not kept; only what they say goes to data/research/board.duckdb. The register number of a director (DIN) is turned into
a mark that cannot be read back, which only serves to tell two people with the same name apart."""
from __future__ import annotations

import hashlib
import html
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import duckdb

from .. import system
from . import build

log = logging.getLogger("hedgedelta.research")
REPORT, OUTCOME = "Corporate Governance Report", "Outcome of Board Meeting"
TABLES = {"seats": "ticker VARCHAR, name VARCHAR, mark VARCHAR, post VARCHAR, since VARCHAR, until VARCHAR, reason VARCHAR, boards INTEGER, seen VARCHAR, link VARCHAR", "committees": "ticker VARCHAR, name VARCHAR, committee VARCHAR, post VARCHAR, since VARCHAR, until VARCHAR, seen VARCHAR, link VARCHAR",
          "met": "ticker VARCHAR, day VARCHAR, body VARCHAR, present INTEGER, total INTEGER, link VARCHAR", "disputes": "ticker VARCHAR, against VARCHAR, status VARCHAR, since VARCHAR, seen VARCHAR, link VARCHAR", "bought": "ticker VARCHAR, firm VARCHAR, day VARCHAR, pct VARCHAR, total VARCHAR, seen VARCHAR, link VARCHAR",
          "decided": "ticker VARCHAR, day VARCHAR, starts VARCHAR, ends VARCHAR, says VARCHAR, link VARCHAR", "got": "link VARCHAR, read_at TIMESTAMP, ok BOOLEAN"}


def path(root: Path) -> Path:
    return build.folder(root) / "board.duckdb"


@contextmanager
def table(root: Path):
    path(root).parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + 20
    while True:
        try:
            con = duckdb.connect(str(path(root)))
            break
        except duckdb.IOException as e:
            if not system.in_use(e) or time.time() > deadline:
                raise
            time.sleep(0.05)
    try:
        for t, c in TABLES.items():
            con.execute(f"CREATE TABLE IF NOT EXISTS {t} ({c})")
        yield con
    finally:
        con.close()


def read(root: Path, sql: str, values=()) -> list[tuple]:
    if not path(root).exists():
        return []
    with table(root) as con:
        return con.execute(sql, values).fetchall()


def mark(number: str | None) -> str | None:
    n = re.sub(r"\D", "", number or "")
    return hashlib.sha256(f"delta research {n.zfill(8)}".encode()).hexdigest()[:16] if n.strip("0") else None


def iso(s: str | None) -> str | None:
    m = re.match(r"(\d{4}-\d\d-\d\d)|(\d\d)-(\d\d)-(\d{4})", s or "")
    return None if not m else m[1] or f"{m[4]}-{m[3]}-{m[2]}"


def report(ticker: str, link: str, content: bytes) -> dict[str, list]:
    """The rows of one governance report."""
    import xml.etree.ElementTree as ET

    by: dict[str, dict] = {}
    for el in ET.fromstring(content):
        ref, text = el.get("contextRef"), (el.text or "").strip()
        if ref and text and text not in ("NA", "Not Applicable", "0001-01-01"):
            by.setdefault(re.sub(r"^D_", "", ref), {}).setdefault(el.tag.rsplit("}", 1)[-1], text)
    top = {k: v for ref, d in by.items() if ref.startswith("Main") for k, v in d.items()}
    seen = iso(top.get("DateOfEndOfReportingPeriod") or top.get("DateOfReport") or top.get("DateOfEndOfFinancialYear"))
    out = {t: [] for t in TABLES}
    num = lambda x: int(float(x)) if x and re.fullmatch(r"[\d.]+", x) else None  # noqa: E731
    where = lambda d, *names: next((v for n in names for k, v in d.items() if re.search(n, k)), None)  # noqa: E731
    for d in by.values():
        if (name := where(d, "^NameO[ft]+heDirector$")):
            post = ", ".join(x for x in (d.get("PositionOfDirectorInBoardOne"), d.get("PositionOfDirectorInBoardTwo"), d.get("PositionOfDirectorInBoardThree")) if x)
            out["seats"].append([ticker, name, mark(where(d, "^DirectorIdentificationNumber")), post, iso(d.get("DateOfAppointmentOfDirector")), iso(d.get("DateOfCessationOfDirector")), d.get("ReasonForCessation"), num(d.get("NumberOfDirectorshipInListedEntitiesIncludingThisListedEntity")), seen, link])
        elif (name := d.get("NameOfCommitteeMembers")):
            out["committees"].append([ticker, name, d.get("NameOfOtherCommittee") or d.get("NameOfCommittee"), d.get("PositionOfDirectorInCommitteeTwo") or d.get("PositionOfDirectorInCommitteeOne"), iso(d.get("DateOfAppointmentOfDirectorInCommittee")), iso(d.get("DateOfCessationOfDirectorInCommittee")), seen, link])
        elif (day := iso(where(d, "^DatesOfMeeting"))):
            body = (d.get("NameOfOtherCommittee") or d.get("NameOfCommittee") or "Committee") if any("Committee" in k for k in d) else "Board"
            out["met"].append([ticker, day, body, num(where(d, "^NumberOfDirectorsPresent", "^NumberOfDirectorPresent")), num(d.get("TotalNumberOfDirectorsAsOnDateOfTheMeeting")), link])
        elif (name := d.get("NameOfTheOpposingParty")):
            out["disputes"].append([ticker, name[:200], (d.get("CurrentStatusOfTheLitigationOrDispute") or "")[:400], iso(d.get("DateOfInitiationOfTheLitigationDispute")), seen, link])
        elif (name := d.get("NameOfTheUnlistedCompanyInWhichSharesOrVotingRightsHaveBeenAcquired")):
            out["bought"].append([ticker, name[:200], iso(d.get("DateOfAcquisition")), d.get("PercentageOfSharesOrVotingRightsAcquiredDuringTheQuarter"), where(d, "^PercentageOfAggregate"), seen, link])
    return out


SKIP = re.compile(r"scrip code|symbol|isin|type of announcement|general information|remarks \(website|date of report|prior intimation|has been fixed|not given|not fixed|not approved", re.I)


def outcome(ticker: str, link: str, content: bytes) -> dict[str, list]:
    text = content.decode("utf-8", "replace")
    plain = lambda s: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()  # noqa: E731
    says, start, end, day = [], None, None, None
    for tr in re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", text):
        cells = [plain(x) for x in re.findall(r"(?is)<td[^>]*>(.*?)(?=<td|$)", tr)]
        if len(cells) < 2 or not cells[0] or not cells[1] or cells[1] in ("NA", "No"):
            continue
        k, v = cells[0].rstrip("* "), " ".join(cells[1:])
        if re.search(r"commencement time", k, re.I):
            start = start or v[:8]
        elif re.search(r"conclusion time", k, re.I):
            end = end or v[:8]
        elif re.search(r"date of (?:the )?board meeting", k, re.I):
            day = day or iso(v)
        elif not SKIP.search(k) and f"{k}: {v}" not in says:
            says.append(f"{k[:120]}: {v[:300]}")
    return {"decided": [[ticker, day, start, end, "; ".join(says)[:1800], link]]} if says else {}


def todo(root: Path, tickers: list[str] | None = None, most: int = 100_000) -> list[tuple]:
    con = build.market(root)
    try:
        only = "AND ticker IN (SELECT unnest(?))" if tickers else ""
        got = con.execute(f"""WITH f AS (SELECT * FROM bse_filings WHERE kind IN ('{REPORT}', '{OUTCOME}') AND data_link IS NOT NULL AND ticker IS NOT NULL {only}),
            l AS (SELECT ticker, max(filed_at) AS last FROM f WHERE kind = '{REPORT}' GROUP BY 1),
            r AS (SELECT f.*, CASE WHEN filed_at = last THEN 0 WHEN filed_at BETWEEN last - INTERVAL 26 MONTH AND last - INTERVAL 22 MONTH THEN 2 ELSE 9 END AS nth FROM f LEFT JOIN l USING (ticker))
            SELECT ticker, kind, data_link FROM (SELECT ticker, kind, data_link, filed_at, CASE WHEN kind = '{OUTCOME}' THEN 1 ELSE nth END AS o FROM r QUALIFY kind = '{OUTCOME}' OR nth < 9 AND row_number() OVER (PARTITION BY ticker, kind, nth ORDER BY filed_at DESC) = 1) ORDER BY o, filed_at DESC""", [tickers] if tickers else []).fetchall()
    finally:
        con.close()
    have = {x for (x,) in read(root, "SELECT link FROM got")}
    return [x for x in dict.fromkeys(got) if x[2] not in have][:most]


def collect(root: Path, tickers: list[str] | None = None, most: int = 100_000, at_once: int = 3, told=lambda text: None, going=lambda: True) -> int:
    """Read the reports that were not read yet. If BSE limits the requests, it waits as the other downloads do."""
    from ..clients import Clients

    jobs = todo(root, tickers, most)
    if not jobs:
        return 0
    cache = Path(root) / "_cache"
    home = cache / "research"
    home.mkdir(parents=True, exist_ok=True)
    c, n, begun = Clients(home, None if tickers else cache), 0, time.time()

    def one(x):
        t, kind, link = x
        if not going():
            return None
        time.sleep(0.25)
        try:
            r = c.bse.session.get(link, timeout=30)
            if r.status_code == 404:
                return x, {}
            r.raise_for_status()
            if kind == REPORT and b"<html" in r.content[:300].lower():
                return x, {}
            return x, (report if kind == REPORT else outcome)(t, link, r.content)
        except Exception as e:  # noqa: BLE001 - the others can still come, and this one is asked again the next time
            log.info("%s: %s", link, e)
            return None

    try:
        with ThreadPoolExecutor(at_once) as pool:
            for i in range(0, len(jobs), 60):
                got = [x for x in pool.map(one, jobs[i:i + 60]) if x]
                save(root, got)
                n += len(got)
                told(f"Board reports: {min(i + 60, len(jobs)):,} of {len(jobs):,}")
                log.info("board reports: %d of %d, %.0f s", i + 60, len(jobs), time.time() - begun)
                if not going() or not got:
                    break
    finally:
        c.close()
    return n


def save(root: Path, got: list) -> None:
    with table(root) as con:
        con.execute("BEGIN")
        for (_, _, link), rows in got:
            con.execute("INSERT INTO got VALUES (?, ?, ?)", [link, datetime.now(), bool(rows)])
            for t, them in rows.items():
                if them:
                    con.executemany(f"INSERT INTO {t} VALUES ({', '.join('?' * len(them[0]))})", them)
        con.execute("COMMIT")
