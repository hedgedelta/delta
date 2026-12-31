"""Sector / industry of every company, in the 4-level classification NSE and BSE share.

BSE covers almost every company, so NSE is only asked about NSE-only ones.
Resumable: saves every 200 companies and only fetches those still missing.
"""
from __future__ import annotations

import logging
import time

from tqdm import tqdm

from . import universe
from .clients import Clients
from .storage import Store
from .universe import bse_code, nse_symbol
from .system import Later

pd = Later("pandas")

log = logging.getLogger("hedgedelta.sectors")
API = "https://api.bseindia.com/BseIndiaAPI/api/ComHeadernew/w"


def _from_bse(c: Clients, code: str) -> dict:
    time.sleep(0.35)  # about 3 requests a second at most
    r = c.bse.session.get(API, params={"quotetype": "EQ", "scripcode": code, "seriesid": ""}, timeout=30)
    r.raise_for_status()
    d = r.json()
    return {"macro": d.get("Sector"), "sector": d.get("IndustryNew"), "industry": d.get("IGroup"), "basic_industry": d.get("ISubGroup")}


def _from_nse(c: Clients, symbol: str, series: str | None = None) -> dict:
    d = c.nse.quote(symbol, series=series or "EQ")  # SME companies (SM, ST) are not found as EQ
    d = d.get("secInfo") or d["equityResponse"][0]["secInfo"]
    return {"macro": d.get("macro"), "sector": d.get("sector"), "industry": d.get("industryInfo"), "basic_industry": d.get("basicIndustry")}


def _not_in_lists(store: Store, known: set):
    """Listed equities the database has that the company lists lack, with their NSE symbol and series."""
    import duckdb

    db = store.root / "market.duckdb"
    if not db.exists():
        return pd.DataFrame()
    try:
        con = duckdb.connect(str(db), read_only=True)
    except duckdb.Error:  # a delta window is loading it: next time
        return pd.DataFrame()
    try:
        rows = con.execute("""SELECT isin, nse_symbol, series AS nse_series, bse_code FROM companies WHERE instrument_type = 'Equity'
            AND coalesce(currently_listed, true) AND isin IS NOT NULL AND (nse_symbol IS NOT NULL OR bse_code IS NOT NULL)""").df()
    finally:
        con.close()
    return rows[~rows["isin"].isin(known)]


def collect(c: Clients, store: Store, limit: int | None = None) -> int:
    uni = universe.load(store)
    p = store.path("universe", "sectors")
    old = pd.read_parquet(p) if p.exists() else pd.DataFrame(columns=["isin"])
    if "checked" not in old.columns:
        old["checked"] = None
    # New companies, and once a week the ones the exchanges had no sector for yet: SME and newly listed ones get one later.
    week_ago = pd.Timestamp.today().normalize() - pd.Timedelta(days=7)
    when = pd.to_datetime(old["checked"], errors="coerce")
    blank = (old["sector"].isna() & (when.isna() | (when < week_ago))) if len(old) and "sector" in old else pd.Series(False, index=old.index)
    again = set(old.loc[blank, "isin"])
    extra = _not_in_lists(store, set(uni["isin"]))  # SME companies: in the database from their prices, not in the two lists
    if len(extra):
        uni = pd.concat([uni, extra], ignore_index=True)
    todo = uni[~uni["isin"].isin(old["isin"]) | uni["isin"].isin(again)]
    if limit:
        todo = todo.head(limit)
    rows, added = [], 0

    def save():
        nonlocal old, rows
        if rows:
            new = pd.DataFrame(rows)
            old = old[~old["isin"].isin(new["isin"])]  # a second try replaces the first
            old = pd.concat([old, new], ignore_index=True) if len(old) else new
            store.write(old, "universe", "sectors")
            rows = []

    for _, r in tqdm(todo.iterrows(), total=len(todo), desc="sectors", unit="co"):
        sym, code = nse_symbol(r), bse_code(r)
        series = r.get("nse_series") if isinstance(r.get("nse_series"), str) else None
        try:
            d = _from_bse(c, code) if code else _from_nse(c, sym, series)
            if code and sym and not d.get("sector"):  # BSE has none yet: NSE may
                d = _from_nse(c, sym, series)
        except Exception as e:  # noqa: BLE001
            log.warning("sector %s: %s", sym or code, e)
            continue
        rows.append({"isin": r["isin"], "nse_symbol": sym, "bse_code": code, **{k: (v or "").strip() or None for k, v in d.items()},
                     "checked": pd.Timestamp.today().date()})
        added += 1
        if len(rows) >= 200:
            save()
    save()
    return added
