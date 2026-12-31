"""Corporate filings beyond announcements, and the menu of all of them under a company.

NSE answers for the whole market at once, so the full history of every company takes about 60 requests:
governance reports (2016 on), shareholding pattern SDD (2024 on), schemes of arrangement, offer documents."""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta


from .clients import Clients, chunks
from .storage import Store, read_rows
from .system import Later

pd = Later("pandas")

log = logging.getLogger("hedgedelta.corp")
GOVERNANCE, SDD, SCHEME, OFFER = "Governance", "Shareholding SDD", "Scheme of arrangement", "Offer document"
FOLDERS = {GOVERNANCE: "governance", SDD: "sdd", SCHEME: "scheme", OFFER: "offer"}
FIRST = {GOVERNANCE: date(2016, 1, 1), SDD: date(2024, 1, 1)}
COLS = ["category", "filing_id", "symbol", "isin", "company", "filed_at", "period_end", "title", "details", "link", "xbrl"]


def _url(v) -> str | None:
    """A link to a file, or None for the many ways NSE writes that there is none."""
    v = str(v or "").strip()
    return v if v.startswith("http") and not re.search(r"/(null|-|0)?$", v) else None


def _text(v) -> str | None:
    v = " ".join(str(v or "").split())
    return None if v in ("", "-", "null") else v


def _when(v, stamp: bool = True):
    t = pd.to_datetime(_text(v), errors="coerce", format="mixed", dayfirst=True)
    return None if pd.isna(t) or t.year < 1990 else t.strftime("%Y-%m-%d %H:%M:%S" if stamp else "%Y-%m-%d")


def _row(category, r, link=None, xbrl=None, filed=None, period=None, title=None, details=None, key=None) -> dict:
    link, xbrl = _url(link), _url(xbrl)
    name = _text(r.get("company") or r.get("cmName") or r.get("companyName") or r.get("name") or r.get("issuer"))
    return dict(zip(COLS, (category, key or (link or xbrl or "").rsplit("/", 1)[-1], _text(r.get("symbol")), _text(r.get("isin")), name,
                           _when(filed), _when(period, False), title, _text(details), link, xbrl)))


def _integrated(r):
    yield _row(GOVERNANCE, r, _url(r.get("pdf_attach")) or r.get("ixbrl"), r.get("xbrl"), r.get("revised_Date") or r.get("broadcast_Date") or r.get("creation_Date"), r.get("qe_Date"),
               "Integrated filing: governance" + (" (revised)" if r.get("type_Sub") == "Revision" else ""), r.get("revision_Remark"), f"I{r['seq_Id']}")


def _governance(r):
    yield _row(GOVERNANCE, r, None, r.get("xbrl"), r.get("submissionDate") or r.get("cgTimeStamp"), r.get("date"),
               "Corporate governance report" + (" (revised)" if r.get("revisedData") in ("R", "Y") else ""), r.get("revisedRemark"), f"R{r['recordId']}")


def _sdd(r):
    yield _row(SDD, r, r.get("ixbrl"), None, r.get("broadcastDate") or r.get("creationDate"), r.get("reportingDate"),
               "Shareholding pattern, system driven" + ("" if r.get("status") in (None, "Original") else f" ({str(r['status']).lower()})"), None,
               None if _url(r.get("ixbrl")) else f"{r.get('symbol')} {r.get('reportingDate')} {r.get('creationDate')}")


def _scheme(r):
    what = _text(r.get("scheme_details"))
    for k, t in (("date_attachmnt", "Scheme"), ("complaint_attachmnt", "Complaints report"), ("observation_attachmnt", "Observation letter of the exchange"), ("remark_attachmnt", "Remark")):
        if _url(r.get(k)):
            yield _row(SCHEME, r, r[k], None, r.get("date"), None, t, what)


def _memo(r):
    if _url(r.get("date_attachmnt")):
        yield _row(SCHEME, r, r["date_attachmnt"], None, r.get("date"), None, "Information memorandum")


def _offer(r):
    for k, t in (("drhp", "Draft red herring prospectus"), ("rhp", "Red herring prospectus"), ("fp", "Final prospectus"), ("adv", "Advertisement")):
        if _url(r.get(k + "Attach")):
            yield _row(OFFER, r, r[k + "Attach"], None, r.get(k + "Date"), None, "Public issue: " + t, r.get(k + "Status"))
    for k, t in (("ipo_inprincipal_xbrl_link", "In-principle application"), ("ipo_inlisting_xbrl_link", "Listing application"), ("ipo_abridged_prospectus_xbrl_link", "Abridged prospectus (issue summary)")):
        if _url(r.get(k)):
            yield _row(OFFER, r, None, r[k], r.get("issue_close_date"), None, "Public issue: " + t)


def _rights(r):
    for link, day, t in (("draftAttch", "draftDate", "Draft letter of offer"), ("finalAttach", "finalDate", "Letter of offer")):
        if _url(r.get(link)):
            yield _row(OFFER, r, r[link], None, r.get(day), None, "Rights issue: " + t)


def _qip(r):
    for k, t in (("attachFile", "Placement document"), ("sharehold", "Shareholding"), ("allottee", "Allottees")):
        if _url(r.get(k)):
            yield _row(OFFER, r, r[k], None, r.get("date"), None, "Institutional placement: " + t, r.get("banker") and "Bankers: " + str(r["banker"]))


def _debt(r):
    if _url(r.get("attachFile")):
        yield _row(OFFER, r, r["attachFile"], None, r.get("date"), None, "Bond or commercial paper: " + (_text(r.get("documentType")) or "document"), r.get("particulars"))


def ask(c: Clients, path: str, **params) -> list[dict]:
    r = c.nse._transport.request(f"{c.nse.base_url}/{path}", params=params).json()
    rows = r.get("data") if isinstance(r, dict) else r
    return rows or []


def between(s: date, e: date) -> dict:
    return {"from_date": f"{s:%d-%m-%Y}", "to_date": f"{e:%d-%m-%Y}"}


def _dated(c, path, make, start, end, step, **params):
    for index in ("equities", "sme"):
        for s, e in chunks(start, end, step):
            for r in ask(c, path, index=index, **between(s, e), **params):
                yield from make(r)


def fetch(c: Clients, category: str, start: date, end: date):
    """Rows of one category for the whole market. Schemes and offers come as complete lists."""
    if category == GOVERNANCE:
        if end >= date(2025, 1, 1):
            yield from _dated(c, "integrated-filing-results", _integrated, max(start, date(2025, 1, 1)), end, 90, type="Integrated Filing- Governance", size=20000, page=1)
        yield from _dated(c, "corporate-governance-master", _governance, start, end, 90)
    elif category == SDD:
        yield from _dated(c, "shareholding-patterns-sdd", _sdd, start, end, 180)
    elif category == SCHEME:
        for r in ask(c, "corporates/offerdocs/arrangementscheme"):
            yield from _scheme(r)
        for r in ask(c, "corporates/offerdocs/arrangementscheme/infomemo"):
            yield from _memo(r)
    else:
        for path, index, make in (("", "equities", _offer), ("", "sme", _offer), ("/rights", "equities", _rights), ("/rights", "qip", _qip), ("", "debt", _debt)):
            for r in ask(c, "corporates/offerdocs" + path, index=index):
                yield from make(r)


def company(c: Clients, symbol: str, start: date, end: date):
    """Governance and SDD of one company, its whole history, in three requests."""
    for path, make, more in (("integrated-filing-results", _integrated, {"type": "Integrated Filing- Governance", "size": 500, "page": 1}),
                             ("corporate-governance-master", _governance, between(date(2000, 1, 1), end)), ("shareholding-patterns-sdd", _sdd, {})):
        for r in ask(c, path, index="equities", symbol=symbol, **more):
            yield from make(r)


def save(store: Store, rows: list[dict], key: str = "") -> int:
    """Add what is new and replace what changed; returns how many are new. One file per category (and year)."""
    if not rows:
        return 0
    df = pd.DataFrame(rows, columns=COLS).drop_duplicates(["category", "filing_id"], keep="last")
    new = 0
    for (cat, year), g in df.groupby(["category", df["filed_at"].str[:4].fillna("undated") if not key else pd.Series(key, index=df.index)]):
        name = f"corporate/{FOLDERS[cat]}"
        p = store.path(name, str(year))
        had = read_rows(p) if p.exists() else pd.DataFrame(columns=[*COLS, "fetched_at", "fetched_approx"])
        old = had[COLS].astype("string")  # text even where a column is empty
        both = pd.concat([old, g.astype("string")]).drop_duplicates("filing_id", keep="last").sort_values("filing_id").reset_index(drop=True)
        new += len(both) - len(old)
        if not both.equals(old):
            a, b = both.set_index("filing_id").fillna("\0"), old.set_index("filing_id").fillna("\0").reindex(both["filing_id"])
            as_before = pd.Series((a == b).fillna(False).all(axis=1).to_numpy(), index=a.index)
            times = had.set_index(old["filing_id"])[["fetched_at", "fetched_approx"]]
            times = times[times.index.isin(as_before.index[as_before])]
            store.write(both.join(times, on="filing_id"), name, str(year))
    return new


def collect(c: Clients, store: Store, start: date, end: date) -> int:
    """For the updates. The first time, the whole history."""
    n, failed = 0, []
    for cat, folder in FOLDERS.items():
        first = not (store.root / "corporate" / folder).exists()
        try:
            got = save(store, list(fetch(c, cat, FIRST.get(cat, start) if first else max(start, FIRST.get(cat, start)), end)))
            log.info("%s: %d new", cat, got)
            n += got
        except Exception as e:  # noqa: BLE001 - the others can still go on
            failed.append(f"{cat}: {type(e).__name__}: {e}")
    if failed:
        raise RuntimeError("; ".join(failed))
    return n


if __name__ == "__main__":  # python -m hedgedelta.corp: the whole history now, without waiting for the full download
    from . import update

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    s = Store(update.PROJECT / "data")
    with update._lock(s):
        cl = Clients(s.cache)
        try:
            print(collect(cl, s, date.today() - timedelta(days=30), date.today()), "new filings")
        finally:
            cl.close()
