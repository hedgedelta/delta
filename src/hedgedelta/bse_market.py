"""BSE as a whole: delivery, notices, margin trading, short selling, indices, bond trades, derivatives and the list of XBRL filings (pack E of extra.py).

Only lists and numbers come here; the papers behind the links stay at BSE. What delta has from elsewhere is left out: of the bond trades only BSE's own,
and of the filings not the kinds that other tables hold. Files: data/bse_*/<year>/<month>.parquet, indices data/bse_indices/<index>.parquet."""
from __future__ import annotations

import io
import logging
import time
import zipfile
from datetime import date, timedelta

from .clients import Clients
from .more import NoAnswer, bse, key, link, num, table, text, when
from .storage import Store, read_rows, timed
from .system import Later

pd = Later("pandas")
log = logging.getLogger("hedgedelta.extra")
SITE = "https://www.bseindia.com"
ELSEWHERE = {1, 2, 6, 7, 9, 10, 14, 15, 17, 21, 22, 23, 43, 44}  # insiders, secretarial, votes, annual reports, complaints, related parties, ratings, buy-backs, SAST, results, shareholding, BRSR, governance
BY_WEEK = {3, 4, 5, 8, 16, 18, 19, 20}  # BSE answers these for a week at most
WHOLE_LIST = 45  # this one ignores the dates and always sends everything
_kept: dict = {}


def _get(c: Clients, path: str) -> bytes:
    from .extra import NoFile

    time.sleep(0.25)
    r = c.bse.session.get(SITE + path, timeout=90)
    if r.status_code == 404 or r.ok and r.content.lstrip(b"\xef\xbb\xbf \r\n")[:1] == b"<":  # its page for "not found"
        raise NoFile(path)
    r.raise_for_status()
    return r.content


def _csv(raw: bytes, **kw) -> pd.DataFrame:
    from .extra import _csv as read

    return read(raw, index_col=False, **kw)


def _n(s) -> pd.Series:
    return pd.to_numeric(s.astype("string").str.replace(",", "").str.strip(), errors="coerce")


def _whole(s) -> pd.Series:
    return _n(s).round().astype("Int64")


# --------------------------------------------------------------------------- one day
def delivery_day(c, d):
    r = _csv(_get(c, f"/BSEDATA/gross/{d:%Y}/SCBSEALL{d:%d%m}.zip"), sep="|")
    r.columns = [x.replace("`", "'") for x in r.columns]  # 25 April 2024
    day = pd.to_datetime(r["DATE"].str.strip(), format="%d%m%Y", errors="coerce")
    r = r[day.dt.date.eq(d)]
    return pd.DataFrame({"code": r["SCRIP CODE"].str.strip(), "date": d, "delivered": _whole(r["DELIVERY QTY"]), "delivered_value": _n(r["DELIVERY VAL"]), "traded": _whole(r["DAY'S VOLUME"]),
                         "delivered_pct": _n(r["DELV. PER."]).astype("float32")}).drop_duplicates("code")


def margin_day(c, d):
    lines = _get(c, f"/downloads/Margin/MarginTrading_{d:%d%m%Y}.csv").decode("latin-1").splitlines()
    at = next((i for i, x in enumerate(lines) if x.startswith("Name,ISIN")), None)
    if at is None:
        raise ValueError(f"margin trading {d}: an unknown file")
    r = _csv("\n".join(lines[at:]).encode("latin-1")).iloc[:, :4]
    r.columns = ["name", "isin", "shares", "amount"]
    r = r[r["isin"].astype("string").str.match(r"^IN[A-Z0-9]{10}$", na=False)]
    return pd.DataFrame({"isin": r["isin"], "name": r["name"], "date": d, "financed_shares": _whole(r["shares"]), "financed_lakh": _n(r["amount"])}).drop_duplicates("isin")


EQUITY = ["Market Summary Date", "Session ID", "Series ID", "Series Code", "Product Type", "Product Code", "Asset Code", "Expiry Date", "Strike Price", "Option Type (Call/Put)", "Previous Close Price", "Open Price",
          "High Price", "Low Price", "Close Price", "Total Traded Quantity", "Total Traded Value (in Thousands)(absolute)", "Average Traded Price", "No. of Trades", "Filler1", "Filler2", "Open Interest", "Underlying Asset Close Price"]
SEGMENTS = {"equity": ("/download/BhavCopy/Derivative/", "FO"), "currency": ("/bsedata/CIML_bhavcopy/", "CD"), "commodity": ("/download/BhavCopy/Commodity/Csv/", "CO")}
NUMBERS = ("open", "high", "low", "close", "settle", "underlying_price")
COUNTS = ("volume", "oi", "oi_change", "trades")


def _contracts(r, segment, d, symbol, name, kind, expiry, strike, money, **n) -> pd.DataFrame:
    empty = pd.Series(pd.NA, index=r.index, dtype="string")
    kind = r[kind].astype("string").str.strip().str.upper().str[:2]
    df = pd.DataFrame({"segment": segment, "symbol": r[symbol].astype("string").str.strip(), "contract": r[name].astype("string").str.strip() if name else empty, "kind": kind.where(kind.isin(["CE", "PE"]), "FUT"),
                       "expiry": pd.to_datetime(r[expiry].astype("string").str.strip(), format="mixed", dayfirst=not str(r[expiry].iloc[0] if len(r) else "").startswith("20"), errors="coerce"),
                       "strike": _n(r[strike]).fillna(0), "date": d, **{k: _n(r[n[k]]) if k in n else _n(empty) for k in NUMBERS}, **{k: _whole(r[n[k]]) if k in n else _whole(empty) for k in COUNTS}, "turnover": money})
    return df[df["symbol"].notna() & df["expiry"].notna() & (df["volume"].fillna(0) + df["oi"].fillna(0) > 0)]  # others have only a computed price


def derivatives_day(c, d):
    from .extra import NoFile

    out = []
    for segment, (folder, code) in SEGMENTS.items():
        try:
            if d >= date(2024, 1, 1):
                r = _csv(_get(c, f"{folder}BhavCopy_BSE_{code}_0_0_0_{d:%Y%m%d}_F_0000.CSV"))
                out.append(_contracts(r, segment, d, "TckrSymb", "FinInstrmNm", "OptnTp", "XpryDt", "StrkPric", _n(r["TtlTrfVal"]), open="OpnPric", high="HghPric", low="LwPric", close="ClsPric", settle="SttlmPric",
                                      underlying_price="UndrlygPric", volume="TtlTradgVol", oi="OpnIntrst", oi_change="ChngInOpnIntrst", trades="TtlNbOfTxsExctd"))
            elif segment == "equity":
                raw = _get(c, f"{folder}MS_{d:%Y%m%d}-01.csv")
                r = _csv(raw)
                if len(r.columns) == len(EQUITY) and "Asset Code" not in r.columns:  # a few days have no line with the names
                    r = _csv(raw, header=None, names=EQUITY)
                out.append(_contracts(r, segment, d, "Asset Code", "Series Code", "Option Type (Call/Put)", "Expiry Date", "Strike Price", _n(r["Total Traded Value (in Thousands)(absolute)"]) * 1e3, open="Open Price", high="High Price",
                                      low="Low Price", close="Close Price", underlying_price="Underlying Asset Close Price", volume="Total Traded Quantity", oi="Open Interest", trades="No. of Trades"))
            elif segment == "currency":
                r = _csv(_get(c, f"{folder}BFX_MS2_{d:%Y%m%d}.csv"))
                r = r[r["Symbol"].notna()]
                out.append(_contracts(r, segment, d, "Symbol", None, "Option Type", "Last Trading Date", "Strike Price", _n(r["Total Traded Value (in lakhs)"]) * 1e5, open="Contract Open Price", high="Contract High Price",
                                      low="Contract Low Price", close="Contract Close Price", settle="Contract Settlement Price", underlying_price="Contract Underlying Price", volume="Total Traded Quantity", oi="Open Interest", oi_change="Change in Open Interest"))
        except NoFile:
            continue
    if not out:
        raise NoFile(str(d))
    return pd.concat(out, ignore_index=True).drop_duplicates(["segment", "symbol", "contract", "kind", "expiry", "strike"])


# --------------------------------------------------------------------------- one month
def _month(k: str) -> tuple[date, date]:
    s = date(int(k[:4]), int(k[4:]), 1)
    return s, min((s + timedelta(days=32)).replace(day=1) - timedelta(days=1), date.today())


def _parts(s: date, e: date, days: int):
    while s <= e:
        yield s, min(s + timedelta(days=days - 1), e)
        s += timedelta(days=days)


def _add(store: Store, name: str, k: str, rows: list[dict]) -> int:
    """New rows to the file of the month; those that are there keep their place and time."""
    from .extra import _write

    if not rows:
        return 0
    p = store.root / name / k[:4] / f"{k}.parquet"
    new = timed(pd.DataFrame(rows).drop_duplicates("id"))
    old = read_rows(p) if p.exists() else None
    both = new if old is None else pd.concat([old, new], ignore_index=True).drop_duplicates("id")
    if old is None or len(both) > len(old):
        _write(both.sort_values("id"), p)
    return len(both) - (0 if old is None else len(old))


def notices(c, store, k):
    s, e = _month(k)
    rows = table(bse(c, "getDataAdvance_New", strTxtNoticeNo="", strTxtDate=str(s), strTxtTodate=str(e), strScripcode="", strDep="", strSegment="", subject="", category="", containgtext=""))
    rows = [dict(id=str(r["Notice_No"]), date=when(r["Notice_Date"], True), subject=text(r.get("Subject")), segment=text(r.get("Segment_Name")), category=text(r.get("category_name")),
                                               department=text(r.get("Dept_Name")), code=text(r.get("Scrip_cd")), link=link(r.get("FileName"))) for r in rows]
    own = {r["date"][:4] + r["date"][5:7] for r in rows if r["date"]}  # BSE sends a few of other months along
    return sum(_add(store, "bse_notices", m, [r for r in rows if r["date"] and r["date"][:4] + r["date"][5:7] == m]) for m in own)


def short(c, store, k):
    s, e = _month(k)
    rows = table(bse(c, "ShortSell_ng", codes="", dtFromDates=f"{s:%d/%m/%Y}", dtToDates=f"{e:%d/%m/%Y}", flag="1"))
    return _add(store, "bse_short", k, [dict(id=key(r["TRADING_DATE"], r.get("Scrip ID") or r.get("SHORT_NAME")), date=when(r["TRADING_DATE"], True), symbol=text(r.get("Scrip ID")), name=text(r.get("SHORT_NAME")), quantity=num(r["QUANTITY"]))
                                       for r in rows if r.get("Scrip ID") or r.get("SHORT_NAME")])


def bonds(c, store, k):
    n = 0
    for s, e in _parts(*_month(k), 8):
        rows = table(bse(c, "Mkt_Debt_Trade_SecondaryMarket_beta", EXCHANGE_FLAG="BSE", ISIN="", IsSearch="1", FromDate=f"{s:%d/%m/%Y}", ToDate=f"{e:%d/%m/%Y}"))
        n += _add(store, "bse_bonds", k, [dict(id=key(r["TRADE_DATE"], r["ISIN"]), date=when(r["TRADE_DATE"], True), isin=text(r["ISIN"]), issuer_name=text(r["ISSUERNAME"]), bond=text(r["IssueDescription"]), coupon_pct=num(r["COUPEN"]),
                                               maturity=when(r["MATURITYDATE"], True), credit_rating=text(r.get("CREDIT_RATING")), trades=num(r["Nooftrades"]), value_lakh=num(r["TRADEVALUE"]), last_price=num(r.get("LASTTRADEPRICE")),
                                               average_price=num(r.get("AVGWEIGHTEDPRICE")), average_yield=num(r.get("AVGWEIGHTEDYIELD")), remarks=text(r.get("Remarks"))) for r in rows if r.get("EXCHANGE_FLAG") == "BSE"])
    return n


def filings(c, store, k):
    """The list of the filings that companies sent as data files: what kind, whose, when, and the links."""
    if "kinds" not in _kept:
        _kept["kinds"] = [(int(r["id"]), text(r["xbrl_description"])) for r in table(bse(c, "GetCorXbrlDropdown_ng"))]
    s, e = _month(k)
    rows, bad = [], []
    for flag, what in _kept["kinds"]:
        if flag in ELSEWHERE:
            continue
        for a, b in _parts(s, e, 7) if flag in BY_WEEK else [(s, e)]:
            try:
                if flag == WHOLE_LIST:
                    if flag not in _kept:
                        _kept[flag] = table(bse(c, "GetCorXbrlDetails_ng", Flag=flag, scripcode="", fromdate=f"{a:%Y/%m/%d}", todate=f"{b:%Y/%m/%d}"))
                    got = _kept[flag]
                else:
                    got = table(bse(c, "GetCorXbrlDetails_ng", Flag=flag, scripcode="", fromdate=f"{a:%Y/%m/%d}", todate=f"{b:%Y/%m/%d}"))
            except NoAnswer as x:
                bad.append(f"{what}: {x}")
                continue
            for r in got:
                r = {n.replace(" ", ""): v for n, v in r.items()}
                at, paper, data = when(r.get("xbrldate")) or when(r.get("attachmentdate")), link(r.get("attachments")), link(r.get("xbrlurl"))
                if (paper or data) and r.get("scripcode") and at and (flag != WHOLE_LIST or at[:7] == f"{s:%Y-%m}"):
                    rows.append(dict(id=key(flag, r["scripcode"], paper, data), code=str(r["scripcode"]), company_name=text(r.get("companyname")), kind=what, year=text(r.get("yr")), filed_at=at, link=paper, data_link=data))
    n = _add(store, "bse_filings", k, rows)
    if bad:
        raise NoAnswer("; ".join(bad)[:300])
    return n


# --------------------------------------------------------------------------- indices
def index_codes(c: Clients) -> dict[str, str]:
    return {r["Indx_cd"].strip(): r["shortalias"].strip() for r in table(bse(c, "FillddlIndex", fmdt="", todt=""))}


def index(c, store, code, since: date = date(1979, 1, 1)):
    from .extra import _write

    if "indices" not in _kept:
        _kept["indices"] = index_codes(c)
    rows = table(bse(c, "IndexArchDailyPAR", fmdt=f"{since:%d/%m/%Y}", todt=f"{date.today():%d/%m/%Y}", index=code, period="D"))
    if not rows:
        return 0
    r = pd.DataFrame(rows)
    if not {"tdate", "I_close"} <= set(r.columns):  # BSE lists the index but has no levels of it
        return 0
    df = pd.DataFrame({"code": code, "index_name": _kept["indices"].get(code, code), "date": pd.to_datetime(r["tdate"]).dt.date, **{k: _n(r[v]).replace(0, float("nan")) for k, v in
                      (("open", "I_open"), ("high", "I_high"), ("low", "I_low"), ("close", "I_close"), ("pe", "I_pe"), ("pb", "I_pb"), ("div_yield", "I_yl"))}, "turnover_cr": _n(r["Turnover"])})
    p = store.root / "bse_indices" / f"{code.strip()}.parquet"
    old = read_rows(p) if p.exists() else None
    both = timed(df) if old is None else pd.concat([old, timed(df)], ignore_index=True)
    both["date"] = pd.to_datetime(both["date"])
    both = both[both["close"].notna()].drop_duplicates("date").sort_values("date")
    if old is None or len(both) > len(old):
        _write(both, p)
    return len(both) - (0 if old is None else len(old))


def codes_for_queue(store: Store) -> list[str]:
    c = Clients(store.cache)
    try:
        return list(index_codes(c))
    finally:
        c.close()


def follow(c: Clients, store: Store) -> int:
    """For the evening update: the latest of the parts that have been collected."""
    n, bad = 0, []
    now = {f"{d:%Y%m}" for d in (date.today(), date.today() - timedelta(days=7))}
    for name, fn in MONTHLY.items():
        if (store.root / name).exists():
            for k in sorted(now):
                try:
                    if name == "bse_filings":
                        _kept.clear()
                    n += fn(c, store, k)
                except NoAnswer as e:
                    bad.append(str(e))
    if (store.root / "bse_indices").exists():
        _kept.clear()
        for code in index_codes(c):
            try:
                n += index(c, store, code, date.today() - timedelta(days=20))
            except NoAnswer as e:
                bad.append(str(e))
    if bad:
        raise NoAnswer("; ".join(bad)[:300])
    return n


MONTHLY = {"bse_notices": notices, "bse_short": short, "bse_bonds": bonds, "bse_filings": filings}
DAILY = {"bse_delivery": (delivery_day, date(2018, 1, 1), ["code", "date"]), "bse_margin": (margin_day, date(2025, 10, 6), ["isin", "date"]),
         "bse_derivatives": (derivatives_day, date(2017, 7, 1), ["segment", "symbol", "kind", "expiry", "strike", "date"])}

# --------------------------------------------------------------------------- the database
# folder: (table, columns, key, what it is, the code by which a company is found, date column, about MB saved)
TABLES = {
    "bse_delivery": ("bse_delivery", "code VARCHAR, date DATE, delivered BIGINT, delivered_value DOUBLE, traded BIGINT, delivered_pct FLOAT", "code, date", "shares delivered per day, on BSE", "bse", "date"),
    "bse_notices": ("bse_notices", "id VARCHAR, date DATE, subject VARCHAR, segment VARCHAR, category VARCHAR, department VARCHAR, code VARCHAR, link VARCHAR", "id", "BSE's notices and circulars", "bse", "date"),
    "bse_margin": ("bse_margin_trading", "isin VARCHAR, name VARCHAR, date DATE, financed_shares BIGINT, financed_lakh DOUBLE", "isin, date", "shares bought with borrowed money", "isin", "date"),
    "bse_short": ("bse_short_selling", "id VARCHAR, symbol VARCHAR, name VARCHAR, date DATE, quantity BIGINT", "id", "shares sold short, on BSE", "symbol", "date"),
    "bse_indices": ("bse_index_prices", "code VARCHAR, index_name VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, pe DOUBLE, pb DOUBLE, div_yield DOUBLE, turnover_cr DOUBLE", "code, date", "SENSEX and BSE's other indices", None, "date"),
    "bse_bonds": ("bse_bond_trades", "id VARCHAR, isin VARCHAR, date DATE, issuer_name VARCHAR, bond VARCHAR, coupon_pct DOUBLE, maturity DATE, credit_rating VARCHAR, trades INTEGER, value_lakh DOUBLE, last_price DOUBLE, average_price DOUBLE, average_yield DOUBLE, remarks VARCHAR", "id", "bond trades reported on BSE", "issuer", "date"),
    "bse_derivatives": ("bse_derivatives", "segment VARCHAR, symbol VARCHAR, contract VARCHAR, kind VARCHAR, expiry DATE, strike DOUBLE, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, settle DOUBLE, underlying_price DOUBLE, volume BIGINT, oi BIGINT, oi_change BIGINT, trades BIGINT, turnover DOUBLE",
                        "segment, symbol, contract, kind, expiry, strike, date", "BSE futures and options", "symbol", "date"),
    "bse_filings": ("bse_filings", "id VARCHAR, code VARCHAR, company_name VARCHAR, kind VARCHAR, year VARCHAR, filed_at TIMESTAMP, link VARCHAR, data_link VARCHAR", "id", "data filings (XBRL) with links", "bse", "filed_at"),
}
SCHEMA = "".join(f"CREATE TABLE IF NOT EXISTS {t} (ticker VARCHAR, {cols}, fetched_at TIMESTAMP_NS, fetched_approx BOOLEAN);\n" for t, cols, *_ in TABLES.values())
KEYS = {t: k for t, _, k, *_ in TABLES.values()}
ORDER = {t: f"{d}, {k}" if d not in k else k for t, _, k, _, _, d in TABLES.values()}
FIND = {
    "bse": "LEFT JOIN company_ids n ON n.id_type = 'bse_code' AND n.id = src.code",
    "isin": "LEFT JOIN company_ids n ON n.id_type = 'isin' AND n.id = src.isin",
    "symbol": "LEFT JOIN company_ids n ON n.id_type = 'nse_symbol' AND n.id = src.symbol",
    "issuer": "LEFT JOIN (SELECT left(id, 7) AS k, min(ticker) AS ticker FROM company_ids WHERE id_type = 'isin' AND id LIKE 'INE%' AND substr(id, 8, 2) = '01' GROUP BY 1) n ON n.k = left(src.isin, 7)",
    None: "LEFT JOIN (SELECT NULL::VARCHAR AS ticker WHERE false) n ON true",
}


def load_all(d) -> None:
    for folder, (t, cols, k, _, by, day) in TABLES.items():
        names = [x.split()[0:2] for x in cols.split(", ")]
        pick = ", ".join(f"try_cast(src.{n} AS {kind}) AS {n}" for n, kind in names)
        select = f"SELECT n.ticker, {pick}, src.fetched_at, src.fetched_approx FROM src {FIND[by]}"
        each = "code" if folder == "bse_indices" else f"date_trunc('month', {day})"
        d._load(folder, lambda _, t=t, select=select, each=each: d.load_market(t, select, each), batch=12)
