"""Bulk deals, block deals and short selling disclosures."""
from __future__ import annotations

import io
import logging
from datetime import date

from tqdm import tqdm

from .clients import Clients, chunks
from .storage import Store
from .system import Later

pd = Later("pandas")

log = logging.getLogger("hedgedelta.deals")

NSE_TYPES = ("block_deals", "bulk_deals", "short_selling")
_DEAL_COLS = {
    "Date": "BD_DT_DATE", "Symbol": "BD_SYMBOL", "Security Name": "BD_SCRIP_NAME", "Client Name": "BD_CLIENT_NAME",
    "Buy / Sell": "BD_BUY_SELL", "Quantity Traded": "BD_QTY_TRD", "Trade Price / Wght. Avg. Price": "BD_TP_WATP",
    "Remarks": "BD_REMARKS",
}
_SHORT_COLS = {"Date": "SS_DATE", "Symbol": "SS_SYMBOL", "Security Name": "SS_NAME", "Quantity": "SS_QTY"}


def _nse_deals(c: Clients, kind: str, start: date, end: date, symbol: str = "") -> pd.DataFrame:
    """NSE deals via the CSV download: the JSON endpoint silently stops at 70 rows. All companies, or one; a year at most."""
    r = c.nse._transport.request(
        f"{c.nse.base_url}/historicalOR/bulk-block-short-deals",
        params={"optionType": kind, "from": f"{start:%d-%m-%Y}", "to": f"{end:%d-%m-%Y}", "csv": "true", **({"symbol": symbol} if symbol else {})},
    )
    df = pd.read_csv(io.StringIO(r.content.decode("utf-8-sig")), dtype=str, keep_default_na=False)
    df.columns = [x.strip() for x in df.columns]
    df = df.rename(columns=_SHORT_COLS if kind == "short_selling" else _DEAL_COLS)
    for col in ("BD_QTY_TRD", "BD_TP_WATP", "SS_QTY"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col].str.replace(",", ""), errors="coerce")
    return df


def collect(c: Clients, store: Store, start: date, end: date, exchanges=("NSE", "BSE")) -> None:
    windows = list(chunks(start, end, 90))
    if "NSE" in exchanges:
        for kind in NSE_TYPES:
            for s, e in tqdm(windows, desc=f"NSE {kind}", unit="qtr"):
                key = f"{s:%Y%m%d}_{e:%Y%m%d}"
                if store.exists(f"deals/nse_{kind}", key) and e < date.today():
                    continue
                try:
                    store.write(_nse_deals(c, kind, s, e), f"deals/nse_{kind}", key)
                except Exception as ex:  # noqa: BLE001
                    log.warning("NSE %s %s: %s", kind, key, ex)
    if "BSE" in exchanges:
        from . import bse_extra

        for kind in ("block", "bulk"):
            for s, e in tqdm(windows, desc=f"BSE {kind} deals", unit="qtr"):
                key = f"{s:%Y%m%d}_{e:%Y%m%d}"
                if store.exists(f"deals/bse_{kind}", key) and e < date.today():
                    continue
                try:
                    store.write(bse_extra.deals(c, kind, s, e), f"deals/bse_{kind}", key)
                except Exception as ex:  # noqa: BLE001
                    log.warning("BSE %s deals %s: %s", kind, key, ex)
