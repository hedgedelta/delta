"""Corporate actions (splits, bonuses, dividends, rights...) and price adjustment.

Backtests on raw bhavcopy prices are wrong around splits and bonuses. This
module stores the exchanges' corporate-action feeds and turns splits, bonuses
and (optionally) dividends into backward adjustment factors.
"""
from __future__ import annotations

import logging
import re
from datetime import date

from tqdm import tqdm

from . import bse_extra
from .clients import Clients, chunks
from .storage import Store
from .system import Later

np = Later("numpy")
pd = Later("pandas")

log = logging.getLogger("hedgedelta.actions")


def collect(c: Clients, store: Store, start: date, end: date, exchanges=("NSE", "BSE")) -> None:
    for s, e in tqdm(list(chunks(start, end, 90)), desc="corporate actions", unit="qtr"):
        key = f"{s:%Y%m%d}_{e:%Y%m%d}"
        if "NSE" in exchanges and not store.exists("actions/nse", key):
            try:
                store.write(pd.DataFrame(c.nse.actions(segment="equities", from_date=s, to_date=e)), "actions/nse", key)
            except Exception as ex:  # noqa: BLE001
                log.error("NSE actions %s failed: %s", key, ex)
        if "BSE" in exchanges and not store.exists("actions/bse", key):
            try:
                store.write(bse_extra.actions(c, s, e), "actions/bse", key)
            except Exception as ex:  # noqa: BLE001
                log.error("BSE actions %s failed: %s", key, ex)


# --------------------------------------------------------------------------- parsing
_NUM = r"(\d+(?:\.\d+)?)"
SPLIT_RE = re.compile(rf"(?:spli?t|sub-?division).*?(?:rs|re)\.?\s*{_NUM}.*?to\s*(?:rs|re)\.?\s*{_NUM}", re.I)
BONUS_RE = re.compile(rf"bonus[^\d]*{_NUM}\s*:\s*{_NUM}", re.I)
DIV_RE = re.compile(rf"(?:rs|re)\.?\s*{_NUM}\s*(?:/-)?\s*per\s*(?:sh|eq)", re.I)
BSE_DIV_RE = re.compile(rf"dividend\s*-\s*(?:rs|re)\.?\s*-\s*{_NUM}", re.I)  # "Final Dividend - Rs. - 5.0000"


def parse_subject(subject: str) -> dict:
    """Return {'split': new/old, 'bonus': held/(held+new), 'dividend': Rs} found in a subject line."""
    s = str(subject or "")
    out: dict[str, float] = {}
    m = SPLIT_RE.search(s)
    if m:
        old, new = float(m.group(1)), float(m.group(2))
        if old > 0 and new > 0 and old != new:
            out["split"] = new / old
    m = BONUS_RE.search(s)
    if m and not re.search(r"ncrps|preference|debenture|ncd", s, re.I):  # bonus of non-equity paper: no share split
        a, b = float(m.group(1)), float(m.group(2))  # a new shares for every b held
        if a > 0 and b > 0:
            out["bonus"] = b / (a + b)
    if re.search(r"dividend", s, re.I):
        amounts = [float(x) for x in DIV_RE.findall(s) or BSE_DIV_RE.findall(s)]
        if amounts:
            out["dividend"] = sum(amounts)
    return out


def events(store: Store, exchange: str = "nse") -> pd.DataFrame:
    """Normalised events table: symbol/bse_code, ex_date, kind, value, subject."""
    raw = store.read(f"actions/{exchange}")
    if raw.empty:
        return pd.DataFrame(columns=["symbol", "ex_date", "kind", "value", "subject"])
    cols = {c.lower(): c for c in raw.columns}
    subj = cols.get("subject") or cols.get("purpose")
    exd = cols.get("exdate") or cols.get("ex_date")
    sym = cols.get("symbol") or cols.get("scrip_code")
    rows = []
    for _, r in raw.iterrows():
        try:
            ex = pd.to_datetime(r[exd], dayfirst=not str(r[exd]).isdigit(), errors="coerce")
        except Exception:  # noqa: BLE001
            continue
        if pd.isna(ex):
            continue
        for kind, val in parse_subject(r[subj]).items():
            rows.append({"symbol": str(r[sym]), "ex_date": ex.normalize(), "kind": kind, "value": val, "subject": r[subj]})
    return pd.DataFrame(rows).drop_duplicates(["symbol", "ex_date", "kind", "value"])


def adjusted_prices(prices: pd.DataFrame, ev: pd.DataFrame, dividends: bool = False, key: str = "symbol") -> pd.DataFrame:
    """Backward-adjust OHLC and volume for splits/bonuses (and dividends if asked).

    `prices` is the output of hedgedelta.prices.load() for one exchange. Use
    key="bse_code" with BSE prices and events(store, "bse"). Adds
    adj_factor, adj_open, adj_high, adj_low, adj_close, adj_volume.
    """
    px = prices.sort_values([key, "date"]).copy()
    px[key] = px[key].astype(str)
    px["date"] = pd.to_datetime(px["date"])
    px["adj_factor"] = 1.0
    px["vol_factor"] = 1.0
    kinds = {"split", "bonus"} | ({"dividend"} if dividends else set())
    ev = ev[ev["kind"].isin(kinds)]
    by_sym = {s: g for s, g in ev.groupby("symbol")}
    out = []
    for sym, g in px.groupby(key, sort=False):
        e = by_sym.get(sym)
        if e is not None:
            g = g.copy()
            dates = g["date"].values
            for _, r in e.iterrows():
                before = dates < np.datetime64(r["ex_date"])
                if not before.any() or before.all():
                    continue
                if r["kind"] == "dividend":
                    prev_close = g.loc[before, "close"].iloc[-1]
                    if prev_close and prev_close > r["value"]:
                        g.loc[before, "adj_factor"] *= 1 - r["value"] / prev_close
                else:
                    g.loc[before, "adj_factor"] *= r["value"]
                    g.loc[before, "vol_factor"] *= r["value"]
        out.append(g)
    px = pd.concat(out, ignore_index=True)
    for col in ("open", "high", "low", "close"):
        px[f"adj_{col}"] = px[col] * px["adj_factor"]
    px["adj_volume"] = px["volume"] / px["vol_factor"]
    return px.drop(columns="vol_factor")
