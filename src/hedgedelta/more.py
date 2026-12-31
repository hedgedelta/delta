"""What NSE and BSE keep about each company beyond prices, deals, results and announcements: one table and one folder (data/more/<table>) for each kind.

Every kind is described once, in KINDS: its columns, where one company's rows come from, where those of the whole market come from, and how far back.
A row has an `id` made from what identifies it, so the same row can be fetched any number of times and is stored once.

Personal details in the insider lists (PAN, address, phone, DIN) are dropped here and never saved."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Callable

from . import system
from .clients import Clients, chunks
from .storage import Store, read_rows
from .system import Later

pd = Later("pandas")

log = logging.getLogger("hedgedelta.more")
BSE = "https://www.bseindia.com"
WHO = ["symbol", "bse", "isin", "company"]  # how a source names the company; the database turns it into a ticker
OLDEST = date(2018, 1, 1)


class NoAnswer(Exception):
    """BSE answers {} when its own database failed, and an empty table when there is nothing. `rows`: what did come."""

    def __init__(self, msg: str, rows: list | None = None):
        super().__init__(msg)
        self.rows = rows or []


def together(*parts: Callable) -> list[dict]:
    """The rows of several questions. One that fails does not cost the others theirs."""
    rows, bad = [], []
    for part in parts:
        try:
            rows += part()
        except NoAnswer as e:
            rows += e.rows
            bad.append(str(e))
    if bad:
        raise NoAnswer("; ".join(dict.fromkeys(bad)), rows)
    return rows


# --------------------------------------------------------------------------- values
def text(v) -> str | None:
    v = " ".join(str(v if v is not None else "").split())
    return None if v.lower() in ("", "-", "--", "null", "none", "na", "nan", "nil") else v


def num(v) -> str | None:
    v = re.sub(r"[,\s%]", "", str(v if v is not None else ""))
    try:
        x = float(v)
    except ValueError:
        return None
    return None if x != x else repr(int(x)) if x == int(x) else repr(x)


FORMATS = ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y", "%d/%m/%Y", "%d %b %Y", "%d %B %Y", "%b %d %Y %I:%M%p", "%m/%d/%Y %I:%M:%S %p", "%Y%m%d", "%d-%m-%Y", "%b %Y", "%B %Y", "%b-%Y")


@lru_cache(100_000)
def when(v, only_day: bool = False) -> str | None:
    v = " ".join(str(v or "").split())
    if not v:
        return None
    t = None
    try:
        t = datetime.fromisoformat(v[:19])
    except ValueError:
        for f in FORMATS:
            try:
                t = datetime.strptime(v, f)
                break
            except ValueError:
                continue
    if t is None or not 1990 <= t.year <= 2100:
        return None
    return t.strftime("%Y-%m-%d" if only_day else "%Y-%m-%d %H:%M:%S")


def day(v) -> str | None:
    return when(v, True)


def month_end(v) -> str | None:
    """The last day of a month such as `Dec 2024`."""
    d = day(v)
    if not d:
        return None
    d = date.fromisoformat(d).replace(day=28) + timedelta(days=4)
    return str(d.replace(day=1) - timedelta(days=1))


def link(v) -> str | None:
    v = str(v or "").strip()
    if v.startswith("/"):
        v = BSE + v
    return v if v.startswith("http") and not re.search(r"/(null|-|0)?$", v) else None


def key(*parts) -> str:
    return hashlib.md5("\x1f".join("" if p is None else str(p).strip().lower() for p in parts).encode()).hexdigest()[:20]


# --------------------------------------------------------------------------- asking
def nse(c: Clients, path: str, **q) -> list[dict]:
    r = c.nse._transport.request(f"{c.nse.base_url}/{path}", params=q).json()
    return (r.get("data") if isinstance(r, dict) else r) or []


PATIENCE = {"tries": 3, "timeout": 90}  # less while somebody waits for the screen (hedgedelta.live)


def bse(c: Clients, path: str, tries: int | None = None, **q):
    """The whole answer of a BSE page. Politely: one at a time, and again after a pause if BSE failed."""
    tries = tries or PATIENCE["tries"]
    for i in range(tries):
        time.sleep(0.25 + min(2, PATIENCE["timeout"] / 20) * i)
        try:
            r = c.bse.session.get(f"{c.bse.api_url}/{path}/w", params=q, timeout=PATIENCE["timeout"])
            r.raise_for_status()
            x = r.json()
        except (OSError, ValueError) as e:  # requests' own errors are OSErrors
            if i == tries - 1:
                raise NoAnswer(f"BSE {path}: {type(e).__name__}") from e
            continue
        if isinstance(x, str):
            x = json.loads(x) if x[:1] in "[{" else {}
        if x != {}:
            return x
    raise NoAnswer(f"BSE {path} gave no answer")


def table(x, name: str = "Table") -> list[dict]:
    return x if isinstance(x, list) else x.get(name) or x.get(name.lower()) or []


def dmy(d: date) -> str:
    return f"{d:%d-%m-%Y}"


# --------------------------------------------------------------------------- one row of each kind
def _buyback(r):
    what = text(r.get("attchmntText"))
    m = re.search(r"shares? bought ?back(?: are| is)?\s*:?\s*([\d,]+)", what or "", re.I)
    at = when(r.get("an_dt"))
    return dict(id=key(r.get("symbol"), at, what), symbol=r.get("symbol"), isin=r.get("sm_isin"), company=text(r.get("sm_name")), announced_at=at, published_at=when(r.get("exchdisstime")),
                shares=num(m.group(1)) if m else None, details=what, link=link(r.get("attchmntFile")))


def _complaint(r, symbol):
    period = day(r.get("date")) or month_end(r.get("date"))
    return dict(id=key("NSE", symbol, period), exchange="NSE", symbol=symbol, company=text(r.get("companyName")), period_end=period, pending_before=num(r.get("complBeg")), received=num(r.get("complRecv")),
                resolved=num(r.get("complDisp")), pending_after=num(r.get("complUnres")), filed_at=when(r.get("broadcastDate")), link=link(r.get("xbrl")))


def summary(r):
    """NSE's own AI summary of an announcement, word for word, if it has one."""
    said = str(r.get("voiceSummary") or "").strip()
    if not said or not r.get("seq_id"):
        return None
    return dict(id=str(r["seq_id"]), symbol=text(r.get("symbol")), isin=text(r.get("sm_isin")), company=text(r.get("sm_name")), announcement_id=str(r["seq_id"]),
                announced_at=when(r.get("sort_date") or r.get("an_dt")), summary=said, audio_link=link(r.get("voiceUrl")))


def _event(r):
    s, d = r.get("symbol") or r.get("bm_symbol"), day(r.get("date") or r.get("bm_date"))
    what, more = text(r.get("purpose") or r.get("bm_purpose")), text(r.get("bm_desc"))
    return dict(id=key(s, d, what, more), symbol=s, company=text(r.get("company") or r.get("sm_name")), event_date=d, purpose=what, details=more, link=link(r.get("attachment")))


def _pit(r):
    side = text(r.get("tdpTransactionType"))
    return dict(id=key("NSE", r.get("pid") or r.get("did"), r.get("acqName"), r.get("secAcq"), r.get("acqfromDt"), side, r.get("afterAcqSharesNo")), source="Form C on NSE", symbol=r.get("symbol"), company=text(r.get("company")),
                person=text(r.get("acqName")), category=text(r.get("personCategory")), side=side, security=text(r.get("secType")), quantity=num(r.get("secAcq")), value=num(r.get("secVal")),
                held_before=num(r.get("befAcqSharesNo")), pct_before=num(r.get("befAcqSharesPer")), held_after=num(r.get("afterAcqSharesNo")), pct_after=num(r.get("afterAcqSharesPer")),
                traded_from=day(r.get("acqfromDt")), traded_to=day(r.get("acqtoDt")), mode=text(r.get("acqMode")), disclosed_at=when(r.get("date")), link=link(r.get("xbrl")))


def _system_trade(r):
    side, q, v = next(((s, r.get(a), r.get(b)) for s, a, b in (("Buy", "Buy_No_OF_Shares", "Buy_Value_Securities"), ("Sell", "Sell_No_OF_Shares", "Sell_Value_Securities"),
                       ("Pledge", "Pledgecreate_No_OF_Shares", "Pledgecreate_Value_Securities")) if num(r.get(a)) not in (None, "0")), (None, None, None))
    a, b = day(r.get("Transaction_Date_From")), day(r.get("Transaction_Date_To"))
    return dict(id=key("SDD", r.get("ISIN"), r.get("Name_Of_Person"), side, num(q), a, b, num(r.get("Share_Held_Post_Transaction"))), source="System driven, on BSE", isin=text(r.get("ISIN")), company=text(r.get("Company_Name")),
                person=text(r.get("Name_Of_Person")), category=text(r.get("Category")), side=side, security=text(r.get("Type_Eqd_ISIN")), quantity=num(q), value=num(v),
                held_after=num(r.get("Share_Held_Post_Transaction")), pct_after=num(r.get("Percent_Of_Share_Held_Post_Transaction")), traded_from=a, traded_to=b, disclosed_at=when(r.get("Report_Creation_Date")))


def _pit_bse(r):
    return dict(id=key("BSE", r.get("Fld_ID")), source="Form C on BSE", bse=str(r.get("Fld_ScripCode")), person=text(r.get("Fld_PromoterName")), category=text(r.get("Fld_PersonCatgName")), side=text(r.get("Fld_TransactionType")),
                security=text(r.get("Fld_SecurityTypeNamePrior")), quantity=num(r.get("Fld_SecurityNo")), value=num(r.get("Fld_SecurityValue")), held_before=num(r.get("Fld_SecurityNoPrior")),
                pct_before=num(r.get("Fld_PercentofShareholdingPre")), held_after=num(r.get("Fld_SecurityNoPost")), pct_after=num(r.get("Fld_PercentofShareholdingPost")), traded_from=day(r.get("Fld_FromDate")),
                traded_to=day(r.get("Fld_ToDate")), mode=text(r.get("ModeOfAquisation")), disclosed_at=when(r.get("Fld_StampDate")), link=link(r.get("xbrlurl")))


SIDES = {"b": "Buy", "s": "Sell", "acq": "Acquired", "sale": "Sold", "a": "Acquired"}


def _side(v):
    return SIDES.get(str(v or "").strip().lower(), text(v))


def _pit_1992(r):
    a, b = day(r.get("Fld_AcqSoldDateFrom")), day(r.get("Fld_AcqSoldDateTo"))
    return dict(id=key("1992", r.get("scrip_code"), r.get("Insider_name"), a, b, r.get("Buy_Sell"), r.get("Quantity"), r.get("Quantity_after"), r.get("BroadcastDTtm")), source="1992 rules, on BSE", bse=str(r.get("scrip_code")),
                company=text(r.get("Company_Name")), person=text(r.get("Insider_name")), category={"13(6)": "Regulation 13(6)"}.get(str(r.get("Flag") or "").strip(), text(r.get("Flag")) and "Regulation " + text(r.get("Flag"))),
                side=_side(r.get("Buy_Sell")), quantity=num(r.get("Quantity")), held_after=num(r.get("Quantity_after")), pct_after=num(r.get("Perc_After")), traded_from=a, traded_to=b, mode=text(r.get("FLD_MODE")),
                disclosed_at=when(r.get("BroadcastDTtm")))


def _takeover(r):
    """The same from the list of one company and from that of the whole market, whose dates are written differently."""
    span = re.findall(r"\d\d/\d\d/\d{4}", str(r.get("Acquisition_date") or ""))
    a, b = (day(span[0]), day(span[-1])) if span else (day(r.get("Fld_AcqSoldDateFrom")), None)
    at, flag = day(r.get("NEWDT")), str(r.get("flag") or "").strip()
    return dict(id=key(r.get("scrip_code"), text(r.get("shareholdername")), a, at, str(r.get("Acq_Sale")).strip().lower(), num(r.get("Acq_sale_qty")), num(r.get("Acquisition_After"))), bse=str(r.get("scrip_code")).strip(),
                company=text(r.get("Company_Name")), holder=text(r.get("shareholdername")), side=_side(r.get("Acq_Sale")), shares=num(r.get("Acq_sale_qty")), pct=num(r.get("Acq_sale_Pct")),
                held_after=num(r.get("Acquisition_After")), pct_after=num(r.get("Acquisition_Pct_After")), promoter={"yes": "true", "no": "false"}.get(str(r.get("Fld_NameOfPG") or "").strip().lower()),
                traded_from=a, traded_to=b, mode=text(r.get("FLD_MODE")), regulation=flag if flag.startswith(("29", "7", "10")) else None, disclosed_on=at)


def _pledge_event(r):
    e, d = text(r.get("Fld_DetailsOfEvents")), day(r.get("Date"))
    return dict(id=key(r.get("Fld_ID"), r.get("FLD_ScripCode")), bse=str(r.get("FLD_ScripCode")), company=text(r.get("Fld_NameOfTC")), promoter=text(r.get("Fld_PromoterName")), event=e, kind=text(r.get("Fld_Details")), event_date=d,
                shares=num(r.get("Fld_Present_No")), pct=num(r.get("Fld_Present_Percent")), held=num(r.get("Fld_Pre_NoOfShares")), held_pct=num(r.get("Fld_Pre_PercentageOfShares")),
                pledged_before=num(r.get("Fld_PreEvent_No")), pledged_after=num(r.get("Fld_TotalShares_No")), pledged_after_pct=num(r.get("Fld_TotalShares_Percent")), lender=text(r.get("ENTITY")), reason=text(r.get("Fld_Reason")),
                disclosed_at=when(r.get("Fld_AuthoriseDate")))


def _pledge_change(r):
    d = day(r.get("DATE_Trans"))
    return dict(id=key(r.get("RTAReg31_Id"), r.get("Pro_ISIN"), d, num(r.get("QTY_Trans"))), isin=text(r.get("Pro_ISIN")), company=text(r.get("Com_Name")), promoter=text(r.get("Prom_Name")), event=text(r.get("Trans_Type")), event_date=d,
                shares=num(r.get("QTY_Trans")), pct=num(r.get("Per_EncShare")), held=num(r.get("Pre_Hold")), held_pct=num(r.get("Per_Prehold")), pledged_before=num(r.get("Pre_Pledge")), pledged_before_pct=num(r.get("Per_Pledge")),
                pledged_after=num(r.get("Post_Pledge")), pledged_after_pct=num(r.get("Per_PostPledge")), lender=text(r.get("name_entity_favor_shares_encumbered")), reason=text(r.get("reason_for_encumbrance")), reported_at=when(r.get("created_date")))


def _holding_change(r):
    d = day(r.get("DATETrans"))
    return dict(id=key(r.get("RTAReg29Id"), r.get("ProISIN"), d, num(r.get("QTYTrans"))), isin=text(r.get("ProISIN")), company=text(r.get("ComName")), holder=text(r.get("PromName")), holder_type=text(r.get("Promoter_NonPromoter")),
                event=text(r.get("TransType")), event_date=d, shares=num(r.get("QTYTrans")), pct=num(r.get("PerQTY")), held_before=num(r.get("PreHold")), pct_before=num(r.get("PerPreHold")), held_after=num(r.get("PostHold")),
                pct_after=num(r.get("PerPostHold")), regulation=text(r.get("reg29_1_2")), reported_at=when(r.get("CreatedDate")))


def _rating(r):
    d = day(r.get("DateOfCurrentRating"))
    what = text(r.get("RatingAssignedOn"))
    return dict(id=key(r.get("SCRIP_CODE"), r.get("ISIN"), r.get("CreditRatingAgencyName"), d, what, r.get("CreditRating"), r.get("CurrentAction"), num(r.get("AmountInCrores"))), bse=str(r.get("SCRIP_CODE") or ""), isin=text(r.get("ISIN")),
                company=text(r.get("CompanyName")), agency=text(r.get("CreditRatingAgencyName")), rated_on=d, rating=text(r.get("CreditRating")), outlook=text(r.get("Outlook")), action=text(r.get("CurrentAction")), instrument=what,
                term=text(r.get("TypeOfRating")), amount_cr=num(r.get("AmountInCrores")), details=text(r.get("BriefDetails")), link=link(r.get("RatingRationaleLink")))


def _esg(r):
    d = day(r.get("Rating_Date"))
    return dict(id=key(r.get("ISIN"), r.get("ERP_Name"), d, r.get("ESG_Rating")), bse=str(r.get("Scrip_Code") or ""), isin=text(r.get("ISIN")), company=text(r.get("ISSUER_NAME")), agency=text(r.get("ERP_Name")), rated_on=d,
                rating=text(r.get("ESG_Rating")), sector=text(r.get("Sector")), paid_by=text(r.get("Business_Model_Of_ERP")), remarks=text(r.get("Remarks")), link=link(r.get("ERPFileName")))


def _vote(r):
    d = day(r.get("Fld_MeetingDate"))
    return dict(id=key(r.get("Fld_Scripcode"), r.get("Fld_MasterID"), r.get("Fld_ResolTypeID")), bse=str(r.get("Fld_Scripcode")), company=text(r.get("ScripName")), meeting_date=d, meeting=text(r.get("Description")), resolution=text(r.get("Fld_ResolTypeID")),
                agenda=text(r.get("Fld_AgendaDetails")), promoters_interested=str(bool(r.get("Fld_AgendaInterest"))).lower(), filed_at=when(r.get("Filing_Date_Time")), link=link(r.get("PDFDocumentname")), details_link=link(r.get("Fld_XMLName")))


def _meeting(r):
    d = day(r.get("MEETING_DATE"))
    return dict(id=key(r.get("scrip_code"), r.get("PURPOSE_NAME"), d, when(r.get("DT_TM")), r.get("CancelFla")), bse=str(r.get("scrip_code")), company=text(r.get("Long_Name") or r.get("company_name")), meeting_date=d, purpose=text(r.get("PURPOSE_NAME")),
                change=text(r.get("CancelFla")), announced_at=when(r.get("DT_TM")))


# --------------------------------------------------------------------------- one company: (clients, {nse, bse, name}, today) -> rows
def one_buyback(c, co, today):
    return [_buyback(r) for r in nse(c, "corporates-daily-buyback", index="equities", symbol=co["nse"], from_date="01-01-2000", to_date=dmy(today))]


def one_complaints(c, co, today):
    for index in ("equities", "sme"):
        if rows := nse(c, "investor-complaints", index=index, symbol=co["nse"]):
            return [_complaint(r, co["nse"]) for r in rows]
    return []


def one_summaries(c, co, today):
    return [x for x in map(summary, nse(c, "corporate-announcements", index="equities", symbol=co["nse"], from_date=dmy(today - timedelta(days=60)), to_date=dmy(today))) if x]


def one_events(c, co, today):
    ahead = {"from_date": "01-01-2000", "to_date": dmy(today + timedelta(days=370))}
    return [_event(r) for r in nse(c, "event-calendar", index="equities", symbol=co["nse"], **ahead) or nse(c, "event-calendar", index="sme", symbol=co["nse"], **ahead)]


def one_insider_nse(c, co, today):
    return [_pit(r) for r in nse(c, "corporates-pit", index="equities", symbol=co["nse"], from_date="01-01-2015", to_date=dmy(today))]


def one_insider(c, co, today):
    ask = lambda path, make, **q: lambda: [make(r) for r in table(bse(c, path, **q, scripcode=co["bse"]))]  # noqa: E731
    span = {"fromdt": "", "todt": ""}
    return together(ask("sddpit", _system_trade, **span), ask("InsiderTrade92", _pit_1992, **span, pageno=1),
                    *([] if co.get("nse") else [ask("InsiderTrade15", _pit_bse, **span, pageno=1)]))  # for the others NSE has the same forms


def _simple(path, make, **q):
    return lambda c, co, today: [make(r) for r in table(bse(c, path, **q, scripcode=co["bse"]))]


def one_votes(c, co, today):
    return _votes(c, scripCode=co["bse"], fromDate="", todate="")


def _votes(c, **q):
    """All of them come at once. The address that gave them page by page (..._par) answers nothing any more."""
    return [_vote(r) for r in table(bse(c, "VotingResultInfoData", meetingType="", segment="C", pageNo=1, **q))]


def one_meetings(c, co, today):
    x = bse(c, "ShareHolderMeeting", scripcode=co["bse"])
    return [_meeting(r) for t in ("Table", "Table1") for r in table(x, t)]


def one_details(c, co, today):
    """The company's own page: who runs it, where it is, who audits it. Official addresses only."""
    x, code = bse(c, "CorpInfoNew", scripcode=co["bse"]), co["bse"]
    out = []

    def add(item, name, more=None):
        if name := text(name):
            out.append(dict(id=key(code, item, name), bse=code, item=item, name=name, details=text(more)))

    for r in table(x):
        add("Director or officer", " ".join(str(r.get(k) or "") for k in ("sPrefix", "sFirstname", "sMiddlename", "sLastname")), r.get("sDesignation"))
    for r in table(x, "Table1"):
        add("Office", ", ".join(str(r[k]).strip(" ,") for k in ("Address", "City", "State", "nPIN") if text(r.get(k))), "; ".join(str(r[k]).strip(" ,") for k in ("Tele", "sEmail", "sURL") if text(r.get(k))))
    for r in table(x, "Table2"):
        add("Registrar and transfer agent", r.get("RegName"), "; ".join(str(r[k]).strip(" ,") for k in ("Address", "Phone", "fld_Emailid", "WebSite") if text(r.get(k))))
    for r in table(x, "Table3"):
        add("CIN", r.get("fld_cin"))
        add("Industry", r.get("Industry"))
        add("Listed on BSE since", day(r.get("lISTING_DATE")))
        add("Market lot", num(r.get("MARKET_LOT")))
        add("Impact cost, %", num(r.get("Impact_Cost")))
    for r in table(x, "TableST"):
        add("Statutory auditor", r.get("NameOfFirm"), text(r.get("RegistrationNo")) and f"registration {r['RegistrationNo']}")
    for r in table(x, "TableSC"):
        add("Secretarial auditor", r.get("Name_of_Secretarial_Audit_Firm"), None)
    return out


def one_reports(c, co, today):
    """Papers that only BSE lists this way. For a company that NSE does not have, also those delta takes from NSE for the others."""
    code = co["bse"]

    def paper(kind, period, filed, *links, note=None, status=None):
        for what, url in zip(("", " (data)"), links):
            if url := link(url):
                yield dict(id=key(code, kind, url), bse=code, report=kind + what, period=text(period), filed_at=when(filed), status=text(status) if text(status) != "New" else None, note=text(note), link=url)

    def xbrl(path, kind, pdf=None):
        def go():
            for r in table(bse(c, path, scripcode=code)):
                page, file = r.get("xbrlurl"), link(r.get(pdf)) if pdf else None
                yield from paper(kind, r.get("qtr") or r.get("yr"), r.get("revised_date_time") or r.get("filing_date_time"), *((file, page) if file else (page,)), note=r.get("revised_reson") or r.get("Fld_ResubReason"), status=r.get("status"))

        return lambda: list(go())

    def secretarial():
        return [x for r in table(bse(c, "XbrlAscrDetails", scripcode=code)) for x in paper("Secretarial compliance", r.get("yr"), r.get("FilingDatetimeofPDF") or r.get("xbrldate"), *[u for u in (r.get("pdflink"), r.get("xbrlurl")) if u])]

    def yearly():
        return [x for r in table(bse(c, "regulation31data", scripcode=code)) for x in paper("Promoters' yearly statement on pledges, 31(4)", r.get("Year"), r.get("filing_date_time"), r.get("Fld_attachment"), status=r.get("status"), note=r.get("FLD_ReSubReason"))]

    def annual():
        return [x for r in table(bse(c, "AnnualReport_New", scripcode=code)) for x in paper("Annual report", r.get("Year"), r.get("Fld_AuthoriseDate"), r.get("PDFDownload"), status=r.get("status"))]

    only_bse = [] if co.get("nse") else [xbrl("SHPQNewFormat", "Shareholding pattern"), xbrl("XbrlInvestorComplaint", "Investor complaints"), annual]
    return together(xbrl("XbrlRelatedPartyTrans", "Related party transactions"), xbrl("XbrlBrsrDetails", "Business responsibility and sustainability (BRSR)", "AttachmentName"), secretarial, yearly, *only_bse)


def one_peers(c, co, today):
    x, out = bse(c, "PeerGpCom", scripcode=co["bse"], scripcomare=""), []
    for basis, t in (("Quarter", "Table"), ("Year", "Table1")):
        for i, r in enumerate(table(x, t)):
            q = text(r.get("Results_QuarterName"))
            out.append(dict(id=key(co["bse"], basis, r.get("scrip_cd")), bse=co["bse"], basis=basis, place=str(i), peer_code=str(r.get("scrip_cd")), peer=text(r.get("Name")), period=q, price=num(r.get("LTP")), high_52w=num(r.get("w52hi")),
                            low_52w=num(r.get("w52lo")), revenue_cr=num(r.get("Revenue")), profit_cr=num(r.get("PAT")), equity_cr=num(r.get("Equity")), operating_margin=num(r.get("OPM")), net_margin=num(r.get("NPM")),
                            return_on_net_worth=num(r.get("RONW")) if basis == "Year" else None, eps=num(r.get("EPS")), pe=num(r.get("PE")), pb=num(r.get("PB")) if num(r.get("PB")) != "0" else None, as_of=str(today)))
    return out


def one_limits(c, co, today):
    """Price band, 52-week range, delivery of the last day and BSE's surveillance notes: how it is now."""
    code, out = co["bse"], []

    def add(item, value, more=None):
        if v := text(value):
            out.append(dict(id=key(code, item, v if item == "Surveillance note" else None), bse=code, item=item, value=v, details=text(more), as_of=str(today)))

    b = bse(c, "PriceBand", scripcode=code)
    add("Price band up", b.get("UpperT"), b.get("PBpcUC") and f"{b['PBpcUC']}%, on {b.get('PBdate')}")
    add("Price band down", b.get("LowerT"), b.get("PBpcLC") and f"{b['PBpcLC']}%, on {b.get('PBdate')}")
    h = bse(c, "HighLow", Type="EQ", flag="C", scripcode=code)
    for k, n in (("High", "highest"), ("Low", "lowest")):
        add(f"52-week {n}", h.get(f"Fifty2Wk{k}_adj"), str(h.get(f"Fifty2Wk{k}_adjDt") or "").strip(" ()") + ", adjusted")
    add("Month, high / low", h.get("MonthHighLow"))
    add("Week, high / low", h.get("WeekHighLow"))
    s = bse(c, "SecurityPosition", quotetype="EQ", scripcode=code)
    if num(s.get("QtyTraded")):
        add("Delivered, % of traded", s.get("PcDQ_TQ"), f"{s.get('DeliverableQty')} of {s.get('QtyTraded')} shares, {str(s.get('TradeDate')).replace('|', '')}")
    notes = bse(c, "ScripwiseCautionaryMsg", scripcode=code)
    for t in ("Table", "Table1"):
        for r in table(notes, t):
            add("Surveillance note", r.get("TEXT_MESSAGE"))
    return out


def one_pledged(c, co, today):
    out = []
    for r in table(bse(c, "ConsolidatePledge", scripcode=co["bse"])):
        q = day(r.get("new_EndDate") or r.get("Fld_EndDate"))
        out.append(dict(id=key(co["bse"], q), bse=co["bse"], quarter_end=q, shares_issued=num(r.get("TOTAL_NO_OF_ISSUED_SHARES")), promoter_shares=num(r.get("NoofShares_TOTAL_PROMOTER_HOLDING")), promoter_pct=num(r.get("Percentage_TOTAL_PROMOTER_HOLDING")),
                        pledged_shares=num(r.get("PROMOTEREncum_NoOfshares")), pledged_pct_of_promoter=num(r.get("PROMOTEREncum_Percof_PromoterShares")), pledged_pct_of_company=num(r.get("PROMOTEREncum_Percof_TotalShares")),
                        demat_pledged_shares=num(r.get("Noofsharespledged")), demat_pledged_pct=num(r.get("F_NewCol"))))
    return out


# --------------------------------------------------------------------------- the whole market between two days
def all_buybacks(c, s, e):
    return [_buyback(r) for index in ("equities", "sme") for r in nse(c, "corporates-daily-buyback", index=index, from_date=dmy(s), to_date=dmy(e))]


def all_summaries(c, s, e):
    return [x for index in ("equities", "sme", "invitsreits") for x in map(summary, nse(c, "corporate-announcements", index=index, from_date=dmy(s), to_date=dmy(e))) if x]


def all_events(c, s, e):
    return [_event(r) for index in ("equities", "sme") for r in nse(c, "event-calendar", index=index, from_date=dmy(s), to_date=dmy(e))]


def all_insider(c, s, e):
    rows = [_pit(r) for r in nse(c, "corporates-pit", index="equities", from_date=dmy(s), to_date=dmy(e))]
    if e >= date(2021, 1, 1):  # this page wants the month first
        rows += [_system_trade(r) for r in table(bse(c, "sddphase3new", FDate=f"{s:%m/%d/%Y}", TDate=f"{e:%m/%d/%Y}"))]
    return rows


def all_takeovers(c, s, e):
    """One answer holds the list of every company since the start: 75 MB."""
    return [_takeover(r) for r in table(bse(c, "Corporatesast", scripCode="", Regulation="", fromDT="20000101", ToDate=f"{e:%Y%m%d}", Isdefault=""))]


def all_pledge_changes(c, s, e):
    return [_pledge_change(r) for r in table(bse(c, "sddpledge", FDate=f"{s:%d/%m/%Y}", TDate=f"{e:%d/%m/%Y}", scripcode=""))]


def all_holding_changes(c, s, e):
    return [_holding_change(r) for flag in (0, 1) for r in table(bse(c, "sddsastPM", Flag=flag, FDate=f"{s:%d/%m/%Y}", TDate=f"{e:%d/%m/%Y}", scripcode=""))]


def all_ratings(c, s, e):
    return [_rating(r) for r in table(bse(c, "DiscRatingAction", ISIN="", Timesubfromdt=f"{s:%Y%m%d}", Timesubtodt=f"{e:%Y%m%d}", creditrating="", scripcode=""))]


def all_esg(c, s, e):
    return [_esg(r) for r in table(bse(c, "intermediscERP", ISIN="", Resubmission="", Timesubfromdt=f"{s:%Y%m%d}", Timesubtodt=f"{e:%Y%m%d}", scripcode=""))]


def all_votes(c, s, e):
    return _votes(c, scripCode="", fromDate=f"{s:%Y%m%d}", todate=f"{e:%Y%m%d}")


# --------------------------------------------------------------------------- the list
@dataclass
class Kind:
    what: str  # for the list of tables
    cols: str  # "name TYPE, ..."
    date: str | None  # the column with its day; also the year of its file
    one: list  # [(exchange, "nse" or "bse", function)] for one company
    all: Callable | None = None  # for the whole market; None: only company by company
    first: date = OLDEST
    step: int = 90  # days in one question
    again: int = 10  # days that are asked again each evening: late reports, corrections
    ahead: int = 0  # days into the future
    every: int = 0  # days between two complete fetches, for a list that only comes whole
    now: bool = False  # a state, not a history: a new answer replaces the old one
    group: str = "BSE"
    names: dict = field(default_factory=dict)


B = lambda f: [("BSE", "bse", f)]  # noqa: E731
N = lambda f: [("NSE", "nse", f)]  # noqa: E731
KINDS: dict[str, Kind] = {
    "buybacks_daily": Kind("shares bought back, day by day", "announced_at TIMESTAMP, published_at TIMESTAMP, shares BIGINT, details VARCHAR, link VARCHAR", "announced_at", N(one_buyback), all_buybacks, date(2000, 1, 1), 3650, group="NSE"),
    "investor_complaints": Kind("complaints of investors by quarter", "exchange VARCHAR, period_end DATE, pending_before INTEGER, received INTEGER, resolved INTEGER, pending_after INTEGER, filed_at TIMESTAMP, link VARCHAR", "period_end",
                                N(one_complaints), group="NSE"),
    "announcement_summaries": Kind("NSE's AI summary of filings", "announcement_id VARCHAR, announced_at TIMESTAMP, summary VARCHAR, audio_link VARCHAR", "announced_at", N(one_summaries), all_summaries, date(2026, 12, 1), 7, 3, group="NSE"),
    "event_calendar": Kind("meetings and results ahead and past", "event_date DATE, purpose VARCHAR, details VARCHAR, link VARCHAR", "event_date", N(one_events), all_events, date(2004, 1, 1), 365, 5, 370, group="NSE"),
    "insider_trades": Kind("trades by insiders and promoters", "source VARCHAR, person VARCHAR, category VARCHAR, side VARCHAR, security VARCHAR, quantity DOUBLE, value DOUBLE, held_before DOUBLE, pct_before DOUBLE, held_after DOUBLE, pct_after DOUBLE, "
                           "traded_from DATE, traded_to DATE, mode VARCHAR, disclosed_at TIMESTAMP, link VARCHAR", "disclosed_at", [("NSE", "nse", one_insider_nse), ("BSE", "bse", one_insider)], all_insider, date(2015, 1, 1), 28),
    "takeover_filings": Kind("large holders buying, selling (SAST)", "holder VARCHAR, side VARCHAR, shares DOUBLE, pct DOUBLE, held_after DOUBLE, pct_after DOUBLE, promoter BOOLEAN, traded_from DATE, traded_to DATE, mode VARCHAR, regulation VARCHAR, "
                             "disclosed_on DATE", "disclosed_on", B(_simple("SAST", _takeover, fromdt="", todt="")), all_takeovers, date(2000, 1, 1), 40000, every=7),
    "pledge_events": Kind("pledges that promoters disclosed", "promoter VARCHAR, event VARCHAR, kind VARCHAR, event_date DATE, shares DOUBLE, pct DOUBLE, held DOUBLE, held_pct DOUBLE, pledged_before DOUBLE, pledged_after DOUBLE, pledged_after_pct DOUBLE, "
                          "lender VARCHAR, reason VARCHAR, disclosed_at TIMESTAMP", "event_date", B(_simple("SastPledge", _pledge_event))),
    "pledge_changes": Kind("pledges, from the depositories", "promoter VARCHAR, event VARCHAR, event_date DATE, shares DOUBLE, pct DOUBLE, held DOUBLE, held_pct DOUBLE, pledged_before DOUBLE, pledged_before_pct DOUBLE, pledged_after DOUBLE, "
                           "pledged_after_pct DOUBLE, lender VARCHAR, reason VARCHAR, reported_at TIMESTAMP", "event_date", B(_simple("sddpledge", _pledge_change, FDate="", TDate="")), all_pledge_changes, again=45),
    "pledge_summary": Kind("pledged shares at the quarter end", "quarter_end DATE, shares_issued DOUBLE, promoter_shares DOUBLE, promoter_pct DOUBLE, pledged_shares DOUBLE, pledged_pct_of_promoter DOUBLE, pledged_pct_of_company DOUBLE, "
                           "demat_pledged_shares DOUBLE, demat_pledged_pct DOUBLE", "quarter_end", B(one_pledged)),
    "holding_changes": Kind("large holders, from the depositories", "holder VARCHAR, holder_type VARCHAR, event VARCHAR, event_date DATE, shares DOUBLE, pct DOUBLE, held_before DOUBLE, pct_before DOUBLE, held_after DOUBLE, pct_after DOUBLE, regulation VARCHAR, "
                            "reported_at TIMESTAMP", "event_date", B(lambda c, co, today: [_holding_change(r) for f in (0, 1) for r in table(bse(c, "sddsastPM", Flag=f, FDate="", TDate="", scripcode=co["bse"]))]), all_holding_changes, again=45),
    "credit_ratings": Kind("credit ratings, every action", "agency VARCHAR, rated_on DATE, rating VARCHAR, outlook VARCHAR, action VARCHAR, instrument VARCHAR, term VARCHAR, amount_cr DOUBLE, details VARCHAR, link VARCHAR", "rated_on",
                           B(_simple("DiscRatingAction", _rating, ISIN="", Timesubfromdt="", Timesubtodt="", creditrating="")), all_ratings, date(2024, 1, 1), 30, 30),
    "esg_ratings": Kind("ESG ratings", "agency VARCHAR, rated_on DATE, rating VARCHAR, sector VARCHAR, paid_by VARCHAR, remarks VARCHAR, link VARCHAR", "rated_on",
                        B(_simple("intermediscERP", _esg, ISIN="", Resubmission="", Timesubfromdt="", Timesubtodt="")), all_esg, date(2018, 1, 1), 3650, 30),
    "voting_results": Kind("resolutions voted on by shareholders", "meeting_date DATE, meeting VARCHAR, resolution VARCHAR, agenda VARCHAR, promoters_interested BOOLEAN, filed_at TIMESTAMP, link VARCHAR, details_link VARCHAR", "meeting_date", B(one_votes), all_votes, again=15),
    "shareholder_meetings": Kind("AGMs, EGMs, postal ballots", "meeting_date DATE, purpose VARCHAR, change VARCHAR, announced_at TIMESTAMP", "meeting_date", B(one_meetings)),
    "company_details": Kind("directors, office, auditors", "item VARCHAR, name VARCHAR, details VARCHAR", None, B(one_details), now=True),
    "bse_reports": Kind("related parties, BRSR and other papers", "report VARCHAR, period VARCHAR, filed_at TIMESTAMP, status VARCHAR, note VARCHAR, link VARCHAR", "filed_at", B(one_reports)),
    "peers": Kind("BSE's comparison with similar companies", "basis VARCHAR, place INTEGER, peer_code VARCHAR, peer VARCHAR, period VARCHAR, price DOUBLE, high_52w DOUBLE, low_52w DOUBLE, revenue_cr DOUBLE, profit_cr DOUBLE, equity_cr DOUBLE, operating_margin DOUBLE, "
                  "net_margin DOUBLE, return_on_net_worth DOUBLE, eps DOUBLE, pe DOUBLE, pb DOUBLE, as_of DATE", "as_of", B(one_peers), now=True),
    "trading_limits": Kind("price band, surveillance notes", "item VARCHAR, value VARCHAR, details VARCHAR, as_of DATE", "as_of", B(one_limits), now=True),
}
PER_COMPANY = [k for k, x in KINDS.items() if x.all is None and k != "trading_limits"]  # trading limits change every day: only when someone looks
LATER = ("insider_trades",)  # comes for the whole market, but the oldest and the BSE-only forms company by company
SCHEMA = "\n".join(f"CREATE TABLE IF NOT EXISTS {n} (id VARCHAR NOT NULL, ticker VARCHAR, company VARCHAR, code VARCHAR, {k.cols}, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN);" for n, k in KINDS.items())
KEYS = {n: "id" for n in KINDS}
ORDER = {n: "ticker" + (f", {k.date}" if k.date else "") for n, k in KINDS.items()}


def columns(kind: str) -> dict[str, str]:
    return dict(x.strip().split(" ", 1) for x in KINDS[kind].cols.split(","))


# --------------------------------------------------------------------------- saving
def save(store: Store, kind: str, rows: list[dict], part: str | None = None, instead_of: Callable | None = None) -> int:
    """Add new rows and replace changed ones; the others keep the time they first arrived. How many are new.

    A file holds a year, or `part`. `instead_of(old)` marks saved rows that the answer replaces: those it does not have any more go."""
    cols = ["id", *WHO, *columns(kind)]
    if not rows:
        return 0
    df = pd.DataFrame([{k: r.get(k) for k in cols} for r in rows], columns=cols).astype("string").drop_duplicates("id", keep="last")
    d = KINDS[kind].date
    names = pd.Series(part, index=df.index) if part else df[d].str[:4].fillna("undated") if d else pd.Series("all", index=df.index)
    new = 0
    with (store.cache / "more.lock").open("w") as f:  # companies share files
        system.lock(f, wait=True)
        for name, g in df.groupby(names):
            p = store.path(f"more/{kind}", str(name))
            had = read_rows(p) if p.exists() else pd.DataFrame(columns=[*cols, "fetched_at", "fetched_approx"])
            old = had.reindex(columns=cols).astype("string")
            stay = old[~instead_of(old)] if instead_of and len(old) else old
            both = pd.concat([stay, g]).drop_duplicates("id", keep="last").sort_values("id").reset_index(drop=True)
            new += int((~both["id"].isin(set(old["id"]))).sum())
            if not both.equals(old):
                a, b = both.set_index("id").fillna("\0"), old.set_index("id").fillna("\0").reindex(both["id"])
                as_before = pd.Series((a == b).fillna(False).all(axis=1).to_numpy(), index=a.index)
                times = had.set_index(old["id"])[["fetched_at", "fetched_approx"]]
                store.write(both.join(times[times.index.isin(as_before.index[as_before])], on="id"), f"more/{kind}", str(name))
    return new


def fetch_one(c: Clients, store: Store, kind: str, co: dict, today: date, exchange: str | None = None) -> int:
    """Everything the sources have for one company. Companies share 100 files: a file for each would be tens of thousands of small ones."""
    n, k, bad, came = 0, KINDS[kind], [], 0
    for name, needs, fn in k.one:
        if not co.get(needs) or exchange and name != exchange:
            continue
        failed = False
        try:
            rows = fn(c, co, today)
        except NoAnswer as e:
            rows, failed = e.rows, True
            bad.append(str(e))
        came += len(rows)
        for r in rows:  # so that it is this company's, whatever name the source gives
            r["symbol"], r["bse"], r["isin"] = co.get("nse"), co.get("bse"), None
        n += save(store, kind, rows, f"co_{hashlib.md5(str(co[needs]).encode()).hexdigest()[:2]}", (lambda old, v=str(co["bse"]): old["bse"] == v) if k.now and not failed else None)
    if bad:
        raise NoAnswer("; ".join(bad), [{}] * came)
    return n


def collect(c: Clients, store: Store, kinds: list[str], start: date, today: date, told: Callable | None = None) -> int:
    """The whole market, for the evening update and for the first time. What was never fetched is fetched from its first day on."""
    n, failed = 0, []
    book = store.cache / "more_done.json"
    for kind in kinds:
        k, done = KINDS[kind], json.loads(book.read_text()) if book.exists() else {}
        last = done.get(kind)  # every day before this one is here
        try:
            if k.every and last and (today - date.fromisoformat(last)).days < k.every:
                continue
            begin = min(max(date.fromisoformat(last) if last else k.first, k.first), start) - timedelta(days=k.again) if last else k.first
            end, got = today + timedelta(days=k.ahead), 0
            for i, (s, e) in enumerate(chunks(max(begin, k.first), end, k.step), 1):
                rows = k.all(c, s, e)
                if kind == "event_calendar":  # a meeting called off disappears from the list
                    got += save(store, kind, rows, None, lambda old, a=str(max(s, today)), z=str(e): (old["event_date"] >= a) & (old["event_date"] <= z))
                else:
                    got += save(store, kind, rows)
                if s <= today:
                    with (store.cache / "more.lock").open("w") as f:  # another list may be fetched at the same time
                        system.lock(f, wait=True)
                        done = {**(json.loads(book.read_text()) if book.exists() else {}), kind: str(min(e, today))}
                        tmp = book.with_suffix(".tmp")
                        tmp.write_text(json.dumps(done))
                        system.replace(tmp, book)
                if told:
                    told(i)
                if last is None:
                    log.info("%s: %s to %s, %d new", kind, s, e, got)
            n += got
        except Exception as e:  # noqa: BLE001 - the others can still go on
            failed.append(f"{kind}: {type(e).__name__}: {e}")
            log.warning("%s", failed[-1])
    if failed:
        raise RuntimeError("; ".join(failed))
    return n


MARKET = [k for k, x in KINDS.items() if x.all]


def companies(store: Store) -> dict[str, dict]:
    """ticker -> its names, of every company that trades."""
    import duckdb

    with duckdb.connect(str(store.root / "market.duckdb"), read_only=True) as con:
        return {t: {"nse": n, "bse": b, "name": x} for t, n, b, x in con.execute("""SELECT ticker, nse_symbol, bse_code, company_name FROM companies
            WHERE security_type = 'Equity' AND coalesce(nse_symbol, bse_code) IS NOT NULL AND coalesce(currently_listed, true) ORDER BY ticker""").fetchall()}


def company_pages(c: Clients, store: Store, ticker: str, co: dict | None = None) -> None:
    """All that comes company by company, for one company."""
    co = co or companies(store).get(ticker)
    if not co:
        return
    bad = []
    for kind in [*PER_COMPANY, *LATER]:
        try:
            fetch_one(c, store, kind, co, date.today(), "BSE" if kind in LATER else None)
        except NoAnswer as e:  # the rest of this company is still worth having
            bad.append(str(e))
    if bad:
        raise NoAnswer("; ".join(bad))


def ask_live(root, kind: str, ticker: str) -> bool:
    """Whether the sources must be asked for this company, or the database has it already."""
    from pathlib import Path

    cache = Path(root) / "_cache"
    read = lambda f: json.loads((cache / f).read_text()) if (cache / f).exists() else {}  # noqa: E731
    if kind in ("trading_limits", "insider_trades", "takeover_filings"):  # BSE's whole-market lists of the last two end months ago; its company pages are current
        return True
    if KINDS[kind].all and kind not in LATER and KINDS[kind].group != "NSE":
        return read("more_done.json").get(kind, "") < str(date.today() - timedelta(days=4 + KINDS[kind].every))
    if KINDS[kind].all and kind not in LATER:
        return read("more_done.json").get(kind, "") < str(date.today())
    return read("more_pages.json").get(ticker, "") < str(date.today() - timedelta(days=45))


def rotate(c: Clients, store: Store, many: int = 250) -> int:
    """Each evening the companies whose pages are oldest, so that every one is renewed about once a month."""
    book = store.cache / "more_pages.json"
    if not book.exists():  # the first round is the work of the queue (hedgedelta.extra)
        return 0
    seen, cos, n = json.loads(book.read_text()), companies(store), 0
    for t in sorted(cos, key=lambda t: seen.get(t, ""))[:many]:
        try:
            company_pages(c, store, t, cos[t])
            n += 1
        except Exception as e:  # noqa: BLE001
            log.warning("%s: %s", t, e)
        seen[t] = str(date.today())
    book.write_text(json.dumps(seen))
    return n


def update(c: Clients, store: Store, start: date, today: date) -> int:
    n = collect(c, store, MARKET, start, today)
    rotate(c, store)
    return n


def keep_up(store: Store, every: int = 3600) -> None:
    """While the full download or the packs keep the updates waiting: NSE shows its AI summaries only for recent filings, so save them every hour."""
    from . import db

    mark = store.cache / "more_hourly"
    if not (store.root / "market.duckdb").exists() or mark.exists() and time.time() - mark.stat().st_mtime < every:
        return
    mark.touch()
    c, today = Clients(store.cache), date.today()
    try:
        n = collect(c, store, ["announcement_summaries", "event_calendar"], today, today)
        log.info("AI summaries and calendar: %d new", n)
    except Exception as e:  # noqa: BLE001
        log.warning("AI summaries and calendar: %s", e)
    finally:
        c.close()
    db.sync_more(store)


# --------------------------------------------------------------------------- into the database
def load(d, kind: str) -> None:
    """Make the table equal to the files: rows that are gone or changed go, the rest stays as it is."""
    cols = columns(kind)
    cast = lambda n, t: f"s.{n}::VARCHAR" if t == "VARCHAR" else f"try_cast(s.{n} AS {t})"  # noqa: E731
    d.con.execute(f"""CREATE OR REPLACE TEMP TABLE stage AS SELECT s.id, coalesce(n.ticker, b.ticker, i.ticker, f.ticker) AS ticker, s.company::VARCHAR AS company, coalesce(s.symbol, s.bse, s.isin)::VARCHAR AS code,
        {', '.join(f'{cast(n, t)} AS {n}' for n, t in cols.items())}, s.fetched_at, s.fetched_approx
        FROM (SELECT DISTINCT ON (id) * FROM src ORDER BY id, fetched_at) s
        LEFT JOIN company_ids n ON n.id_type = 'nse_symbol' AND n.id = s.symbol
        LEFT JOIN company_ids b ON b.id_type = 'bse_code' AND b.id = s.bse
        LEFT JOIN company_ids i ON i.id_type = 'isin' AND i.id = s.isin
        LEFT JOIN (SELECT left(id, 7) AS k, min(ticker) AS ticker FROM company_ids WHERE id_type = 'isin' AND id LIKE 'INE%' AND substr(id, 8, 2) = '01' GROUP BY 1 HAVING count(DISTINCT ticker) = 1) f
          ON f.k = left(s.isin, 7) AND s.isin LIKE 'INE%'""")
    d._delete(kind, f"id IN (SELECT id FROM (SELECT * FROM {kind} EXCEPT SELECT * FROM stage))")
    d._insert(kind, f"SELECT * FROM stage WHERE id NOT IN (SELECT id FROM {kind})", "")


def load_all(d) -> None:
    for kind in KINDS:
        d._load(f"more/{kind}", lambda _, kind=kind: load(d, kind), whole=True)
    from . import offers

    offers.load(d)


if __name__ == "__main__":  # python -m hedgedelta.more: what comes for the whole market, now, without waiting for the full download
    import sys

    from . import db, update as updates

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    st = Store(updates.PROJECT / "data")
    with updates._lock(st):
        cl = Clients(st.cache)
        try:
            print(collect(cl, st, sys.argv[1:] or MARKET, date.today(), date.today()), "new rows")
        finally:
            cl.close()
            db.sync_more(st)
