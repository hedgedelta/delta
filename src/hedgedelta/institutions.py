"""Institutions: what the big investors bought and sold, beyond the block and bulk deals.

Two sections, from what is published:
  FII and DII    NSE's figures of each evening: what foreign (FII/FPI) and Indian institutions (DII) bought and sold in the cash
                 market of NSE, BSE and MSEI, in ₹ crore. Totals of each kind, without names: no exchange gives names below a
                 block or bulk deal. delta keeps each day, so the history grows from the first day it looked.
  Mutual funds   Every fund house publishes each month every share each scheme holds. Two months side by side are what each
                 scheme bought and sold that month, by name, in shares and ₹. Read from the fund houses' own sites, those
                 that put the files on their pages: PPFAS, DSP and Tata for now.

Kept in data/institutions/. As tables for SQL: fii_dii, mf_holdings, mf_changes."""
from __future__ import annotations

import io
import json
import logging
import re
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

log = logging.getLogger("hedgedelta.institutions")
UA = {"User-Agent": "Mozilla/5.0"}
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]


def home() -> Path:
    from . import app

    p = app.data() / "institutions"
    p.mkdir(parents=True, exist_ok=True)
    return p


# --------------------------------------------------------------------------- FII and DII
def fetch_flows() -> list[dict]:
    """Today's figures from NSE: [{date, category, buy, sell, net}] in ₹ crore."""
    import tempfile

    from nse import NSE

    n = NSE(download_folder=tempfile.mkdtemp(), timeout=30)
    try:
        r = n._transport.request(f"{n.base_url}/fiidiiTradeReact")
        got = r.json()
    finally:
        n.exit()
    return [{"date": datetime.strptime(x["date"], "%d-%b-%Y").date(), "category": "FII" if "FII" in x["category"] else "DII",
             "buy": float(x["buyValue"]), "sell": float(x["sellValue"]), "net": float(x["netValue"])} for x in got]


def record_flows(root: Path | None = None) -> pd.DataFrame:
    """Fetch today's figures and keep them with the days before."""
    p = (Path(root) / "institutions" if root else home()) / "fii_dii.parquet"
    p.parent.mkdir(parents=True, exist_ok=True)
    old = pd.read_parquet(p) if p.exists() else pd.DataFrame(columns=["date", "category", "buy", "sell", "net"])
    new = pd.DataFrame(fetch_flows())
    both = pd.concat([old, new]).drop_duplicates(["date", "category"], keep="last").sort_values(["date", "category"], ascending=[False, True])
    both.to_parquet(p, index=False)
    return both


def flows() -> pd.DataFrame:
    p = home() / "fii_dii.parquet"
    fresh = p.exists() and datetime.now() - datetime.fromtimestamp(p.stat().st_mtime) < timedelta(hours=1)
    if not fresh:
        try:
            return record_flows()
        except Exception as e:  # noqa: BLE001 - what was kept
            log.info("FII and DII: %s", e)
    return pd.read_parquet(p) if p.exists() else pd.DataFrame(columns=["date", "category", "buy", "sell", "net"])


# --------------------------------------------------------------------------- mutual funds
def _get(url: str, timeout: int = 120):
    import requests

    r = requests.get(url, headers=UA, timeout=timeout)
    r.raise_for_status()
    return r


def _links(page: str, pattern: str) -> list[str]:
    html = _get(page, 40).text
    base = re.match(r"https?://[^/]+", page)[0]
    found = re.findall(r"""(?:href|src)=["']([^"']+)["']""", html) + re.findall(r"""https?://[^"'\s<>\\]+""", html)
    return list(dict.fromkeys(u if u.startswith("http") else base + u for u in found if re.search(pattern, u, re.I)))


def _when(name: str) -> date | None:
    """The month a file is of, from its name: November_30_2026, 30-november-2026, 30th November 2026, 30 Nov 2026."""
    s = re.sub(r"%20|[_\-.]", " ", name.lower())
    m = re.search(r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\w*\s+(?:\d{1,2}(?:st|nd|rd|th)?\s+)?(20\d\d)", s)
    if not m:
        return None
    month = next(i for i, x in enumerate(MONTHS, 1) if x.startswith(m[1][:3]))
    return date(int(m[2]), month, 1)


def _ppfas() -> dict[date, list[str]]:
    got: dict[date, list[str]] = {}
    for u in _links("https://amc.ppfas.com/downloads/portfolio-disclosure/", r"/portfolio-disclosure/20\d\d/[A-Z]+_PPFAS_Monthly.*\.xlsx?"):
        if d := _when(u.rsplit("/", 1)[-1].split("?")[0]):  # one file for each scheme
            got.setdefault(d, []).append(u)
    return got


def _dsp() -> dict[date, list[str]]:
    got = {}
    for u in _links("https://www.dspim.com/mandatory-disclosures/portfolio-disclosures", r"month[-_ ]?end[-_ ]?portfolio.*\.zip"):
        if "debt" not in u.lower() and "half" not in u.lower() and (d := _when(u.rsplit("/", 1)[-1])) and d not in got:
            got[d] = [u]
    return got


def _tata() -> dict[date, list[str]]:
    got = {}
    for u in _links("https://www.tatamutualfund.com/schemes-related/portfolio", r"/system/files/.*Monthly%20Portfolio.*\.xlsx"):
        u = u.rstrip("\\")
        if (d := _when(u.rsplit("/", 1)[-1])) and d not in got:
            got[d] = [u]
    return got


HOUSES = {"PPFAS": _ppfas, "DSP": _dsp, "Tata": _tata}
EQUITY = re.compile(r"^IN[E9][A-Z0-9]{4}(01|02)[A-Z0-9]{3}$")  # INE + the company + 01 for shares (02 partly paid) + serial + check


def parse(raw: bytes, house: str) -> pd.DataFrame:
    """Every share of every scheme in one file: scheme, isin, name, shares, value in ₹ crore. A zip: its equity workbook."""
    if raw[:2] == b"PK" and not raw[:200].count(b"[Content_Types]") and zipfile.is_zipfile(io.BytesIO(raw)):
        z = zipfile.ZipFile(io.BytesIO(raw))
        names = [n for n in z.namelist() if n.lower().endswith((".xlsx", ".xls")) and "debt" not in n.lower()]
        if names and "xl/workbook.xml" not in z.namelist():
            return pd.concat([parse(z.read(n), house) for n in names] or [pd.DataFrame()], ignore_index=True)
    rows = []
    book = pd.read_excel(io.BytesIO(raw), sheet_name=None, header=None, dtype=object)
    for sheet, df in book.items():
        head = next((i for i in range(min(len(df), 40)) if any(str(v).strip().upper() in ("ISIN", "ISIN CODE", "ISIN NO", "ISIN NO.") for v in df.iloc[i]) and
                     any("QUANTITY" in str(v).upper() for v in df.iloc[i])), None)
        if head is None:
            continue
        cols = [str(v).strip().lower() for v in df.iloc[head]]
        at = lambda word: next((k for k, c in enumerate(cols) if word in c), None)  # noqa: E731
        i_isin, i_name, i_qty, i_val = at("isin"), at("name"), at("quantity"), at("market") if at("market") is not None else at("mkt val")
        if None in (i_isin, i_qty, i_val):
            continue
        i_name = i_name if i_name is not None else i_isin - 1
        scheme = next((str(v).strip() for r in range(head) for v in df.iloc[r] if isinstance(v, str) and len(v.strip()) > 6
                       and not re.search(r"portfolio|statement|as on|^\(|rs\.? in|^index$|suitable|investors should|risk-o-meter", v, re.I)), sheet)
        scheme = re.sub(r"\s*\(.*$", "", scheme).strip() or sheet
        for r in df.iloc[head + 1:].itertuples(index=False):
            isin = str(r[i_isin]).strip().upper()
            if not EQUITY.match(isin):
                continue
            try:
                qty, val = float(r[i_qty]), float(r[i_val])
            except (TypeError, ValueError):
                continue
            rows.append((house, scheme, isin, str(r[i_name]).strip(), qty, val / 100))  # lakh to crore
    return pd.DataFrame(rows, columns=["house", "scheme", "isin", "name", "shares", "crore"]).groupby(["house", "scheme", "isin"], as_index=False).agg(
        name=("name", "first"), shares=("shares", "sum"), crore=("crore", "sum"))


def holdings(house: str, month: date, urls: list[str]) -> pd.DataFrame:
    """One month of one fund house, kept once read."""
    p = home() / "mf" / f"{house}_{month:%Y_%m}.parquet"
    if p.exists():
        return pd.read_parquet(p)
    df = pd.concat([parse(_get(u, 300).content, house) for u in urls], ignore_index=True).assign(month=month)
    p.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(p, index=False)
    return df


def changes(months: int = 2, say=lambda s: None) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """(holdings of the last months, what each scheme bought and sold in the newest month, what went wrong)."""
    every, wrong = [], []
    for house, find in HOUSES.items():
        try:
            have = find()
            for m in sorted(have, reverse=True)[:months]:
                say(f"{house} {m:%b %Y}")
                every.append(holdings(house, m, have[m]))
        except Exception as e:  # noqa: BLE001 - the other houses
            wrong.append(f"{house}: {type(e).__name__}: {e}"[:160])
    if not every:
        return pd.DataFrame(), pd.DataFrame(), wrong
    held = pd.concat(every, ignore_index=True)
    return held, diff(held), wrong


def diff(held: pd.DataFrame) -> pd.DataFrame:
    """What each scheme bought and sold between its last two months."""
    out = []
    for (house, scheme), g in held.groupby(["house", "scheme"]):
        ms = sorted(g["month"].unique())
        if len(ms) < 2:
            continue
        now, before = g[g.month == ms[-1]].set_index("isin"), g[g.month == ms[-2]].set_index("isin")
        for isin in now.index.union(before.index):
            a = before.loc[isin] if isin in before.index else None
            b = now.loc[isin] if isin in now.index else None
            sa, sb = (a["shares"] if a is not None else 0.0), (b["shares"] if b is not None else 0.0)
            if abs(sb - sa) < 1:
                continue
            big = b if sb >= sa else a  # the price from the larger holding: a few shares left have a rounded value
            price = big["crore"] / big["shares"] * 1e7 if big["shares"] else 0
            out.append({"month": ms[-1], "house": house, "scheme": scheme, "isin": isin, "name": (b if b is not None else a)["name"],
                        "before": sa, "after": sb, "change": sb - sa, "crore": round((sb - sa) * price / 1e7, 2),
                        "what": "new" if not sa else "sold all" if not sb else "bought" if sb > sa else "sold"})
    return pd.DataFrame(out)


def _tickers(isins: list[str]) -> dict[str, str]:
    from . import app

    try:
        return dict(app.query(app.db_path(), "SELECT id, ticker FROM company_ids WHERE id_type = 'isin' AND id IN (SELECT unnest(?::VARCHAR[]))", [isins])[1])
    except Exception:  # noqa: BLE001
        return {}


# --------------------------------------------------------------------------- the screen
def show(a) -> None:
    from rich.text import Text

    from . import app

    which = " ".join(getattr(a, "which", None) or []).strip().lower()
    out = app.out
    out.print(Text("Institutions", f"bold {app.LIME}"))
    out.print(Text("What institutions bought and sold beyond the block and bulk deals. Exchanges give no names below those deals, so: "
                   "FII and DII as totals of each day, and mutual funds by name, month by month.", "dim"))
    if which in ("", "all", "fii", "dii", "flows"):
        with app.loading():
            f = flows()
        out.print()
        out.print(Text.assemble(("FII and DII  ", f"bold {app.LIME}"), ("cash market of NSE, BSE and MSEI, ₹ crore. FII: foreign institutions, DII: "
                                                                     "Indian ones (mutual funds, insurers, banks, pension funds).", "dim")))
        if f.empty:
            out.print(Text("  NSE did not answer just now, and nothing was kept yet.", "dim"))
        else:
            wide = f.pivot_table(index="date", columns="category", values=["buy", "sell", "net"]).sort_index(ascending=False)
            rows = [(d, *(wide.loc[d].get((k, c)) for c in ("FII", "DII") for k in ("buy", "sell", "net"))) for d in wide.index[:30]]
            app.emit(app.grid(["Date", "FII bought", "FII sold", "FII net", "DII bought", "DII sold", "DII net"], rows,
                              paint={"FII net": lambda v: app.LOSS if str(v).startswith("-") else app.GAIN, "DII net": lambda v: app.LOSS if str(v).startswith("-") else app.GAIN})[1])
            first = min(f["date"])
            out.print(Text(f"Kept since {first:%d %b %Y}: NSE gives the figures of the latest day only, so each day delta looks adds one.", "dim"))
    if which in ("", "all", "mf", "funds", "mutual") or (which and which not in ("fii", "dii", "flows")):
        with app.loading():
            held, moved, wrong = changes()
        out.print()
        out.print(Text.assemble(("Mutual funds  ", f"bold {app.LIME}"), ("what each scheme bought and sold in the month, by name, from the fund houses' "
                                                                       f"monthly portfolios: {', '.join(HOUSES)}. ₹ crore at the month-end price.", "dim")))
        if moved.empty:
            out.print(Text("  Nothing to compare yet." + (" " + "; ".join(wrong) if wrong else ""), "dim"))
            return
        month = max(moved["month"])
        moved = moved[moved.month == month]
        if which and which not in ("", "all", "mf", "funds", "mutual"):
            moved = moved[moved["name"].str.lower().str.contains(which, regex=False) | moved["scheme"].str.lower().str.contains(which, regex=False)
                          | moved["isin"].str.lower().eq(which)]
        ticker = _tickers(sorted(set(moved["isin"])))
        moved = moved.assign(ticker=moved["isin"].map(ticker).fillna(""))
        by_co = moved.groupby(["isin", "ticker"], as_index=False).agg(name=("name", "first"), crore=("crore", "sum"), schemes=("scheme", "nunique"), shares=("change", "sum"))
        for title, part in (("Bought most", by_co.sort_values("crore", ascending=False).head(15)), ("Sold most", by_co.sort_values("crore").head(15))):
            out.print()
            out.print(Text.assemble((f"{title} in {pd.Timestamp(month):%B %Y}", f"bold {app.LIME}"), ("   all these schemes together", "dim")))
            app.emit(app.grid(["Ticker", "Company", "Shares", "₹ crore", "Schemes"], [(r.ticker or "–", r.name[:40], round(r.shares), r.crore, r.schemes) for r in part.itertuples()],
                              paint={"₹ crore": lambda v: app.LOSS if str(v).startswith("-") else app.GAIN})[1])
        out.print()
        out.print(Text.assemble((f"Every scheme, every change in {pd.Timestamp(month):%B %Y}", f"bold {app.LIME}"), (f"   {app.num(len(moved))}, the largest first", "dim")))
        rows = [(r.house, r.scheme[:38], r.ticker or "–", r.name[:32], r.what, round(r.before), round(r.after), round(r.change), r.crore)
                for r in moved.reindex(moved["crore"].abs().sort_values(ascending=False).index).itertuples()]
        app.emit(app.grid(["House", "Scheme", "Ticker", "Company", "What", "Shares before", "Shares after", "Change", "₹ crore"], rows,
                          paint={"₹ crore": lambda v: app.LOSS if str(v).startswith("-") else app.GAIN, "What": lambda v: app.GAIN if v in ("bought", "new") else app.LOSS})[1])
        if wrong:
            out.print(Text("Not read this time: " + "; ".join(wrong), "dim"))


def register(con) -> None:
    """fii_dii, mf_holdings and mf_changes as tables for SQL, from what is kept."""
    p = home()
    if (p / "fii_dii.parquet").exists():
        con.register("fii_dii", pd.read_parquet(p / "fii_dii.parquet"))
    files = sorted((p / "mf").glob("*.parquet")) if (p / "mf").exists() else []
    if files:
        held = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
        con.register("mf_holdings", held)
        con.register("mf_changes", diff(held))
