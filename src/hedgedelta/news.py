"""Media news headlines per company from Google News RSS (India edition).

Exchange announcements (hedgedelta.filings) are the official disclosures; this adds
press coverage. Google News RSS returns roughly the latest 100 items per query,
so run it on a schedule (e.g. daily) to build a history over time.
"""
from __future__ import annotations

import logging
import time
import urllib.parse
from datetime import date

from tqdm import tqdm

from .storage import Store, read_rows
from .universe import nse_symbol
from .system import Later

feedparser = Later("feedparser")
pd = Later("pandas")
requests = Later("requests")

log = logging.getLogger("hedgedelta.news")

RSS = "https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"
UA = {"User-Agent": "Mozilla/5.0 (research data collector)"}


def _clean_name(name: str) -> str:
    for suffix in (" Limited", " Ltd.", " Ltd"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    return name.strip()


def fetch(query: str) -> pd.DataFrame:
    url = RSS.format(q=urllib.parse.quote(query))
    r = requests.get(url, headers=UA, timeout=30)
    if r.status_code >= 500:  # often over after a moment
        time.sleep(5)
        r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    feed = feedparser.parse(r.content)
    rows = [
        {
            "title": e.get("title"),
            "link": e.get("link"),
            "published": e.get("published"),
            "source": (e.get("source") or {}).get("title"),
        }
        for e in feed.entries
    ]
    df = pd.DataFrame(rows)
    if not df.empty:
        df["published"] = pd.to_datetime(df["published"], errors="coerce", utc=True)
    return df


def collect(store: Store, companies: pd.DataFrame, days: int = 30, pause: float = 1.5) -> None:
    today = date.today()
    for _, row in tqdm(companies.iterrows(), total=len(companies), desc="news", unit="co"):
        sym = nse_symbol(row) or str(row.get("bse_code"))
        name = _clean_name(str(row.get("name") or row.get("bse_name") or sym))
        q = f'"{name}" when:{days}d'
        try:
            df = fetch(q)
        except Exception as e:  # noqa: BLE001
            log.warning("news %s: %s", sym, e)
            continue
        if df.empty:
            continue
        df.insert(0, "symbol", sym)
        df["query"] = q
        df["fetched_on"] = str(today)
        # Merge with what we already have so repeated runs build a history.
        key = sym
        if store.exists("news/google", key):
            old = read_rows(store.path("news/google", key))
            old["published"] = pd.to_datetime(old["published"], errors="coerce", utc=True)
            df = pd.concat([old, df]).drop_duplicates("link")
        store.write(df.sort_values("published"), "news/google", key)
        time.sleep(pause)
