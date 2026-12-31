"""BSE endpoints not covered by the `bse` package (verified against bseindia.com, Dec 2026)."""
from __future__ import annotations

from datetime import date


from .clients import Clients
from .system import Later

pd = Later("pandas")

API = "https://api.bseindia.com/BseIndiaAPI/api"
DEAL_TYPE = {"bulk": "1", "block": "2"}


def deals(c: Clients, kind: str, start: date, end: date, scripcode: str = "") -> pd.DataFrame:
    """Historical BSE bulk or block deals between two dates (all stocks, or one scrip)."""
    r = c.bse.session.get(
        f"{API}/BulkDealData_ng/w",
        params={
            "DealType": DEAL_TYPE[kind],
            "sc_code": scripcode,
            "FDate": f"{start:%d/%m/%Y}",
            "TDate": f"{end:%d/%m/%Y}",
        },
        timeout=60,
    )
    r.raise_for_status()
    df = pd.DataFrame((r.json() or {}).get("Table") or [])
    if not df.empty:
        df["deal_type"] = kind
    return df


def actions(c: Clients, start: date, end: date, scripcode: str = "") -> pd.DataFrame:
    """Corporate actions by ex-date. `bse.actions` sends strSearch=D, which ignores the
    dates and returns only forthcoming actions; strSearch=S honours the range."""
    r = c.bse.session.get(
        f"{API}/DefaultData/w",
        params={
            "ddlcategorys": "E",
            "ddlindustrys": "",
            "segment": "0",
            "strSearch": "S",
            "Fdate": f"{start:%Y%m%d}",
            "TDate": f"{end:%Y%m%d}",
            **({"scripcode": scripcode} if scripcode else {}),
        },
        timeout=60,
    )
    r.raise_for_status()
    return pd.DataFrame(r.json() or [])
