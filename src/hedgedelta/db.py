"""Local DuckDB database (<out>/market.duckdb) built from the parquet files.

`companies` is the main table; every other table has a `ticker` that points to it. It has one row for
each thing that trades: shares, and also ETFs, REITs, InvITs, gold bonds, government and company bonds.
`instrument_type` says which (see instruments.py); `issuer_ticker` links a company's bonds, rights and
warrants to the company.
`sync` is incremental: it loads only files that are new or changed since last time.

How duplicates are prevented
  * small tables: a declared PRIMARY KEY, plus a FOREIGN KEY to companies
  * the large tables (daily_prices, deals, financial_facts, announcements): by the loader, in the
    same transaction as the load. A key index on 100M rows would not fit in memory on a
    laptop. `check` verifies keys and links for every table.
"""
from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path

import duckdb

from . import bse_market, fast, instruments, more, nse_ir, system
from .actions import parse_subject
from .storage import Store
from .system import Later

pd = Later("pandas")

log = logging.getLogger("hedgedelta.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
  ticker VARCHAR PRIMARY KEY, company_name VARCHAR NOT NULL, sector VARCHAR, exchange_name VARCHAR,
  macro_sector VARCHAR, industry VARCHAR, basic_industry VARCHAR, isin VARCHAR, nse_symbol VARCHAR, bse_code VARCHAR,
  listing_date DATE, face_value DOUBLE, security_type VARCHAR, currently_listed BOOLEAN,
  instrument_type VARCHAR, series VARCHAR, issuer_ticker VARCHAR, coupon_pct DOUBLE, issued VARCHAR, maturity VARCHAR);
CREATE TABLE IF NOT EXISTS company_ids (
  id_type VARCHAR, id VARCHAR, ticker VARCHAR REFERENCES companies(ticker), PRIMARY KEY (id_type, id));
CREATE TABLE IF NOT EXISTS daily_prices (
  ticker VARCHAR NOT NULL, exchange VARCHAR NOT NULL, date DATE NOT NULL, series VARCHAR, open DOUBLE, high DOUBLE, low DOUBLE,
  close DOUBLE, last DOUBLE, prev_close DOUBLE, volume BIGINT, turnover DOUBLE, trades BIGINT, deliv_qty BIGINT, deliv_pct DOUBLE);
CREATE TABLE IF NOT EXISTS corporate_actions (
  ticker VARCHAR REFERENCES companies(ticker), exchange VARCHAR, ex_date DATE, subject VARCHAR, record_date DATE,
  split_factor DOUBLE, bonus_factor DOUBLE, dividend DOUBLE, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN, PRIMARY KEY (ticker, exchange, ex_date, subject));
CREATE TABLE IF NOT EXISTS price_adjustments (
  ticker VARCHAR, exchange VARCHAR, ex_date DATE, split_bonus_factor DOUBLE, total_factor DOUBLE, PRIMARY KEY (ticker, exchange, ex_date));
CREATE TABLE IF NOT EXISTS deals (
  ticker VARCHAR NOT NULL, exchange VARCHAR, deal_date DATE, deal_type VARCHAR, client_name VARCHAR, side VARCHAR,
  quantity BIGINT, price DOUBLE, times_reported INTEGER, remarks VARCHAR, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN);
CREATE TABLE IF NOT EXISTS short_selling (
  ticker VARCHAR REFERENCES companies(ticker), exchange VARCHAR, date DATE, quantity BIGINT, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN, PRIMARY KEY (ticker, exchange, date));
CREATE TABLE IF NOT EXISTS financial_filings (
  ticker VARCHAR REFERENCES companies(ticker), filing_id VARCHAR, period_end DATE, nature VARCHAR, audited VARCHAR, filed_at TIMESTAMP,
  source_file VARCHAR, xbrl_url VARCHAR, form VARCHAR, link VARCHAR, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN, PRIMARY KEY (ticker, filing_id));
CREATE TABLE IF NOT EXISTS financial_facts (
  ticker VARCHAR NOT NULL, source_file VARCHAR NOT NULL, nature VARCHAR, element VARCHAR NOT NULL, context VARCHAR NOT NULL,
  period_start DATE, period_end DATE, dimensions VARCHAR, value DOUBLE, value_text VARCHAR, unit VARCHAR);
CREATE TABLE IF NOT EXISTS financial_statements (
  ticker VARCHAR REFERENCES companies(ticker), nature VARCHAR, period_end DATE, months INTEGER, source_file VARCHAR, filed_at TIMESTAMP,
  {statement_cols}, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN, PRIMARY KEY (ticker, nature, period_end, months));
CREATE TABLE IF NOT EXISTS results_summary (
  ticker VARCHAR REFERENCES companies(ticker), period VARCHAR, unit VARCHAR, metric VARCHAR, value DOUBLE, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN,
  PRIMARY KEY (ticker, period, unit, metric));
CREATE TABLE IF NOT EXISTS shareholding (
  ticker VARCHAR REFERENCES companies(ticker), period_date DATE, promoter_pct DOUBLE, public_pct DOUBLE, employee_trust_pct DOUBLE,
  submitted_on DATE, link VARCHAR, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN, PRIMARY KEY (ticker, period_date));
CREATE TABLE IF NOT EXISTS announcements (
  ticker VARCHAR NOT NULL, exchange VARCHAR NOT NULL, announcement_id VARCHAR NOT NULL, announced_at TIMESTAMP, category VARCHAR,
  subject VARCHAR, details VARCHAR, attachment_url VARCHAR, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN);
CREATE TABLE IF NOT EXISTS board_meetings (
  ticker VARCHAR REFERENCES companies(ticker), meeting_date DATE, announced_at TIMESTAMP, purpose VARCHAR, details VARCHAR, link VARCHAR, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN,
  PRIMARY KEY (ticker, meeting_date, announced_at, purpose));
CREATE TABLE IF NOT EXISTS corporate_filings (
  ticker VARCHAR, category VARCHAR NOT NULL, filing_id VARCHAR NOT NULL, company VARCHAR, filed_at TIMESTAMP, period_end DATE,
  title VARCHAR, details VARCHAR, link VARCHAR, xbrl_url VARCHAR, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN);
CREATE TABLE IF NOT EXISTS annual_reports (
  ticker VARCHAR REFERENCES companies(ticker), url VARCHAR, from_year INTEGER, to_year INTEGER, published_at TIMESTAMP, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN,
  PRIMARY KEY (ticker, url));
CREATE TABLE IF NOT EXISTS news (
  ticker VARCHAR REFERENCES companies(ticker), published_at TIMESTAMP, title VARCHAR, source VARCHAR, link VARCHAR, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN,
  PRIMARY KEY (ticker, published_at, title));
CREATE TABLE IF NOT EXISTS index_prices (
  index_name VARCHAR NOT NULL, date DATE NOT NULL, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume BIGINT, turnover DOUBLE, pe DOUBLE, pb DOUBLE, div_yield DOUBLE, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN);
CREATE TABLE IF NOT EXISTS futures (
  ticker VARCHAR, symbol VARCHAR NOT NULL, expiry DATE NOT NULL, date DATE NOT NULL, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, settle DOUBLE,
  volume BIGINT, oi BIGINT, oi_change BIGINT, turnover DOUBLE, lot INTEGER);
CREATE TABLE IF NOT EXISTS ipos (
  ticker VARCHAR, symbol VARCHAR, company VARCHAR, security_type VARCHAR, opened DATE, closed DATE, listed DATE, issue_price VARCHAR, price_range VARCHAR, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN);
CREATE TABLE IF NOT EXISTS ipo_filings (
  filed DATE, company VARCHAR, key VARCHAR, ticker VARCHAR, title VARCHAR, document VARCHAR, page VARCHAR NOT NULL, pdf VARCHAR, cin VARCHAR, promoters VARCHAR, website VARCHAR,
  chairman VARCHAR, managing_director VARCHAR, ceo VARCHAR, cfo VARCHAR, registered_office VARCHAR, fresh_issue_cr DOUBLE, offer_for_sale_shares BIGINT, issue_kind VARCHAR,
  details VARCHAR, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN);
CREATE TABLE IF NOT EXISTS nse_ir_announcements (
  announcement_id VARCHAR PRIMARY KEY, ticker VARCHAR, category VARCHAR, title VARCHAR NOT NULL, announcement_date DATE, file_uploaded_at TIMESTAMP, attachment_url VARCHAR,
  other_urls VARCHAR, file_size VARCHAR, file_size_kb DOUBLE, source_url VARCHAR, on_page BOOLEAN, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN);
CREATE TABLE IF NOT EXISTS bond_trades (
  isin VARCHAR NOT NULL, date DATE NOT NULL, ticker VARCHAR, issuer VARCHAR, last_price DOUBLE, avg_price DOUBLE, last_yield DOUBLE, avg_yield DOUBLE, turnover DOUBLE, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN);
CREATE TABLE IF NOT EXISTS securities_lending (
  ticker VARCHAR, symbol VARCHAR NOT NULL, series VARCHAR, date DATE NOT NULL, reverse_leg DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, quantity BIGINT, value DOUBLE, trades BIGINT, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN);
CREATE TABLE IF NOT EXISTS gold_receipts (
  symbol VARCHAR NOT NULL, date DATE NOT NULL, isin VARCHAR, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, prev_close DOUBLE, volume BIGINT, turnover DOUBLE, trades BIGINT, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN);
CREATE TABLE IF NOT EXISTS fetch_times (
  table_name VARCHAR, part VARCHAR, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN, PRIMARY KEY (table_name, part));
CREATE TABLE IF NOT EXISTS loaded_files (path VARCHAR PRIMARY KEY, mtime DOUBLE);
CREATE OR REPLACE VIEW daily_prices_adjusted AS
  SELECT p.*, p.close * coalesce(a.split_bonus_factor, 1) AS adj_close, p.close * coalesce(a.total_factor, 1) AS total_return_close,
         coalesce(a.split_bonus_factor, 1) AS adj_factor, p.volume / coalesce(a.split_bonus_factor, 1) AS adj_volume
  FROM daily_prices p ASOF LEFT JOIN price_adjustments a
    ON p.ticker = a.ticker AND p.exchange = a.exchange AND p.date < a.ex_date;
"""

# financial_statements column -> XBRL elements (first one present wins). Amounts in rupees.
FLOW = {
    "revenue": ["RevenueFromOperations", "NetPremiumIncome", "PremiumEarned"], "interest_earned": ["InterestEarned"], "other_income": ["OtherIncome"], "total_income": ["Income"],
    "expenses": ["Expenses"], "interest_expended": ["InterestExpended"], "finance_costs": ["FinanceCosts"],
    "depreciation": ["DepreciationDepletionAndAmortisationExpense"],
    "profit_before_tax": ["ProfitBeforeTax", "ProfitLossFromOrdinaryActivitiesBeforeTax", "ProfitLossBeforeTax", "ProfitOrLossBeforeTax"], "tax": ["TaxExpense"],
    "net_profit": ["ProfitLossForPeriod", "ProfitLossForThePeriod", "ProfitLossAfterTaxAndExtraordinaryItems", "ProfitLossAfterTax"],
    "eps_basic": ["BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations", "BasicEarningsLossPerShareFromContinuingOperations",
                  "BasicEarningsPerShareAfterExtraordinaryItems"],
    "eps_diluted": ["DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations", "DilutedEarningsLossPerShareFromContinuingOperations",
                    "DilutedEarningsPerShareAfterExtraordinaryItems"],
    "paid_up_equity": ["PaidUpValueOfEquityShareCapital", "PaidUpEquityShareCapital", "PaidUpEquityCapital"],
    "operating_cash_flow": ["CashFlowsFromUsedInOperatingActivities"], "investing_cash_flow": ["CashFlowsFromUsedInInvestingActivities"],
    "financing_cash_flow": ["CashFlowsFromUsedInFinancingActivities"],
}
STOCK = {
    "total_assets": ["Assets"], "current_assets": ["CurrentAssets"], "total_equity": ["Equity"], "total_liabilities": ["Liabilities"],
    "current_liabilities": ["CurrentLiabilities"], "borrowings_current": ["BorrowingsCurrent"], "borrowings_noncurrent": ["BorrowingsNoncurrent"],
    "cash": ["CashAndCashEquivalents"], "inventories": ["Inventories"], "trade_receivables": ["TradeReceivablesCurrent"],
    "trade_payables": ["TradePayablesCurrent"], "deposits": ["Deposits"], "advances": ["Advances"],
}

KEYS = {
    "companies": "ticker", "company_ids": "id_type, id", "daily_prices": "ticker, exchange, date",
    "corporate_actions": "ticker, exchange, ex_date, subject", "price_adjustments": "ticker, exchange, ex_date",
    "deals": "ticker, exchange, deal_date, deal_type, client_name, side, quantity, price", "short_selling": "ticker, exchange, date",
    "financial_filings": "ticker, filing_id", "financial_facts": "ticker, source_file, element, context, value, value_text",
    "financial_statements": "ticker, nature, period_end, months", "results_summary": "ticker, period, unit, metric",
    "shareholding": "ticker, period_date", "announcements": "exchange, announcement_id",
    "board_meetings": "ticker, meeting_date, announced_at, purpose", "annual_reports": "ticker, url", "corporate_filings": "category, filing_id", "nse_ir_announcements": "announcement_id", "news": "ticker, published_at, title",
    "returns": "date, ticker", "latest": "ticker",
    "index_prices": "index_name, date", "futures": "symbol, expiry, date", "ipos": "company, opened, security_type", "ipo_filings": "page", "bond_trades": "isin, date",
    "securities_lending": "symbol, series, reverse_leg, date", "gold_receipts": "symbol, date", "fetch_times": "table_name, part",
}

LAYOUT = "layout 6"  # raise it when a change here needs the database to be built again; it is a row in loaded_files

# How the rows of the large tables are sorted when the database is built: smaller, and one company reads faster.
KEYS.update({**bse_market.KEYS, **more.KEYS, "offer_document_text": "doc_id, page"})
# The list is the one in corporate_filings; the text is read when someone asks for it (hedgedelta.offers).
OFFERS = """
CREATE TABLE IF NOT EXISTS offer_document_text (doc_id VARCHAR NOT NULL, page INTEGER NOT NULL, text VARCHAR, ticker VARCHAR, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN);
CREATE OR REPLACE VIEW offer_documents AS SELECT f.filing_id AS doc_id, f.ticker, f.company, f.title AS type, f.filed_at, f.details, f.link, f.xbrl_url, coalesce(t.pages, 0) AS pages_saved, f.fetched_at, f.fetched_approx
  FROM corporate_filings f LEFT JOIN (SELECT doc_id, count(*) AS pages FROM offer_document_text GROUP BY 1) t ON t.doc_id = f.filing_id WHERE f.category = 'Offer document';
"""
ORDER = {**bse_market.ORDER, **more.ORDER, "financial_facts": "ticker, element, nature, period_end", "announcements": "ticker, announced_at", "corporate_filings": "ticker, category, filed_at", "loaded_files": "path", "trading_calendar": "date"}

# In the largest tables every row of a file arrived at the same moment, so it is stored once, in fetch_times:
# table -> what its `part` is. Everywhere else the time is in the row.
PARTS = {"daily_prices": "exchange || ' ' || date", "financial_facts": "source_file", "futures": "date::VARCHAR"}
FETCHED = "fetched_at, fetched_approx"
# Several rows that become one: the moment the first of them arrived.
FIRST = "min(fetched_at) AS fetched_at, arg_min(fetched_approx, fetched_at) AS fetched_approx"


def ist(x: str) -> str:
    """A fetch time (UTC) as text in Indian time, with 7 decimals like DATETIME2(7) in SQL Server."""
    return f"left(strftime({x} + INTERVAL 330 MINUTE, '%Y-%m-%d %H:%M:%S.%n'), 27)"


# The last two columns of every list: they go into saved files, and on the screen into one line below the list (app.lookup).
TIME_NAMES = ("Fetched at (IST)", "Fetch time approximate")
TIMES = f'{ist("fetched_at")} AS "{TIME_NAMES[0]}", fetched_approx AS "{TIME_NAMES[1]}"'


def with_times(table: str) -> str:
    """A table with the fetch time of each row, also where that is kept in fetch_times."""
    base = {"daily_prices_adjusted": "daily_prices", "prices": "daily_prices"}.get(table, table)
    if base not in PARTS:
        return table
    return f"(SELECT d_.*, f_.fetched_at, f_.fetched_approx FROM {table} d_ LEFT JOIN fetch_times f_ ON f_.table_name = '{base}' AND f_.part = {PARTS[base]})"


WINDOW = r"^[16]\d{5}$"
# Equity shares (INE...01, IN9...) and funds/ETFs (INF...). On NSE only these are known by their symbol alone: bonds of a
# company trade under its own symbol with another series, so everything else goes by ISIN (see load_securities).
# BSE files of 2015-16 carry no ISIN; there the 5xxxxx codes are equities.
IS_STOCK = "((_isin LIKE 'INE%' AND substr(_isin, 8, 2) = '01') OR _isin LIKE 'IN9%' OR _isin LIKE 'INF%' OR (_isin IS NULL AND _bse LIKE '5_____'))"


def _date(x: str) -> str:
    fmts = "['%Y-%m-%d', '%d-%b-%Y', '%Y-%m-%dT%H:%M:%S', '%d %b %Y', '%Y%m%d']"
    return f"coalesce(try_cast({x} AS DATE), CAST(try_strptime(CAST({x} AS VARCHAR), {fmts}) AS DATE))"


def _ts(x: str) -> str:
    return f"coalesce(try_cast({x} AS TIMESTAMP), try_strptime(CAST({x} AS VARCHAR), ['%d-%b-%Y %H:%M:%S', '%d-%b-%Y %H:%M', '%d-%b-%Y']))"


def _num(x: str, t: str = "DOUBLE") -> str:
    return f"CAST(try_cast(nullif(replace(CAST({x} AS VARCHAR), ',', ''), 'nan') AS DOUBLE) AS {t})"


def _txt(x: str) -> str:
    return f"nullif(trim(CAST({x} AS VARCHAR)), '')"


def _link(x: str) -> str:
    """A link to a file; the exchanges write one ending in null or - when there is none."""
    return f"(CASE WHEN CAST({x} AS VARCHAR) LIKE 'http%' AND NOT regexp_matches(CAST({x} AS VARCHAR), '/(null|-)?$') THEN CAST({x} AS VARCHAR) END)"


class Database:
    def __init__(self, store: Store, path: Path | None = None):
        self.store = store
        self.path = path or store.root / "market.duckdb"
        self.con = duckdb.connect(str(self.path))
        tmp = store.cache / "duckdb_tmp"
        self.con.execute(f"SET memory_limit='3GB'; SET preserve_insertion_order=false; SET temp_directory='{tmp}'")
        cols = ", ".join(f"{c} DOUBLE" for c in (*FLOW, *STOCK))
        self.con.execute(SCHEMA.replace("{statement_cols}", cols) + fast.SCHEMA + more.SCHEMA + OFFERS + bse_market.SCHEMA)
        self.reading = store.root.name == "live"  # headlines are for reading on the screen only: never in the research database
        if not self.reading:
            self.con.execute("DROP TABLE IF EXISTS news")
        self.option_view()
        self.added: dict[str, int] = {}
        self.on_nse: dict[str, tuple] = {}  # ISIN of a share or fund -> (last day, NSE symbol), from the files being loaded

    # ---------------------------------------------------------------- files
    def option_view(self) -> None:
        """Options stay in their sorted files, one per month: the database would only hold the same rows again."""
        cols = ("symbol VARCHAR", "kind VARCHAR", "expiry DATE", "strike FLOAT", "date DATE", "open FLOAT", "high FLOAT", "low FLOAT", "close FLOAT", "settle FLOAT",
                "volume BIGINT", "oi BIGINT", "oi_change BIGINT", "turnover DOUBLE", "lot BIGINT", "fetched_at TIMESTAMP_NS", "fetched_approx BOOLEAN")
        root = self.store.root / "fno" / "options"
        have = any(root.glob("*/*.parquet"))
        src = (f"(SELECT {', '.join(x.split()[0] for x in cols)} FROM read_parquet('{root}/*/*.parquet'))" if have
               else "(SELECT " + ", ".join(f"NULL::{x.split()[1]} AS {x.split()[0]}" for x in cols) + " WHERE false)")
        self.con.execute(f"""CREATE OR REPLACE VIEW options AS SELECT n.ticker, o.* FROM {src} o
            LEFT JOIN (SELECT id, ticker FROM company_ids WHERE id_type = 'nse_symbol') n ON n.id = o.symbol""")

    def load_market(self, table: str, select: str, by: str) -> None:
        """Tables with one file per month (or year): a changed file replaces its rows."""
        self.con.execute(f"CREATE OR REPLACE TEMP TABLE stage AS {select}")
        self._delete(table, f"EXISTS (SELECT 1 FROM (SELECT DISTINCT {by} AS k FROM stage) s WHERE s.k = {by})")
        self._insert(table, f"SELECT DISTINCT ON ({KEYS[table]}) * FROM stage", "")

    def load_markets(self) -> None:
        who = "LEFT JOIN company_ids n ON n.id_type = 'nse_symbol' AND n.id = src.symbol"
        # Until 9 Nov 2015 the indices had other names; some differ from today's name by more than the first word.
        names = {"S&P CNX Nifty": "Nifty 50", "CNX Nifty": "Nifty 50", "CNX Nifty Junior": "Nifty Next 50", "S&P CNX 500": "Nifty 500", "CNX Midcap": "Nifty Midcap 100", "CNX Smallcap": "Nifty Smallcap 100",
                 "CNX Finance": "Nifty Financial Services", "CNX Consumption": "Nifty India Consumption", "CNX Service Sector": "Nifty Services Sector", "CNX Dividend Opportunities": "Nifty Dividend Opportunities 50",
                 "CNX High Beta": "Nifty High Beta 50", "CNX Low Volatility": "Nifty Low Volatility 50", "CNX Alpha Index": "Nifty Alpha 50", "CNX 100 Equal Weight": "Nifty100 Equal Weight", "CPSE": "Nifty CPSE",
                 "S&P CNX 500 Shariah": "Nifty500 Shariah", "CNX 500 Shariah": "Nifty500 Shariah", "S&P CNX Nifty Shariah": "Nifty50 Shariah", "CNX Nifty Shariah": "Nifty50 Shariah", "CNX Shariah25": "Nifty Shariah 25",
                 "S&P CNX Nifty Dividend": "Nifty50 Dividend Points", "CNX Nifty Dividend": "Nifty50 Dividend Points", "NSE Quality 30": "Nifty Quality 30", "LIX 15": "Nifty100 Liquid 15", "LIX15 Midcap": "Nifty Midcap Liquid 15",
                 "NI15": "Nifty Growth Sectors 15", "NV 20": "Nifty50 Value 20", "CNX DEFTY": "Nifty50 USD", "NIFTY Midcap 50": "Nifty Midcap 50"}
        case = "CASE index_name " + " ".join(f"WHEN '{a}' THEN '{b}'" for a, b in names.items()) + r" ELSE index_name END"
        case = rf"regexp_replace(regexp_replace({case}, '^(CNX|NIFTY) ?', 'Nifty ', 'i'), ' ([12])X ', ' \1x ')"  # one spelling: it changed over the years
        self._load("indices", lambda _: self.load_market("index_prices", f"SELECT {case} AS index_name, * EXCLUDE (index_name) FROM src", "date_trunc('month', date)"), batch=24)
        self._load("fno/futures", lambda _: self.load_market("futures", f"SELECT n.ticker, src.* EXCLUDE (kind, strike, fetched_at, fetched_approx) FROM src {who}", "date_trunc('month', date)") or self.note_times("futures", "date::DATE::VARCHAR"), batch=24)
        self._load("lending", lambda _: self.load_market("securities_lending", f"SELECT n.ticker, src.* FROM src {who}", "date_trunc('month', date)"), batch=24)
        self._load("gold", lambda _: self.load_market("gold_receipts", "SELECT * EXCLUDE (series) FROM src", "date_trunc('month', date)"), batch=24)
        # An ISIN of a bond starts with the code of its issuer, the same as in the ISIN of its shares.
        self._load("bonds", lambda _: self.load_market("bond_trades", """SELECT src.isin, date, c.ticker, c.company_name AS issuer, src.* EXCLUDE (isin, date) FROM src LEFT JOIN
            (SELECT left(id, 7) AS k, min(ticker) AS ticker, min(company_name) AS company_name FROM company_ids JOIN companies USING (ticker)
             WHERE id_type = 'isin' AND id LIKE 'INE%' AND substr(id, 8, 2) = '01' GROUP BY 1) c ON c.k = left(src.isin, 7)""", "date_trunc('month', date)"), batch=24)
        self._load("ipos", lambda _: self.load_market("ipos", f"""SELECT n.ticker, {_txt('symbol')} AS symbol, {_txt(self.c('company', 'companyName'))} AS company, {_txt(self.c('securityType'))} AS security_type,
            {_date(self.c('ipoStartDate'))} AS opened, {_date(self.c('ipoEndDate'))} AS closed, {_date(self.c('listingDate'))} AS listed, {_txt(self.c('issuePrice'))} AS issue_price,
            {_txt(self.c('priceRange'))} AS price_range, {FETCHED} FROM src LEFT JOIN company_ids n ON n.id_type = 'nse_symbol' AND n.id = src.symbol""", "year(opened)"), whole=True)

        j = lambda k: f"json_extract_string(details, '$.\"{k}\"')"  # noqa: E731
        self._load("ipo_filings", lambda _: self.load_market("ipo_filings", f"""SELECT try_cast(filed AS DATE) AS filed, company, key,
            (SELECT min(c.ticker) FROM companies c WHERE lower(regexp_replace(c.company_name, '[^A-Za-z0-9]+', '', 'g')) = lower(regexp_replace(src.company, '[^A-Za-z0-9]+', '', 'g'))) AS ticker,
            title, document, page, pdf, {j('CIN')} AS cin, {j('Promoters')} AS promoters, {j('Website')} AS website, {j('Chairman')} AS chairman,
            {j('Managing director')} AS managing_director, {j('CEO')} AS ceo, {j('CFO')} AS cfo, {j('Registered office')} AS registered_office,
            try_cast({j('Fresh issue, ₹ crore')} AS DOUBLE) AS fresh_issue_cr, try_cast({j('Offer for sale, shares')} AS BIGINT) AS offer_for_sale_shares, {j('kind')} AS issue_kind,
            details, {FETCHED} FROM src""", "date_trunc('month', filed)"), batch=60)

    def load_old_prices(self, reloading: bool) -> None:
        """NSE files from before they had ISINs: old_symbols says which company a symbol was in those years."""
        c = self.c
        nums = ", ".join(f"{_num('s.' + c(k)) if c(k) != 'NULL' else 'NULL::DOUBLE'} AS {k}" for k in ("open", "high", "low", "close", "last", "prev_close", "turnover", "deliv_pct"))
        ints = ", ".join(f"{_num('s.' + c(k), 'BIGINT') if c(k) != 'NULL' else 'NULL::BIGINT'} AS {k}" for k in ("volume", "trades", "deliv_qty"))
        self._stage(f"""SELECT m.use AS _nse, NULL::VARCHAR AS _bse, m.isin AS _isin, NULL::VARCHAR AS _name, 'NSE' AS exchange, s.date::DATE AS date, s.series::VARCHAR AS series, {nums}, {ints}
            FROM src s JOIN read_parquet('{self.store.root}/universe/old_symbols.parquet') m ON m.symbol = s.symbol AND s.date::DATE BETWEEN m.first AND m.last""", timed=False)
        self.note_times("daily_prices", "'NSE ' || date::DATE")
        if reloading:
            self._delete("daily_prices", "exchange = 'NSE' AND date IN (SELECT DISTINCT date FROM stage)")
        self._insert("daily_prices", """SELECT * EXCLUDE (_nse, _bse, _isin, _name) FROM stage
            QUALIFY row_number() OVER (PARTITION BY ticker, date ORDER BY series <> 'EQ', volume DESC) = 1""", "")

    def _changed(self, dataset: str) -> list[tuple[str, float, bool]]:
        """(path, mtime, loaded before?) of files that are new or changed."""
        known = dict(self.con.execute("SELECT path, mtime FROM loaded_files WHERE starts_with(path, ?)", [dataset]).fetchall())
        out = []
        for f in sorted((self.store.root / dataset).rglob("*.parquet")):
            rel, m = f.relative_to(self.store.root).as_posix(), f.stat().st_mtime
            if known.get(rel) != m:
                out.append((rel, m, rel in known))
        return out

    def _read(self, files: list[str]) -> None:
        """Expose parquet files as the view `src`, and remember which columns exist."""
        lst = ", ".join("'" + str(self.store.root / f).replace("'", "''") + "'" for f in files)
        raw = f"read_parquet([{lst}], union_by_name=true, filename='_file')"
        have = {r[0] for r in self.con.execute(f"DESCRIBE SELECT * FROM {raw}").fetchall()} & {"fetched_at", "fetched_approx"}
        # Files from before rows had their own time: that of the file.
        times = pd.DataFrame([(str(self.store.root / f), (self.store.root / f).stat().st_mtime_ns) for f in files], columns=["f", "ns"]).astype({"f": "string", "ns": "int64"})
        self.con.register("times_", times)
        self.con.execute("CREATE OR REPLACE TEMP TABLE file_times AS SELECT f, make_timestamp_ns(ns) AS at FROM times_")
        self.con.unregister("times_")
        at, approx = ("coalesce(r.fetched_at, t.at)", "coalesce(r.fetched_approx, r.fetched_at IS NULL)") if len(have) == 2 else ("t.at", "true")
        self.con.execute(f"""CREATE OR REPLACE TEMP VIEW src AS SELECT r.* EXCLUDE ({', '.join(['_file', *sorted(have)])}), {at} AS fetched_at, {approx} AS fetched_approx
            FROM {raw} r LEFT JOIN file_times t ON t.f = r._file""")
        self.cols = {r[0].lower(): r[0] for r in self.con.execute("DESCRIBE src").fetchall()}

    def note_times(self, table: str, part: str) -> None:
        """When the parts of a large table arrived."""
        self.con.execute(f"""INSERT INTO fetch_times SELECT '{table}', {part} AS part, {FIRST} FROM src WHERE {part} IS NOT NULL GROUP BY ALL
            ON CONFLICT DO UPDATE SET fetched_at = excluded.fetched_at, fetched_approx = excluded.fetched_approx""")

    def c(self, *names: str) -> str:
        """The first of these columns that exists, else NULL."""
        have = [f'"{self.cols[n.lower()]}"' for n in names if n.lower() in self.cols]
        return f"coalesce({', '.join(have)})" if len(have) > 1 else (have[0] if have else "NULL")

    def _load(self, dataset: str, loader, whole: bool = False, batch: int = 500, newest_first: bool = False, only: str = "") -> None:
        """Run `loader(reloading)` over the changed files, one transaction per batch. `only`: of these, whose path starts so."""
        todo = [t for t in self._changed(dataset) if t[0].startswith(only)]
        if newest_first:
            todo.reverse()
        if not todo:
            return
        if whole:  # the loader needs every file of the dataset together
            root = self.store.root
            allf = [f.relative_to(root).as_posix() for f in sorted((root / dataset).rglob("*.parquet"))]
            groups = [(allf, todo)]
        else:
            groups = [([t[0] for t in todo[i:i + batch]], todo[i:i + batch]) for i in range(0, len(todo), batch)]
        for files, marks in groups:
            self.con.execute("BEGIN")
            try:
                self._read(files)
                loader(any(m[2] for m in marks))
                self.con.executemany("INSERT OR REPLACE INTO loaded_files VALUES (?, ?)", [(p, m) for p, m, _ in marks])
                self.con.execute("COMMIT")
            except Exception:
                self.con.execute("ROLLBACK")
                raise

    def _insert(self, table: str, select: str, conflict: str = "DO NOTHING") -> None:
        n0 = self.con.execute(f"SELECT count(*) FROM {table}").fetchall()[0][0]
        tail = f" ON CONFLICT {conflict}" if conflict else ""
        self.con.execute(f"INSERT INTO {table} BY NAME {select}{tail}")
        n = self.con.execute(f"SELECT count(*) FROM {table}").fetchall()[0][0] - n0
        self.added[table] = self.added.get(table, 0) + n

    def _delete(self, table: str, where: str) -> None:
        n = self.con.execute(f"DELETE FROM {table} WHERE {where}").fetchall()[0][0]
        self.added[table] = self.added.get(table, 0) - n

    # ---------------------------------------------------------------- companies
    def _universe_rows(self) -> pd.DataFrame:
        p = self.store.path("universe", "companies")
        if not p.exists():
            raise FileNotFoundError("run `python -m hedgedelta universe` first")
        u = pd.read_parquet(p)
        for col in ("nse_symbol", "bse_code", "bse_symbol", "isin", "name", "bse_name"):
            u[col] = u[col].astype(object).where(u[col].notna(), None) if col in u else None
        u["bse_code"] = u["bse_code"].map(lambda v: re.sub(r"\.0$", "", str(v)) if v is not None else None)
        nse = set(u["nse_symbol"].dropna())

        def ticker(r):
            if r.nse_symbol:
                return r.nse_symbol
            t = r.bse_symbol or r.bse_code
            return f"{t}.BO" if t in nse else t

        u["ticker"] = [ticker(r) for r in u.itertuples()]
        u["company_name"] = [str(r.name or r.bse_name or r.ticker).strip() for r in u.rename(columns={"name": "nm"}).assign(name=u["name"]).itertuples(index=False)]
        u["exchange_name"] = [",".join(x for x, v in (("NSE", r.nse_symbol), ("BSE", r.bse_code)) if v) for r in u.itertuples()]
        u = u.drop(columns=["INDUSTRY", "Industry"], errors="ignore")  # sparse; the sectors file has the full set
        s = self.store.path("universe", "sectors")
        sec = pd.read_parquet(s).drop_duplicates("isin") if s.exists() else pd.DataFrame(columns=["isin"])
        u = u.merge(sec[[k for k in ("isin", "macro", "sector", "industry", "basic_industry") if k in sec]], on="isin", how="left")
        for k in ("macro", "sector", "industry", "basic_industry", "nse_listing_date", "face_value"):
            if k not in u:
                u[k] = None
        return u.drop_duplicates("ticker")

    def current_layout(self) -> bool:
        """False for a database from before the last change to the tables or to how they are worked out."""
        return bool(self.con.execute("SELECT 1 FROM loaded_files WHERE path = ?", [LAYOUT]).fetchall())

    def renamed(self) -> bool:
        """True if a company now trades under another ticker: its rows must move, so rebuild."""
        u = self._universe_rows()
        ids = {(a, b): t for a, b, t in self.con.execute("SELECT id_type, id, ticker FROM company_ids").fetchall()}
        for r in u.itertuples():
            for kind, v in (("isin", r.isin), ("bse_code", r.bse_code), ("nse_symbol", r.nse_symbol)):
                if v and ids.get((kind, v), r.ticker) != r.ticker:
                    log.info("%s is now %s", ids[(kind, v)], r.ticker)
                    return True
        return False

    def load_companies(self) -> None:
        u = self._universe_rows()
        self.con.register("uni", u.astype({k: "string" for k in ("ticker", "company_name", "macro", "sector", "industry", "basic_industry",
                                                                  "isin", "nse_symbol", "bse_code", "nse_listing_date", "exchange_name")}))
        self.con.execute("BEGIN")
        cols = ("company_name", "sector", "exchange_name", "macro_sector", "industry", "basic_industry", "isin", "nse_symbol", "bse_code",
                "listing_date", "face_value", "security_type", "currently_listed")
        self._insert("companies", f"""SELECT ticker, company_name, sector, exchange_name, macro AS macro_sector, industry, basic_industry, isin,
            nse_symbol, bse_code, {_date('nse_listing_date')} AS listing_date, {_num('face_value')} AS face_value,
            if(isin LIKE 'INF%', 'Fund', 'Equity') AS security_type, true AS currently_listed FROM uni""",
            "(ticker) DO UPDATE SET " + ", ".join(f"{k} = coalesce(excluded.{k}, {k})" for k in cols))
        self.con.execute("CREATE OR REPLACE TEMP TABLE listed AS SELECT ticker FROM uni")
        for kind in ("isin", "bse_code", "nse_symbol"):
            self._insert("company_ids", f"SELECT '{kind}' AS id_type, {kind} AS id, ticker FROM uni WHERE {kind} IS NOT NULL")
        self.con.execute("COMMIT")
        self.con.unregister("uni")

    def load_securities(self) -> None:
        """Give every bond, gold bond, REIT, right ... in new NSE price files its own row and ticker.

        Ticker: the NSE symbol, or SYMBOL-SERIES where a symbol has several (IRFC-N7 is a bond, IRFC the share)."""
        files = [f for f, _, _ in self._changed("prices/nse")]
        if not files:
            return
        self._read(files)
        c = self.c
        rows = self.con.execute(f"""WITH x AS (SELECT {_txt(c('symbol'))} AS _nse, {_txt(c('isin'))} AS _isin, coalesce({_txt(c('series'))}, 'NA') AS series, {_date('date')} AS d,
              NULL::VARCHAR AS _bse FROM src)
            SELECT _isin, arg_max(_nse, d), arg_max(series, d) FILTER (series NOT IN ('BL', 'T0')), max(d), min(d) FROM x
            WHERE length(_isin) = 12 AND NOT {IS_STOCK} AND _isin NOT IN (SELECT id FROM company_ids WHERE id_type = 'isin')
            GROUP BY 1 ORDER BY 4 DESC, 1""").fetchall()
        self.on_nse = {i: (d, s) for i, s, d in self.con.execute(f"""SELECT _isin, arg_max(_nse, d), max(d) FROM (SELECT {_txt(c('symbol'))} AS _nse,
            {_txt(c('isin'))} AS _isin, NULL::VARCHAR AS _bse, {_date('date')} AS d FROM src) WHERE {IS_STOCK} GROUP BY 1""").fetchall()}
        shares = {s for _, s in self.on_nse.values()}
        taken = {t: i for t, i in self.con.execute("SELECT ticker, isin FROM companies").fetchall()}
        linked = {s for (s,) in self.con.execute("SELECT id FROM company_ids WHERE id_type = 'nse_symbol'").fetchall()}
        many = pd.Series([r[1] for r in rows], dtype=object).value_counts().to_dict()
        new, ids = [], []
        for isin, symbol, series, last, first in rows:
            what = instruments.kind(isin, series, symbol, None)
            if what in ("REIT", "InvIT"):  # a unit split gives a new ISIN, as with shares
                if symbol in linked:
                    ids.append(("isin", isin, symbol if symbol in taken else self._one("SELECT ticker FROM company_ids WHERE id_type = 'nse_symbol' AND id = ?", symbol)))
                    continue
            own = symbol not in shares and symbol not in linked and (many[symbol] == 1 or what in ("REIT", "InvIT"))
            t = next(x for x in (symbol if own else None, f"{symbol}-{series}", f"{symbol}-{isin}") if x and x not in taken)
            taken[t] = isin
            new.append((t, t, "NSE", isin, symbol, series, first))
            ids.append(("isin", isin, t))
            if own:
                linked.add(symbol)
                ids.append(("nse_symbol", symbol, t))
        if not new and not ids:
            return
        self.con.execute("BEGIN")
        frame = pd.DataFrame(new, columns=["ticker", "company_name", "exchange_name", "isin", "nse_symbol", "series", "first"]).astype("string")
        self.con.register("fresh", frame)
        self._insert("companies", "SELECT * EXCLUDE (first), false AS currently_listed FROM fresh")
        self.con.unregister("fresh")
        self.con.register("fresh", pd.DataFrame(ids, columns=["id_type", "id", "ticker"]).astype("string"))
        self._insert("company_ids", "SELECT * FROM fresh")
        self.con.unregister("fresh")
        self.con.execute("COMMIT")

    def _one(self, sql: str, *params):
        return self.con.execute(sql, params).fetchall()[0][0]

    def sectors_by_isin(self) -> None:
        """Companies outside the two main lists (SME ones) get their sector from the sectors file too, by ISIN."""
        s = self.store.path("universe", "sectors")
        if not s.exists():
            return
        self.con.execute(f"""UPDATE companies SET macro_sector = x.macro, sector = x.sector, industry = x.industry, basic_industry = x.basic_industry
            FROM (SELECT isin, any_value(macro) AS macro, any_value(sector) AS sector, any_value(industry) AS industry, any_value(basic_industry) AS basic_industry
                  FROM read_parquet('{s.as_posix()}') WHERE sector IS NOT NULL GROUP BY 1) x
            WHERE companies.isin = x.isin AND companies.sector IS NULL""")

    def classify(self) -> None:
        """instrument_type, names and terms, from the ISIN, the series and the symbol. Only writes what changes."""
        if self.added.get("daily_prices"):
            self.con.execute("""UPDATE companies SET bse_code = x.id FROM (SELECT ticker, max(id) AS id FROM company_ids WHERE id_type = 'bse_code' GROUP BY 1 HAVING count(*) = 1) x
                WHERE companies.ticker = x.ticker AND companies.bse_code IS NULL""")
            self.con.execute("""CREATE OR REPLACE TEMP TABLE seen_as AS SELECT ticker, min(date) AS first,
                coalesce(arg_max(series, date) FILTER (exchange = 'NSE' AND series NOT IN ('BL', 'T0')), arg_max(series, date) FILTER (exchange = 'BSE')) AS series,
                max(date) FILTER (exchange = 'NSE') AS n, max(date) FILTER (exchange = 'BSE') AS b FROM daily_prices GROUP BY 1""")
            # Where it trades: the exchanges of its last month, and for listed companies also what the lists say.
            self.con.execute("""UPDATE companies SET exchange_name = x.e FROM (SELECT s.ticker, concat_ws(',',
                  CASE WHEN n >= greatest(n, b) - 30 OR (l.ticker IS NOT NULL AND contains(c.exchange_name, 'NSE')) THEN 'NSE' END,
                  CASE WHEN b >= greatest(n, b) - 30 OR (l.ticker IS NOT NULL AND contains(c.exchange_name, 'BSE')) THEN 'BSE' END) AS e
                FROM seen_as s JOIN companies c USING (ticker) LEFT JOIN listed l USING (ticker)) x
                WHERE companies.ticker = x.ticker AND x.e <> '' AND companies.exchange_name IS DISTINCT FROM x.e""")
            self.con.execute("UPDATE companies SET series = s.series FROM seen_as s WHERE companies.ticker = s.ticker AND companies.series IS DISTINCT FROM s.series")
            first = dict(self.con.execute("SELECT ticker, first FROM seen_as").fetchall())
        else:
            first = {}
        issuers = dict(self.con.execute("""SELECT left(isin, 7), arg_max(ticker, currently_listed::INT * 2 + (nse_symbol IS NOT NULL)::INT) FROM companies
            WHERE isin LIKE 'INE%' AND substr(isin, 8, 2) = '01' GROUP BY 1""").fetchall())
        names = dict(self.con.execute("SELECT ticker, company_name FROM companies").fetchall())
        cols = ("company_name", "security_type", "instrument_type", "issuer_ticker", "coupon_pct", "issued", "maturity")
        out = []
        for r in self.con.execute(f"SELECT ticker, isin, nse_symbol, bse_code, series, {', '.join(cols)} FROM companies").fetchall():
            t, isin, nse, code, series, *old = r
            name = old[0]
            plain = name in (t, nse, code) or " " not in name  # still only a symbol
            symbol = nse if nse and not (nse in issuers.values() and t != nse) else (name if " " not in name else nse)
            if old[2] and old[4:] != [None, None, None] and not first:
                continue  # done before
            what = instruments.kind(isin, series, symbol or name, code)
            x = instruments.terms(what, symbol or name, first.get(t))
            issuer = issuers.get("INE" + (isin or "")[3:7]) if what not in ("Equity", "ETF", "Mutual fund", "REIT", "InvIT") else None
            issuer = issuer if issuer != t else None
            if x["name"] and plain:
                name = x["name"]
            elif issuer and what in instruments.SUFFIX and instruments.SUFFIX[what] not in name and (plain or what in ("Rights", "Partly paid")):
                terms = f" {x['coupon_pct']:.2f}%" if x["coupon_pct"] else ""
                name = f"{names[issuer]} {instruments.SUFFIX[what]}{terms}{' ' + x['maturity'] if x['maturity'] else ''} ({symbol or name})"
            elif what == "Bond/NCD" and plain:
                name = f"{symbol or name} bond"
            name = name.replace(f" ({t})", "")
            new = [name, instruments.CLASSES[what], what, issuer, x["coupon_pct"], old[5] or x["issued"], old[6] or x["maturity"]]
            if new != old:
                out.append((t, *new))
        if not out:
            return
        frame = pd.DataFrame(out, columns=["ticker", *cols])
        self.con.register("typed", frame.astype({k: "string" for k in frame if k != "coupon_pct"} | {"coupon_pct": float}))
        self.con.execute("UPDATE companies SET " + ", ".join(f"{k} = x.{k}" for k in cols) + " FROM (SELECT * REPLACE (nullif(coupon_pct, 'nan'::DOUBLE) AS coupon_pct) FROM typed) x WHERE companies.ticker = x.ticker")
        self.con.unregister("typed")

    def _stage(self, select: str, where: str = "true", price: bool = False, timed: bool = True) -> None:
        """Make temp table `stage` from `src`, with every row linked to a company.

        The select supplies _nse (symbol), _bse (code), _isin and _name. Companies we do not
        know yet (delisted, SME) get a minimal row, so no data is dropped."""
        con = self.con
        if timed:
            head, tail = select.rsplit(" FROM src", 1)
            select = f"{head}, {FETCHED} FROM src{tail}"
        con.execute(f"CREATE OR REPLACE TEMP TABLE raw_stage AS SELECT * FROM ({select}) WHERE {where}")
        if price:  # an ISIN of another length is a placeholder; a bond must not be taken for the share with the same symbol
            con.execute("UPDATE raw_stage SET _isin = NULL WHERE length(_isin) <> 12")
            con.execute(f"UPDATE raw_stage SET _nse = NULL WHERE _nse IS NOT NULL AND NOT {IS_STOCK}")
            con.execute(f"ALTER TABLE raw_stage ADD COLUMN _window BOOLEAN; UPDATE raw_stage SET _window = coalesce(regexp_matches(_bse, '{WINDOW}'), false)")
        if con.execute("SELECT data_type FROM (DESCRIBE raw_stage) t(column_name, data_type, a, b, c, d) WHERE column_name = '_bse'").fetchall() == [("VARCHAR",)]:
            # 600180 and 100180 are special windows (one-off sessions, foreign investors) of share 500180, at other prices.
            con.execute(f"UPDATE raw_stage SET _bse = '5' || substr(_bse, 2) WHERE regexp_matches(_bse, '{WINDOW}')")
        match = """coalesce(b.ticker, i.ticker, n.ticker) AS ticker FROM raw_stage s
            LEFT JOIN company_ids b ON b.id_type = 'bse_code' AND b.id = s._bse
            LEFT JOIN company_ids i ON i.id_type = 'isin' AND i.id = s._isin
            LEFT JOIN company_ids n ON n.id_type = 'nse_symbol' AND n.id = s._nse"""

        def remember(rows: str) -> None:  # ISINs change on splits, NSE symbols on renames: keep every one seen
            for kind, col in (("isin", "_isin"), ("bse_code", "_bse"), ("nse_symbol", "_nse")):
                con.execute(f"""INSERT INTO company_ids SELECT '{kind}', {col}, min(ticker) FROM {rows}
                    WHERE ticker IS NOT NULL AND {col} IS NOT NULL GROUP BY {col} ON CONFLICT DO NOTHING""")

        remember(f"(SELECT s.*, {match})")
        dated = "date" in [x[0] for x in con.execute("DESCRIBE raw_stage").fetchall()]
        unknown = con.execute(f"""SELECT _nse, _bse, max(_isin), max(_name), list(DISTINCT _isin) FROM (SELECT s.*, {match})
            WHERE ticker IS NULL AND (_nse IS NOT NULL OR _bse IS NOT NULL) GROUP BY 1, 2
            ORDER BY {"max(date) DESC," if dated else ""} 1, 2""").fetchall()
        if unknown:
            taken = {t for (t,) in con.execute("SELECT ticker FROM companies").fetchall()}
            new, ids, by_isin = [], [], {}
            for nse, bse, isin, name, isins in unknown:
                if isin and isin in by_isin:  # same company under an older symbol or code
                    ids.append(("nse_symbol", nse, by_isin[isin]) if nse else ("bse_code", bse, by_isin[isin]))
                    continue
                both = max((self.on_nse[i] for i in isins if i in self.on_nse), default=None) if bse else None  # also on NSE: use that symbol
                if both and both[1] not in taken:
                    nse = both[1]
                t = nse or bse
                if t in taken:
                    t = f"{t}.NS" if nse else f"{t}.BO"
                if t in taken:
                    continue
                taken.add(t)
                new.append((t, name or t, "NSE" if nse else "BSE", isin, nse, bse, "Fund" if (isin or "").startswith("INF") else "Equity"))
                ids += [(k, v, t) for k, v in (("nse_symbol", nse), ("bse_code", bse)) if v]
                if isin:
                    by_isin[isin] = t
                    ids.append(("isin", isin, t))
            con.executemany("""INSERT INTO companies (ticker, company_name, exchange_name, isin, nse_symbol, bse_code, security_type, currently_listed)
                VALUES (?, ?, ?, ?, ?, ?, ?, false)""", new)
            con.executemany("INSERT INTO company_ids VALUES (?, ?, ?) ON CONFLICT DO NOTHING", ids)
            self.added["companies"] = self.added.get("companies", 0) + len(new)
        con.execute(f"CREATE OR REPLACE TEMP TABLE stage AS SELECT * FROM (SELECT s.*, {match}) WHERE ticker IS NOT NULL")
        con.execute("""UPDATE companies SET company_name = x.n FROM (SELECT ticker, max(_name) AS n FROM stage WHERE _name IS NOT NULL GROUP BY 1) x
            WHERE companies.ticker = x.ticker AND company_name IN (companies.ticker, nse_symbol, bse_code)""")
        remember("stage")

    # ---------------------------------------------------------------- tables
    def load_prices(self, reloading: bool) -> None:
        c = self.c
        nums = ", ".join(f"{_num(c(k))} AS {k}" for k in ("open", "high", "low", "close", "last", "prev_close", "turnover", "deliv_pct"))
        ints = ", ".join(f"{_num(c(k), 'BIGINT')} AS {k}" for k in ("volume", "trades", "deliv_qty"))
        self._stage(f"""SELECT if(exchange = 'NSE', {_txt(c('symbol'))}, NULL) AS _nse, if(exchange = 'BSE', {_txt(c('bse_code'))}, NULL) AS _bse,
            {_txt(c('isin'))} AS _isin, if(exchange = 'BSE', {_txt(c('symbol'))}, NULL) AS _name, exchange, {_date('date')} AS date, coalesce({_txt(c('series'))}, if(exchange = 'NSE', 'NA', NULL)) AS series, {nums}, {ints} FROM src""", price=True, timed=False)
        self.note_times("daily_prices", f"exchange || ' ' || {_date('date')}")
        if reloading:
            self._delete("daily_prices", "(exchange, date) IN (SELECT DISTINCT exchange, date FROM stage)")
        # One row a day: the normal market, not the block-deal (BL) or T+0 (T0) windows.
        self._insert("daily_prices", """SELECT * EXCLUDE (_nse, _bse, _isin, _name, _window) FROM stage
            QUALIFY row_number() OVER (PARTITION BY ticker, exchange, date ORDER BY _window,
              CASE WHEN series = 'EQ' THEN 0 WHEN series IN ('BL', 'T0') THEN 2 ELSE 1 END, volume DESC) = 1""", "")

    def load_actions(self, exchange: str) -> None:
        c = self.c
        if exchange == "NSE":
            ident = f"{_txt(c('symbol'))} AS _nse, NULL::VARCHAR AS _bse, {_txt(c('isin'))} AS _isin, {_txt(c('comp'))} AS _name"
        else:
            ident = f"NULL::VARCHAR AS _nse, {_txt(c('scrip_code'))} AS _bse, NULL::VARCHAR AS _isin, {_txt(c('long_name'))} AS _name"
        self._stage(f"""SELECT {ident}, '{exchange}' AS exchange, {_date(c('exDate'))} AS ex_date, {_txt(c('subject', 'Purpose'))} AS subject,
            {_date(c('recDate', 'RD_Date'))} AS record_date FROM src""", f"{IS_STOCK} AND ex_date IS NOT NULL AND subject IS NOT NULL")
        subj = pd.DataFrame([{"subject": s, **parse_subject(s)} for (s,) in self.con.execute("SELECT DISTINCT subject FROM stage").fetchall()],
                            columns=["subject", "split", "bonus", "dividend"])
        self.con.register("subj", subj.astype({"subject": "string", "split": float, "bonus": float, "dividend": float}))
        self._insert("corporate_actions", f"""SELECT ticker, exchange, ex_date, subject, max(record_date) AS record_date, max(split) AS split_factor,
            max(bonus) AS bonus_factor, max(dividend) AS dividend, {FIRST} FROM stage JOIN subj USING (subject) GROUP BY ALL""")
        self.con.unregister("subj")

    def load_deals(self, exchange: str, kind: str) -> None:
        c = self.c
        if exchange == "NSE":
            ident = f"{_txt(c('BD_SYMBOL', 'SS_SYMBOL'))} AS _nse, NULL::VARCHAR AS _bse, {_txt(c('BD_SCRIP_NAME', 'SS_NAME'))} AS _name"
        else:
            ident = f"NULL::VARCHAR AS _nse, {_txt(c('SCRIP_CODE'))} AS _bse, {_txt(c('Security_Name', 'scripname'))} AS _name"
        self._stage(f"""SELECT {ident}, NULL::VARCHAR AS _isin, '{exchange}' AS exchange, '{kind}' AS deal_type,
            {_date(c('BD_DT_DATE', 'SS_DATE', 'DEAL_DATE'))} AS deal_date, coalesce({_txt(c('BD_CLIENT_NAME', 'CLIENT_NAME'))}, '') AS client_name,
            CASE upper(left({_txt(c('BD_BUY_SELL', 'TRANSACTION_TYPE'))}, 1)) WHEN 'S' THEN 'SELL' ELSE 'BUY' END AS side,
            {_num(c('BD_QTY_TRD', 'SS_QTY', 'QUANTITY'), 'BIGINT')} AS quantity, coalesce({_num(c('BD_TP_WATP', 'PRICE'))}, 0) AS price,
            nullif({_txt(c('BD_REMARKS', 'REMARK'))}, '-') AS remarks FROM src""", "deal_date IS NOT NULL AND quantity IS NOT NULL")
        if kind == "short":
            self._insert("short_selling", f"SELECT ticker, exchange, deal_date AS date, max(quantity) AS quantity, {FIRST} FROM stage GROUP BY ALL")
        else:  # a deal the exchange lists twice becomes one row with times_reported = 2
            self._delete("deals", f"exchange = '{exchange}' AND deal_type = '{kind}'")  # every file is read each time
            self._insert("deals", f"""SELECT ticker, exchange, deal_date, deal_type, client_name, side, quantity, price,
                count(*) AS times_reported, max(remarks) AS remarks, {FIRST} FROM stage GROUP BY 1, 2, 3, 4, 5, 6, 7, 8""", "")

    def load_filings(self, reloading: bool) -> None:
        c = self.c
        self._stage(f"""SELECT {_txt(c('symbol'))} AS _nse, NULL::VARCHAR AS _bse, {_txt(c('isin'))} AS _isin, {_txt(c('companyName', 'cmName'))} AS _name,
            coalesce('I' || {_txt(c('seq_Id'))}, 'L' || {_txt(c('seqNumber'))}) AS filing_id, {_date(c('toDate', 'qe_Date'))} AS period_end,
            if({c('consolidated')} = 'Consolidated', 'Consolidated', 'Standalone') AS nature, {_txt(c('audited'))} AS audited,
            {_ts(c('broadCastDate', 'broadcast_Date', 'creation_Date'))} AS filed_at,
            nullif({_txt(c('xbrl'))}, 'https://nsearchives.nseindia.in/corporate/xbrl/-') AS xbrl_url,
            if({c('seq_Id')} IS NULL, 'Results', 'Integrated filing') AS form,
            coalesce({_link(c('pdf_attach'))}, {_link(c('ixbrl'))}, {_link(c('resultDetailedDataLink'))}) AS link FROM src""", "filing_id IS NOT NULL")
        self._insert("financial_filings", f"""SELECT ticker, filing_id, period_end, nature, audited, filed_at, regexp_extract(xbrl_url, '[^/]+$') AS source_file,
            xbrl_url, form, link, {FETCHED} FROM stage QUALIFY row_number() OVER (PARTITION BY ticker, filing_id ORDER BY filed_at DESC NULLS LAST) = 1""")

    def load_facts(self, reloading: bool) -> None:
        c = self.c
        self._stage(f"""SELECT {_txt(c('symbol'))} AS _nse, {_txt(c('bse_code'))} AS _bse, NULL::VARCHAR AS _isin, NULL::VARCHAR AS _name, source_file, element, context,
            max(CASE WHEN element = 'NatureOfReportStandaloneConsolidated' THEN value END) OVER (PARTITION BY source_file) AS nature,
            {_date(c('period_start'))} AS period_start, {_date(c('period_end', 'instant'))} AS period_end, {_txt(c('dimensions'))} AS dimensions,
            value_num AS value, CASE WHEN value_num IS NULL THEN "value" END AS value_text, {_txt(c('unit'))} AS unit FROM src""")
        if reloading:
            self._delete("financial_facts", "(ticker, source_file) IN (SELECT DISTINCT ticker, source_file FROM stage)")
        self._insert("financial_facts", "SELECT DISTINCT ON (ticker, source_file, element, context, value, value_text) * EXCLUDE (_nse, _bse, _isin, _name, fetched_at, fetched_approx) FROM stage", "")
        self.note_times("financial_facts", "source_file")

        def pick(m):
            return ", ".join("coalesce(" + ", ".join(f"max(value) FILTER (element = '{e}')" for e in els) + f") AS {col}" for col, els in m.items())

        names = [*FLOW, *STOCK]
        self._insert("financial_statements", f"""WITH f AS (SELECT * FROM stage WHERE dimensions IS NULL AND value IS NOT NULL AND period_end IS NOT NULL),
            flow AS (SELECT ticker, source_file, nature, period_start, period_end, {FETCHED}, {pick(FLOW)} FROM f WHERE period_start IS NOT NULL GROUP BY ALL),
            stock AS (SELECT source_file, period_end, {pick(STOCK)} FROM f WHERE period_start IS NULL GROUP BY ALL)
            SELECT ticker, nature, period_end, CAST(round(date_diff('day', period_start, period_end) / 30.4) AS INTEGER) AS months, source_file,
              try_strptime(regexp_extract(source_file, '_(\\d{{14}})[_.]', 1), '%d%m%Y%H%M%S') AS filed_at, {', '.join(names)}, {FETCHED}
            FROM flow LEFT JOIN stock USING (source_file, period_end)
            WHERE nature IS NOT NULL AND coalesce(total_income, revenue, net_profit, profit_before_tax) IS NOT NULL
            QUALIFY row_number() OVER (PARTITION BY ticker, nature, period_end, months ORDER BY filed_at DESC NULLS LAST, source_file DESC) = 1""",
            "DO UPDATE SET " + ", ".join(f"{n} = excluded.{n}" for n in ("source_file", "filed_at", "fetched_at", "fetched_approx", *names))
            + " WHERE excluded.filed_at >= financial_statements.filed_at OR financial_statements.filed_at IS NULL")

    def load_results(self, reloading: bool) -> None:
        self._stage(f"""SELECT NULL::VARCHAR AS _nse, {_txt('bse_code')} AS _bse, NULL::VARCHAR AS _isin, NULL::VARCHAR AS _name, trim(period) AS period,
            replace(section, 'results_in_', '') AS unit, trim(title) AS metric, {_num('"value"')} AS value FROM src""", "value IS NOT NULL")
        self._insert("results_summary", f"SELECT ticker, period, unit, metric, any_value(value) AS value, {FIRST} FROM stage GROUP BY 1, 2, 3, 4",
                     "DO UPDATE SET value = excluded.value, fetched_at = excluded.fetched_at, fetched_approx = excluded.fetched_approx")

    def load_shareholding(self, reloading: bool) -> None:
        c = self.c
        self._stage(f"""SELECT {_txt('symbol')} AS _nse, NULL::VARCHAR AS _bse, {_txt(c('isin'))} AS _isin, {_txt(c('name'))} AS _name, {_date('"date"')} AS period_date,
            {_num(c('pr_and_prgrp'))} AS promoter_pct, {_num(c('public_val'))} AS public_pct, {_num(c('employeeTrusts'))} AS employee_trust_pct,
            {_date(c('submissionDate'))} AS submitted_on, {_num(c('recordId'))} AS rid, {_link(c('xbrl'))} AS link FROM src""", "period_date IS NOT NULL")
        self._insert("shareholding", f"""SELECT ticker, period_date, promoter_pct, public_pct, employee_trust_pct, submitted_on, link, {FETCHED} FROM stage
            QUALIFY row_number() OVER (PARTITION BY ticker, period_date ORDER BY rid DESC) = 1""",
            """DO UPDATE SET promoter_pct = excluded.promoter_pct, public_pct = excluded.public_pct,
            employee_trust_pct = excluded.employee_trust_pct, submitted_on = excluded.submitted_on, link = excluded.link, fetched_at = excluded.fetched_at, fetched_approx = excluded.fetched_approx""")

    def load_announcements(self, exchange: str) -> None:
        c = self.c
        if exchange == "NSE":
            sel = f"""{_txt('symbol')} AS _nse, NULL::VARCHAR AS _bse, {_txt(c('sm_isin'))} AS _isin, {_txt(c('sm_name'))} AS _name,
                {_txt('seq_id')} AS announcement_id, {_ts(c('sort_date', 'an_dt'))} AS announced_at, {_txt(c('desc'))} AS category,
                {_txt(c('desc'))} AS subject, {_txt(c('attchmntText'))} AS details, {_txt(c('attchmntFile'))} AS attachment_url"""
        else:
            sel = f"""NULL::VARCHAR AS _nse, {_txt('bse_code')} AS _bse, NULL::VARCHAR AS _isin, {_txt(c('SLONGNAME'))} AS _name,
                {_txt('NEWSID')} AS announcement_id, {_ts('NEWS_DT')} AS announced_at, {_txt(c('CATEGORYNAME'))} AS category,
                {_txt(c('NEWSSUB'))} AS subject, {_txt(c('HEADLINE'))} AS details, {_txt(c('attachment_url'))} AS attachment_url"""
        self._stage(f"SELECT {sel}, '{exchange}' AS exchange FROM src", "announcement_id IS NOT NULL")
        self.con.execute(f"""CREATE OR REPLACE TEMP TABLE seen AS SELECT announcement_id FROM announcements
            WHERE exchange = '{exchange}' AND announcement_id IN (SELECT announcement_id FROM stage)""")
        self._insert("announcements", """SELECT DISTINCT ON (announcement_id) * EXCLUDE (_nse, _bse, _isin, _name) FROM stage
            WHERE announcement_id NOT IN (SELECT announcement_id FROM seen)""", "")

    def load_meetings(self, reloading: bool) -> None:
        c = self.c
        self._stage(f"""SELECT {_txt(c('symbol', 'bm_symbol'))} AS _nse, NULL::VARCHAR AS _bse, {_txt(c('sm_isin'))} AS _isin, {_txt(c('sm_name'))} AS _name,
            {_date('bm_date')} AS meeting_date, {_ts(c('bm_timestamp'))} AS announced_at, coalesce({_txt(c('bm_purpose'))}, '') AS purpose,
            {_txt(c('bm_desc'))} AS details, coalesce({_link(c('ixbrl'))}, {_link(c('attachment'))}) AS link FROM src""", "meeting_date IS NOT NULL AND announced_at IS NOT NULL")
        self._insert("board_meetings", "SELECT DISTINCT ON (ticker, meeting_date, announced_at, purpose) * EXCLUDE (_nse, _bse, _isin, _name) FROM stage")

    def load_reports(self, reloading: bool) -> None:
        c = self.c
        self._stage(f"""SELECT {_txt('symbol')} AS _nse, NULL::VARCHAR AS _bse, NULL::VARCHAR AS _isin, {_txt(c('companyName'))} AS _name, {_txt('fileName')} AS url,
            {_num(c('fromYr'), 'INTEGER')} AS from_year, {_num(c('toYr'), 'INTEGER')} AS to_year, {_ts(c('broadcast_dttm'))} AS published_at FROM src""", "url IS NOT NULL")
        self._insert("annual_reports", "SELECT DISTINCT ON (ticker, url) * EXCLUDE (_nse, _bse, _isin, _name) FROM stage")

    def load_corporate(self) -> None:
        """Governance, schemes, offers: linked by symbol or ISIN, else by a company name that only one company has.

        Issuers that were never listed keep their rows, without a ticker."""
        con = self.con
        con.execute(r"""CREATE OR REPLACE TEMP MACRO plain(x) AS regexp_replace(regexp_replace(regexp_replace(lower(replace(x, '&', ' and ')),
            '\((formerly|erstwhile|earlier)[^)]*\)?', ' ', 'g'), '\b(limited|ltd|private|pvt|the|company|co)\b', '', 'g'), '[^a-z0-9]', '', 'g')""")
        con.execute("""CREATE OR REPLACE TEMP TABLE known AS SELECT s.*, coalesce(n.ticker, i.ticker) AS t FROM src s
            LEFT JOIN company_ids n ON n.id_type = 'nse_symbol' AND n.id = s.symbol LEFT JOIN company_ids i ON i.id_type = 'isin' AND i.id = s.isin""")
        con.execute(f"""CREATE OR REPLACE TEMP TABLE stage AS
            WITH names AS (SELECT plain(company_name) AS k, coalesce(issuer_ticker, ticker) AS t FROM companies
                UNION SELECT plain(company), t FROM known WHERE t IS NOT NULL AND title NOT LIKE 'Bond%'),
            one AS (SELECT k, min(t) AS t FROM names WHERE k <> '' GROUP BY k HAVING count(DISTINCT t) = 1)
            SELECT coalesce(c.issuer_ticker, known.t, one.t) AS ticker, category, filing_id, company, filed_at::TIMESTAMP AS filed_at, period_end::DATE AS period_end, title, details, link, xbrl AS xbrl_url, {FETCHED}
            FROM known LEFT JOIN one ON one.k = plain(company) LEFT JOIN companies c ON c.ticker = known.t
            EXCEPT SELECT * FROM corporate_filings""")
        self._delete("corporate_filings", "(category, filing_id) IN (SELECT (category, filing_id) FROM stage)")
        self._insert("corporate_filings", "SELECT DISTINCT ON (category, filing_id) * FROM stage", "")

    def load_nse_ir(self) -> None:
        """NSE's own list, as it is now: one small file."""
        self._delete("nse_ir_announcements", "true")
        self._insert("nse_ir_announcements", f"""SELECT announcement_id, (SELECT min(ticker) FROM company_ids WHERE id_type = 'isin' AND id = '{nse_ir.ISIN}') AS ticker, category, title,
            announcement_date::DATE AS announcement_date, file_uploaded_at::TIMESTAMP AS file_uploaded_at, attachment_url, other_urls, file_size, file_size_kb, source_url, on_page, {FETCHED} FROM src""", "")

    def load_news(self, reloading: bool) -> None:
        self._stage(f"""SELECT if(regexp_full_match(symbol, '\\d{{6}}'), NULL, symbol) AS _nse, if(regexp_full_match(symbol, '\\d{{6}}'), symbol, NULL) AS _bse,
            NULL::VARCHAR AS _isin, NULL::VARCHAR AS _name, CAST(published AT TIME ZONE 'Asia/Kolkata' AS TIMESTAMP) AS published_at, {_txt('title')} AS title,
            {_txt('source')} AS source, link FROM src""", "published_at IS NOT NULL AND title IS NOT NULL")
        self._insert("news", "SELECT DISTINCT ON (ticker, published_at, title) * EXCLUDE (_nse, _bse, _isin, _name) FROM stage")

    def build_adjustments(self) -> None:
        """Cumulative split/bonus (and dividend) factors; a price uses the first ex-date after it.

        Consolidations (10 old shares become 1) come without a ratio, and splits of ETF units are not listed at all: there the
        ratio is the usual one nearest to the jump of the price. Demergers and rights only count in total_factor."""
        self.con.execute("BEGIN")
        self.con.execute("DELETE FROM price_adjustments")
        self.con.execute("""INSERT INTO price_adjustments
            WITH given AS (SELECT DISTINCT ticker, exchange, ex_date, kind, v FROM corporate_actions
                UNPIVOT (v FOR kind IN (split_factor, bonus_factor, dividend))),
            odd AS (SELECT DISTINCT ticker, ex_date, if(subject ILIKE '%consolidation%', 'merged', 'spin') AS kind FROM corporate_actions
                WHERE split_factor IS NULL AND bonus_factor IS NULL AND regexp_matches(subject, 'consolidation|demerger|spin.?off|scheme of arr|^rights? ', 'i')),
            etfs AS (SELECT ticker FROM companies WHERE isin LIKE 'INF%'),
            days AS (SELECT ticker, exchange, date, close, coalesce(nullif(open, 0), close) AS open, lag(close) OVER w AS before, lag(date) OVER w AS day_before FROM daily_prices
                WHERE (ticker IN (SELECT ticker FROM odd) OR ticker IN (SELECT ticker FROM etfs)) AND close > 0 WINDOW w AS (PARTITION BY ticker, exchange ORDER BY date)),
            near AS (SELECT unnest([2, 3, 4, 5, 10, 20, 50, 100]) AS n),
            jumps AS (SELECT DISTINCT d.ticker, d.exchange, max(m.ex_date) OVER (PARTITION BY d.ticker, d.exchange, d.date, m.kind) AS ex_date, m.kind, d.open / d.before AS fell, d.close / d.before AS jump, d.date - d.day_before AS gap
                FROM days d JOIN odd m ON m.ticker = d.ticker AND m.ex_date > d.day_before AND m.ex_date <= d.date),
            ev AS (SELECT * FROM given
                -- a split or bonus that only the other exchange lists
                UNION ALL SELECT DISTINCT g.ticker, x.exchange, g.ex_date, g.kind, g.v FROM given g JOIN (VALUES ('NSE'), ('BSE')) x(exchange) ON x.exchange <> g.exchange
                  WHERE g.kind <> 'dividend' AND NOT EXISTS (SELECT 1 FROM given o WHERE o.ticker = g.ticker AND o.exchange = x.exchange AND o.kind = g.kind AND abs(o.ex_date - g.ex_date) <= 15)
                UNION ALL SELECT ticker, exchange, ex_date, kind, n FROM jumps, near WHERE kind = 'merged' AND abs(ln(jump / n)) < 0.13
                -- units of ETFs are split without a notice in the lists
                UNION ALL SELECT d.ticker, d.exchange, d.date, 'merged', 1 / n FROM days d, near WHERE d.ticker IN (SELECT ticker FROM etfs) AND n IN (2, 5, 10, 20, 50, 100)
                  AND d.date - d.day_before <= 10 AND abs(ln(d.close / d.before * n)) < 0.07 AND NOT EXISTS (SELECT 1 FROM given g WHERE g.ticker = d.ticker AND g.kind <> 'dividend' AND abs(g.ex_date - d.date) <= 15)
                -- shares of another company, or rights, were handed out: like a dividend, worth what the price opened lower
                UNION ALL SELECT ticker, exchange, ex_date, 'spin', fell FROM jumps j WHERE kind = 'spin' AND fell < 0.9 AND gap <= 10
                  AND NOT EXISTS (SELECT 1 FROM given g WHERE g.ticker = j.ticker AND g.kind <> 'dividend' AND abs(g.ex_date - j.ex_date) <= 5)),
            prev AS (SELECT e.ticker, e.exchange, e.ex_date, arg_max(p.close, p.date) AS pc FROM daily_prices p
                JOIN (SELECT DISTINCT ticker, exchange, ex_date FROM ev) e
                  ON p.ticker = e.ticker AND p.exchange = e.exchange AND p.date < e.ex_date AND p.date >= e.ex_date - 30 GROUP BY ALL),
            f AS (SELECT ticker, exchange, ex_date, product(if(kind IN ('dividend', 'spin'), 1, v)) AS sb,
                product(CASE WHEN kind <> 'dividend' THEN v WHEN pc > v THEN 1 - v / pc ELSE 1 END) AS tot
                FROM ev LEFT JOIN prev USING (ticker, exchange, ex_date)
                JOIN (SELECT ticker, exchange, max(date) AS last_day FROM daily_prices GROUP BY ALL) USING (ticker, exchange)
                WHERE ex_date <= last_day GROUP BY ALL)
            SELECT ticker, exchange, ex_date, product(sb) OVER w, product(tot) OVER w FROM f
            WINDOW w AS (PARTITION BY ticker, exchange ORDER BY ex_date DESC)""")
        self.con.execute("COMMIT")

    # ---------------------------------------------------------------- everything
    def load_all(self) -> dict[str, int]:
        self.load_companies()
        self.load_securities()
        self._load("prices/bse", self.load_prices, batch=200, newest_first=True)
        # BSE goes first because its codes tie old and new ISINs together, and the newest files
        # go first so that a company gets its latest symbol as ticker.
        self._load("prices/nse", self.load_prices, batch=200, newest_first=True)
        if (self.store.root / "universe" / "old_symbols.parquet").exists():
            self._load("prices/nse_old", self.load_old_prices, batch=200, newest_first=True)
        for x in ("NSE", "BSE"):
            self._load(f"actions/{x.lower()}", lambda _, x=x: self.load_actions(x), whole=True)
        for x, d, kind in (("NSE", "nse_block_deals", "block"), ("NSE", "nse_bulk_deals", "bulk"), ("NSE", "nse_short_selling", "short"),
                           ("BSE", "bse_block", "block"), ("BSE", "bse_bulk", "bulk")):
            self._load(f"deals/{d}", lambda _, x=x, kind=kind: self.load_deals(x, kind), whole=True)
        self._load("financials/nse_filings", self.load_filings)
        self._load("financials/xbrl", self.load_facts, batch=1000)
        self._load("financials/bse_results_snapshot", self.load_results)
        self._load("shareholding/nse", self.load_shareholding)
        self._load("filings/nse_announcements", lambda _: self.load_announcements("NSE"))
        self._load("filings/bse_announcements", lambda _: self.load_announcements("BSE"))
        self._load("filings/nse_board_meetings", self.load_meetings)
        self._load("filings/nse_annual_reports", self.load_reports)
        self._load("corporate", lambda _: self.load_corporate(), whole=True)
        self._load("nse_ir", lambda _: self.load_nse_ir(), whole=True)
        more.load_all(self)
        bse_market.load_all(self)
        if self.reading:
            self._load("news/google", self.load_news)
        self.load_markets()
        self.option_view()
        if self.added.get("daily_prices") or self.added.get("corporate_actions"):
            self.build_adjustments()
            changed = True
        else:
            changed = not self.con.execute("SELECT 1 FROM returns LIMIT 1").fetchall()
        self.con.execute("""UPDATE companies SET exchange_name = x.e FROM (SELECT ticker, CASE WHEN bool_or(id_type = 'nse_symbol') AND bool_or(id_type = 'bse_code')
            THEN 'NSE,BSE' WHEN bool_or(id_type = 'nse_symbol') THEN 'NSE' ELSE 'BSE' END AS e FROM company_ids GROUP BY 1) x
            WHERE companies.ticker = x.ticker AND NOT currently_listed AND exchange_name <> x.e""")
        # Companies outside the two main lists (SME, ETFs, delisted): symbol from the ids, listed if traded lately.
        self.con.execute("""UPDATE companies SET nse_symbol = x.id FROM (SELECT ticker, min(id) AS id FROM company_ids WHERE id_type = 'nse_symbol' GROUP BY 1) x
            WHERE companies.ticker = x.ticker AND nse_symbol IS NULL""")
        if self.added.get("daily_prices"):
            self.con.execute("""UPDATE companies SET currently_listed = x.live FROM (
                SELECT ticker, max(date) >= (SELECT max(date) FROM daily_prices) - 30 AS live FROM daily_prices GROUP BY 1) x
                WHERE companies.ticker = x.ticker AND currently_listed IS DISTINCT FROM x.live
                  AND companies.ticker NOT IN (SELECT ticker FROM listed)""")
        self.classify()
        self.sectors_by_isin()
        once = not self.con.execute("SELECT 1 FROM loaded_files WHERE path = 'insurers 1'").fetchall()  # insurers' results, read since 31 Dec 2026
        if changed or once or any(self.added.get(t) for t in ("financial_statements", "financial_facts", "shareholding", "companies")):
            fast.refresh(self.con, changed)
            self.con.execute("INSERT INTO loaded_files VALUES ('insurers 1', 0) ON CONFLICT DO NOTHING")
        # The marks of the layouts before it too: a delta window still open from before an update looks for its own, and would otherwise build it back.
        for n in range(3, int(LAYOUT.split()[1]) + 1):
            self.con.execute("INSERT INTO loaded_files VALUES (?, 0) ON CONFLICT DO NOTHING", [f"layout {n}"])
        self.con.execute("CHECKPOINT")
        return self.added

    def build_fast(self) -> None:
        """The small tables behind the company page, after new results."""
        if any(self.added.get(t) for t in ("financial_statements", "financial_facts")):
            fast.refresh(self.con, False)

    def compact_to(self, path: Path) -> None:
        """A copy without the space that loading leaves behind, sorted so that one company's rows lie together."""
        path.unlink(missing_ok=True)
        Database(self.store, path).con.close()  # the tables, with their keys
        self.con.execute(f"ATTACH '{path}' AS small")
        try:
            for (t,) in self.con.execute("SELECT table_name FROM duckdb_tables() WHERE database_name = current_database() AND NOT temporary ORDER BY table_name <> 'companies'").fetchall():  # the others refer to it
                order = ORDER.get(t) or KEYS.get(t) or "ALL"
                self.con.execute(f"INSERT INTO small.{t} BY NAME SELECT * FROM {t} ORDER BY {order}")
            self.con.execute("CHECKPOINT small")
        finally:
            self.con.execute("DETACH small")

    def check(self) -> dict[str, tuple[int, int, int]]:
        """table -> (rows, duplicate keys, rows without a company)."""
        out = {}
        for t, k in KEYS.items():
            if t == "news" and not self.reading:
                continue
            n = self.con.execute(f"SELECT count(*) FROM {t}").fetchall()[0][0]
            dup = self.con.execute(f"SELECT coalesce(sum(n - 1), 0) FROM (SELECT count(*) AS n FROM {t} GROUP BY {k} HAVING count(*) > 1)").fetchall()[0][0]
            linked = self.con.execute("SELECT 1 FROM duckdb_columns() WHERE table_name = ? AND column_name = 'ticker'", [t]).fetchall()
            orphan = self.con.execute(f"SELECT count(*) FROM {t} WHERE ticker NOT IN (SELECT ticker FROM companies)").fetchall()[0][0] if linked else 0
            out[t] = (n, int(dup), orphan)
        return out


def unfinished(store: Store) -> Path:
    """Exists while files are being loaded into the database in use, and after that was cut off: then a part is missing."""
    return store.cache / "database_unfinished"


def loaded(store: Store) -> Path:
    """Its time is when everything was loaded last. The database itself changes more often: some lists are added on their own."""
    return store.cache / "database_loaded"


def early_marker(store: Store) -> Path:
    """Exists while the database was built from an unfinished full download.

    Companies get their ticker from the newest price file, so once every file is there
    the database is built again, to end up the same as if it had been built only then."""
    return store.cache / "database_built_early"


def sync_announcements(store: Store) -> int | None:
    """Only the announcements table, for the 5-minute job. The first full load is left to `sync`."""
    if early_marker(store).exists():
        return None
    return _sync_part(store, "announcements", lambda d: [d._load(f"filings/{x.lower()}_announcements", lambda _, x=x: d.load_announcements(x)) for x in ("NSE", "BSE")])


def sync_nse_ir(store: Store) -> int | None:
    return _sync_part(store, "nse_ir_announcements", lambda d: d._load("nse_ir", lambda _: d.load_nse_ir(), whole=True))


def sync_more(store: Store) -> int | None:
    """What hedgedelta.more fetched, without touching anything else."""
    return _sync_part(store, "announcement_summaries", more.load_all)


def _sync_part(store: Store, table: str, load) -> int | None:
    """Load one kind of file into the database as it is."""
    path = store.root / "market.duckdb"
    if not path.exists():
        return None
    try:
        d = Database(store)
    except duckdb.IOException as e:
        if not system.in_use(e):
            raise
        log.warning("market.duckdb is open in another program; it will be updated on the next run")
        return None
    if not d.current_layout():  # `sync` builds it again tonight
        d.con.close()
        return None
    try:
        load(d)
    finally:
        d.con.close()
    n = d.added.get(table, 0)
    if n:
        log.info("database: %s +%d", table, n)
    return n


def room(path: Path) -> bool:
    """Building takes a new copy with gaps and one without, beside the one in use."""
    return shutil.disk_usage(path.parent).free > 2.5 * path.stat().st_size + 1e9


def sync(store: Store, rebuild: bool = False) -> dict[str, int] | None:
    """Bring market.duckdb up to date. Returns rows added per table (None if it is in use)."""
    path = store.root / "market.duckdb"
    if rebuild and path.exists() and not room(path):
        log.warning("too little disk space to build the database again; adding the new files to it instead")
        rebuild = False
    try:
        if path.exists() and not rebuild:
            d = Database(store)
            if d.current_layout() and not d.renamed():
                unfinished(store).touch()  # stays there if this is cut off
                added = d.load_all()
                d.con.close()
                unfinished(store).unlink(missing_ok=True)
                loaded(store).touch()
                log.info("database: %s", ", ".join(f"{t} +{n}" for t, n in added.items() if n) or "nothing new")
                return added
            d.con.close()
            if not room(path):
                log.warning("the database should be built again, but there is too little disk space; kept as it is")
                return {}
            log.info("a ticker or the layout changed: rebuilding the database")
        new = path.with_suffix(".building")
        new.unlink(missing_ok=True)
        d = Database(store, new)
        added = d.load_all()
        small = path.with_suffix(".compact")
        try:  # how large a loose build gets: the next build's percentage in the terminal is measured against it (background.py)
            (store.cache / "last_build_size").write_text(str(new.stat().st_size))
        except OSError:
            pass
        d.compact_to(small)
        d.con.close()
        new.unlink()
        system.replace(small, path)
        unfinished(store).unlink(missing_ok=True)
        loaded(store).touch()
        log.info("database built: %s", ", ".join(f"{t} {n}" for t, n in added.items()))
        return added
    except PermissionError:  # Windows: someone is reading the old one
        log.warning("market.duckdb is open in another program; it will be updated on the next run")
        return None
    except duckdb.IOException as e:
        if not system.in_use(e):
            raise
        log.warning("market.duckdb is open in another program; it will be updated on the next run")
        return None
