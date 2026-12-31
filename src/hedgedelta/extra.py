"""Packs A, B and C: older history and other markets, after the full download. `python -m hedgedelta.extra` waits for it and then works through them.

One item at a time, at the same polite speed as everything else. What is done is noted, so it can stop at any point and go on later.
It pauses by itself while the disk is nearly full. Scheduled updates leave the work to it meanwhile: it runs the evening update itself."""
from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import time
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

os.environ.setdefault("TQDM_DISABLE", "1")


from . import bse_extra, bse_market, corp, db, deals, more, prices, system, update
from .clients import Clients, business_days, chunks
from .storage import Store, read_rows, timed
from .system import Later

pd = Later("pandas")

log = logging.getLogger("hedgedelta.extra")
FLOOR = 5e9  # bytes that stay free on the disk
ARCHIVE = "https://nsearchives.nseindia.com"
UDIFF = date(2024, 7, 8)
END_OLD = date(2014, 12, 31)  # the full download has prices, actions and deals from 2015
STOCK_SERIES = ("EQ", "BE", "BT", "BZ")


class NoFile(Exception):
    """A holiday, or before the first file."""


def _get(c: Clients, url: str) -> bytes:
    try:
        return c.nse._transport.request(url).content
    except Exception as e:  # noqa: BLE001
        if "404" in str(e) or "unavailable" in type(e).__name__.lower():
            raise NoFile(url) from None
        raise


def _csv(raw: bytes, **kw) -> pd.DataFrame:
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            raw = z.read(z.namelist()[0])
    df = pd.read_csv(io.BytesIO(raw), dtype=str, skipinitialspace=True, encoding_errors="replace", **kw)
    df.columns = [str(x).strip() for x in df.columns]
    return df


def _f(s) -> pd.Series:
    return pd.to_numeric(s.astype("string").str.replace(",", "").str.strip(), errors="coerce")


def _i(s) -> pd.Series:
    return _f(s).round().astype("Int64")


def _d(s, fmt="mixed") -> pd.Series:
    return pd.to_datetime(s.astype("string").str.strip(), format=fmt, dayfirst=fmt == "mixed", errors="coerce").dt.date


# --------------------------------------------------------------------------- one day of each market
def index_day(c, d):
    r = _csv(_get(c, f"{ARCHIVE}/content/indices/ind_close_all_{d:%d%m%Y}.csv"))
    return pd.DataFrame({"index_name": r["Index Name"].str.strip(), "date": d, "open": _f(r["Open Index Value"]), "high": _f(r["High Index Value"]), "low": _f(r["Low Index Value"]),
                         "close": _f(r["Closing Index Value"]), "volume": _i(r["Volume"]), "turnover": _f(r["Turnover (Rs. Cr.)"]) * 1e7,
                         "pe": _f(r["P/E"]), "pb": _f(r["P/B"]), "div_yield": _f(r["Div Yield"])})


def bond_day(c, d):
    r = _csv(_get(c, f"{ARCHIVE}/archives/debt/cbm/cbm_trd{d:%Y%m%d}.csv"))
    col = lambda *w: next((r[x] for x in r.columns if all(k in x.lower() for k in w)), pd.Series(None, index=r.index, dtype="string"))  # noqa: E731
    return pd.DataFrame({"date": d, "isin": r["ISIN"].str.strip(), "last_price": _f(col("last trade price")), "turnover": _f(col("total trade value")) * 1e5,
                         "last_yield": _f(col("last trade yield")), "avg_price": _f(col("weighted", "price")), "avg_yield": _f(col("weighted", "yield"))}).dropna(subset=["isin"])


def lending_day(c, d):
    raw = _get(c, f"{ARCHIVE}/archives/slbs/bhavcopy/SLBM_BC_{d:%d%m%Y}.DAT")
    rows = [[x.strip() for x in line.split(",")] for line in raw.decode("latin-1").splitlines() if line.count(",") >= 15]
    rows = [x if x[3] != "N" else [*x[:3], "", *x[3:]] for x in rows]  # without the day of return in the first years
    r = pd.DataFrame([x[:17] for x in rows], columns=range(17), dtype="string")
    return pd.DataFrame({"symbol": r[1], "series": r[2], "date": d, "reverse_leg": _d(r[3]), "open": _f(r[6]), "high": _f(r[7]), "low": _f(r[8]), "close": _f(r[9]),
                         "quantity": _i(r[11]), "value": _f(r[12]), "trades": _i(r[16])})


def gold_day(c, d):
    r = _csv(_get(c, f"{ARCHIVE}/content/egr/BhavCopy_NSE_EG_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"))
    return pd.DataFrame({"symbol": r["TckrSymb"].str.strip(), "series": r["SctySrs"], "date": d, "isin": r["ISIN"], "open": _f(r["OpnPric"]), "high": _f(r["HghPric"]), "low": _f(r["LwPric"]),
                         "close": _f(r["ClsPric"]), "prev_close": _f(r["PrvsClsgPric"]), "volume": _i(r["TtlTradgVol"]), "turnover": _f(r["TtlTrfVal"]), "trades": _i(r["TtlNbOfTxsExctd"])})


def fno_day(c, d):
    """Futures and options. Contracts without a trade and without an open position are left out: their price is only a formula."""
    if d >= UDIFF:
        r = _csv(_get(c, f"{ARCHIVE}/content/fo/BhavCopy_NSE_FO_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"))
        n = dict(zip(("open", "high", "low", "close", "settle", "volume", "oi", "oi_change"), ("OpnPric", "HghPric", "LwPric", "ClsPric", "SttlmPric", "TtlTradgVol", "OpnIntrst", "ChngInOpnIntrst")))
        kind, symbol, expiry, strike = r["OptnTp"], r["TckrSymb"], _d(r["XpryDt"], "%Y-%m-%d"), r["StrkPric"]
        money, lot = _f(r["TtlTrfVal"]), _i(r["NewBrdLotQty"])
    else:
        r = _csv(_get(c, f"{ARCHIVE}/content/historical/DERIVATIVES/{d:%Y}/{f'{d:%b}'.upper()}/fo{f'{d:%d%b%Y}'.upper()}bhav.csv.zip"))
        n = dict(zip(("open", "high", "low", "close", "settle", "volume", "oi", "oi_change"), ("OPEN", "HIGH", "LOW", "CLOSE", "SETTLE_PR", "CONTRACTS", "OPEN_INT", "CHG_IN_OI")))
        kind, symbol, expiry, strike = r["OPTION_TYP"] if "OPTION_TYP" in r else r["OPTIONTYPE"], r["SYMBOL"], _d(r["EXPIRY_DT"]), r["STRIKE_PR"]
        money, lot = _f(r["VAL_INLAKH"]) * 1e5, pd.Series(pd.NA, index=r.index, dtype="Int64")
    kind = kind.astype("string").str.strip().str.upper()
    kind = kind.where(kind.isin(["CE", "PE", "CA", "PA"]), "FUT")
    df = pd.DataFrame({"symbol": symbol.str.strip(), "kind": kind, "expiry": expiry, "strike": _f(strike), "date": d, **{k: _f(r[v]) for k, v in n.items()}, "turnover": money, "lot": lot})
    for k in ("volume", "oi", "oi_change"):
        df[k] = df[k].round().astype("Int64")
    df["strike"] = df["strike"].fillna(0)
    df = df[df["symbol"].notna() & df["expiry"].notna() & ((df["volume"].fillna(0) + df["oi"].fillna(0)) > 0)]  # volume counts contracts, open interest shares
    return df.astype({k: "float32" for k in ("strike", "open", "high", "low", "close", "settle")})


# folder: (one day, first day, how the rows of a month are sorted)
MARKETS = {
    "indices": (index_day, date(2012, 1, 1), ["index_name", "date"]),
    "bonds": (bond_day, date(2012, 1, 1), ["isin", "date"]),
    "lending": (lending_day, date(2008, 4, 1), ["symbol", "series", "date"]),
    "gold": (gold_day, date(2026, 9, 1), ["symbol", "date"]),
    "fno": (fno_day, date(2000, 6, 1), ["symbol", "kind", "expiry", "strike", "date"]),
}


MARKETS.update(bse_market.DAILY)


def _write(df: pd.DataFrame, p: Path) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    pq.write_table(pa.Table.from_pandas(df, preserve_index=False), tmp, compression="zstd", compression_level=12, row_group_size=50_000)
    tmp.replace(p)


def month(c: Clients, store: Store, name: str, key: str) -> int:
    """Every day of one month (YYYYMM) that is not in the file yet. One file per month; futures and options apart."""
    day, first, order = MARKETS[name]
    s = date(int(key[:4]), int(key[4:]), 1)
    e = min((s + timedelta(days=32)).replace(day=1) - timedelta(days=1), date.today())
    files = {"": store.root / name / key[:4] / f"{key}.parquet"} if name != "fno" else {k: store.root / name / k / key[:4] / f"{key}.parquet" for k in ("futures", "options")}
    old = {k: read_rows(p) for k, p in files.items() if p.exists()}
    last = max((x["date"].max() for x in old.values() if len(x)), default=None)
    new = []
    for d in business_days(max(s, first), e):
        if last and d <= last:
            continue
        try:
            x = day(c, d)
        except NoFile:
            continue
        if len(x):
            new.append(x)
    if not new:
        return 0
    df = pd.concat(new, ignore_index=True)
    for k, p in files.items():
        part = df if not k else df[df["kind"].eq("FUT") if k == "futures" else df["kind"].ne("FUT")]
        if len(part):
            _write(timed(pd.concat([old[k], part], ignore_index=True) if k in old else part).sort_values(order, kind="stable"), p)
    return len(df)


def months(first: date, last: date) -> list[str]:
    """Newest first: if something stops, the years that matter most are here."""
    out, d = [], last.replace(day=1)
    while d >= first.replace(day=1):
        out.append(f"{d:%Y%m}")
        d = (d - timedelta(days=1)).replace(day=1)
    return out


def follow(c: Clients, store: Store) -> int:
    """For the evening update: the latest days of the markets that have been collected, and the new public issues."""
    n = 0
    for name in MARKETS:
        if (store.root / name).exists():
            for key in reversed(months(date.today() - timedelta(days=10), date.today())):
                n += month(c, store, name, key)
    if (store.root / "ipos").exists():
        ipos(c, store, str(date.today().year))
    if (store.root / "ipo_filings").exists():  # new offer documents filed with SEBI this month and last
        for key in months(date.today() - timedelta(days=31), date.today()):
            try:
                ipo_filings(c, store, key, read=True)
            except Exception as e:  # noqa: BLE001 - SEBI not answering must not stop the evening update
                log.warning("SEBI filings of %s: %s", key, e)
    return n + bse_market.follow(c, store)


# --------------------------------------------------------------------------- pack A
def nse_prices(c, store, key):
    d = datetime.strptime(key, "%Y%m%d").date()
    r = _csv(_get(c, f"{ARCHIVE}/content/historical/EQUITIES/{d:%Y}/{f'{d:%b}'.upper()}/cm{f'{d:%d%b%Y}'.upper()}bhav.csv.zip"))
    with_isin = "ISIN" in r
    if not with_isin:
        r["ISIN"] = None
    for k in ("OPEN", "HIGH", "LOW", "CLOSE", "LAST", "PREVCLOSE", "TOTTRDQTY", "TOTTRDVAL"):
        r[k] = _f(r[k])
    df = prices._nse_legacy(r)
    df["trades"] = _i(r["TOTALTRADES"]) if "TOTALTRADES" in r else pd.Series(pd.NA, index=df.index, dtype="Int64")
    df["date"] = d
    for k in ("symbol", "series"):
        df[k] = df[k].astype("string").str.strip()
    if d.year >= 2002:
        try:
            raw = _get(c, f"{ARCHIVE}/archives/equities/mto/MTO_{d:%d%m%Y}.DAT").decode("latin-1")
            rows = [x.strip().split(",") for x in raw.splitlines() if x.startswith("20,")]
            m = pd.DataFrame([(x[2].strip(), x[3].strip(), x[-2], x[-1]) if len(x) >= 7 else (x[2].strip(), "EQ", x[-2], x[-1]) for x in rows if len(x) >= 6], columns=["symbol", "series", "deliv_qty", "deliv_pct"])
            m[["deliv_qty", "deliv_pct"]] = m[["deliv_qty", "deliv_pct"]].apply(pd.to_numeric, errors="coerce")
            df = df.merge(m.drop_duplicates(["symbol", "series"]), on=["symbol", "series"], how="left")
        except NoFile:
            pass
    # Without ISINs a symbol alone does not say which company it was: these wait in a folder of their own for old_symbols.
    store.write(df if with_isin else df[df["series"].isin(STOCK_SERIES)], f"prices/nse/{d.year}" if with_isin else f"prices/nse_old/{d.year}", key)


def bse_prices(c, store, key):
    d = datetime.strptime(key, "%Y%m%d").date()
    r = c.bse.session.get(f"https://www.bseindia.com/download/BhavCopy/Equity/EQ{d:%d%m%y}_CSV.ZIP", timeout=30)
    if r.status_code == 404 or r.status_code == 200 and not r.content.startswith(b"PK"):
        raise NoFile(key)
    r.raise_for_status()
    df = prices._bse_legacy(_csv(r.content), d)
    for k in ("open", "high", "low", "close", "last", "prev_close", "volume", "turnover", "trades"):
        df[k] = _f(df[k])
    store.write(df, f"prices/bse/{d.year}", key)


def old_symbols(c, store, key):
    """Which company an NSE symbol was in the years before the files had ISINs.

    Follow the exchange's list of renamed symbols to the first file with ISINs. A symbol that stopped before gets a name of its
    own if another company uses it later, so histories are never joined by mistake."""
    import duckdb

    root = store.root / "prices"
    if not list((root / "nse_old").rglob("*.parquet")):
        return
    r = _csv(_get(c, f"{ARCHIVE}/content/equities/symbolchange.csv"), header=None, on_bad_lines="skip")
    r = r[r.iloc[:, -1].str.contains(r"\d{4}$", na=False)]
    moves: dict[str, list] = {}
    for old, new, at in zip(r.iloc[:, -3].str.strip(), r.iloc[:, -2].str.strip(), _d(r.iloc[:, -1])):
        if pd.notna(at) and old != new:
            moves.setdefault(old, []).append((at, new))
    con = duckdb.connect()
    runs: dict[str, list] = {}
    for s, a, b in con.execute(f"""WITH d AS (SELECT DISTINCT symbol, date::DATE AS d FROM read_parquet('{root}/nse_old/*/*.parquet', union_by_name=true)),
            g AS (SELECT *, d - lag(d) OVER (PARTITION BY symbol ORDER BY d) > 730 AS gap FROM d), n AS (SELECT *, count(*) FILTER (gap) OVER (PARTITION BY symbol ORDER BY d) AS part FROM g)
            SELECT symbol, min(d), max(d) FROM n GROUP BY symbol, part ORDER BY 2""").fetchall():
        runs.setdefault(s, []).append((a, b))
    known: dict[str, list] = {}
    for s, isin, a in con.execute(f"""SELECT symbol, isin, min(date::DATE) FROM read_parquet('{root}/nse/*/*.parquet', union_by_name=true) WHERE length(isin) = 12
            AND (isin LIKE 'INE%' AND substr(isin, 8, 2) = '01' OR isin LIKE 'IN9%' OR isin LIKE 'INF%') GROUP BY 1, 2 ORDER BY 3""").fetchall():
        known.setdefault(s, []).append((a, isin))

    def follow_to(s, last, depth=0):
        """(ISIN or None, the last symbol it had)"""
        for at, new in sorted(moves.get(s, [])):
            if last - timedelta(days=15) <= at <= last + timedelta(days=400) and depth < 8:
                end = next((b for a, b in runs.get(new, []) if b >= at), None)
                if end:
                    return follow_to(new, end, depth + 1)
                return next((i for a, i in known.get(new, []) if a >= at - timedelta(days=15)), None), new
        return next((i for a, i in known.get(s, []) if a >= last - timedelta(days=15)), None), s

    # A symbol that comes back after years is the same company (of 4,071 symbols since 2015 none went to another one),
    # unless the first company was renamed away from it.
    out = []
    for s, parts in runs.items():
        for a, b in parts:
            isin, name = follow_to(s, b)
            if not isin and name in known:
                name = f"{name}.{b.year}"
            out.append((s, a, b, isin, name))
    _write(pd.DataFrame(out, columns=["symbol", "first", "last", "isin", "use"]), store.root / "universe" / "old_symbols.parquet")
    log.info("old symbols: %d, of which %d lead to a company known today", len(out), sum(1 for x in out if x[3]))


def old_deals(c, store, key):
    kind, s, e = key.split()
    s, e = date.fromisoformat(s), date.fromisoformat(e)
    exch, kind = kind.split("_", 1)
    df = deals._nse_deals(c, kind, s, e) if exch == "nse" else bse_extra.deals(c, kind, s, e)
    store.write(df, f"deals/{exch}_{kind}", f"{s:%Y%m%d}_{e:%Y%m%d}")


def old_actions(c, store, key):
    exch, s, e = key.split()
    s, e = date.fromisoformat(s), date.fromisoformat(e)
    df = bse_extra.actions(c, s, e) if exch == "bse" else pd.DataFrame(c.nse.actions(segment="sme" if exch == "sme" else "equities", from_date=s, to_date=e))
    store.write(df, "actions/bse" if exch == "bse" else "actions/nse", ("sme_" if exch == "sme" else "") + f"{s:%Y%m%d}_{e:%Y%m%d}")


def ipos(c, store, key):
    y = int(key)
    rows = [x for s, e in chunks(date(y, 1, 1), min(date(y, 12, 31), date.today()), 90) for x in c.nse.list_past_ipo(from_date=s, to_date=e) or []]
    if rows:
        df, p = pd.DataFrame(rows).astype("string").drop_duplicates(), store.path("ipos", key)
        if p.exists():  # the whole year comes again each time: what is unchanged keeps its time
            old, cols = read_rows(p), list(df.columns)
            times = old.assign(k=update._keys(old, cols)).drop_duplicates("k").set_index("k")[["fetched_at", "fetched_approx"]]
            df = df.assign(k=update._keys(df, cols)).join(times, on="k").drop(columns="k")
        store.write(df, "ipos", key)


READ_BACK = 548  # days: the prospectus of a draft filed this recently is read too (a draft stays valid a year after SEBI's view)


ADDED_LATER = {"ipo_filings", "ipo_documents"}  # run on their own where the packs had finished before they were added


def ipo_filings(c, store, key, read: bool = False):
    """Every offer document filed with SEBI in a month: drafts (DRHP) and red herrings (RHP), with what a prospectus says where it was read already.
    read: also read the prospectus of each draft of the month (ipo_documents does this for the last 18 months, after every list is in)."""
    from . import upcoming

    y, m = int(key[:4]), int(key[4:])
    first = date(y, m, 1)
    last = min((first + timedelta(days=32)).replace(day=1) - timedelta(days=1), date.today())
    rows = []
    for kind, what in ((upcoming.DRAFTS, "Draft"), (upcoming.RHPS, "Red herring")):
        for x in upcoming.sebi_archive(kind, first, last):
            name = upcoming.company_of(x["title"])
            row = {"filed": x["date"], "company": name, "key": upcoming.key(name), "title": x["title"], "document": what, "page": x["page"], "pdf": None, "details": None}
            kept = upcoming.folder() / f"doc_{upcoming.key(name)}.json"
            if not re.search(r"addendum|corrigendum", x["title"], re.I) and (kept.exists() or read and what == "Draft"):
                try:
                    if kept.exists():
                        d = json.loads(kept.read_text(encoding="utf-8"))
                    else:
                        row["pdf"] = upcoming._pdf_of(x["page"])
                        d = upcoming.document(name, row["pdf"]) if row["pdf"] else None
                    if d:
                        row["pdf"], row["details"] = d.get("document") or row["pdf"], json.dumps(d, default=str)
                except Exception as e:  # noqa: BLE001 - one document that will not read must not lose the month
                    log.info("prospectus of %s: %s", name, e)
            rows.append(row)
    if rows:
        store.write(pd.DataFrame(rows).astype("string"), "ipo_filings", key)


def ipo_documents(c, store, key):
    ipo_filings(c, store, key, read=True)


# --------------------------------------------------------------------------- pack C
def company_history(c, store, key):
    """Everything NSE lists for one symbol, all years: a company's history fits in one answer each."""
    old = {"from_date": "01-01-1995", "to_date": "31-12-2017"}
    ask = lambda path, **q: [{**r, "symbol": key} for r in corp.ask(c, path, index="equities", symbol=key, **q)]  # noqa: E731
    update.merge_by_company(store, ask("corporate-announcements", **old), "filings/nse_announcements", "symbol", ["seq_id"])
    update.merge_by_company(store, ask("corporate-board-meetings", **old), "filings/nse_board_meetings", "symbol", ["bm_date", "bm_timestamp", "bm_purpose"])
    rows = [{**r, "_endpoint": f"financial-results/{p.lower()}"} for p in ("Quarterly", "Annual", "Half-Yearly") for r in ask("corporates-financial-results", period=p)]
    update.merge_by_company(store, rows, "financials/nse_filings", "symbol", ["seq_Id", "seqNumber"])


def bse_feed(c, store, key):
    """BSE announcements of one month, all companies."""
    from . import filings

    s = date(int(key[:4]), int(key[4:]), 1)
    rows, d = [], s
    while d.month == s.month:
        rows += update._bse_feed(c, d)
        d += timedelta(days=1)
    if rows:
        df = pd.DataFrame([{update.BSE_RENAME.get(k, k): v for k, v in r.items()} for r in rows]).drop_duplicates("NEWSID")
        df["attachment_url"] = df["ATTACHMENTNAME"].map(lambda a: filings.BSE_ATTACH.format(a) if a else None)
        df["bse_code"] = df["SCRIP_CD"].astype(str)
        store.write(df.drop(columns=["TotalPageCnt", "RECORDID", "DataInsDate"], errors="ignore"), "filings/bse_announcements", f"old_{key}")


def _symbols(store) -> list[str]:
    import duckdb

    with duckdb.connect(str(store.root / "market.duckdb"), read_only=True) as con:
        return [s for (s,) in con.execute("""SELECT DISTINCT id FROM company_ids JOIN companies USING (ticker) WHERE id_type = 'nse_symbol' AND instrument_type IN ('Equity', 'REIT', 'InvIT')
            AND id NOT LIKE '%.%' AND id NOT LIKE '%/%' ORDER BY id""").fetchall()]


def company_pages(c, store, key):
    """What BSE and NSE give only company by company: pledges, meetings, directors, peers, complaints ..."""
    more.company_pages(c, store, key)
    book = store.cache / "more_pages.json"
    seen = json.loads(book.read_text()) if book.exists() else {}
    book.write_text(json.dumps({**seen, key: str(date.today())}))


def _days(a: date, b: date) -> list[str]:
    return [f"{d:%Y%m%d}" for d in business_days(a, b)][::-1]


def _windows(names, start, end) -> list[str]:
    return [f"{n} {s} {e}" for n in names for s, e in chunks(start, end, 90)]


def _since(name: str) -> list[str]:
    return months(MARKETS[name][1], date.today())


# name, what the owner sees, its items, the work for one item, about how many seconds an item takes
TASKS = [
    ("A", "nse_prices", "NSE prices, 2014 back to 1994", lambda s: _days(date(1994, 11, 3), END_OLD), nse_prices, 0.7),
    ("A", "old_symbols", "Old NSE symbols matched to companies", lambda s: ["all"], old_symbols, 20),
    ("A", "bse_prices", "BSE prices, 2014 back to 2006", lambda s: _days(date(2006, 1, 1), END_OLD), bse_prices, 0.4),
    ("A", "old_deals", "Block and bulk deals, 2004 to 2014", lambda s: _windows(["nse_block_deals", "nse_bulk_deals", "nse_short_selling", "bse_block", "bse_bulk"], date(2004, 1, 1), END_OLD), old_deals, 1),
    ("A", "old_actions", "Dividends, splits and bonuses, 1995 to 2014", lambda s: _windows(["bse"], date(1995, 1, 1), END_OLD) + _windows(["nse"], date(2005, 1, 1), END_OLD)
        + _windows(["sme"], date(2012, 1, 1), date.today()), old_actions, 1),
    ("A", "indices", "Index history since 2012", lambda s: months(*(MARKETS["indices"][1], date.today())), None, 8),
    ("A", "ipos", "Public issues since 2016", lambda s: [str(y) for y in range(2016, date.today().year + 1)], ipos, 5),
    ("A", "ipo_filings", "Offer documents filed with SEBI since 2017", lambda s: months(date(2017, 1, 1), date.today()), ipo_filings, 8),
    ("A", "ipo_documents", "What the drafts of the last 18 months say: owners, officers, amount, sellers", lambda s: months(date.today() - timedelta(days=548), date.today()), ipo_documents, 600),
    ("A", "bonds", "Corporate bond trades since 2012", lambda s: months(MARKETS["bonds"][1], date.today()), None, 8),
    ("A", "lending", "Securities lending since 2008", lambda s: months(MARKETS["lending"][1], date.today()), None, 8),
    ("A", "gold", "Gold receipts since 2026", lambda s: months(MARKETS["gold"][1], date.today()), None, 8),
    ("B", "fno", "Futures and options, back to June 2000", lambda s: months(MARKETS["fno"][1], date.today()), None, 14),
    ("C", "company_history", "NSE filings before 2018", _symbols, company_history, 3),
    ("C", "bse_feed", "BSE filings before 2018", lambda s: months(date(2002, 1, 1), date(2017, 12, 31)), bse_feed, 90),
    ("D", "company_pages", "BSE pages and investor complaints", lambda s: list(more.companies(s)), company_pages, 14),
    ("E", "bse_delivery", "BSE delivery since 2018", lambda s: _since("bse_delivery"), None, 16),
    ("E", "bse_notices", "BSE notices", lambda s: months(date(2026, 1, 1), date.today()), bse_market.notices, 2),
    ("E", "bse_margin", "BSE margin trading since late 2025", lambda s: _since("bse_margin"), None, 12),
    ("E", "bse_short", "BSE short selling since 2007", lambda s: months(date(2007, 1, 1), date.today()), bse_market.short, 1),
    ("E", "bse_indices", "BSE indices, SENSEX since 1979", bse_market.codes_for_queue, bse_market.index, 2),
    ("E", "bse_bonds", "BSE bond trades since 2017", lambda s: months(date(2017, 1, 1), date.today()), bse_market.bonds, 14),
    ("E", "bse_derivatives", "BSE futures and options since 2017", lambda s: _since("bse_derivatives"), None, 25),
    ("E", "bse_filings", "BSE data filings since 2018", lambda s: months(date(2018, 1, 1), date.today()), bse_market.filings, 45),
]

def _on_bse(store) -> list[str]:
    """Every company on BSE: first those that trade there alone, whose results NSE does not have."""
    import duckdb

    with duckdb.connect(str(store.root / "market.duckdb"), read_only=True) as con:
        return [b for (b,) in con.execute("""SELECT bse_code FROM companies WHERE bse_code IS NOT NULL AND security_type = 'Equity'
            AND coalesce(currently_listed, true) GROUP BY bse_code ORDER BY bool_or(nse_symbol IS NOT NULL), bse_code""").fetchall()]


def bse_company_results(c, store, key):
    from . import bse_results

    bse_results.fetch(c, store, key)


TASKS.append(("E", "bse_results", "Results of every BSE company", _on_bse, bse_company_results, 7))
TASKS.sort(key=lambda t: "ABECD".index(t[0]))  # E takes hours, C and D days


# --------------------------------------------------------------------------- the queue
class Queue:
    def __init__(self, store: Store):
        self.store = store
        self.done_file, self.state_file = store.cache / "extra_done.txt", store.cache / "extra_state.json"
        self.done = set(self.done_file.read_text().splitlines()) if self.done_file.exists() else set()
        self.state = json.loads(self.state_file.read_text()) if self.state_file.exists() else {"added": datetime.now().isoformat(timespec="seconds"), "tasks": {}}
        self.failed: dict[str, int] = {}

    def save(self, **k):
        self.state.update(k, at=datetime.now().isoformat(timespec="seconds"), pid=os.getpid())
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        tmp.replace(self.state_file)

    def finish(self, task: str, key: str):
        self.done.add(f"{task}\t{key}")
        with self.done_file.open("a") as f:
            f.write(f"{task}\t{key}\n")


def free() -> int:
    return shutil.disk_usage(update.PROJECT).free


def enough_space(q: Queue, need: float = FLOOR) -> None:
    """Wait here while the disk is nearly full."""
    if free() >= need:
        return
    log.warning("paused: %.1f GB free, %.1f GB needed", free() / 1e9, need / 1e9)
    while free() < need * 1.1:
        q.save(paused=f"only {free() / 1e9:.1f} GB of disk space is free; it goes on by itself above {need * 1.1 / 1e9:.1f} GB")
        time.sleep(60)
    log.info("going on: %.1f GB free", free() / 1e9)
    q.save(paused=None)


def load(q: Queue, rebuild: bool = False) -> None:
    """Into the database. If another program has it open, try again a few times."""
    q.save(now="Loading into the database")
    for _ in range(10):
        lock = update._lock(q.store)
        if lock:
            with lock:
                if db.sync(q.store, rebuild=rebuild) is not None:
                    return
        time.sleep(60)
    log.warning("the database stayed in use; the next update loads the new files")


def evening(c: Clients, q: Queue) -> None:
    """The weekday update, which the schedule leaves to us."""
    now = datetime.now()
    if now.weekday() < 5 and now.strftime("%H:%M") >= "19:30" and q.state.get("evening") != str(now.date()):
        q.save(now="Evening update", evening=str(now.date()))
        update.run(c, q.store, inside=True)


def work(c: Clients, store: Store, q: Queue, tasks=TASKS) -> bool:
    """Every item of every task that is not done. False if some failed."""
    bad, pack = 0, None
    plan = [(p, n, label, items(store) if n != "company_history" else None, fn, secs) for p, n, label, items, fn, secs in tasks]
    for p, name, label, items, fn, secs in plan:
        if pack and p != pack:
            load(q, rebuild=pack == "A")
            q.save(packs_done=[*q.state.get("packs_done", []), pack] if pack not in q.state.get("packs_done", []) else q.state["packs_done"])
        pack = p
        enough_space(q)
        items = _symbols(store) if items is None else items
        todo = [k for k in items if f"{name}\t{k}" not in q.done]
        info = q.state["tasks"].setdefault(name, {})
        have = len(items) - len(todo)
        info.update(total=len(items), done=have, secs=secs)
        if not todo:
            continue
        log.info("pack %s: %s, %d of %d to do", p, label, len(todo), len(items))
        q.save(now=label, pack=p, task=name)
        begun, n, row = time.time(), 0, 0
        for again in range(3):
            left = []
            for key in todo:
                if n % 20 == 0:
                    enough_space(q)
                    evening(c, q)
                    q.save(now=label, pack=p, task=name)
                try:
                    (fn(c, store, key) if fn else month(c, store, name, key))
                    q.finish(name, key)
                    row, have = 0, have + 1
                except NoFile:
                    q.finish(name, key)  # a holiday
                    row, have = 0, have + 1
                except Exception as e:  # noqa: BLE001
                    left.append(key)
                    row += 1
                    log.warning("%s %s: %s: %s", name, key, type(e).__name__, str(e)[:200])
                    if row >= 10:  # no internet, or the exchange wants a break
                        q.save(paused="the exchange does not answer; trying again every 10 minutes")
                        time.sleep(600)
                        q.save(paused=None)
                        row = 5
                n += 1
                info.update(done=have, secs=(time.time() - begun) / n)
            if not left:
                break
            todo, n = left, 0
            begun = time.time()
            time.sleep(30)
        else:
            bad += len(left)
            log.error("%s: %d items failed three times and are tried again at the next start", label, len(left))
        log.info("pack %s: %s done", p, label)
    load(q)
    if not bad:
        q.save(packs_done=["A", "B", "C", "D", "E"])
    return not bad


def _flock(store: Store):
    f = (store.cache / "extra.lock").open("a")
    if system.lock(f):
        return f
    f.close()
    return None


def busy(store: Store) -> bool:
    """True while the packs are waiting or being fetched."""
    if not (store.cache / "extra.lock").exists():
        return False
    f = _flock(store)
    if f:
        f.close()
    return f is None


def pending(store: Store) -> bool:
    p = store.cache / "extra_state.json"
    return p.exists() and not json.loads(p.read_text()).get("finished")


def start(store: Store) -> None:
    """Run the queue in the background, also after this window closes."""
    if busy(store):
        return
    (update.PROJECT / "logs").mkdir(exist_ok=True)
    system.background(system.python("-m", "hedgedelta.extra"), system.HERE, update.PROJECT / "logs" / "extra_run.log")


def left(state: dict, store: Store) -> float:
    """Seconds still to go, from the speed so far and rough guesses for the rest."""
    total = 0.0
    for _, name, _, items, _, secs in TASKS:
        t = state["tasks"].get(name)
        n = t["total"] - t["done"] if t else (4000 if name == "company_history" else 166 if name == "bse_indices" else len(items(store)))
        total += n * (t or {}).get("secs", secs)
    return total


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    store = Store(update.PROJECT / "data")
    lock = _flock(store)
    if lock is None:
        log.info("already running")
        return
    system.stay_awake()
    q = Queue(store)
    if q.state.get("finished"):
        later = [x for x in TASKS if x[1] in ADDED_LATER]  # tasks added after everything was fetched: only these, now
        if later:
            c = Clients(store.cache, store.cache)
            try:
                work(c, store, q, tasks=later)
            finally:
                c.close()
        log.info("all packs are here already")
        return
    q.save(paused=None, now="Waiting for the full download to finish")
    log.info("queued: starts when the full download has finished")
    while not update.backfill_finished() or update.backfill_running():
        time.sleep(60)
        q.save(now="Waiting for the full download to finish" if update.backfill_running() else "Waiting: the full download has stopped; continue it with: delta download start")
    if q.done_file.exists():  # the BSE parts may have come meanwhile, see bse_now.py
        q.done = set(q.done_file.read_text().splitlines())
    c = Clients(store.cache, store.cache)
    try:
        if not q.state.get("caught_up"):
            q.save(now="Catching up after the full download")
            enough_space(q)
            for _ in range(3):
                if update.run(c, store, inside=True):
                    break
                time.sleep(600)
            q.save(caught_up=True)
        for _ in range(3):
            if work(c, store, q):
                q.save(finished=datetime.now().isoformat(timespec="seconds"), now=None)
                log.info("ALL PACKS FINISHED")
                break
            time.sleep(1800)
        else:
            log.error("some items still fail; the next start tries them again")
    finally:
        c.close()


if __name__ == "__main__":
    main()
