"""Every mutual fund scheme in India, from AMFI (the mutual fund industry body): its type, class and category as SEBI groups
them, the fund house, plan and option, the latest NAV, and returns from AMFI's NAVs of 1 month, 1, 3 and 5 years ago.

Kept in data/funds: schemes.parquet (refreshed once a day), and nav-<date>.txt, the NAVs of one past day (kept for good).
"""
from __future__ import annotations

import logging
import re
import time
from datetime import date, timedelta
from pathlib import Path

import requests

from .system import Later

pd = Later("pandas")
log = logging.getLogger("hedgedelta.funds")

NOW = "https://portal.amfiindia.com/spages/NAVAll.txt"
ON_DAY = "https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx?frmdt={:%d-%b-%Y}"
AGENT = {"User-Agent": "Mozilla/5.0 (compatible; delta market data)"}
BACK = {"1m": 30, "1y": 365, "3y": 3 * 365, "5y": 5 * 365}
CLASSES = ["Equity", "Debt", "Hybrid", "Index funds", "ETFs", "Fund of funds", "Solution oriented", "Other"]


def folder(root: Path) -> Path:
    p = Path(root) / "funds"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _get(url: str) -> str:
    r = requests.get(url, headers=AGENT, timeout=120)
    r.raise_for_status()
    return r.content.decode("utf-8", "replace")


def kind(heading: str) -> tuple[str, str, str]:
    """'Open Ended Schemes(Equity Scheme - Large Cap Fund)' -> ('Open ended', 'Equity', 'Large Cap Fund')."""
    m = re.match(r"\s*(Open|Close|Interval)\w*\s+Ended\s+Schemes?\s*\((.*)\)\s*$", heading, re.I) or re.match(r"\s*(Interval) Fund Schemes?\s*\((.*)\)\s*$", heading, re.I)
    if not m:
        return "Other", "Other", heading.strip()
    structure = {"open": "Open ended", "close": "Close ended", "interval": "Interval"}[m[1].lower()]
    inside = m[2].replace("**", "").strip()
    group, _, category = inside.partition(" - ")
    category = (category or group).strip()
    g = group.lower()
    cls = ("ETFs" if "exchange traded" in g or "etf" in g.split() else "Index funds" if "index fund" in g
           else "Fund of funds" if "fund of funds" in g or "fof" in category.lower() and "other" in g
           else "Solution oriented" if "solution" in g or "life cycle" in g or "child" in g or "retirement" in g
           else "Equity" if "equity" in g or "elss" in g or g in ("growth",)
           else "Debt" if any(w in g for w in ("debt", "income", "gilt", "money market", "liquid"))
           else "Hybrid" if "hybrid" in g or "balanced" in g
           else "Other")
    if cls == "Other" and "other scheme" in g:  # 'Other Scheme - Index Funds', '- Gold ETF', '- FoF Domestic'
        c = category.lower()
        cls = "Index funds" if "index" in c else "ETFs" if "etf" in c else "Fund of funds" if "fof" in c or "fund of funds" in c else "Other"
    category = re.sub(r"\s+", " ", category)
    return structure, cls, SAME.get(category.lower(), category)


SAME = {"elss- tax saver fund": "ELSS", "banking and psu fund": "Banking and PSU Debt Fund", "gilt": "Gilt Fund", "other etf": "Other ETFs",
        "fof domestic": "Domestic fund of funds", "fund of funds scheme (domestic)": "Domestic fund of funds", "fof overseas": "Overseas fund of funds",
        "fund of funds investing overseas": "Overseas fund of funds", "sectoral/ thematic": "Sectoral or thematic", "income": "Income (mostly fixed term plans)",
        "growth": "Growth (older category)", "dynamic bond": "Dynamic Bond Fund"}


def parse_now(text: str) -> list[dict]:
    """NAVAll.txt: a heading line for each kind, a line for each fund house, then one line per scheme."""
    rows, heading, house = [], "", ""
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("Scheme Code"):
            continue
        if ";" not in s:
            if re.search(r"Ended Schemes|Interval Fund", s, re.I):
                heading = s
            else:
                house = s
            continue
        f = s.split(";")
        if len(f) < 8 or not f[0].strip().isdigit():
            continue
        try:
            nav = float(f[6])
        except ValueError:
            nav = None
        structure, cls, category = kind(heading)
        rows.append({"code": int(f[0]), "isin": f[1].strip() if f[1].strip() not in ("-", "") else None,
                     "isin_reinvest": f[2].strip() if f[2].strip() not in ("-", "") else None, "scheme": f[3].strip(),
                     "plan": f[4].strip() or None, "option": f[5].strip() or None, "nav": nav,
                     "nav_date": pd.to_datetime(f[7].strip(), format="%d-%b-%Y", errors="coerce"),
                     "house": house, "structure": structure, "asset_class": cls, "category": category})
    return rows


def parse_day(text: str) -> dict[int, float]:
    """The NAV-on-a-day report: Scheme Code;Scheme Name;Plan;Option;ISIN;ISIN;Net Asset Value;Date."""
    out = {}
    for line in text.splitlines():
        f = line.split(";")
        if len(f) >= 8 and f[0].strip().isdigit():
            try:
                out[int(f[0])] = float(f[-2])
            except ValueError:
                pass
    return out


def navs_on(root: Path, day: date) -> tuple[date, dict[int, float]]:
    """The NAVs of `day`, or of the working day before it: a past day is downloaded once and kept."""
    for back in range(6):
        d = day - timedelta(days=back)
        f = folder(root) / f"nav-{d:%Y-%m-%d}.txt"
        if f.exists():
            got = parse_day(f.read_text(encoding="utf-8"))
        else:
            text = _get(ON_DAY.format(d))
            got = parse_day(text)
            if len(got) > 1000:
                f.write_text(text, encoding="utf-8")
            time.sleep(1)
        if len(got) > 1000:  # a holiday gives none
            return d, got
    return day, {}


def record(root: Path) -> int:
    """Download today's list and the NAVs of the days the returns are measured from. Returns the schemes saved."""
    out = folder(root) / "schemes.parquet"
    if out.exists() and time.time() - out.stat().st_mtime < 6 * 3600:
        return 0
    rows = parse_now(_get(NOW))
    if len(rows) < 5000:
        raise RuntimeError(f"AMFI sent only {len(rows)} schemes")
    df = pd.DataFrame(rows)
    last = df["nav_date"].max().date()
    for key, days in BACK.items():
        try:
            d, navs = navs_on(root, last - timedelta(days=days))
        except Exception as e:  # noqa: BLE001 - a return left blank, the rest still saved
            log.info("AMFI NAVs %s back: %s", key, e)
            continue
        years = days / 365
        then = df["code"].map(navs)
        ratio = df["nav"] / then
        df[f"ret_{key}"] = (ratio ** (1 / years) - 1) if years > 1 else ratio - 1
        df.loc[(then <= 0) | then.isna(), f"ret_{key}"] = None
    tmp = out.with_suffix(".part")
    df.to_parquet(tmp, index=False)
    tmp.replace(out)
    for old in folder(root).glob("nav-*.txt"):  # keep the days still used, and a few spare
        if (date.today() - date.fromisoformat(old.stem[4:])).days > 5 * 365 + 40:
            old.unlink(missing_ok=True)
    return len(df)


def load(root: Path):
    """The saved schemes, or None before the first download."""
    p = folder(root) / "schemes.parquet"
    return pd.read_parquet(p) if p.exists() else None
