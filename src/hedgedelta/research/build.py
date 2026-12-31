"""Makes the graph from everything that delta has saved, and nothing else: no request goes out.

nodes   listed companies, other firms, people, infrastructure projects, filings
edges   who does what with whom, first and last time, how much, how often, and up to five pieces of evidence with their source
`money` says which way the money went: 1 from a to b, -1 from b to a, 0 when it is not known or no money is involved.

Of employees who trade in the shares of their company only those above CRORE rupees in total are in it. Register numbers, addresses and
family details are left out."""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import date, datetime
from pathlib import Path

import duckdb

from .. import system
from ..infra import names as firms
from . import who

log = logging.getLogger("hedgedelta.research")
CRORE = 1e7
MAKER = 60  # a client with deals in more companies than this trades for a living; it says little about any one of them
KINDS = {  # what a link is called on the screen, and how much it says about a real tie (for the layout and for paths)
    "insider": ("Insider or promoter", 3.0), "director": ("Director", 3.0), "holds": ("Holds shares", 2.5), "group": ("Same group", 3.0), "loan": ("Loan or deposit", 3.0), "repay": ("Loan paid back", 2.5), "dispute": ("Dispute", 2.5), "meeting": ("Board meeting", 1.0), "invest": ("Investment", 3.0),
    "trade": ("Sales and purchases", 2.0), "pay": ("Pay, fees, rent", 1.5), "other": ("Other related-party deal", 1.5), "guarantee": ("Guarantee", 2.5), "funds": ("Bought new shares", 3.0), "deal": ("Block or bulk deal", 1.0),
    "swap": ("Traded with each other", 2.0), "pledge": ("Pledged shares", 2.0), "lends": ("Lent against shares", 2.0), "auditor": ("Auditor", 1.0), "rates": ("Rating agency", 0.3), "builds": ("Project role", 1.5),
    "order": ("Gave an order", 2.0), "filed": ("Filing", 0.8), "news": ("Named in the news", 1.0), "says": ("Read by AI", 1.5)}
MATERIAL = re.compile(r"acqui|related part|order|contract|insolvency|default|litigation|dispute|orders? passed|penalt|fraud|director|management|auditor|resign|preferential|allotment of sec|amalgam|merger|arrangement|demerger|takeover|disinvest|diversif|joint venture|agreement|guarantee|loan|"
                      r"clarification|deviation|credit rating|buyback|fund rais|restructur|raid|search|forensic|investigat|pledge|encumb", re.I)
DULL = re.compile(r"loss of share|newspaper|trading window|analyst|con\.? ?call|esop|esps|record date|book closure|certificate under|investor presentation|transcript|recording|compliance cert|share transfer agent", re.I)


def folder(root: Path) -> Path:
    return Path(root) / "research"


def path(root: Path) -> Path:
    return folder(root) / "graph.duckdb"


def market(root: Path, wait: float = 120):
    deadline = time.time() + wait
    while True:
        try:
            con = duckdb.connect(str(Path(root) / "market.duckdb"), read_only=True)
            con.execute("SET memory_limit = '6GB'")
            con.execute("SET threads = 6")
            return con
        except duckdb.IOException as e:
            if not system.in_use(e) or time.time() > deadline:
                raise
            time.sleep(1)


class Making:
    def __init__(self):
        self.nodes: dict[str, list] = {}  # key: [id, kind, name, ticker, about]
        self.edges: dict[tuple, list] = {}  # (a, b, kind, money): [first, last, amount, times, facts, label]
        self.spelled: dict[tuple[int, str], int] = {}
        self.people = who.People()
        self.listed: dict[str, str] = {}
        self.names: dict[str, str] = {}

    # ---- nodes
    def node(self, key: str, kind: str, name: str, ticker: str | None = None, **about) -> int:
        n = self.nodes.get(key)
        if n is None:
            n = self.nodes[key] = [len(self.nodes), kind, name, ticker, {}]
        n[4].update({k: v for k, v in about.items() if v is not None})
        return n[0]

    def company(self, ticker: str) -> int | None:
        n = self.nodes.get("c:" + str(ticker))
        return n[0] if n else None

    def anyone(self, name: str, ticker: str | None = None) -> int | None:
        """The entry of this name, made if it is new. `ticker`: the company it was found with, for names that many people have."""
        x = who.look(str(name)) if name is not None and name == name else None
        if not x:
            return None
        kind, k = x
        if kind == "f":
            if t := self.listed.get(k):
                i = self.company(t)
            else:
                i = self.node("f:" + k, "firm", who.shown(name))
        else:
            k = self.people.same.get(k, k)
            if self.people.common(k):
                i = self.node(f"p:{k}@{ticker or '?'}", "person", f"{who.shown(name)} ({ticker})" if ticker else who.shown(name), common=True)
            else:
                i = self.node("p:" + k, "person", who.shown(name))
        self.spelled[i, str(name)] = self.spelled.get((i, str(name)), 0) + 1
        return i

    # ---- links
    def link(self, a, b, kind: str, money: int = 0, amount=None, times: int = 1, first=None, last=None, facts=(), label: str | None = None) -> None:
        if a is None or b is None or a == b:
            return
        amount = float(amount) if amount is not None and amount == amount else 0.0
        first, last = day(first), day(last) or day(first)
        first = first or last
        e = self.edges.get((a, b, kind, money))
        if e is None:
            self.edges[a, b, kind, money] = [first, last, amount, int(times), list(facts), label]
            return
        e[0] = min((x for x in (e[0], first) if x), default=None)
        if last and (not e[1] or last >= e[1]):
            e[1], e[5] = last, label or e[5]
        e[2] += amount
        e[3] += int(times)
        e[4] += facts


def day(x) -> str | None:
    if x is None or x != x:
        return None
    s = str(x)[:10]
    return s if re.match(r"(19|20)\d\d-\d\d-\d\d", s) and s != "NaT" else None


def fact(when, text: str, amount=None, source: str = "", link=None) -> list:
    return [day(when), re.sub(r"\s+", " ", str(text)).strip()[:400], float(amount) if amount is not None and amount == amount else None, source, link if isinstance(link, str) and link.startswith("http") else None]


def rows(con, sql: str, args=()) -> list[tuple]:
    return con.execute(sql, args).fetchall()


# --------------------------------------------------------------------------- the parts
def companies(m: Making, con) -> None:
    for t, name, nse, bse, isin, sector, industry, basic, live, cap in rows(con, """SELECT c.ticker, c.company_name, nse_symbol, bse_code, c.isin, c.sector, c.industry, c.basic_industry, currently_listed, l.market_cap FROM companies c
            LEFT JOIN latest l USING (ticker) WHERE coalesce(security_type, 'Equity') = 'Equity' AND coalesce(c.instrument_type, 'Equity') = 'Equity' OR c.instrument_type IN ('REIT', 'InvIT') ORDER BY currently_listed DESC NULLS LAST, c.ticker"""):
        name = name or t
        m.node("c:" + t, "company", re.sub(r"\bLtd\b\.?", "Limited", name), t, nse=nse, bse=bse, isin=isin, sector=sector, industry=basic or industry, listed=bool(live), market_cap=cap)
        x = who.look(name if who.FIRM.search(name.upper()) else name + " LIMITED")
        if x:
            m.listed.setdefault(x[1], t)
            m.names[t] = x[1]


# text that says which way the money went
IN_ = r"loans? (?:taken|received|availed|from)|borrow|deposits? (?:taken|accept|received)|receipt|received|income|recover|sale|sold|issue of|subscription received"
OUT = r"loans? (?:given|granted|to\b)|advance|paid|payment|purchase|expense|remuneration|salary|salaries|sitting|commission|fee|donation|contribution|repaid|repayment|reimburse|rent\b|charges|bonus|pension|csr"


def related_kind(kind: str, detail: str, given: bool) -> tuple[str, int] | None:
    """(what it is, which way the money went: 1 from the company to the other side). None: a limit or a balance, no movement."""
    k, d = (kind or "").lower(), (detail or "").lower()
    if re.search(r"limit|approval|receivable|payable|outstanding|balance|closing|opening", d):
        return None
    if k in ("loan", "inter-corporate deposit", "advance"):
        return "loan", 1 if given else 0
    if k == "investment":
        return "invest", 1 if given else 0
    if k.startswith("sale of"):
        return "trade", -1
    if k.startswith("purchase of"):
        return "trade", 1
    if k in ("remuneration",):
        return "pay", 1
    if k.startswith(("interest", "dividend")):
        return "pay", 1 if "paid" in k else -1
    if "guarantee" in d:
        return "guarantee", 0
    way = -1 if re.search(IN_, d) else 1 if re.search(OUT, d) else 0
    if re.search(r"repa(?:id|y)|refund|returned|received back|returned back", d) and re.search(r"loan|deposit|borrow|icd|advance", d):
        return "repay", 0
    if "advance" in d and re.search(r"goods|supply|supplies|customer|vendor|service|material", d):
        return "trade", -1 if re.search(r"received|customer", d) else 1
    if re.search(r"loan|deposit|borrow|\bicd\b|advance", d):
        return "loan", way
    if re.search(r"equity|\bshares?\b|debenture|\binvestments?\b|share capital|warrant", d) and not re.search(r"shares? of (?!stock)|expense|income|service|cost", d):
        return "invest", way
    if re.search(r"sale|sold|purchase|goods|service income|revenue", d):
        return "trade", way
    if re.search(r"rent|fee|salar|sitting|commission|remuneration|interest|dividend|pension|bonus|reimburse|professional", d):
        return "pay", way
    return "other", way


ROLE = [("Non-executive director", r"non.?independent|non.?executive(?!.*(?<!non )(?<!non-)independent)"), ("Independent director", r"independent"), ("Managing director", r"managing director|\bmd\b"), ("Whole-time director", r"whole.?time|executive director"), ("Chief financial officer", r"chief financial|\bcfo\b"), ("Company secretary", r"company secretary|\bcs\b"),
        ("Chief executive", r"chief executive|\bceo\b"), ("Director", r"director|chairman|chairperson"), ("Promoter", r"promoter"), ("Key manager", r"\bkmp\b|key manage")]


def role(text: str) -> str | None:
    return next((r for r, x in ROLE if re.search(x, text or "", re.I)), None)


def related(m: Making, con) -> None:
    """Related-party deals, which every listed company files each half year with its results."""
    con.execute("""CREATE TEMP TABLE rp AS SELECT ticker, source_file, context, max(value_text) FILTER (element = 'NameOfCounterParty') AS other, max(value_text) FILTER (element = 'NameOfListedEntityOrSubsidiaryEnteringIntoTheTransaction') AS entity,
        max(value_text) FILTER (element = 'RelationshipOfTheCounterpartyWithTheListedEntityOrItsSubsidiary') AS tie, max(value_text) FILTER (element = 'TypeOfRelatedPartyTransaction') AS kind, max(value_text) FILTER (element = 'DetailsOfOtherRelatedPartyTransaction') AS detail,
        max(value) FILTER (element = 'AmountOfRelatedPartyTransactionDuringTheReportingPeriod') AS amount, max(value_text) FILTER (element = 'NatureOfTheLoansOrInterCorporateDepositsOrAdvancesOrInvestments') AS given,
        max(value_text) FILTER (element = 'PurposeForWhichTheFundsWillBeUtilisedByTheUltimateRecipientOfFundsForEndusage') AS purpose, max(value) FILTER (element = 'InterestRateOfLoansOrInterCorporateDepositsOrAdvancesOrInvestments') AS rate,
        max(value_text) FILTER (element = 'PANOfCounterParty') AS number, max(period_end) AS until
        FROM financial_facts WHERE element IN ('NameOfCounterParty', 'NameOfListedEntityOrSubsidiaryEnteringIntoTheTransaction', 'RelationshipOfTheCounterpartyWithTheListedEntityOrItsSubsidiary', 'TypeOfRelatedPartyTransaction', 'DetailsOfOtherRelatedPartyTransaction', 'PANOfCounterParty',
            'AmountOfRelatedPartyTransactionDuringTheReportingPeriod', 'NatureOfTheLoansOrInterCorporateDepositsOrAdvancesOrInvestments', 'PurposeForWhichTheFundsWillBeUtilisedByTheUltimateRecipientOfFundsForEndusage', 'InterestRateOfLoansOrInterCorporateDepositsOrAdvancesOrInvestments')
        GROUP BY 1, 2, 3 HAVING other IS NOT NULL""")


def related_names(m: Making, con) -> None:
    for name, number in rows(con, "SELECT DISTINCT other, number FROM rp"):
        x = who.look(name)
        if x and x[0] == "p":
            m.people.add(x[1], number if number and re.fullmatch(r"[A-Z]{3}P[A-Z]\d{4}[A-Z]", number.strip().upper()) else None)


def related_links(m: Making, con) -> int:
    size = {t: (a or 0, r or 0) for t, a, r in rows(con, "SELECT ticker, max(total_assets), max(greatest(coalesce(revenue, 0), coalesce(total_income, 0))) FROM financial_statements GROUP BY 1")}
    cap = {t: c for t, c in rows(con, "SELECT ticker, market_cap FROM latest WHERE market_cap IS NOT NULL")}
    odd, interest, loans = 0, set(), []
    for t, entity, other, tie, kind, detail, given, purpose, rate, until, amount, link in rows(con, """SELECT rp.ticker, entity, other, tie, kind, detail, given, any_value(purpose), any_value(rate), until, amount, any_value(f.xbrl_url)
            FROM rp LEFT JOIN financial_filings f ON f.source_file = rp.source_file GROUP BY ALL"""):
        c = m.company(t)
        if c is None:
            continue
        x = who.look(entity or "")
        a = c if not x or x[1] == m.names.get(t) or x[0] == "p" else m.anyone(entity, t)
        b = m.anyone(other, t)
        if a is None or b is None or a == b:
            continue
        if a != c:
            m.link(c, a, "group", last=until, facts=[fact(until, f"{who.shown(entity)} files its related-party deals with {t}, as a part of the group", source="Related-party filing")], label="Subsidiary")
        person = who.look(other)[0] == "p"
        tie = "" if tie is None else str(tie)
        near = person and who.RELATIVE.search(tie)
        said = "Relative of a director or manager" if near else tie[:120]
        r = None if near else role(tie)
        if person and r:
            m.link(b, a, "director" if "irector" in r else "insider", last=until, facts=[fact(until, f"{r} of {who.shown(entity or t)}, by its related-party filing", source="Related-party filing")], label=r)
        elif not person and re.search(r"subsidiary|holding|parent|associate|joint venture|group|promoter|common", tie, re.I):
            up = re.search(r"holding|parent|promoter", tie, re.I) and not re.search(r"fellow|subsidiary of", tie, re.I)
            m.link(b if up else a, a if up else b, "group", last=until, facts=[fact(until, f"{who.shown(other)} is called '{said}' in the related-party filing of {who.shown(entity or t)}", source="Related-party filing")], label=said)
        k = related_kind(kind, detail, bool(given))
        if not k or not amount or amount <= 0:
            continue
        what, way = k
        assets, turnover = size.get(t, (0, 0))
        most = max(assets, turnover * 1.5, (cap.get(t) or 0)) or 1e11
        wrong = amount > most * (0.05 if what == "pay" and person else 1) and amount > (5 * CRORE if what == "pay" and person else CRORE)
        odd += wrong
        text = f"{kind if (kind or '').lower() != 'any other transaction' else detail or 'Other deal'}" + (f" ({detail})" if detail and (kind or "").lower() != "any other transaction" else "") + f": {who.shown(entity or t)} and {who.shown(other)}, {said or 'related party'}"
        if given and purpose:
            text += f". Purpose: {str(purpose)[:100]}" + (f", {rate * 100 if rate < 1 else rate:.4g}% interest" if rate else "")
        if wrong:
            text += ". The amount as filed cannot be right for a company of this size, so it is not counted"
        if what == "pay" and (kind or "").lower().startswith("interest"):
            interest.add((a, b) if way > 0 else (b, a))
        if what == "loan" and way:
            loans.append((a, b, way))
        m.link(a, b, what, way, None if wrong else amount, facts=[fact(until, text, amount, "Related-party filing", link)], last=until, label=(kind if (kind or "").lower() != "any other transaction" else detail or "Other")[:60])
    for a, b, way in dict.fromkeys(loans):  # some fill in the form the wrong way round: the one who pays the interest is the one who borrowed
        giver, taker = (a, b) if way > 0 else (b, a)
        if (giver, taker) in interest and (taker, giver) not in interest:
            e = m.edges.pop((a, b, "loan", way), None)
            if e:
                m.link(a, b, "loan", -way, e[2], e[3], e[0], e[1], e[4], e[5])
    return odd


PROMOTER = "category ILIKE '%promoter%' OR category = 'Both'"
BUSINESS = f"({PROMOTER} OR category ILIKE '%director%' OR category ILIKE '%key manag%')"
_insider_label = """CASE WHEN category ILIKE '%relative%' OR category ILIKE '%daughter%' THEN 'Relative of an insider' WHEN category = 'Both' THEN 'Promoter and director' WHEN category ILIKE '%promoter group%' THEN 'Promoter group' WHEN category ILIKE '%promoter%' THEN 'Promoter'
    WHEN category ILIKE '%director%' THEN 'Director' WHEN category ILIKE '%key manag%' THEN 'Key manager' WHEN category ILIKE '%design%' OR category ILIKE '%employ%' THEN 'Employee with inside access' ELSE 'Insider' END"""


def insider_table(con) -> None:
    """Every disclosed trade once, with a value that fits the price of the share that day: the typed ones are at times a thousand times too large."""
    con.execute("CREATE TEMP TABLE px AS SELECT ticker, date::DATE AS date, max(close) AS close FROM prices GROUP BY 1, 2")
    con.execute(f"""CREATE TEMP TABLE it AS WITH a AS (SELECT DISTINCT ON (ticker, person, side, quantity, traded_from, coalesce(mode, '')) *, coalesce(traded_from, disclosed_at)::DATE AS d, {_insider_label} AS label FROM insider_trades WHERE person IS NOT NULL AND ticker IS NOT NULL)
        SELECT a.* EXCLUDE (value), a.value AS typed, CASE WHEN quantity > 0 AND px.close > 0 AND px.date > a.d - 15 AND (a.value IS NULL OR a.value NOT BETWEEN 0.3 * quantity * px.close AND 3 * quantity * px.close) AND coalesce(mode, '') NOT ILIKE '%ESOP%'
            AND coalesce(mode, '') NOT ILIKE '%right%' AND coalesce(mode, '') NOT ILIKE '%prefer%' AND coalesce(mode, '') NOT ILIKE '%conver%' THEN quantity * px.close ELSE least(a.value, coalesce(3 * quantity * px.close, a.value)) END AS value
        FROM a ASOF LEFT JOIN px ON a.ticker = px.ticker AND a.d >= px.date""")
    con.execute(f"CREATE TEMP TABLE keep AS SELECT person FROM it GROUP BY 1 HAVING bool_or({BUSINESS}) OR sum(value) FILTER (side IN ('Buy', 'Sell')) >= {CRORE}")


def insiders(m: Making, con) -> None:
    for p, t, label, first, last, n, bought, sold, held, pct, facts in rows(con, """SELECT person, ticker, arg_max(label, d), min(d), max(d), count(*), sum(value) FILTER (side = 'Buy'), sum(value) FILTER (side = 'Sell'), arg_max(held_after, d), arg_max(pct_after, d),
            list([d::VARCHAR, side || ' ' || format('{:,}', quantity::BIGINT) || ' shares' || coalesce(', ' || mode, '') || coalesce(', then held ' || pct_after || '%', ''), value::VARCHAR, source, link] ORDER BY value DESC NULLS LAST)[:5]
            FROM it WHERE person IN (SELECT person FROM keep) AND side IN ('Buy', 'Sell') AND coalesce(mode, '') NOT ILIKE '%prefer%' AND coalesce(mode, '') NOT ILIKE '%conver%' AND coalesce(mode, '') NOT ILIKE '%right%' GROUP BY 1, 2"""):
        i, c = m.anyone(p, t), m.company(t)
        m.link(i, c, "insider", 0, (bought or 0) + (sold or 0), n, first, last, [fact(f[0], f[1], float(f[2]) if f[2] else None, "Insider disclosure: " + (f[3] or ""), f[4]) for f in facts], label)
    for p, t, first, last, n, v, how, facts in rows(con, """SELECT person, ticker, min(d), max(d), count(*), sum(value), any_value(mode), list([d::VARCHAR, mode || ': ' || format('{:,}', quantity::BIGINT) || ' ' || coalesce(security, 'shares'), value::VARCHAR, source, link] ORDER BY value DESC NULLS LAST)[:5]
            FROM it WHERE side = 'Buy' AND (mode ILIKE '%prefer%' OR mode ILIKE '%conver%' OR mode ILIKE '%right%') AND person IN (SELECT person FROM keep) GROUP BY 1, 2"""):
        m.link(m.anyone(p, t), m.company(t), "funds", 1, v, n, first, last, [fact(f[0], f[1], float(f[2]) if f[2] else None, "Insider disclosure: " + (f[3] or ""), f[4]) for f in facts], how)


def holdings(m: Making, con) -> None:
    for h, t, kind, first, last, n, pct, held, bought, facts in rows(con, """SELECT holder, ticker, any_value(holder_type), min(event_date), max(event_date), count(*), arg_max(pct_after, event_date), arg_max(held_after, event_date), max(pct_after),
            list([event_date::VARCHAR, ltrim(event, '|') || ': ' || format('{:,}', shares::BIGINT) || ' shares, from ' || coalesce(pct_before::VARCHAR, '?') || '% to ' || coalesce(pct_after::VARCHAR, '?') || '%'] ORDER BY event_date DESC)[:5]
            FROM holding_changes WHERE holder IS NOT NULL AND ticker IS NOT NULL AND shares IS NOT NULL AND pct_after <= 100 GROUP BY 1, 2 HAVING max(pct_after) >= 1 OR any_value(holder_type) = 'Promoter'"""):
        m.link(m.anyone(h, t), m.company(t), "holds", 0, None, n, first, last, [fact(f[0], f[1], source="Depositories, through BSE") for f in facts], f"{pct:g}% after the last change" + (", promoter" if kind == "Promoter" else ""))


def pledges(m: Making, con) -> None:
    ours = "ticker IS NOT NULL AND promoter IS NOT NULL AND event NOT ILIKE '%margin%' AND coalesce(reason, '') NOT ILIKE '%trading on the stock%' AND coalesce(lender, '') NOT ILIKE '%margin%' AND upper(coalesce(lender, '')) <> upper(promoter) AND coalesce(held_pct, 0) > 0"
    said = """list([event_date::VARCHAR, event || ': ' || format('{:,}', shares::BIGINT) || ' shares' || coalesce(' in favour of ' || lender, '') || coalesce(', then ' || pledged_after_pct || '% of the holding pledged', '') || coalesce('. ' || reason, '')] ORDER BY event_date DESC)[:5]"""
    for p, t, first, last, n, pct, facts in rows(con, f"SELECT promoter, ticker, min(event_date), max(event_date), count(*), arg_max(pledged_after_pct, event_date), {said} FROM pledge_changes WHERE {ours} AND shares IS NOT NULL GROUP BY 1, 2"):
        m.link(m.anyone(p, t), m.company(t), "pledge", 0, None, n, first, last, [fact(f[0], f[1], source="Pledge data of the depositories") for f in facts], f"{min(pct or 0, 100):g}% of the holding pledged after the last change")
    for p, le, t, first, last, n, v, facts in rows(con, f"""SELECT promoter, lender, p.ticker, min(event_date), max(event_date), count(*), sum(shares * px.close) FILTER (event ILIKE '%creation%'), {said} FROM pledge_changes p ASOF LEFT JOIN px ON p.ticker = px.ticker AND p.event_date::DATE >= px.date
            WHERE {ours.replace('ticker IS', 'p.ticker IS')} AND lender IS NOT NULL AND shares IS NOT NULL GROUP BY 1, 2, 3"""):
        m.link(m.anyone(le, t), m.anyone(p, t), "lends", 1, v, n, first, last, [fact(f[0], f"{t}: {f[1]}", source="Pledge data of the depositories") for f in facts], f"Holds {t} shares as security")


def deals(m: Making, con) -> None:
    con.execute("CREATE TEMP TABLE dl AS SELECT DISTINCT ticker, exchange, deal_date::DATE AS d, deal_type, trim(client_name) AS client, side, quantity, price, quantity * price AS value FROM deals WHERE client_name IS NOT NULL AND ticker IS NOT NULL")
    con.execute("CREATE TEMP TABLE one AS SELECT ticker, exchange, d, client, side, max(value) AS value, arg_max(quantity, value) AS quantity, arg_max(price, value) AS price, arg_max(deal_type, value) AS deal_type FROM dl GROUP BY 1, 2, 3, 4, 5")  # a bulk deal holds that day's block deals
    con.execute(f"CREATE TEMP TABLE clients AS SELECT client, count(DISTINCT ticker) AS many FROM one GROUP BY 1 HAVING sum(value) >= {CRORE}")
    for c, t, many, first, last, n, bought, sold, facts in rows(con, """SELECT client, ticker, any_value(many), min(d), max(d), count(*), sum(value) FILTER (side = 'BUY'), sum(value) FILTER (side = 'SELL'),
            list([d::VARCHAR, if(side = 'BUY', 'Bought ', 'Sold ') || format('{:,}', quantity::BIGINT) || ' shares at ₹' || format('{:,.2f}', price) || ', ' || deal_type || ' deal', value::VARCHAR, exchange] ORDER BY value DESC)[:5] FROM one JOIN clients USING (client) GROUP BY 1, 2"""):
        i = m.anyone(c, t)
        if i is None:
            continue
        if many > MAKER:
            next(v for v in [m.nodes[k] for k in (m.back(i),)])[4]["maker"] = True
        m.link(i, m.company(t), "deal", 0, (bought or 0) + (sold or 0), n, first, last, [fact(f[0], f[1], float(f[2]), f"Block and bulk deals, {f[3]}") for f in facts], f"Bought {crore(bought)}, sold {crore(sold)}")
    # one buyer and one seller with the same quantity and price on the same day: most likely with each other
    for s, b, t, first, last, n, v, facts in rows(con, """WITH p AS (SELECT ticker, exchange, d, quantity, round(price, 1) AS price, min(client) FILTER (side = 'SELL') AS seller, min(client) FILTER (side = 'BUY') AS buyer, max(value) AS value FROM dl GROUP BY 1, 2, 3, 4, 5
                HAVING count(DISTINCT client) FILTER (side = 'SELL') = 1 AND count(DISTINCT client) FILTER (side = 'BUY') = 1 AND seller <> buyer)
            SELECT seller, buyer, ticker, min(d), max(d), count(*), sum(value), list([d::VARCHAR, format('{:,}', quantity::BIGINT) || ' shares of ' || ticker || ' at ₹' || format('{:,.2f}', price), value::VARCHAR, exchange] ORDER BY value DESC)[:4]
            FROM p WHERE value > 1e6 AND seller NOT IN (SELECT client FROM clients WHERE many > ?) AND buyer NOT IN (SELECT client FROM clients WHERE many > ?) GROUP BY 1, 2, 3""", [MAKER, MAKER]):
        m.link(m.anyone(b, t), m.anyone(s, t), "swap", 1, v, n, first, last, [fact(f[0], f"{who.shown(b)} bought and {who.shown(s)} sold the same {f[1]} on that day", float(f[2]), f"Block and bulk deals, {f[3]}") for f in facts], f"{t} shares")


BOARD = re.compile(r"\b((?:Mr|Mrs|Ms|Miss|Shri|Smt|Dr|Prof|CA|CS)\b\.?\s*(?:\((?:Dr|Mrs|Ms)\.?\)\s*)?[A-Z][A-Za-z.' ]{3,48}?)\s*[,\-–]?\s*[\(\[]?\s*(?:holding\s+)?DIN\b\W*(?:No\W*)?(\d{7,8})?", re.I)


def votes(con):
    for t, d, text, link in rows(con, "SELECT ticker, meeting_date, agenda, coalesce(link, details_link) FROM voting_results WHERE ticker IS NOT NULL AND contains(upper(agenda), 'DIN') AND regexp_matches(agenda, 'appoint|re-?design|regulari[sz]|director|remuneration', 'i')"):
        for name, number in BOARD.findall(text):
            yield t, d, name.strip(), number.zfill(8) if number else None, text, link


def councils(m: Making, root: Path) -> None:
    """Boards, committees, meetings, disputes and stakes from the governance reports (see board.py)."""
    from . import board

    src = "Governance report, BSE"
    for t, name, _, post, since, until, reason, many, seen, link in board.read(root, "SELECT * FROM seats"):
        text = f"{post or 'Director'} of {t}" + (f" since {since}" if since else "") + (f", left {until}" + (f" ({reason})" if reason else "") if until else "") + (f"; sits on the boards of {many} listed companies" if (many or 0) > 1 else "")
        m.link(m.anyone(name, t), m.company(t), "director", first=since, last=until or seen, facts=[fact(until or seen, text, source=src, link=link)], label=("Former director" if until else role(post) or "Director"))
    for t, name, what, seen, link in board.read(root, "SELECT ticker, name, string_agg(DISTINCT committee || coalesce(' (' || lower(post) || ')', ''), ', '), max(seen), any_value(link) FROM committees WHERE until IS NULL GROUP BY 1, 2"):
        m.link(m.anyone(name, t), m.company(t), "director", last=seen, facts=[fact(seen, f"Sits on: {what}", source=src, link=link)])
    for t, name, status, since, seen, link in board.read(root, "SELECT * FROM disputes"):
        x = who.look(name)
        if x and x[0] == "f":
            m.link(m.company(t), m.anyone(name), "dispute", first=since, last=seen, facts=[fact(seen, f"Dispute of {t} with {name}: {status or 'no details'}", source=src, link=link)], label="Dispute")
    for t, name, when, _, total, seen, link in board.read(root, "SELECT * FROM bought"):
        share = float(total) if total and re.fullmatch(r"[\d.]+", total) else None
        m.link(m.company(t), m.anyone(name, t), "invest", 1, first=when, last=when or seen, facts=[fact(when or seen, f"{t} bought shares of {name}" + (f" and now holds {share * 100 if share <= 1 else share:.4g}%" if share else ""), source=src, link=link)], label="Stake in an unlisted company")
    for t, when, a, b, says, link in board.read(root, "SELECT ticker, day, starts, ends, says, link FROM decided"):
        c = m.company(t)
        if c is None or not link:
            continue
        key = "d:" + link.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        i = m.node(key, "meeting", f"Board meeting of {t}" + (f", {when}" if when else ""), t, when=when, link=link, starts=a, ends=b, says=says[:900])
        m.link(i, c, "meeting", last=when, facts=[fact(when, says, source="Outcome of the board meeting, BSE", link=link)], label="Board meeting")


def meetings(con, root: Path) -> list[tuple]:
    """Every board and committee meeting whose date is known: (ticker, day, body, start, end, present, total, for which quarter, link)."""
    from . import board

    con.execute("""CREATE TEMP TABLE sat AS SELECT ticker, day::DATE AS day, any_value(starts) AS starts, max(ends) AS ends, max(q) AS q FROM (
        SELECT ticker, source_file, max(value_text) FILTER (element = 'DateOfBoardMeetingWhenFinancialResultsWereApproved') AS day, max(value_text) FILTER (element = 'StartTimeOfBoardMeeting') AS starts, max(value_text) FILTER (element = 'EndTimeOfBoardMeeting') AS ends, max(period_end) AS q
        FROM financial_facts WHERE element IN ('DateOfBoardMeetingWhenFinancialResultsWereApproved', 'StartTimeOfBoardMeeting', 'EndTimeOfBoardMeeting') GROUP BY 1, 2) WHERE try_cast(day AS DATE) IS NOT NULL AND day::DATE - q BETWEEN 0 AND 400 GROUP BY 1, 2""")
    out = {(t, day(d), "Board"): [a, b, None, None, day(q), None] for t, d, a, b, q in rows(con, "SELECT * FROM sat")}
    for t, d, body, n, total, link in board.read(root, "SELECT ticker, day, body, max(present), max(total), any_value(link) FROM met GROUP BY 1, 2, 3"):
        x = out.setdefault((t, d, body), [None, None, None, None, None, link])
        x[2], x[3], x[5] = n, total, link
    for t, d, a, b, link in board.read(root, "SELECT ticker, day, max(starts), max(ends), any_value(link) FROM decided WHERE day IS NOT NULL GROUP BY 1, 2"):
        x = out.setdefault((t, d, "Board"), [None, None, None, None, None, link])
        x[0], x[1], x[5] = x[0] or a, x[1] or b, x[5] or link
    return [(*k, *v) for k, v in out.items()]


def boards(m: Making, con) -> None:
    for t, d, name, _, text, link in votes(con):
        m.link(m.anyone(name, t), m.company(t), "director", last=d, facts=[fact(d, f"Shareholders voted: {text}", source="Voting result, BSE", link=link)], label=role(text) or "Director")
    for t, name, first, last in rows(con, "SELECT ticker, value_text, min(period_end), max(period_end) FROM financial_facts WHERE element = 'AuditorsFirmName' AND value_text IS NOT NULL AND length(value_text) BETWEEN 5 AND 90 GROUP BY 1, 2"):
        x = who.look(name if re.search(r"&|LLP|associates|\bco\b", name, re.I) else name + " & Co")
        c = m.company(t)
        if x and c is not None:
            i = m.node("f:" + x[1], "firm", who.shown(name), auditor=True)
            m.link(i, c, "auditor", first=first, last=last, facts=[fact(last, f"Signed the results as {who.shown(name)}", source="Results filed with the exchange")], label="Auditor")


def ratings(m: Making, con) -> None:
    for a, t, last, first, n, now, facts in rows(con, """SELECT agency, ticker, max(rated_on), min(rated_on), count(*), arg_max(concat_ws(', ', rating, outlook), rated_on),
            list([rated_on::VARCHAR, concat_ws(', ', rating, outlook, action, instrument), (amount_cr * 1e7)::VARCHAR, link] ORDER BY rated_on DESC)[:5] FROM credit_ratings WHERE ticker IS NOT NULL AND agency IS NOT NULL GROUP BY 1, 2"""):
        m.link(m.anyone(a), m.company(t), "rates", 0, None, n, first, last, [fact(f[0], f[1], float(f[2]) if f[2] else None, "Credit rating", f[3]) for f in facts], now)


def projects(m: Making, con_ignored=None) -> None:
    from ..infra import server

    with server.reading() as pg:
        nse = {t[4]["nse"]: k[2:] for k, t in m.nodes.items() if t[1] == "company" and t[4].get("nse")}
        bse = {str(t[4]["bse"]): k[2:] for k, t in m.nodes.items() if t[1] == "company" and t[4].get("bse")}
        them = {}
        for cid, name, n, b in pg.execute("SELECT company_id, official_company_name, nse_symbol, bse_symbol FROM companies").fetchall():
            if firms.person(name) or who.look(name) and who.look(name)[0] == "p" and not n and not b:
                continue  # consultants hired as a person
            t = nse.get(n) or bse.get(str(b))
            them[cid] = m.company(t) if t else m.anyone(name)
        for a, b, kind in pg.execute("SELECT parent_id, child_id, kind FROM company_links UNION ALL SELECT parent_company_id, company_id, 'group' FROM companies WHERE parent_company_id IS NOT NULL").fetchall():
            m.link(them.get(a), them.get(b), "group", facts=[fact(None, "Joint venture" if "joint" in kind else "Same group", source="Infrastructure data of delta")], label="Joint venture" if "joint" in kind else "Group company")
        works = {}
        for pid, name, sector, state, status, cost, cur, owner, end in pg.execute("SELECT project_id, official_project_name, sector, state, project_status, coalesce(revised_project_cost, original_project_cost, total_investment), currency, project_owner, coalesce(revised_completion_date, expected_completion_date) FROM infrastructure_projects").fetchall():
            works[pid] = m.node(f"j:{pid}", "project", name[:200], sector=sector, state=state, status=status, cost=float(cost) if cost and cur in (None, "INR") else None, owner=owner, due=day(end))
        for pid, cid, r, value, cur, when, name, src, url, conf in pg.execute("SELECT r.project_id, r.company_id, company_role, sum(contract_value), any_value(contract_currency), max(contract_award_date), any_value(package_name), any_value(x.source_name), any_value(x.source_url), any_value(confidence_level) FROM project_company_relationships r JOIN project_sources x ON x.source_id = r.evidence_source_id GROUP BY 1, 2, 3").fetchall():
            inr = float(value) if value and cur == "INR" else None
            m.link(them.get(cid), works.get(pid), "builds", 0, inr, 1, when, when, [fact(when, f"{r}" + (f": {name}" if name else "") + (f", {cur} {float(value):,.0f}" if value and cur != "INR" else ""), inr, src, url)], r)
        for giver, cid, value, cur, when, name, src, url in pg.execute("""SELECT awarding_authority, winning_company_id, contract_value, contract_currency, award_date, contract_name, x.source_name, x.source_url FROM contracts k LEFT JOIN project_sources x ON x.source_id = k.source_document_id
                WHERE awarding_authority IS NOT NULL AND winning_company_id IS NOT NULL AND contract_status NOT IN ('Lowest bidder', 'Terminated')""").fetchall():
            inr = float(value) if value and cur == "INR" else None
            if them.get(cid) is not None and who.look(giver) and who.look(giver)[0] == "f":
                m.link(m.anyone(giver), them[cid], "order", 1, inr, 1, when, when, [fact(when, name or "Order", inr, src, url)], "Order or contract")


def papers(m: Making, con, root: Path, most: int = 12000) -> list[tuple]:
    """Filings that say something about money or people: a node each, and their text for the reader."""
    import pandas as pd

    got = rows(con, "SELECT ticker, announced_at, category, coalesce(subject, '') || ' ' || coalesce(details, ''), attachment_url, announcement_id FROM announcements WHERE announced_at IS NOT NULL ORDER BY announced_at DESC LIMIT 400000")
    if not got:  # the database is not complete yet: take the files
        ids = dict(rows(con, "SELECT id, ticker FROM company_ids WHERE id_type IN ('nse_symbol', 'bse_code')"))
        for f in (Path(root) / "filings" / "nse_announcements").glob("*.parquet"):
            d = pd.read_parquet(f)
            if {"symbol", "an_dt", "desc", "attchmntText"} <= set(d):
                got += [(ids.get(s, s), w, k, x, u, str(q)) for s, w, k, x, u, q in zip(d["symbol"], pd.to_datetime(d["an_dt"], format="mixed", dayfirst=True, errors="coerce"), d["desc"], d["attchmntText"].fillna(""), d["attchmntFile"], d["seq_id"])]
        for f in (Path(root) / "filings" / "bse_announcements").glob("*.parquet"):
            d = pd.read_parquet(f)
            if {"bse_code", "NEWS_DT", "NEWSSUB", "HEADLINE"} <= set(d):
                got += [(ids.get(str(s), s), w, f"{k or ''} {k2 or ''}", f"{a or ''} {x or ''}", u, str(q)) for s, w, k, k2, a, x, u, q in zip(d["bse_code"], pd.to_datetime(d["NEWS_DT"], format="mixed", errors="coerce"), d["CATEGORYNAME"], d["SUBCATNAME"], d["NEWSSUB"], d["HEADLINE"], d["attachment_url"], d["NEWSID"])]
    good, seen = [], set()
    for t, w, k, x, u, q in sorted((g for g in got if day(g[1])), key=lambda g: str(g[1]), reverse=True):
        text = re.sub(r"\s+", " ", x or "").strip()
        c = m.company(t)
        if c is None or not MATERIAL.search(f"{k} {text[:300]}") or DULL.search(str(k)) or (t, text[:120]) in seen or len(text) < 60:
            continue
        seen.add((t, text[:120]))
        i = m.node(f"d:{q}", "filing", text[:160], t, when=str(w)[:19], link=u if isinstance(u, str) and u.startswith("http") else None, category=str(k)[:80])
        m.link(i, c, "filed", last=w, facts=[fact(w, text, source="Filing with the exchange", link=u)], label=str(k).strip()[:60])
        good.append((f"d:{q}", str(w)[:19], t, text[:1500]))
        if len(good) >= most:
            break
    return good


def crore(v) -> str:
    v = (v or 0) / CRORE
    return f"₹{v:,.0f} crore" if v >= 10 else f"₹{v:,.2f} crore"


# --------------------------------------------------------------------------- all of it
def make(root: Path, told=lambda text: None) -> dict:
    begun, m, con = time.time(), Making(), market(root)
    back: list[str] = []

    def key_of(i: int) -> str:
        if len(back) < len(m.nodes):
            back.extend(list(m.nodes)[len(back):])
        return back[i]

    m.back = key_of
    try:
        told("Listed companies")
        companies(m, con)
        told("Related-party deals")
        related(m, con)
        told("Insider trades")
        insider_table(con)
        told("Names")
        related_names(m, con)
        for sql in ("SELECT DISTINCT person FROM it WHERE person IN (SELECT person FROM keep)", "SELECT DISTINCT holder FROM holding_changes", "SELECT DISTINCT promoter FROM pledge_changes", "SELECT DISTINCT client_name FROM deals"):
            for (n,) in rows(con, sql):
                x = who.look(n) if n else None
                if x and x[0] == "p":
                    m.people.add(x[1])
        from . import board

        for name, number in [(v[2], board.mark(v[3])) for v in votes(con)] + board.read(root, "SELECT DISTINCT name, mark FROM seats"):
            x = who.look(name)
            if x and x[0] == "p":
                m.people.add(x[1], number)
        m.people.settle()
        for text, part in (("Related-party money", related_links), ("Insiders and promoters", insiders), ("Large holders", holdings), ("Pledged shares", pledges), ("Block and bulk deals", deals), ("Boards and auditors", boards), ("Ratings", ratings)):
            told(text)
            t0 = time.time()
            part(m, con)
            log.info("%s: %.0f s, %d nodes, %d links", text, time.time() - t0, len(m.nodes), len(m.edges))
        told("Infrastructure projects")
        try:
            projects(m)
        except Exception as e:  # noqa: BLE001 - without PostgreSQL the rest is there
            log.warning("no infrastructure projects: %s", e)
        told("Filings")
        texts = papers(m, con, root)
        told("Boards and their meetings")
        councils(m, root)
        sat = meetings(con, root)
        told("Looking for money that goes round")
        from . import leads

        found = leads.find(m, con)
        told("Saving")
        write(root, m, texts, found, sat)
    finally:
        con.close()
    log.info("graph: %d nodes, %d links, %d leads in %.0f s", len(m.nodes), len(m.edges), len(found), time.time() - begun)
    return {"nodes": len(m.nodes), "links": len(m.edges), "leads": len(found)}


def write(root: Path, m: Making, texts: list, found: list[dict], sat: list = ()) -> None:
    import pandas as pd

    folder(root).mkdir(parents=True, exist_ok=True)
    new = folder(root) / "graph.new.duckdb"
    new.unlink(missing_ok=True)
    nodes = pd.DataFrame([(v[0], k, v[1], v[2], v[3], json.dumps(v[4], default=str)) for k, v in m.nodes.items()], columns=["id", "key", "kind", "name", "ticker", "about"])
    edges = pd.DataFrame([(a, b, k, w, e[0], e[1], e[2] or None, e[3], e[5], json.dumps(sorted(e[4], key=lambda f: (f[2] or 0, f[0] or ""), reverse=True)[:5], default=str)) for (a, b, k, w), e in m.edges.items()], columns=["a", "b", "kind", "money", "first", "last", "amount", "times", "label", "facts"])
    spelled = pd.DataFrame([(i, n, c) for (i, n), c in m.spelled.items()], columns=["id", "spelling", "times"])
    texts_ = pd.DataFrame(texts, columns=["key", "at", "ticker", "text"])
    leads = pd.DataFrame([(n, x["kind"], x["title"], x["score"], x.get("amount"), x.get("first"), x.get("last"), json.dumps(x["nodes"]), json.dumps(x["steps"], default=str), x["why"], x["but"]) for n, x in enumerate(found)], columns=["id", "kind", "title", "score", "amount", "first", "last", "nodes", "steps", "why", "but"])
    with duckdb.connect(str(new)) as con:
        for name, d in (("nodes", nodes), ("edges", edges), ("spelled", spelled), ("texts", texts_), ("leads", leads), ("meetings", pd.DataFrame(sat, columns=["ticker", "day", "body", "starts", "ends", "present", "total", "quarter", "link"]))):
            con.register("d", d)
            con.execute(f"CREATE TABLE {name} AS SELECT * FROM d")
            con.unregister("d")
        con.execute("CREATE TABLE meta AS SELECT ? AS made, ? AS market", [datetime.now().isoformat(timespec="seconds"), str((Path(root) / "market.duckdb").stat().st_mtime_ns)])
    system.replace(new, path(root))
