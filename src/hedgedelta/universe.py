"""Company universe: every NSE and BSE listed equity, joined on ISIN."""
from __future__ import annotations

import logging
import re


from .clients import Clients
from .storage import Store
from .system import Later

pd = Later("pandas")

log = logging.getLogger("hedgedelta.universe")



def nse_equities(c: Clients, store: Store) -> pd.DataFrame:
    url = f"{c.nse.archive_url}/content/equities/EQUITY_L.csv"
    path = c.nse.download_document(url, folder=store.cache)
    df = pd.read_csv(path)
    df.columns = [col.strip() for col in df.columns]
    df = df.rename(
        columns={
            "SYMBOL": "nse_symbol",
            "NAME OF COMPANY": "name",
            "SERIES": "nse_series",
            "DATE OF LISTING": "nse_listing_date",
            "ISIN NUMBER": "isin",
            "FACE VALUE": "face_value",
            "MARKET LOT": "market_lot",
            "PAID UP VALUE": "paid_up_value",
        }
    )
    return df


def bse_equities(c: Clients) -> pd.DataFrame:
    rows: list[dict] = []
    try:
        rows = c.bse.listSecurities(group="", segment="Equity", status="Active")
    except Exception as e:  # some versions validate `group`; fall back to looping groups
        log.info("BSE full list failed (%s); fetching group by group", e)
        for g in c.bse.getScripGroups():
            try:
                rows += c.bse.listSecurities(group=g, segment="Equity", status="Active")
            except Exception as ge:  # noqa: BLE001
                log.warning("BSE group %s failed: %s", g, ge)
    df = pd.DataFrame(rows)
    ren = {}
    for col in df.columns:
        lc = col.lower()
        if lc in ("scrip_cd", "scripcode", "security_code"):
            ren[col] = "bse_code"
        elif lc in ("scrip_id", "scripid", "security_id"):
            ren[col] = "bse_symbol"
        elif lc in ("isin_number", "isin_no", "isin"):
            ren[col] = "isin"
        elif lc in ("scrip_name", "issuer_name"):
            ren[col] = "bse_name"
    return df.rename(columns=ren)


def build(c: Clients, store: Store) -> pd.DataFrame:
    nse = nse_equities(c, store)
    store.write(nse, "universe", "nse_equities")
    try:
        bse = bse_equities(c)
        store.write(bse, "universe", "bse_equities")
    except Exception as e:  # noqa: BLE001
        log.error("BSE securities list failed: %s", e)
        bse = pd.DataFrame(columns=["isin", "bse_code"])
    keep = [k for k in ("isin", "bse_code", "bse_symbol", "bse_name", "INDUSTRY", "Industry", "GROUP", "Mktcap") if k in bse.columns]
    merged = nse.merge(bse[keep], on="isin", how="outer") if "isin" in bse.columns else nse
    store.write(merged, "universe", "companies")
    log.info("Universe: %d NSE, %d BSE, %d merged rows", len(nse), len(bse), len(merged))
    return merged


def load(store: Store) -> pd.DataFrame:
    p = store.path("universe", "companies")
    return pd.read_parquet(p) if p.exists() else pd.DataFrame()


def select(
    c: Clients,
    store: Store,
    symbols: list[str] | None = None,
    index: str | None = None,
    limit: int | None = None,
) -> pd.DataFrame:
    """Return the companies to work on, with nse_symbol / bse_code / isin / name."""
    uni = load(store)
    if uni.empty:
        uni = build(c, store)
    if index:
        data = c.nse.list_equity_stocks_by_index(index)
        members = {r["symbol"] for r in data.get("data", []) if r.get("symbol") != index.upper()}
        uni = uni[uni["nse_symbol"].isin(members)]
    if symbols:
        wanted = {s.strip().upper() for s in symbols}
        code = uni.get("bse_code")
        mask = uni["nse_symbol"].astype(str).str.upper().isin(wanted)
        if code is not None:
            mask |= code.astype(str).str.replace(r"\.0$", "", regex=True).isin(wanted)
        uni = uni[mask]
    if limit:
        uni = uni.head(limit)
    return uni.reset_index(drop=True)


def bse_code(row) -> str | None:
    v = row.get("bse_code")
    if v is None or (isinstance(v, float) and pd.isna(v)) or str(v) in ("", "nan", "None"):
        return None
    return re.sub(r"\.0$", "", str(v))


def nse_symbol(row) -> str | None:
    v = row.get("nse_symbol")
    if v is None or (isinstance(v, float) and pd.isna(v)) or str(v) in ("", "nan", "None"):
        return None
    return str(v)
