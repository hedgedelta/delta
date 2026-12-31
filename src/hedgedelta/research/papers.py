"""Research papers on quantitative finance, and the trading ideas in them, tested on Indian shares.

The papers come from arXiv (export.arxiv.org), whose terms allow collecting them through its API, one call every 3 seconds, and from the
daily lists of Quantocracy (quantocracy.com), whose robots.txt allows everything: its RSS feed, one page every 5 seconds, gives the quant
articles and papers it links to, with their short descriptions. SSRN refuses automated access (it blocks scripts), so it is not collected.
Only what arXiv publishes openly is kept: title, authors, abstract, dates, categories and the link; the papers themselves stay there.

From each abstract the ideas that can be tested on daily prices are recognised (FAMILIES): momentum, reversal, low volatility, trend
filters and so on. Each idea has one plain rule; strategies.py tests it on NSE shares against portfolios drawn by chance."""
from __future__ import annotations

import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path

log = logging.getLogger(__name__)

API = "https://export.arxiv.org/api/query"
AGENT = {"User-Agent": "HedgeDelta-Research/1.0 (papers for a local research page)"}
WAIT = 3.2  # seconds between calls, as arXiv asks
EACH = 200  # papers a call
FIRST = 3000  # papers on the first run; afterwards only the new ones
SECTIONS = {"q-fin.PM": "Portfolio management", "q-fin.TR": "Trading and market microstructure", "q-fin.ST": "Statistical finance",
            "q-fin.CP": "Computational finance", "q-fin.MF": "Mathematical finance", "q-fin.PR": "Pricing of securities", "q-fin.RM": "Risk management",
            "q-fin.GN": "General finance", "q-fin.EC": "Economics"}
A = "{http://www.w3.org/2005/Atom}"

# Ideas that daily prices can test, and the words that show a paper is about one. Order matters: the first that fits names the paper's idea.
FAMILIES = {
    "momentum": ("Momentum", "Buy what rose most over the last 12 months, leaving out the last month.",
                 r"\bmomentum\b|\btrend[- ]following\b|time[- ]series momentum|cross[- ]sectional momentum|past winners"),
    "reversal": ("Short-term reversal", "Buy what fell most over the last week: it often bounces back.",
                 r"\breversal\b|mean[- ]reversion|mean[- ]reverting|\bcontrarian\b|overreaction"),
    "lowvol": ("Low volatility", "Buy the shares that swung least over the last 3 months.",
               r"low[- ]volatility|low[- ]risk anomaly|\bbetting against beta\b|idiosyncratic volatility|minimum[- ]variance"),
    "kalman": ("Kalman trend", "Buy the strongest trends as a Kalman filter sees them: it turns sooner than a moving average.",
               r"\bkalman\b|state[- ]space|hidden markov|regime[- ]switching|\bfilter(ing)?\b.*\btrend"),
    "high52": ("Near the 52-week high", "Buy the shares closest to their high of the last year.",
               r"52[- ]week high|anchoring|all[- ]time high|price ceiling"),
    "breakout": ("Moving average trend", "Buy shares above their 200-day average, strongest first.",
                 r"moving average|death cross|golden cross|technical (analysis|trading) rule|\bbreakout\b|channel|crossover"),
    "volume": ("Volume and attention", "Buy shares with rising prices on unusually heavy trading.",
               r"trading volume|\bturnover\b|\battention\b|order flow|order imbalance|\bliquidity\b"),
    "quality": ("Steady risers", "Buy the shares that rose most smoothly over the year: the rise divided by its swing.",
                r"sharpe|risk[- ]adjusted|information ratio|\bquality\b|smooth"),
}


def folder(root: Path) -> Path:
    f = Path(root) / "research" / "papers"
    f.mkdir(parents=True, exist_ok=True)
    return f


def family(text: str) -> str | None:
    t = text.lower()
    for key, (_, _, words) in FAMILIES.items():
        if re.search(words, t):
            return key
    return None


def parse(xml: str) -> list[dict]:
    out = []
    for e in ET.fromstring(xml).findall(f"{A}entry"):
        link = (e.findtext(f"{A}id") or "").strip()
        m = re.search(r"abs/([^v]+)(v\d+)?$", link)
        if not m:
            continue
        title = " ".join((e.findtext(f"{A}title") or "").split())
        summary = " ".join((e.findtext(f"{A}summary") or "").split())
        cats = [c.get("term") for c in e.findall(f"{A}category") if c.get("term")]
        out.append({"source": "arXiv", "id": m[1], "title": title, "summary": summary, "authors": [" ".join((a.findtext(f"{A}name") or "").split()) for a in e.findall(f"{A}author")][:12],
                    "published": (e.findtext(f"{A}published") or "")[:10], "updated": (e.findtext(f"{A}updated") or "")[:10],
                    "section": next((SECTIONS[c] for c in cats if c in SECTIONS), "Quantitative finance"), "categories": cats,
                    "link": f"https://arxiv.org/abs/{m[1]}", "pdf": f"https://arxiv.org/pdf/{m[1]}", "idea": family(f"{title} {summary}")})
    return out


QUANTOCRACY = "https://quantocracy.com/category/daily-wraps/feed/"  # the main feed does not page back
QUANTO_WAIT, QUANTO_FIRST = 5.0, 40  # seconds between pages (its Crawl-Delay is not set; SSRN's 5 s as a polite measure); pages on the first run


def parse_quanto(xml: str) -> list[dict]:
    """The links of Quantocracy's daily lists: title, the blog or journal in brackets, the short description, the day."""
    import html
    from email.utils import parsedate_to_datetime

    out = []
    for item in ET.fromstring(xml).iter("item"):
        when = item.findtext("pubDate") or ""
        try:
            day = parsedate_to_datetime(when).date().isoformat()
        except (TypeError, ValueError):
            day = ""
        body = item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or ""
        for m in re.finditer(r'class="qo-title" href="([^"]+)"[^>]*>(.*?)</a>.*?class="qo-description">(.*?)</div>', body, re.S):
            link, title, desc = m[1], " ".join(html.unescape(re.sub(r"<[^>]+>", "", m[2])).split()), " ".join(html.unescape(re.sub(r"<[^>]+>", "", m[3])).split())
            src = re.search(r"\[([^\]]+)\]\s*$", title)
            name = title[:src.start()].strip() if src else title
            out.append({"id": "q:" + re.sub(r"[?#].*$", "", link).rstrip("/"), "title": name, "summary": desc, "authors": [src[1]] if src else [],
                        "published": day, "updated": day, "section": "Quant blogs and papers (Quantocracy)", "categories": [], "source": "Quantocracy",
                        "link": link, "pdf": link if link.lower().endswith(".pdf") else None, "idea": family(f"{name} {desc}")})
    return out


def collect_quanto(root: Path, going=lambda: True, told=lambda t: None) -> int:
    import requests

    have = kept(root)
    known = {p["id"] for p in have}
    first = not any(p.get("source") == "Quantocracy" for p in have)
    new: list[dict] = []
    for page in range(1, (QUANTO_FIRST if first else 6) + 1):
        if not going():
            break
        told(f"Collecting from Quantocracy: page {page}")
        try:
            r = requests.get(QUANTOCRACY, params={"paged": page} if page > 1 else None, headers=AGENT, timeout=60)
        except requests.RequestException as e:
            log.info("quantocracy: %s", e)
            break
        if r.status_code != 200:
            break
        got = parse_quanto(r.text)
        fresh = [p for p in got if p["id"] not in known]
        new += fresh
        known |= {p["id"] for p in fresh}
        if not got or (not first and len(fresh) < len(got)) or (first and page > 1 and not fresh):  # the end, or back where it began
            break
        time.sleep(QUANTO_WAIT)
    if new:
        allp = sorted(new + kept(root), key=lambda p: p["published"], reverse=True)
        (folder(root) / "papers.json").write_text(json.dumps(allp, ensure_ascii=False), encoding="utf-8")
    return len(new)


def kept(root: Path) -> list[dict]:
    p = folder(root) / "papers.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def collect(root: Path, most: int | None = None, going=lambda: True, told=lambda t: None) -> int:
    """New papers, newest first, until one already kept turns up. Returns how many were added."""
    import requests

    have = kept(root)
    known = {p["id"] for p in have}
    most = most or (FIRST if not have else 1000)
    new: list[dict] = []
    for start in range(0, most, EACH):
        if not going():
            break
        told(f"Collecting papers from arXiv: {len(new) + len(have):,} so far")
        r = None
        for attempt in range(4):
            try:
                r = requests.get(API, params={"search_query": "cat:q-fin.*", "sortBy": "submittedDate", "sortOrder": "descending",
                                              "start": start, "max_results": EACH}, headers=AGENT, timeout=60)
                if r.status_code == 200:
                    break
            except requests.RequestException as e:
                log.info("arxiv: %s", e)
            time.sleep(WAIT * (attempt + 2))
        if r is None or r.status_code != 200:
            break
        got = parse(r.text)
        fresh = [p for p in got if p["id"] not in known]
        new += fresh
        known |= {p["id"] for p in fresh}
        if not got or (have and len(fresh) < len(got)):  # reached what was kept before
            break
        time.sleep(WAIT)
    if new:
        allp = sorted(new + have, key=lambda p: p["published"], reverse=True)
        (folder(root) / "papers.json").write_text(json.dumps(allp, ensure_ascii=False), encoding="utf-8")
    try:
        added = collect_quanto(root, going, told)
    except Exception as e:  # noqa: BLE001 - arXiv's papers are kept all the same
        log.info("quantocracy: %s", e)
        added = 0
    (folder(root) / "checked").write_text(time.strftime("%Y-%m-%d %H:%M"), encoding="utf-8")
    return len(new) + added


def due(root: Path, hours: float = 6) -> bool:
    p = folder(root) / "checked"
    return not p.exists() or time.time() - p.stat().st_mtime > hours * 3600


def overview(root: Path, q: str = "", idea: str = "", most: int = 120) -> dict:
    """What the page shows: the papers (found by words or idea), and how many each idea and section has."""
    from . import strategies

    allp = kept(root)
    counts, sections = {}, {}
    for p in allp:
        if p.get("idea"):
            counts[p["idea"]] = counts.get(p["idea"], 0) + 1
        sections[p["section"]] = sections.get(p["section"], 0) + 1
    words = [w for w in q.lower().split() if w]
    for p in allp:
        p.setdefault("source", "arXiv")
    hits = [p for p in allp if (not idea or p.get("idea") == idea) and all(w in f"{p['title']} {p['summary']} {' '.join(p['authors'])}".lower() for w in words)]
    tested = strategies.results(root)
    ideas = [{"key": k, "name": n, "rule": rule, "papers": counts.get(k, 0), "test": tested.get(k)} for k, (n, rule, _) in FAMILIES.items()]
    p = folder(root) / "checked"
    return {"papers": hits[:most], "found": len(hits), "total": len(allp), "by_source": {s: sum(p["source"] == s for p in allp) for s in ("arXiv", "Quantocracy", "Turnleaf", "SSRN")}, "ideas": ideas, "sections": sorted(sections.items(), key=lambda x: -x[1]),
            "checked": p.read_text(encoding="utf-8") if p.exists() else None, "tested_on": strategies.tested_on(root)}


def main(root: Path) -> None:
    from . import strategies

    n = collect(root, told=log.info)
    log.info("papers: %d new", n)
    strategies.run(root, told=log.info)


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    main(Path(sys.argv[1]))
