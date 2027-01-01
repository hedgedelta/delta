"""Tables worked out from the others, for research: one query instead of five, and fast.

  returns           one row per share and day, for the whole market, stored by date
  latest            one row per share: price, year high and low, size, results, holding
  trading_calendar  the days NSE and BSE were open
  prices, fundamentals, events   the same data under simple names (views, they take no space)

`refresh` works them out again and writes only the rows that changed, so a daily update stays small."""
from __future__ import annotations

TYPES = "('Equity', 'ETF', 'REIT', 'InvIT', 'Partly paid')"

SCHEMA = """
CREATE TABLE IF NOT EXISTS returns (
  date DATE NOT NULL, ticker VARCHAR NOT NULL, close DOUBLE, adj_close DOUBLE, ret FLOAT, gap_days SMALLINT, turnover BIGINT);
CREATE TABLE IF NOT EXISTS trading_calendar (date DATE PRIMARY KEY, nse BOOLEAN, bse BOOLEAN, month_end BOOLEAN);
CREATE TABLE IF NOT EXISTS latest (
  ticker VARCHAR PRIMARY KEY, company_name VARCHAR, instrument_type VARCHAR, sector VARCHAR, date DATE, close DOUBLE, ret_1d DOUBLE, ret_1m DOUBLE, ret_1y DOUBLE,
  high_52w DOUBLE, low_52w DOUBLE, avg_turnover_1m DOUBLE, market_cap DOUBLE, results_to DATE, revenue_12m DOUBLE, net_profit_12m DOUBLE, pe DOUBLE, promoter_pct DOUBLE);
CREATE OR REPLACE VIEW prices AS
  SELECT ticker, exchange, date, open * adj_factor AS open, high * adj_factor AS high, low * adj_factor AS low, adj_close AS close, adj_volume AS volume, turnover,
         deliv_pct, total_return_close, close AS traded_close FROM daily_prices_adjusted;
CREATE OR REPLACE VIEW fundamentals AS
  SELECT ticker, period_end, months, filed_at AS known_from, * EXCLUDE (ticker, period_end, months, filed_at, source_file) FROM financial_statements
  QUALIFY row_number() OVER (PARTITION BY ticker, period_end, months ORDER BY nature = 'Consolidated' DESC) = 1;
CREATE OR REPLACE VIEW events AS
  SELECT ticker, deal_date::TIMESTAMP AS event_time, deal_type || ' deal' AS kind, concat_ws(' ', client_name, side, format('{:,}', quantity), 'at', price) AS what, NULL::VARCHAR AS link FROM deals
  UNION ALL SELECT ticker, ex_date::TIMESTAMP, 'ex-date', subject, NULL FROM corporate_actions
  UNION ALL SELECT ticker, coalesce(filed_at, period_end), 'results', concat_ws(' ', nature, months, 'months to', period_end), NULL FROM financial_statements
  UNION ALL SELECT ticker, announced_at, 'filing', subject, attachment_url FROM announcements
  UNION ALL SELECT ticker, filed_at, lower(category), title, coalesce(link, xbrl_url) FROM corporate_filings;
"""
KEYS = {"returns": "date, ticker", "trading_calendar": "date", "latest": "ticker"}

# One exchange per share and day: NSE, and BSE for the years before or after its time on NSE. Mixing them day by day would give wrong returns.
RETURNS = f"""
WITH k AS (SELECT ticker, min(date) FILTER (exchange = 'NSE') AS since, max(date) FILTER (exchange = 'NSE') AS until FROM daily_prices GROUP BY 1),
x AS (SELECT p.* FROM daily_prices_adjusted p JOIN k USING (ticker) JOIN companies c USING (ticker)
      WHERE c.instrument_type IN {TYPES} AND p.close > 0 AND (p.exchange = 'NSE' OR since IS NULL OR p.date < since OR p.date > until))
SELECT date, ticker, close, adj_close, (total_return_close / lag(total_return_close) OVER w - 1)::FLOAT AS ret,
       least(date - lag(date) OVER w, 32767)::SMALLINT AS gap_days, round(turnover)::BIGINT AS turnover FROM x WINDOW w AS (PARTITION BY ticker ORDER BY date)"""

CALENDAR = """
WITH d AS (SELECT date, bool_or(exchange = 'NSE') AS nse, bool_or(exchange = 'BSE') AS bse FROM daily_prices GROUP BY 1)
SELECT *, date_trunc('month', lead(date) OVER (ORDER BY date)) > date_trunc('month', date) AS month_end FROM d"""

# Shares = paid-up capital / face value, at the last results, corrected for later splits and bonuses. Needs both numbers from the same filing.
LATEST = """
WITH top AS (SELECT max(date) AS day FROM returns),
px AS (SELECT r.ticker, max(date) AS date, arg_max(close, date) AS close, arg_max(adj_close, date) AS adj, arg_max(ret, date) AS ret_1d,
        exp(sum(ln(1 + ret)) FILTER (ret > -1 AND date > day - INTERVAL 1 MONTH)) - 1 AS ret_1m,
        exp(sum(ln(1 + ret)) FILTER (ret > -1 AND date > day - INTERVAL 1 YEAR)) - 1 AS ret_1y,
        min(date) AS first, avg(turnover) FILTER (date > day - INTERVAL 1 MONTH) AS avg_turnover_1m
      FROM returns r, top WHERE date > day - INTERVAL 13 MONTH GROUP BY 1, day),
hl AS (SELECT p.ticker, max(high * adj_factor) AS high_52w, min(low * adj_factor) FILTER (low > 0) AS low_52w FROM daily_prices_adjusted p, top
       WHERE date > day - INTERVAL 1 YEAR AND ticker IN (SELECT ticker FROM px) GROUP BY 1),
q AS (SELECT ticker, nature, period_end, revenue, net_profit, row_number() OVER (PARTITION BY ticker, nature ORDER BY period_end DESC) AS n FROM financial_statements WHERE months = 3),
year AS (SELECT ticker, nature, max(period_end) AS results_to, sum(revenue) AS revenue_12m, sum(net_profit) AS net_profit_12m, count(net_profit) AS quarters FROM q WHERE n <= 4
         GROUP BY 1, 2 HAVING count(*) = 4 AND max(period_end) - min(period_end) < 300 QUALIFY row_number() OVER (PARTITION BY ticker ORDER BY max(period_end) DESC, nature = 'Consolidated' DESC) = 1),
face AS (SELECT source_file, any_value(value) AS face FROM financial_facts WHERE element = 'FaceValueOfEquityShareCapital' AND value > 0 GROUP BY 1),
sh AS (SELECT s.ticker, s.period_end, s.paid_up_equity / coalesce(f.face, c.face_value) AS shares FROM financial_statements s LEFT JOIN face f USING (source_file) JOIN companies c USING (ticker)
         WHERE s.paid_up_equity > 0 AND coalesce(f.face, c.face_value) > 0
         AND (s.eps_basic IS NULL AND s.source_file LIKE 'INTEGRATED_FILING_%I_%'  -- insurers give no earnings per share and no face value: the listed face value
              OR s.paid_up_equity / f.face / nullif(s.net_profit / nullif(s.eps_basic, 0), 0) BETWEEN 0.5 AND 2)  -- some filings give a wrong unit
       QUALIFY row_number() OVER (PARTITION BY ticker ORDER BY period_end DESC, nature = 'Consolidated' DESC, months) = 1),
now AS (SELECT sh.ticker, shares / coalesce(arg_min(a.split_bonus_factor, a.ex_date) FILTER (a.ex_date > sh.period_end), 1) AS shares
        FROM sh LEFT JOIN price_adjustments a ON a.ticker = sh.ticker AND a.exchange = (SELECT min(b.exchange) FROM price_adjustments b WHERE b.ticker = sh.ticker) GROUP BY sh.ticker, shares),
hold AS (SELECT ticker, arg_max(promoter_pct, period_date) AS promoter_pct FROM shareholding GROUP BY 1)
SELECT px.ticker, c.company_name, c.instrument_type, c.sector, px.date, px.close, ret_1d, ret_1m, if(first <= day - INTERVAL 1 YEAR, ret_1y, NULL) AS ret_1y, high_52w, low_52w, avg_turnover_1m,
       close * if(shares < 2e11, shares, NULL) AS market_cap, results_to, revenue_12m, if(quarters = 4, net_profit_12m, NULL) AS net_profit_12m,
       if(quarters = 4 AND net_profit_12m > 0, close * if(shares < 2e11, shares, NULL) / net_profit_12m, NULL) AS pe, promoter_pct
FROM px CROSS JOIN top JOIN companies c USING (ticker) LEFT JOIN hl USING (ticker) LEFT JOIN year USING (ticker) LEFT JOIN now USING (ticker) LEFT JOIN hold USING (ticker)"""


# Insurers file in their own taxonomy (life: LI, general: GI); statements loaded before it was known lack revenue, profit and capital,
# and those of general insurers are missing. Filled from their facts: a cheap step that changes nothing once done.
_INS = """(SELECT ticker, coalesce(any_value(nature), 'Standalone') AS nature, source_file, period_end, round(date_diff('day', period_start, period_end) / 30.4)::INTEGER AS months,
        coalesce(max(value) FILTER (element = 'NetPremiumIncome'), max(value) FILTER (element = 'PremiumEarned')) AS revenue,
        coalesce(max(value) FILTER (element = 'ProfitLossAfterTaxAndExtraordinaryItems'), max(value) FILTER (element = 'ProfitLossAfterTax')) AS net_profit,
        coalesce(max(value) FILTER (element = 'ProfitLossBeforeTax'), max(value) FILTER (element = 'ProfitOrLossBeforeTax')) AS pbt,
        max(value) FILTER (element = 'Income') AS total_income
      FROM financial_facts WHERE (source_file LIKE 'INTEGRATED_FILING_LI_%' OR source_file LIKE 'INTEGRATED_FILING_GI_%') AND dimensions IS NULL
        AND period_start IS NOT NULL AND value IS NOT NULL GROUP BY ticker, source_file, period_start, period_end) x
  LEFT JOIN (SELECT source_file, period_end, coalesce(max(value) FILTER (element = 'PaidUpEquityShareCapital'), max(value) FILTER (element = 'PaidUpEquityCapital')) AS paid
      FROM financial_facts WHERE (source_file LIKE 'INTEGRATED_FILING_LI_%' OR source_file LIKE 'INTEGRATED_FILING_GI_%') AND dimensions IS NULL AND period_start IS NULL GROUP BY ALL) k
  USING (source_file, period_end)"""
INSURERS = [f"""
UPDATE financial_statements s SET revenue = coalesce(s.revenue, y.revenue), net_profit = coalesce(s.net_profit, y.net_profit),
       profit_before_tax = coalesce(s.profit_before_tax, y.pbt), paid_up_equity = coalesce(s.paid_up_equity, y.paid)
FROM (SELECT * FROM {_INS}) y
WHERE s.source_file = y.source_file AND s.period_end = y.period_end AND s.months = y.months
  AND (s.revenue IS NULL AND y.revenue IS NOT NULL OR s.net_profit IS NULL AND y.net_profit IS NOT NULL OR s.paid_up_equity IS NULL AND y.paid IS NOT NULL)""",
f"""
INSERT INTO financial_statements BY NAME
SELECT ticker, nature, period_end, months, source_file, try_strptime(regexp_extract(source_file, '_(\\d{{14}})[_.]', 1), '%d%m%Y%H%M%S') AS filed_at,
       revenue, total_income, net_profit, pbt AS profit_before_tax, paid AS paid_up_equity
FROM {_INS}
WHERE coalesce(revenue, net_profit) IS NOT NULL AND months IN (3, 6, 9, 12)
QUALIFY row_number() OVER (PARTITION BY ticker, nature, period_end, months ORDER BY source_file DESC) = 1
ON CONFLICT DO NOTHING"""]


def refresh(con, prices: bool) -> None:
    """Bring the tables in line. `prices`: prices, dividends or splits changed too."""
    for sql in INSURERS:
        con.execute(sql)
    for table, sql in (("returns", RETURNS), ("trading_calendar", CALENDAR), ("latest", LATEST)):
        if not prices and table != "latest":
            continue
        key = KEYS[table]
        if not con.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchall():
            con.execute(f"INSERT INTO {table} BY NAME {sql} ORDER BY {key}")
            continue
        # Only what differs, so that the file does not grow. Two steps: a key just deleted can be used again only in the next
        # transaction. If the second step is cut off, the next refresh sees the missing rows and adds them.
        cols = ", ".join(r[0] for r in con.execute(f"DESCRIBE {table}").fetchall())
        con.execute(f"CREATE OR REPLACE TEMP TABLE now_ AS SELECT {cols} FROM ({sql})")
        con.execute(f"CREATE OR REPLACE TEMP TABLE same_ AS SELECT {key} FROM (SELECT * FROM now_ INTERSECT SELECT * FROM {table})")
        con.execute(f"DELETE FROM {table} t WHERE NOT EXISTS (SELECT 1 FROM same_ s WHERE {' AND '.join(f's.{k} = t.{k}' for k in key.split(', '))})")
        con.execute(f"INSERT INTO {table} BY NAME SELECT * FROM now_ ANTI JOIN same_ USING ({key}) ORDER BY {key}")
        con.execute("DROP TABLE now_")
        con.execute("DROP TABLE same_")
