"""Exchange filings: corporate announcements, board meetings, annual reports.

Announcements are the official, price-sensitive "news" of a company (results,
orders, acquisitions, credit ratings, insider trades, pledges, etc.). Each row
keeps the link to its PDF; pass attachments=True to download the PDFs too.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from pathlib import Path

from tqdm import tqdm

from .clients import Clients, chunks
from .storage import Store
from .universe import bse_code, nse_symbol
from .system import Later

pd = Later("pandas")

log = logging.getLogger("hedgedelta.filings")

BSE_ATTACH = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/{}"


def listed(answer) -> list[dict]:
    """The rows of an answer of NSE. Sometimes it is not a list but a message, such as {"msg": "No record found"}: no rows, not an error."""
    if isinstance(answer, dict):
        answer = answer.get("data") or []
    if not isinstance(answer, list):
        raise ValueError(f"NSE answered with {type(answer).__name__}")
    return [r for r in answer if isinstance(r, dict)]


def _nse(c: Clients, store: Store, sym: str, start: date, end: date, refresh: bool) -> None:
    if refresh or not store.exists("filings/nse_announcements", sym):
        rows, complete = [], True
        try:  # one company's whole history comes in one answer
            rows = listed(c.nse.announcements(symbol=sym, from_date=start, to_date=end))
        except Exception as ex:  # noqa: BLE001
            log.warning("NSE announcements %s: %s", sym, ex)
            complete = False  # do not save a partial history: a re-run would skip it
        store.write(pd.DataFrame(rows).assign(symbol=sym) if rows and complete else None, "filings/nse_announcements", sym)
    if refresh or not store.exists("filings/nse_board_meetings", sym):
        rows, complete = [], True
        try:
            rows = listed(c.nse.board_meetings(symbol=sym, from_date=start, to_date=end))
        except Exception as ex:  # noqa: BLE001
            log.warning("NSE board meetings %s: %s", sym, ex)
            complete = False
        store.write(pd.DataFrame(rows).assign(symbol=sym) if rows and complete else None, "filings/nse_board_meetings", sym)
    if refresh or not store.exists("filings/nse_annual_reports", sym):
        try:
            data = c.nse.annual_reports(symbol=sym)
            store.write(pd.DataFrame(listed(data)).assign(symbol=sym), "filings/nse_annual_reports", sym)
        except Exception as ex:  # noqa: BLE001
            log.warning("NSE annual reports %s: %s", sym, ex)


def _bse(c: Clients, store: Store, code: str, start: date, end: date, refresh: bool) -> None:
    if not refresh and store.exists("filings/bse_announcements", code):
        return
    rows = []
    for s, e in chunks(start, end, 365):
        page, got = 1, 0
        while True:
            try:
                data = c.bse.announcements(
                    page_no=page, scripcode=code,
                    from_date=datetime.combine(s, datetime.min.time()),
                    to_date=datetime.combine(e, datetime.min.time()),
                )
            except Exception as ex:  # noqa: BLE001
                log.warning("BSE announcements %s %s p%d: %s", code, s, page, ex)
                return  # do not save a partial history: a re-run would skip it
            table = data.get("Table") or []
            rows += table
            got += len(table)
            total = int((data.get("Table1") or [{}])[0].get("ROWCNT") or 0)
            if not table or got >= total or page > 200:
                break
            page += 1
    df = pd.DataFrame(rows)
    if not df.empty and "ATTACHMENTNAME" in df.columns:
        df["attachment_url"] = df["ATTACHMENTNAME"].map(lambda n: BSE_ATTACH.format(n) if n else None)
    store.write(df.assign(bse_code=code) if not df.empty else df, "filings/bse_announcements", code)


def download_attachments(c: Clients, store: Store, companies: pd.DataFrame) -> None:
    """Download filing PDFs to <out>/documents/<exchange>/<symbol>/."""
    for _, row in tqdm(companies.iterrows(), total=len(companies), desc="attachments", unit="co"):
        sym, code = nse_symbol(row), bse_code(row)
        if sym and store.exists("filings/nse_announcements", sym):
            df = pd.read_parquet(store.path("filings/nse_announcements", sym))
            folder = store.root / "documents" / "nse" / sym
            folder.mkdir(parents=True, exist_ok=True)
            for url in df.get("attchmntFile", pd.Series(dtype=str)).dropna():
                if url.startswith("http") and not (folder / url.rsplit("/", 1)[-1]).exists():
                    try:
                        c.nse.download_document(url, folder=folder)
                    except Exception as ex:  # noqa: BLE001
                        log.debug("NSE doc %s: %s", url, ex)
        if code and store.exists("filings/bse_announcements", code):
            df = pd.read_parquet(store.path("filings/bse_announcements", code))
            folder = store.root / "documents" / "bse" / code
            folder.mkdir(parents=True, exist_ok=True)
            for url in df.get("attachment_url", pd.Series(dtype=str)).dropna():
                target = folder / url.rsplit("/", 1)[-1]
                if target.exists():
                    continue
                try:
                    r = c.bse.session.get(url, timeout=60)
                    if r.ok:
                        target.write_bytes(r.content)
                except Exception as ex:  # noqa: BLE001
                    log.debug("BSE doc %s: %s", url, ex)


def collect(c: Clients, store: Store, companies: pd.DataFrame, start: date, end: date,
            exchanges=("NSE", "BSE"), attachments: bool = False, refresh: bool = False) -> None:
    for _, row in tqdm(companies.iterrows(), total=len(companies), desc="filings", unit="co"):
        sym, code = nse_symbol(row), bse_code(row)
        for go, on, ex in ((_nse, sym, "NSE"), (_bse, code, "BSE")):
            if on and ex in exchanges:
                try:  # one company that goes wrong must not stop the others; it is not saved, so the next run tries it again
                    go(c, store, on, start, end, refresh)
                except Exception as e:  # noqa: BLE001
                    log.warning("%s filings %s not saved: %s: %s", ex, on, type(e).__name__, e)
    if attachments:
        download_attachments(c, store, companies)
