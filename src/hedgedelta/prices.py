"""Daily end-of-day prices for the whole market from NSE and BSE bhavcopies.

One file per exchange per trading day, normalised to a single schema:
date, exchange, symbol, bse_code, isin, series, open, high, low, close, last,
prev_close, volume, turnover, trades (+ deliv_qty, deliv_pct for NSE).

Prices are UNADJUSTED. Use `hedgedelta.actions.adjusted_prices` for split/bonus
(and optionally dividend) adjusted series before backtesting.
"""
from __future__ import annotations

import io
import logging
import zipfile
from datetime import date, timedelta
from pathlib import Path

from tqdm import tqdm

from .clients import Clients, business_days
from .storage import Store
from .system import Later

pd = Later("pandas")

log = logging.getLogger("hedgedelta.prices")

COLS = [
    "date", "exchange", "symbol", "bse_code", "isin", "series",
    "open", "high", "low", "close", "last", "prev_close",
    "volume", "turnover", "trades",
]
UDIFF_SWITCH = date(2024, 7, 8)


# --------------------------------------------------------------------------- parsers
def _udiff(df: pd.DataFrame, exchange: str) -> pd.DataFrame:
    if "FinInstrmTp" in df.columns:
        df = df[df["FinInstrmTp"].astype(str).str.strip().eq("STK")]
    out = pd.DataFrame(
        {
            "date": pd.to_datetime(df["TradDt"]).dt.date,
            "exchange": exchange,
            "symbol": df["TckrSymb"],
            "bse_code": df["FinInstrmId"].astype(str) if exchange == "BSE" else None,
            "isin": df["ISIN"],
            "series": df["SctySrs"],
            "open": df["OpnPric"],
            "high": df["HghPric"],
            "low": df["LwPric"],
            "close": df["ClsPric"],
            "last": df["LastPric"],
            "prev_close": df["PrvsClsgPric"],
            "volume": df["TtlTradgVol"],
            "turnover": df["TtlTrfVal"],
            "trades": df["TtlNbOfTxsExctd"],
        }
    )
    return out


def _nse_legacy(df: pd.DataFrame) -> pd.DataFrame:
    df.columns = [c.strip() for c in df.columns]
    return pd.DataFrame(
        {
            "date": pd.to_datetime(df["TIMESTAMP"], format="mixed", dayfirst=True).dt.date,
            "exchange": "NSE",
            "symbol": df["SYMBOL"],
            "bse_code": None,
            "isin": df["ISIN"],
            "series": df["SERIES"],
            "open": df["OPEN"],
            "high": df["HIGH"],
            "low": df["LOW"],
            "close": df["CLOSE"],
            "last": df["LAST"],
            "prev_close": df["PREVCLOSE"],
            "volume": df["TOTTRDQTY"],
            "turnover": df["TOTTRDVAL"],
            "trades": df.get("TOTALTRADES"),
        }
    )


def _bse_legacy(df: pd.DataFrame, d: date) -> pd.DataFrame:
    df.columns = [c.strip() for c in df.columns]
    return pd.DataFrame(
        {
            "date": d,
            "exchange": "BSE",
            "symbol": df["SC_NAME"].astype(str).str.strip(),
            "bse_code": df["SC_CODE"].astype(str),
            "isin": df.get("ISIN_CODE"),
            "series": df["SC_GROUP"].astype(str).str.strip(),
            "open": df["OPEN"],
            "high": df["HIGH"],
            "low": df["LOW"],
            "close": df["CLOSE"],
            "last": df["LAST"],
            "prev_close": df["PREVCLOSE"],
            "volume": df["NO_OF_SHRS"],
            "turnover": df["NET_TURNOV"],
            "trades": df["NO_TRADES"],
        }
    )


# --------------------------------------------------------------------------- fetchers
def _nse_delivery(c: Clients, d: date, tmp: Path) -> pd.DataFrame:
    """Delivery qty/% per symbol+series; the MTO file covers years before the full report (late 2019)."""
    from nse import NSEFileUnavailableError

    try:
        p = c.nse.delivery_bhavcopy(d, folder=tmp)
        raw = Path(p).read_bytes()  # NSE published an Excel workbook under the .csv name on 8 Aug 2022
        dl = pd.read_excel(io.BytesIO(raw)) if raw.startswith(b"PK") else pd.read_csv(io.BytesIO(raw))
    except NSEFileUnavailableError:
        p = c.nse.download_document(f"{c.nse.archive_url}/archives/equities/mto/MTO_{d:%d%m%Y}.DAT", folder=tmp)
        rows = [x.strip().split(",") for x in Path(p).read_text().splitlines() if x.startswith("20,")]
        dl = pd.DataFrame(
            [(r[2], r[3], r[-2], r[-1]) for r in rows if len(r) >= 7], columns=["SYMBOL", "SERIES", "DELIV_QTY", "DELIV_PER"]
        )
    Path(p).unlink(missing_ok=True)
    return dl


def _nse_day(c: Clients, d: date, tmp: Path, delivery: bool) -> pd.DataFrame:
    csv = c.nse.equity_bhavcopy(d, folder=tmp)
    raw = pd.read_csv(csv)
    csv.unlink(missing_ok=True)
    df = _udiff(raw, "NSE") if d >= UDIFF_SWITCH else _nse_legacy(raw)
    if delivery:
        try:
            dl = _nse_delivery(c, d, tmp)
            dl.columns = [x.strip() for x in dl.columns]
            dl = dl.rename(columns={"SYMBOL": "symbol", "SERIES": "series", "DELIV_QTY": "deliv_qty", "DELIV_PER": "deliv_pct"})
            dl["series"] = dl["series"].astype(str).str.strip()
            for col in ("deliv_qty", "deliv_pct"):
                dl[col] = pd.to_numeric(dl[col].astype(str).str.strip(), errors="coerce")
            df = df.merge(dl[["symbol", "series", "deliv_qty", "deliv_pct"]], on=["symbol", "series"], how="left")
        except Exception as e:  # noqa: BLE001
            if type(e).__name__ != "NSEFileUnavailableError":
                raise  # network trouble: leave the day unsaved so that a re-run retries it
            if d >= date.today() - timedelta(days=3):
                raise  # delivery report not published yet: a later run gets prices and delivery together
            log.warning("NSE delivery data %s unavailable: %s", d, e)
    return df


def _bse_day(c: Clients, d: date, tmp: Path) -> pd.DataFrame:
    if d >= UDIFF_SWITCH:
        csv = c.bse.bhavcopyReport(d, folder=tmp)
        raw = pd.read_csv(csv)
        Path(csv).unlink(missing_ok=True)
        return _udiff(raw, "BSE")
    broken = None
    for name in (f"EQ_ISINCODE_{d:%d%m%y}.zip", f"EQ{d:%d%m%y}_CSV.ZIP"):  # the second (no ISIN) covers 2015-16
        r = c.bse.session.get(f"https://www.bseindia.com/download/BhavCopy/Equity/{name}", timeout=30)
        if r.status_code != 404:
            r.raise_for_status()  # blocked or server error: retry on a later run, do not record as a holiday
        if r.status_code == 200 and r.content.startswith(b"PK"):
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                try:
                    return _bse_legacy(pd.read_csv(z.open(z.namelist()[0])), d)
                except pd.errors.ParserError as e:  # three files of 2022 are garbled at the source; the second name is intact
                    broken = e
    if broken:
        raise broken
    raise FileNotFoundError(f"BSE bhavcopy not available for {d}")


def _missing_file(store: Store, exch: str) -> Path:
    return store.cache / f"no_bhavcopy_{exch}.txt"


def collect(
    c: Clients,
    store: Store,
    start: date,
    end: date,
    exchanges=("NSE", "BSE"),
    delivery: bool = True,
) -> None:
    tmp = store.cache / "bhav"
    tmp.mkdir(exist_ok=True)
    for exch in exchanges:
        mf = _missing_file(store, exch)
        known_missing = set(mf.read_text().split()) if mf.exists() else set()
        days = [d for d in business_days(start, end)
                if not store.exists(f"prices/{exch.lower()}/{d.year}", f"{d:%Y%m%d}") and f"{d:%Y%m%d}" not in known_missing]
        ok = miss = 0
        for d in tqdm(days, desc=f"{exch} bhavcopy", unit="day"):
            try:
                df = _nse_day(c, d, tmp, delivery) if exch == "NSE" else _bse_day(c, d, tmp)
                store.write(df, f"prices/{exch.lower()}/{d.year}", f"{d:%Y%m%d}")
                ok += 1
            except Exception as e:  # noqa: BLE001
                name = type(e).__name__
                if name in ("NSEFileUnavailableError", "FileNotFoundError") or "unavailable" in str(e).lower():
                    miss += 1  # exchange holiday (or not yet published)
                    if d < date.today() - timedelta(days=3):
                        with mf.open("a") as f:
                            f.write(f"{d:%Y%m%d}\n")
                else:
                    log.error("%s %s failed: %s: %s", exch, d, name, e)
        log.info("%s: %d days saved, %d holidays/unavailable", exch, ok, miss)


def symbol_history(c: Clients, store: Store, symbol: str, start: date, end: date, series: str = "eq") -> pd.DataFrame:
    """Per-symbol NSE history (an alternative to bhavcopies for a handful of stocks)."""
    rows = c.nse.fetch_equity_historical_data(symbol, from_date=start, to_date=end, series=series)
    df = pd.DataFrame(rows)
    store.write(df, "prices/nse_symbol_history", symbol)
    return df


def load(store: Store, exchange: str = "nse") -> pd.DataFrame:
    df = store.read(f"prices/{exchange.lower()}")
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"])
        for col in ("open", "high", "low", "close", "last", "prev_close", "volume", "turnover", "trades"):
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df
