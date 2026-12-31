"""The sections of NSE's "Corporate filings" page, for one company: `filings TCS --type board`, and the menu under a company."""
from __future__ import annotations

from rich.text import Text

from . import app, more
from .db import TIMES

LINKS = "nullif(concat_ws(' ', {}, {}), '')"
CORPORATE = """SELECT filed_at AS "When", period_end AS "Period", title AS "Type", coalesce(details, '') AS "What", {} AS "Link", @T
    FROM corporate_filings WHERE ticker = ? AND category = '{}'"""
_c = lambda name: CORPORATE.format(LINKS.format("link", "xbrl_url"), name)  # noqa: E731
RESULTS = """SELECT filed_at AS "When", form AS "Type", nature AS "Accounts", strftime(period_end, 'Period ended %-d %b %Y') || coalesce(', ' || lower(audited), '') AS "What",
    {} AS "Link", @T FROM financial_filings WHERE ticker = ?{}"""

# key: (name, the live sources, query, its date, the same on BSE: how such announcements are called, first year)
ALL = {
    "announcements": ("Announcements", "filings", None, None, None),
    "board": ("Board meetings", "meetings", """SELECT announced_at AS "When", strftime(meeting_date, 'meeting on %-d %b %Y') AS "Meeting", purpose AS "Purpose", details AS "What",
        link AS "Link", @T FROM board_meetings WHERE ticker = ?""", "When", "category = 'Board Meeting'"),
    "actions": ("Corporate actions", "actions", None, None, None),
    "results": ("Financial results", "results", RESULTS.format(LINKS.format("link", "xbrl_url"), ""), "When", "category = 'Result'"),
    "shareholding": ("Shareholding pattern", "holdings", """SELECT submitted_on AS "When", strftime(period_date, 'as of %-d %b %Y') AS "As of",
        concat_ws(', ', 'Promoters ' || promoter_pct || '%', 'public ' || public_pct || '%', 'employee trusts ' || nullif(employee_trust_pct, 0) || '%') AS "What", link AS "Link", @T
        FROM shareholding WHERE ticker = ?""", "When", r"regexp_matches(subject, 'shareholding (pattern|for the)', 'i')"),
    "sdd": ("Shareholding pattern SDD", "governance", _c("Shareholding SDD"), "When", None),
    "offer": ("Offer documents, issue summary", "papers", _c("Offer document"), "When", r"regexp_matches(subject, 'prospectus|letter of offer|offer document|placement document', 'i')"),
    "financials": ("Integrated filing: financials", "results", RESULTS.format(LINKS.format("link", "xbrl_url"), " AND form = 'Integrated filing'"), "When",
                   r"regexp_matches(subject, 'integrated filing \(financial', 'i')"),
    "governance": ("Integrated filing: governance", "governance", _c("Governance"), "When", r"regexp_matches(subject, 'integrated filing \(governance|corporate governance', 'i')"),
    "scheme": ("Scheme of arrangement", "papers", _c("Scheme of arrangement"), "When", r"regexp_matches(subject, 'scheme of|amalgamation|demerger', 'i')"),
    "reports": ("Annual reports", "reports", """SELECT published_at AS "When", from_year || '-' || to_year AS "Year", 'Annual report' AS "What", url AS "Link", @T FROM annual_reports WHERE ticker = ?""",
                "When", "regexp_matches(subject, 'annual report', 'i')"),
}
_shares = lambda c: f"CAST({c} AS BIGINT)"  # noqa: E731
_days = """CASE WHEN traded_from IS NULL THEN '' WHEN traded_to IS NULL OR traded_to = traded_from THEN strftime(traded_from, '%-d %b %Y') ELSE strftime(traded_from, '%-d %b') || ' to ' || strftime(traded_to, '%-d %b %Y') END"""
ALL |= {
    "buyback": ("Daily buy-back", "buybacks_daily", """SELECT announced_at AS "When", coalesce(format('{:,} shares', shares), 'shares bought back') AS "Shares", details AS "What", link AS "Link", @T FROM buybacks_daily WHERE ticker = ?""", "When", None),
    "complaints": ("Investor complaints", "investor_complaints", """SELECT period_end AS "Quarter", pending_before AS "Open before", received AS "Received", resolved AS "Resolved", pending_after AS "Still open", filed_at AS "Filed", @T
        FROM investor_complaints WHERE ticker = ?""", "Quarter", None),
    "calendar": ("Event calendar", "event_calendar", """SELECT event_date AS "Date", CASE WHEN event_date >= current_date THEN 'coming up' END AS "Status", purpose AS "Purpose", coalesce(details, '') AS "What", link AS "Link", @T
        FROM event_calendar WHERE ticker = ?""", "Date", None),
}
# What BSE has about a company that is nowhere else in delta: `bse TCS --type pledges`, and the BSE menu under a company.
BSE = {
    "insider": ("Insider trading", "insider_trades", f"""SELECT disclosed_at::DATE AS "Told on", person AS "Person", category AS "Who", side AS "Trade", {_shares('quantity')} AS "Quantity", value / 1e7 AS "Value (₹ cr)",
        {_shares('held_after')} AS "Holds after", pct_after AS "Holds %", {_days} AS "Traded", mode AS "How", source AS "List", @T FROM insider_trades WHERE ticker = ?""", "Told on", None),
    "takeover": ("Large holders (SAST)", "takeover_filings", f"""SELECT disclosed_on AS "Told on", holder AS "Holder", side AS "Trade", {_shares('shares')} AS "Shares", pct AS "%", {_shares('held_after')} AS "Holds after", pct_after AS "Holds %",
        if(promoter, 'yes', if(promoter IS NULL, NULL, 'no')) AS "Promoter", {_days} AS "Traded", mode AS "How", regulation AS "Rule", @T FROM takeover_filings WHERE ticker = ?""", "Told on", None),
    "pledges": ("Pledges", "pledge_events", f"""SELECT event_date AS "Date", promoter AS "Promoter", event AS "What", {_shares('shares')} AS "Shares", pct AS "%", {_shares('pledged_after')} AS "Pledged after", pledged_after_pct AS "Pledged %",
        lender AS "In favour of", reason AS "Reason", @T FROM pledge_events WHERE ticker = ?""", "Date", None),
    "depository": ("Pledges by depositories", "pledge_changes", f"""SELECT event_date AS "Date", promoter AS "Promoter", event AS "What", {_shares('shares')} AS "Shares", pct AS "%", {_shares('pledged_after')} AS "Pledged after", pledged_after_pct AS "Pledged %",
        lender AS "In favour of", reason AS "Reason", @T FROM pledge_changes WHERE ticker = ?""", "Date", None),
    "pledged": ("Pledged at quarter end", "pledge_summary", f"""SELECT quarter_end AS "Quarter", {_shares('shares_issued')} AS "All shares", {_shares('promoter_shares')} AS "Promoters hold", promoter_pct AS "Promoters %", {_shares('pledged_shares')} AS "Promoters pledged",
        pledged_pct_of_promoter AS "% of theirs", pledged_pct_of_company AS "% of all", {_shares('demat_pledged_shares')} AS "Pledged by anyone", demat_pledged_pct AS "Anyone %", @T FROM pledge_summary WHERE ticker = ?""", "Quarter", None),
    "holders": ("Trades by depositories", "holding_changes", f"""SELECT event_date AS "Date", holder AS "Holder", holder_type AS "Who", event AS "What", {_shares('shares')} AS "Shares", pct AS "%", {_shares('held_after')} AS "Holds after", pct_after AS "Holds %", @T
        FROM holding_changes WHERE ticker = ?""", "Date", None),
    "ratings": ("Credit ratings", "credit_ratings", """SELECT rated_on AS "Date", agency AS "Agency", concat_ws(', ', rating, outlook) AS "Rating", concat_ws('. ', concat_ws(', ', action, instrument, term, '₹' || format('{:,.2f}', amount_cr) || ' crore'), details) AS "What", link AS "Link", @T
        FROM credit_ratings WHERE ticker = ?""", "Date", None),
    "esg": ("ESG ratings", "esg_ratings", """SELECT rated_on AS "Date", agency AS "Agency", concat_ws('. ', 'Rating ' || rating, remarks, 'Paid by: ' || lower(paid_by)) AS "What", link AS "Link", @T FROM esg_ratings WHERE ticker = ?""", "Date", None),
    "meetings": ("Shareholder meetings", "shareholder_meetings", """SELECT meeting_date AS "Date", purpose AS "Meeting", change AS "Change", announced_at AS "Announced", @T FROM shareholder_meetings WHERE ticker = ?""", "Date", None),
    "votes": ("Voting results", "voting_results", """SELECT meeting_date AS "Date", meeting AS "Meeting", resolution AS "Resolution", agenda || if(promoters_interested, ' (promoters have an interest)', '') AS "What", concat_ws(' ', link, details_link) AS "Link", @T
        FROM voting_results WHERE ticker = ?""", "Date", None),
    "people": ("Directors, office, auditors", "company_details", """SELECT item AS "Item", name AS "Name", details AS "Details", @T FROM company_details WHERE ticker = ?""", "Item", None),
    "peers": ("Peer comparison", "peers", """SELECT basis AS "For", period AS "Results", peer AS "Company", price AS "Price (₹)", revenue_cr AS "Revenue (₹ cr)", profit_cr AS "Profit (₹ cr)", operating_margin AS "Operating %", net_margin AS "Net %",
        return_on_net_worth AS "Return on worth %", eps AS "EPS (₹)", pe AS "P/E", pb AS "P/B", high_52w AS "52-week high", low_52w AS "52-week low", place AS "_place", @T FROM peers WHERE ticker = ?""", "For", None),
    "limits": ("Price band, surveillance", "trading_limits", """SELECT item AS "Item", value AS "Value", details AS "Details", @T FROM trading_limits WHERE ticker = ?""", "Item", None),
    "papers": ("Related parties, BRSR", "bse_reports", """SELECT filed_at AS "When", period AS "Period", report AS "Type", concat_ws('. ', status, note) AS "What", link AS "Link", @T FROM bse_reports WHERE ticker = ?""", "When", None),
}
GRID = {"actions", "complaints", "insider", "takeover", "pledges", "depository", "pledged", "holders", "meetings", "people", "peers", "limits"}  # tables; the others are lists with a text and a link
ORDERS = {"calendar": '"Date" < current_date, abs("Date" - current_date)', "people": '"Item" <> \'Director or officer\', "Item"', "peers": '"For", "_place"', "limits": '"Item" <> \'Surveillance note\', "Item"'}
UNDATED = {"people", "peers", "limits"}
SAME = {"buybacks": "buyback", "buy-back": "buyback", "events": "calendar", "sast": "takeover", "directors": "people", "surveillance": "limits", "related": "papers", "brsr": "papers", "agm": "meetings",
        "board-meetings": "board", "meetings": "board", "dividends": "actions", "holding": "shareholding", "offers": "offer", "ipo": "offer", "integrated": "financials",
        "schemes": "scheme", "annual": "reports", "annual-reports": "reports"}
SINCE = {"complaints": "NSE has them from 2015.", "calendar": "NSE has them from 2004.", "buyback": "Most companies never buy back on the market. NSE has them from 2000.", "ratings": "BSE has them from January 2025.", "sdd": "SEBI started these in 2025.", "financials": "These started in 2025; earlier results are under Financial results.", "governance": "NSE has them from 2016, with files from late 2018.",
         "scheme": "NSE has them from 2013.", "board": "NSE has them from about 2004.", "results": "NSE has them from 2005.", "shareholding": "NSE has them from 2015."}


NOTES = {
    "offer": "read 1 shows its text here; search risk factors looks in the text of all of them.",
    "insider": "The same trade can be in two lists: once from the person (Form C), once from the depositories (System driven).",
    "complaints": "From the quarter to December 2024 on, most companies report them in the Integrated filing: governance.",
    "peers": "The comparison is BSE's.", "limits": "As BSE shows it now.",
    "takeover": "BSE's list has some rows twice; each is here once.",
}


def kind(s: str, of: dict | None = None) -> str:
    """`--type board`; the first letters are enough."""
    import argparse

    ALL = globals()["ALL"] if of is None else of
    low = s.lower()
    low = low if low in ALL else SAME.get(low, low)
    hits = [low] if low in ALL else [k for k in ALL if k.startswith(low)]
    if len(hits) != 1:
        raise argparse.ArgumentTypeError(f"'{s}' is not a type of filing; choose from {', '.join(ALL)}")
    return hits[0]


def bse_kind(s: str) -> str:
    return kind(s, BSE)


def show(a) -> None:
    """One section of one company: every year, unless --days says less."""
    label, live, sql, when, on_bse = {**ALL, **BSE}[a.type]
    word = "bse" if a.type in BSE else "filings"
    p = app.target(a.csv, a.force) if a.csv else None
    app.need_db()
    if not a.ticker:
        raise app.Stop(f"Say which company, for example: {word} TCS --type {a.type}")
    with app.connect() as con:
        t = app.resolve(con, a.ticker)[0]
        why = app.not_for(con, t)
        nse, bse = con.execute("SELECT nse_symbol, bse_code FROM companies WHERE ticker = ?", [t]).fetchall()[0]
    if word == "bse" and not bse and a.type not in ("insider",):
        why = why or f"{t} is not on BSE."
    if why and a.type not in ("offer", "actions", "ratings"):
        if p:
            raise app.Stop(why)
        return app.emit([Text(why)])
    start = app.since(a.days)
    if a.type == "actions":
        sql, when = """SELECT ex_date AS "Ex-date", exchange AS "Exchange", subject AS "What", dividend AS "Dividend (₹)", record_date AS "Record date", @T FROM corporate_actions WHERE ticker = ?""", "Ex-date"
    said = app.live_data([live], t, start).get(live) if nse or a.type == "actions" or word == "bse" else None

    def ask(q, col, said):
        hide = ' EXCLUDE ("_place")' if "_place" in q else ""
        q = f'SELECT *{hide} FROM ({q.replace("@T", TIMES)})' + ("" if a.type in UNDATED else f' WHERE "{col}" >= ? OR "{col}" IS NULL AND {a.days == app.ALL}')
        q += " ORDER BY " + ORDERS.get(a.type, f'"{col}" DESC NULLS LAST')
        return q + (f" LIMIT {int(a.limit)}" if a.limit else ""), [t] if a.type in UNDATED else [t, start], said

    asked = ask(sql, when, said)
    res = app.lookup(*asked)
    if not res.rows and on_bse and bse:  # only on BSE, or nothing on NSE: the same papers are announcements there
        got = None if nse else app.live_data(["filings"], t, start).get("filings")
        asked = ask(app.ANN.replace('ticker AS "Ticker", ', "") + f" WHERE ticker = ? AND exchange = 'BSE' AND {on_bse}", "When", got)
        res = app.lookup(*asked)
    if not said and not res.why and live not in ("papers", "governance", *more.KINDS):  # those are complete
        app.partial_note()
    if p:
        if not res.rows:
            raise app.Stop("Nothing to save: there are no rows in this period.")
        with app.connect(res.path) as con:
            app.save(con, asked[0], asked[1], p)
        return
    n = len(res.rows)
    empty = (f"{t} has none." if a.days == app.ALL else f"None in the {app.period(a.days)}. Ask for more days, or all, to look further back.") + (f" {SINCE[a.type]}" if a.type in SINCE else "")
    parts = None if a.type in GRID else app.items([r if r[-2] else (*r[:-3], r[-3], r[-1]) for r in res.rows])
    title = f"{label}: {t}" if a.type in UNDATED else f"{label}, {app.period(a.days)}: {t}"
    end = f"{app.num(n)} in total" + ("." if a.type in GRID else ". Times are IST. open 1 opens a document in your browser.") + (f" {NOTES[a.type]}" if a.type in NOTES else "")
    app.emit(app._then(app.section(title, res, empty, parts), f"{end}\n{res.fetched}" if n else None))

