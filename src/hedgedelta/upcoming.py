"""Upcoming: the public issues still to come, IPO and FPO, each company in detail.

Where it comes from:
- NSE: the issues open now and those with dates (ipo-current-issue, all-upcoming-issues), and for each the issue details:
  price band, lot, size, lead managers, registrar, the red herring prospectus, the anchor investors, the bids so far.
- SEBI: the draft prospectuses filed (no dates yet) and the red herring prospectuses, with their PDF.
- The prospectus itself, its first 40 pages: promoters (the owners), chairman, managing director and CEO, office, website,
  the fresh issue and the offer for sale, and the selling shareholders (the investors who sell).

Lists are kept 2 hours, what a prospectus says for good (it does not change): data/upcoming."""
from __future__ import annotations

import html
import io
import json
import re
import time
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from rich.text import Text

from . import app

SEBI = "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid={}"
DRAFTS, RHPS = 10, 11
UA = {"User-Agent": "Mozilla/5.0", "Accept-Language": "en"}
PAGES = 40  # of a prospectus: the cover, the definitions and the summary
LARGEST = 80_000_000  # bytes of one prospectus
FRESH = 2 * 3600


def folder() -> Path:
    p = app.data() / "upcoming"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _kept(name: str, fetch, ttl: float = FRESH):
    f = folder() / f"{name}.json"
    if f.exists() and time.time() - f.stat().st_mtime < ttl:
        return json.loads(f.read_text(encoding="utf-8"))
    try:
        v = fetch()
    except Exception:  # noqa: BLE001 - the copy from before, if there is one
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
        raise
    f.write_text(json.dumps(v, default=str), encoding="utf-8")
    return v


def _nse():
    import tempfile

    from nse import NSE

    return NSE(download_folder=Path(tempfile.mkdtemp(prefix="delta_upcoming_")), timeout=30)


def nse_issues() -> list[dict]:
    """The issues open now and those with dates, with NSE's details of each."""
    def fetch():
        n = _nse()
        try:
            got = []
            for state, path, params in (("Open now", "ipo-current-issue", None), ("Opening soon", "all-upcoming-issues", {"category": "ipo"})):
                rows = n._transport.request(f"{n.base_url}/{path}", params=params).json()
                for r in rows if isinstance(rows, list) else []:
                    r["state"] = state
                    try:
                        series = "SME" if str(r.get("series", "")).upper() in ("SME", "ST", "SM") else "EQ"
                        r["detail"] = n._transport.request(f"{n.base_url}/ipo-detail", params={"symbol": r["symbol"], "series": series}).json()
                    except Exception:  # noqa: BLE001 - the list line alone
                        r["detail"] = {}
                    got.append(r)
            return got
        finally:
            n.exit()

    return _kept("nse_issues", fetch)


def sebi_filings(kind: int) -> list[dict]:
    """SEBI's latest filings of a kind: date, title, page."""
    import requests

    def fetch():
        r = requests.get(SEBI.format(kind), headers=UA, timeout=30)
        r.raise_for_status()
        got = []
        for day, link, title in re.findall(r"<td>([A-Z][a-z]{2} \d{1,2}, \d{4})</td>\s*<td>\s*<a href=['\"]([^'\"]+)['\"][^>]*>(.*?)</a>", r.text, re.S):
            got.append({"date": datetime.strptime(day, "%b %d, %Y").date().isoformat(), "page": link, "title": html.unescape(re.sub(r"<[^>]+>|\s+", " ", title)).strip()})
        return got

    return _kept(f"sebi_{kind}", fetch)


AJAX = "https://www.sebi.gov.in/sebiweb/ajax/home/getnewslistinfo.jsp"
NAMES = {DRAFTS: "Draft Offer Documents filed with SEBI", RHPS: "Red Herring Documents filed with ROC"}
_ROW = r"<td>([A-Z][a-z]{2} \d{1,2}, \d{4})</td>\s*<td>\s*<a href=['\"]([^'\"]+)['\"][^>]*>(.*?)</a>"


def sebi_archive(kind: int, frm: date, to: date, wait: float = 2.0) -> list[dict]:
    """Every filing of a kind that SEBI lists between two days (its list goes back to 2017), page after page of 25, a pause between pages."""
    import requests

    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0 HedgeDelta-Research/1.0", "Accept-Language": "en"})
    listing = SEBI.format(kind)
    s.get(listing, timeout=30).raise_for_status()  # the session SEBI's page turning needs
    form = {"nextValue": "1", "search": "", "fromDate": f"{frm:%d-%m-%Y}", "toDate": f"{to:%d-%m-%Y}", "fromYear": "", "toYear": "", "deptId": "-1",
            "sid": "3", "ssid": "15", "smid": str(kind), "ssidhidden": "15", "intmid": "-1", "sText": "Filings", "ssText": "Public Issues", "smText": NAMES[kind]}
    got, seen = [], set()
    for page in range(200):
        time.sleep(wait if page else 0)
        r = s.post(AJAX, data={**form, "next": "s" if page == 0 else "n", "doDirect": "-1" if page == 0 else str(page)},
                   headers={"Referer": listing, "X-Requested-With": "XMLHttpRequest"}, timeout=40)
        r.raise_for_status()
        rows = re.findall(_ROW, r.text, re.S)
        new = 0
        for day, link, title in rows:
            if link in seen:
                continue
            seen.add(link)
            new += 1
            got.append({"date": datetime.strptime(day, "%b %d, %Y").date().isoformat(), "page": link, "title": html.unescape(re.sub(r"<[^>]+>|\s+", " ", title)).strip()})
        if len(rows) < 25 or not new:
            break
    return got


def _pdf_of(page: str) -> str | None:
    import requests

    r = requests.get(page, headers=UA, timeout=30)
    m = re.search(r"file=(https://www\.sebi\.gov\.in/sebi_data/attachdocs/[^'\"&]+\.pdf)", r.text, re.I)  # .pdf or .PDF
    return m[1] if m else None


def company_of(title: str) -> str:
    """'Acko Technology And Services Limited - DRHP' -> 'Acko Technology And Services Limited'."""
    t = re.split(r"\s*[-–_]\s*(?=(?:draft|addendum|corrigendum|drhp|rhp|red|prospectus)\b)|\s+[-–]\s+|_|\s+(?=(?:addendum|corrigendum)\b)", title, maxsplit=1, flags=re.I)[0]
    t = re.sub(r"\b(drhp|rhp|red herring prospectus|draft red herring prospectus|prospectus|draft letter of offer|letter of offer)\b.*$", "", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip(" -–,")


def key(name: str) -> str:
    n = re.sub(r"[^a-z0-9]+", " ", name.lower())
    n = re.sub(r"\b(limited|ltd|private|pvt|the|and|india)\b", " ", n)
    return re.sub(r"\s+", "", n)[:40]


# --------------------------------------------------------------------------- the prospectus
def _first_pages(raw: bytes) -> list[str]:
    from pypdf import PdfReader

    if raw[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            pdfs = sorted((x for x in z.infolist() if x.filename.lower().endswith(".pdf")), key=lambda x: -x.file_size)
            if not pdfs:
                return []
            raw = z.read(pdfs[0])  # the prospectus is the largest; the others are the general information document and forms
    import logging

    logging.getLogger("pypdf").setLevel(logging.ERROR)
    r = PdfReader(io.BytesIO(raw))
    return [(r.pages[i].extract_text() or "") for i in range(min(PAGES, len(r.pages)))]


def _namely(text: str, *words: str) -> str:
    """'“Managing Director” Managing director of our Company, namely, Gaurav Talera.' -> Gaurav Talera"""
    for w in words:
        m = re.search(rf"{w}[^.\n]{{0,200}}?namely,?\s+((?:(?:Mr|Ms|Mrs|Dr)\.?\s+)?[A-Z][\w.'-]*(?:\s+[A-Z][\w.'-]*){{0,5}})", text, re.I | re.S)
        if m:
            name = re.split(r"(?<=[a-z]{2})\.\s|\s+(?:For|See|and|who|is)\b", re.sub(r"\s+", " ", m[1]))[0]
            return name.strip(" .,")
    return ""


def read_document(raw: bytes) -> dict:
    """What the first pages of a prospectus say."""
    pages = _first_pages(raw)
    text = "\n".join(pages)
    cover = "\n".join(pages[:3])
    one = re.sub(r"[ \t]+", " ", cover)
    got: dict = {}
    if m := re.search(r"CORPORATE IDENTITY NUMBER\s*:?\s*([A-Z0-9]{21})", one, re.I):
        got["CIN"] = m[1]
    if m := re.search(r"OUR PROMOTERS?\s*:?\s*(.+?)(?:\n\s*\n|DETAILS OF|\n[A-Z ]{12,}\n)", one, re.S):
        got["Promoters"] = re.sub(r"\s+", " ", m[1]).strip(" .")[:300].title()
    elif re.search(r"DOES NOT HAVE AN? (?:IDENTIFIABLE )?PROMOTER", one, re.I):
        got["Promoters"] = "None: the company has no identifiable promoter (widely held)"
    if m := re.search(r"(https?://\S+|www\.[\w.-]+\.[a-z]{2,}\S*)", one):
        got["Website"] = m[1].rstrip("/.")
    if m := re.search(r"E-?mail\s*:?\s*([\w.+-]+@[\w.-]+\.\w+)", one, re.I):
        got["Email"] = m[1]
    if m := re.search(r"(?:Tel(?:ephone)?|Phone)\s*:?\s*(\+?[\d ()-]{8,20}\d)", one, re.I):
        got["Telephone"] = re.sub(r"\s+", " ", m[1]).strip()
    if m := re.search(r"\n([A-Z][A-Za-z .]+),?\s*\n?\s*Company Secretary and\s*\n?\s*Compliance Officer", cover):
        got["Company secretary"] = m[1].strip()
    head = re.search(r"REGISTERED(?: AND CORPORATE)?\s+OFFICE.*?WEBSITE[^\n]*\n", cover, re.S | re.I)  # the headings, then the address
    secretary = re.search(r"\n([A-Z][A-Za-z .]+),?\s*\n?\s*Company Secretary", cover)
    if head and secretary and head.end() < secretary.start():
        addr = re.sub(r"\s+", " ", cover[head.end():secretary.start()]).strip(" ,")
        if 10 < len(addr) < 300:
            got["Registered office"] = addr
    for label, words in (("Chairman", ("“Chairman”", "Chairman", "Chairperson")), ("Managing director", ("“Managing Director”", "Managing Director")),
                         ("CEO", ("“Chief Executive Officer”", "Chief Executive Officer", "CEO")), ("CFO", ("“Chief Financial Officer”", "Chief Financial Officer", "CFO"))):
        if v := _namely(text, *words):
            got[label] = v
    if m := re.search(r"aggregating\s+up\s+to\s+₹\s*([\d,]+(?:\.\d+)?)\s*(million|crore|lakh)", cover, re.I):
        n = float(m[1].replace(",", "")) * {"million": 0.1, "crore": 1, "lakh": 0.01}[m[2].lower()]
        got["Fresh issue, ₹ crore"] = round(n, 2)
    if m := re.search(r"(?:OFFER FOR SALE|Offer for Sale)\s+(?:size\s+)?.{0,60}?Up\s+to\s+([\d,]+)\s+Equity\s+Shares", cover, re.S):
        got["Offer for sale, shares"] = int(m[1].replace(",", ""))
    if re.search(r"FURTHER PUBLIC OFFER|\bFPO\b", one, re.I) and not re.search(r"first (?:public )?(?:offer|issue)", one, re.I):
        got["kind"] = "FPO"
    elif re.search(r"first (?:public )?(?:offer|issue)|INITIAL PUBLIC OFFER", text, re.I):
        got["kind"] = "IPO"
    sellers = []
    for m in re.finditer(r"\n([A-Z][^\n]{2,80}?)\s+((?:Promoter(?: Group)?|Corporate|Individual|Investor|Other)[^\n]{0,30}?\s*\n?\s*Selling\s*\n?\s*Shareholder)\s*\n?\s*Up to ([\d,]+) Equity", cover):
        sellers.append({"name": re.sub(r"\s+", " ", m[1]).strip(), "type": re.sub(r"\s+", " ", m[2]).replace(" Selling Shareholder", "").replace("Selling Shareholder", "").strip(),
                        "shares": int(m[3].replace(",", "")), "at": m.start(1)})
    if not sellers:  # the name over two lines
        for m in re.finditer(r"\n([A-Z][^\n]{2,60})\n([^\n]{2,40}\n)?([A-Za-z ]{0,30}Selling\s*\n?\s*Shareholder)\s*\n?\s*Up to ([\d,]+) Equity", cover):
            sellers.append({"name": re.sub(r"\s+", " ", m[1] + " " + (m[2] or "")).strip(), "type": re.sub(r"\s+", " ", m[3]).replace(" Selling Shareholder", "").strip(),
                            "shares": int(m[4].replace(",", "")), "at": m.start(1)})
    for s in sellers:  # a name over two lines: the line before it as well
        before = cover[:s.pop("at")].rstrip("\n").rsplit("\n", 1)[-1].strip()
        if before and re.match(r"[A-Z]", before) and not re.search(r"Equity Shares|million|Shareholder|\d|WACA|Name of|Type|SELLING|Weighted|\*", before, re.I) and len(before) < 60:
            s["name"] = f"{before} {s['name']}"
    for s in sellers:  # a cost per share of the row before: Negligible, Nil, 0.02
        s["name"] = re.sub(r"^(?:(?:Negligible|Nil|N\.?A\.?|[\d.,]+\*?)\s+)+", "", s["name"]).strip()
    if sellers:
        got["Selling shareholders"] = sellers
    got["pages read"] = len(pages)
    return got


def document(name: str, link: str) -> dict:
    """What the prospectus at this link says, kept for good."""
    import requests

    f = folder() / f"doc_{key(name)}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    for attempt in range(4):  # SEBI's server sometimes breaks off a large file
        try:
            r = requests.get(link, headers={**UA, "Referer": "https://www.nseindia.com/"}, timeout=120, stream=True)
            r.raise_for_status()
            raw = b""
            for chunk in r.iter_content(1 << 20):
                raw += chunk
                if len(raw) > LARGEST:
                    raise app.Stop("the prospectus is too large to read here")
            break
        except (requests.ConnectionError, requests.exceptions.ChunkedEncodingError, requests.Timeout):
            if attempt == 3:
                raise
            time.sleep(2 + 3 * attempt)
    got = read_document(raw) | {"document": link, "read": datetime.now().isoformat(timespec="minutes")}
    f.write_text(json.dumps(got), encoding="utf-8")
    return got


# --------------------------------------------------------------------------- the issues
def _info(detail: dict) -> dict:
    return {str(x.get("title") or "").strip(): str(x.get("value") or "").strip().strip('"') for x in (detail.get("issueInfo") or {}).get("dataList", [])}


def _bids(detail: dict) -> list[tuple]:
    rows = []
    for x in detail.get("bidDetails") or []:
        try:
            times = float(x.get("noOfTime") or 0)
        except ValueError:
            times = None
        if x.get("noOfSharesOffered"):
            rows.append((x.get("category", ""), int(_num(x.get("noOfSharesOffered")) or 0), int(_num(x.get("noOfsharesBid")) or 0), times))
    return rows


def _num(s) -> float | None:
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return None


def _day(s: str) -> date | None:
    for f in ("%d-%b-%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s.strip(), f).date()
        except (ValueError, AttributeError):
            continue
    return None


def listing_day(closed: date | None) -> date | None:
    """T+3: the third working day after the issue closes (weekends left out; exchange holidays may push it a day)."""
    if not closed:
        return None
    d, n = closed, 0
    while n < 3:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return d


def listed_already(name: str) -> str | None:
    """The ticker, when a company of this name trades already: then its issue is an FPO."""
    if not app.db_path().exists():
        return None
    try:
        with app.connect(wait=2) as con:
            k = app.plain(name)
            r = con.execute("SELECT ticker FROM companies WHERE currently_listed AND lower(regexp_replace(company_name, '[^A-Za-z0-9]+', ' ', 'g')) "
                            "LIKE ? LIMIT 1", [re.sub(r" (limited|ltd)$", "", k) + "%"]).fetchall()
            return r[0][0] if r else None
    except Exception:  # noqa: BLE001
        return None


def issues() -> list[dict]:
    """Every issue to come, newest first: from NSE with dates, and from SEBI the drafts without."""
    got, seen = [], set()
    rhps = {key(company_of(x["title"])): x for x in sebi_filings(RHPS)}
    for r in nse_issues():
        info = _info(r.get("detail") or {})
        name = r.get("companyName") or r["symbol"]
        opened, closed = _day(r.get("issueStartDate", "")), _day(r.get("issueEndDate", ""))
        sme = str(r.get("series", "")).upper() in ("SME", "ST", "SM")
        kind = "FPO" if re.search(r"further|fpo", str(r.get("issueType", "")) + info.get("Issue Size", ""), re.I) or listed_already(name) else "IPO"
        doc = info.get("Red Herring Prospectus") or info.get("Prospectus") or (rhps.get(key(name)) or {}).get("page")
        seen.add(key(name))
        got.append({"kind": kind, "state": r["state"], "company": name, "symbol": r.get("symbol"), "board": "SME" if sme else "Main board",
                    "opens": opened, "closes": closed, "listing": listing_day(closed), "price": r.get("issuePrice", "").replace("Rs.", "₹"),
                    "shares": _num(r.get("issueSize")), "type": r.get("issueType", ""), "subscribed": _num(r.get("noOfTime")),
                    "lot": info.get("Bid Lot", "").replace(" Equity Shares and in multiples thereof", ""), "face value": info.get("Face Value", ""),
                    "size": info.get("Issue Size", ""), "lead managers": info.get("Book Running Lead Managers", ""), "registrar": info.get("Name of the Registrar", ""),
                    "registrar contact": info.get("Contact person name number and Email id", ""), "document": doc, "anchor report": info.get("Anchor Allocation Report"),
                    "bids": _bids(r.get("detail") or {}), "filed": None})
    for x in sebi_filings(DRAFTS):
        name = company_of(x["title"])
        if key(name) in seen or re.search(r"addendum|corrigendum", x["title"], re.I) and key(name) in seen:
            continue
        seen.add(key(name))
        kind = "FPO" if re.search(r"\bfpo\b|further public", x["title"], re.I) or listed_already(name) else "IPO"
        got.append({"kind": kind, "state": "Filed with SEBI", "company": name, "symbol": None, "board": "", "opens": None, "closes": None, "listing": None,
                    "price": "", "shares": None, "type": "", "subscribed": None, "lot": "", "face value": "", "size": "", "lead managers": "", "registrar": "",
                    "registrar contact": "", "document": x["page"], "anchor report": None, "bids": [], "filed": date.fromisoformat(x["date"]),
                    "filing": x["title"]})
    order = {"Open now": 0, "Opening soon": 1, "Filed with SEBI": 2}
    return sorted(got, key=lambda i: (order[i["state"]], i["opens"] or date.max, -(i["filed"] or date.min).toordinal()))


def details(i: dict) -> dict:
    """What the prospectus says of this issue; {} with a reason when it cannot be read."""
    link = i.get("document")
    if not link:
        return {"why": "no prospectus is out yet"}
    try:
        if "sebi.gov.in/filings/" in link:
            link = _pdf_of(link) or link
        return document(i["company"], link)
    except Exception as e:  # noqa: BLE001 - the card says so
        return {"why": f"the prospectus could not be read ({type(e).__name__})"}


# --------------------------------------------------------------------------- the screen
def _cr(shares: float | None, price: str) -> float | None:
    """The size of the issue in ₹ crore at the top of the price band."""
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", price.replace(",", ""))]
    return round(shares * max(nums) / 1e7, 2) if shares and nums else None


def table(kind: str, all_: list[dict]):
    rows = []
    for n, i in enumerate(all_, 1):
        if i["kind"] != kind:
            continue
        name = re.sub(r"\s+(Limited|Ltd\.?)$", "", i["company"], flags=re.I)
        rows.append((n, {"Open now": "Open", "Opening soon": "Soon", "Filed with SEBI": "Filed"}[i["state"]], name + (" (SME)" if i["board"] == "SME" else ""),
                     i["opens"] or i["filed"], i["closes"], i["listing"], i["price"].replace(" to ", "-").replace("₹", ""), _cr(i["shares"], i["price"]), i["subscribed"]))
    return rows


def show(a) -> None:
    with app.loading():
        try:
            all_ = issues()
        except Exception as e:  # noqa: BLE001
            raise app.Stop(f"NSE or SEBI did not answer just now ({type(e).__name__}). Try again in a minute.") from e
    pick = " ".join(a.which or []).strip()
    pick = "" if pick.lower() in ("all", "list") else pick
    if pick:
        several = app.numbers(pick, len(all_))
        found = [all_[n - 1] for n in several] if several else \
            [i for n, i in enumerate(all_, 1) if pick == str(n) or pick.lower() in i["company"].lower() or pick.upper() == (i["symbol"] or "")]
        if not found:
            raise app.Stop(f"No upcoming issue '{pick}'. Type upcoming for the list.")
        for i in found[:len(several) if several else 3]:
            card(i, all_.index(i) + 1)
        return
    cols = ["No", "State", "Company", "Opens or filed", "Closes", "Lists", "Price ₹", "₹ crore", "Bid ×"]
    app.out.print(Text("Upcoming", f"bold {app.LIME}"))
    app.out.print(Text(f"Public issues still to come: open now, opening soon with dates, and filed with SEBI without dates yet. From NSE and SEBI, {datetime.now():%d %b %Y %H:%M}.", "dim"))
    for kind, what in (("IPO", "Initial public offers: companies coming to the market for the first time"), ("FPO", "Further public offers: listed companies selling new shares to the public")):
        rows = table(kind, all_)
        app.out.print()
        app.out.print(Text.assemble((f"{kind}  ", f"bold {app.LIME}"), (f"{what}. {len(rows)}", "dim")))
        if rows:
            app.emit(app.grid(cols, rows)[1])
        else:
            app.out.print(Text("  None just now.", "dim"))
    app.out.print()
    app.out.print(Text("upcoming 3 or upcoming oswal: one company in detail: owners, chairman, managing director and CEO, amount, investors who sell, lead managers, bids.", "dim"))
    app.out.print(Text("State: Open (bidding now), Soon (dates set), Filed (draft prospectus with SEBI, no dates yet). Lists: expected, three working days after it closes (T+3); "
                       "an exchange holiday moves it a day. ₹ crore at the top of the price band. Bid ×: times subscribed so far.", "dim"))


def card(i: dict, n: int) -> None:
    d = details(i)
    o = app.out
    o.print()
    o.print(Text.assemble((f"{n}  {i['company']}", f"bold {app.LIME}"), (f"   {i['kind']}, {i['state'][0].lower() + i['state'][1:]}" + (f", {i['board']}" if i["board"] else ""), "dim")))
    rows = []

    def add(label, v):
        if v not in (None, "", [], 0):
            rows.append((label, v if not isinstance(v, date) else f"{v:%d %b %Y}"))

    add("Symbol", i["symbol"])
    add("Filed with SEBI", i.get("filed"))
    add("Opens", i["opens"])
    add("Closes", i["closes"])
    add("Lists (expected, T+3)", i["listing"])
    add("Price band", i["price"])
    add("Lot", i["lot"])
    add("Face value", i["face value"])
    add("Size, ₹ crore at the top of the band", _cr(i["shares"], i["price"]))
    add("Shares offered", f"{app.num(i['shares'])}" if i["shares"] else "")
    add("Issue", i["size"] or i["type"])
    add("Fresh issue, ₹ crore (prospectus)", d.get("Fresh issue, ₹ crore"))
    add("Offer for sale, shares (prospectus)", f"{app.num(d['Offer for sale, shares'])}" if d.get("Offer for sale, shares") else "")
    add("Promoters (owners)", d.get("Promoters"))
    add("Chairman", d.get("Chairman"))
    add("Managing director", d.get("Managing director"))
    add("CEO", d.get("CEO"))
    add("CFO", d.get("CFO"))
    add("Company secretary", d.get("Company secretary"))
    add("Registered office", d.get("Registered office"))
    add("Website", d.get("Website"))
    add("Email", d.get("Email"))
    add("Telephone", d.get("Telephone"))
    add("CIN", d.get("CIN"))
    add("Lead managers", i["lead managers"])
    add("Registrar", i["registrar"])
    add("Registrar contact", i["registrar contact"])
    add("Subscribed so far, times", f"{i['subscribed']:.2f}" if i["subscribed"] else "")
    add("Prospectus", d.get("document") or i.get("document"))
    add("Anchor investors (the exchange's letter, scanned)", i["anchor report"])
    if d.get("why"):
        add("Not read", d["why"])
    app.emit(app.grid(["What", "Detail"], [(k, str(v)) for k, v in rows])[1])
    if s := d.get("Selling shareholders"):
        o.print(Text("Investors who sell in the offer (selling shareholders)", f"bold {app.LIME}"))
        app.emit(app.grid(["Name", "Type", "Shares offered, up to"], [(x["name"], x["type"], x["shares"]) for x in s])[1])
    if i["bids"]:
        o.print(Text("Bids so far, by category (NSE and BSE)", f"bold {app.LIME}"))
        app.emit(app.grid(["Category", "Shares offered", "Shares bid", "Times"], i["bids"])[1])
    o.print(Text("From NSE's issue details and the first pages of the prospectus. Names are as the prospectus writes them; open the prospectus for everything.", "dim"))


# --------------------------------------------------------------------------- applied, not listed: from delta's database
def filed(con, text: str) -> list[dict]:
    """Offer documents in delta's database (ipo_filings) of a company whose name matches, newest first; [] when there is no such table yet."""
    words = [w for w in re.split(r"\W+", text.lower()) if w and w not in ("limited", "ltd", "the")]
    if not words:
        return []
    try:
        cur = con.execute("SELECT * FROM ipo_filings WHERE " + " AND ".join(["lower(company) LIKE ?"] * len(words)) + " ORDER BY filed DESC",
                          [f"%{w}%" for w in words])
    except Exception:  # noqa: BLE001 - the table comes with the next database refresh
        return []
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def filed_card(rows: list[dict]) -> None:
    """What delta knows of a company that applied to list: each document it filed with SEBI, and what its latest draft says."""
    first = rows[0]
    app.out.print(Text.assemble(("  " + first["company"], f"bold {app.LIME}"), ("  applied to list: not traded yet", "dim")))
    for r in rows[:8]:
        app.out.print(Text(f"    {r['filed']:%d %b %Y}  {r['document']:<11}  {r['title']}", "white"))
    d = next((json.loads(r["details"]) for r in rows if r.get("details")), None)
    if d:
        for label in ("kind", "CIN", "Promoters", "Chairman", "Managing director", "CEO", "CFO", "Company secretary", "Fresh issue, ₹ crore", "Offer for sale, shares",
                      "Registered office", "Website", "Email", "Telephone"):
            if d.get(label) not in (None, ""):
                app.out.print(Text.assemble((f"    {('Issue' if label == 'kind' else label):<24}", "dim"), (f"{d[label]:,}" if isinstance(d[label], (int, float)) else str(d[label]), "white")))
        for s in d.get("Selling shareholders") or []:
            app.out.print(Text.assemble(("    Sells                   ", "dim"), (f"{s['name']} ({s['type']}): {s['shares']:,} shares", "white")))
    app.out.print(Text(f"    Prospectus: {next((r['pdf'] for r in rows if r.get('pdf')), first['page'])}", "dim"))
    app.out.print(Text("    Dates, price and bids once it opens: upcoming " + first["company"].split()[0].lower(), "dim"))

