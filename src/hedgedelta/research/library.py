"""The papers behind the predictor: Turnleaf Analytics' yearly #QuantLinkADay lists, and the full texts of the papers that may be read.

Nik, 30 Dec 2026: "use all the papers ... download all the papers in background". What can be read is read:
- the lists themselves, on turnleafanalytics.com (its robots.txt allows them), one call every few seconds;
- full texts from arXiv (one call every 3 s, as arXiv asks) and from central banks' open pages;
- never SSRN, which blocks scripts; its papers keep their title and link only.
Full texts are kept as plain text in data/research/papers/full, and each is scanned for the signals it studies.
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import time
from pathlib import Path

from .papers import AGENT, family, folder, kept

log = logging.getLogger(__name__)

LISTS = {2026: "https://turnleafanalytics.com/hundreds-of-quant-papers-from-quantlinkaday-in-2026/",
         2025: "https://turnleafanalytics.com/hundreds-of-quant-papers-from-quantlinkaday-in-2025/",
         2024: "https://turnleafanalytics.com/hundreds-of-quant-papers-from-quantlinkaday-in-2024/",
         2023: "https://turnleafanalytics.com/hundreds-of-quant-papers-from-quantlinkaday-in-2023/"}
LIST_WAIT = 5.0
ARXIV_WAIT = 3.2
OTHER_WAIT = 4.0
MONTHS = {m: i + 1 for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}
LINE = re.compile(r'(\d{2})-([A-Z][a-z]{2})\s*/\s*([^/<]+?)\s*/\s*<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S)
# Signals a paper may study, as words in its text. They pick what the predictor is built from.
SIGNALS = {
    "momentum": r"\bmomentum\b|past (?:12|twelve)[- ]month returns?",
    "reversal": r"short[- ]term reversal|mean[- ]reversion|\breversal\b",
    "low risk": r"low[- ]volatility|low[- ]beta|idiosyncratic volatility|betting against beta",
    "trend": r"trend[- ]following|moving average|time[- ]series momentum",
    "52-week high": r"52[- ]week high",
    "value": r"book[- ]to[- ]market|\bvalue (?:factor|premium|stocks)|earnings yield|price[- ]to[- ]earnings",
    "quality": r"profitability|return on equity|\bquality\b|accruals",
    "size": r"\bsize (?:factor|premium|effect)|small[- ]cap",
    "volume and liquidity": r"\bturnover\b|trading volume|illiquidity|amihud|bid[- ]ask spread",
    "order flow": r"order flow|order imbalance|limit order book|microstructure",
    "institutional money": r"institutional (?:investors?|ownership|flows?|trading)|fund flows?|block trades?|mutual fund (?:flows?|holdings)",
    "insiders": r"insider (?:trading|purchases?|buying|sales?)|director dealings",
    "short selling": r"short (?:selling|interest|sellers?)|securities lending",
    "news and sentiment": r"\bnews\b|sentiment|textual analysis|\bllm\b|large language model|earnings calls?",
    "earnings": r"earnings (?:surprise|announcements?|drift)|post[- ]earnings|\bpead\b",
    "macro and rates": r"interest rates?|inflation|monetary policy|yield curve|central bank",
    "supply chain and shipping": r"supply chains?|shipping|freight|trade routes?|chokepoints?|geopolitic",
    "options and volatility": r"implied volatility|option(?:s)? (?:prices|market)|volatility risk premium|\bvix\b",
    "machine learning": r"machine learning|neural network|deep learning|gradient boosting|random forest|transformer",
}


def full_folder(root: Path) -> Path:
    f = folder(root) / "full"
    f.mkdir(parents=True, exist_ok=True)
    return f


def key(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:16]


def where(url: str) -> str:
    host = re.sub(r"^https?://(www\.)?", "", url).split("/")[0]
    return "arXiv" if "arxiv.org" in host else "SSRN" if "ssrn.com" in host else host


def parse_list(text: str, year: int) -> list[dict]:
    out = []
    for d, mon, topic, url, title in LINE.findall(text):
        title = html.unescape(re.sub(r"<[^>]+>", "", title)).strip()
        if not title or mon not in MONTHS:
            continue
        url = html.unescape(url).strip()
        m = re.search(r"arxiv\.org/(?:abs|pdf)/([\w.\-/]+?)(?:v\d+)?(?:\.pdf)?$", url)
        out.append({"id": "t:" + (("arxiv:" + m.group(1)) if m else url), "title": title, "summary": "", "authors": [where(url)],
                    "published": f"{year}-{MONTHS[mon]:02d}-{int(d):02d}", "section": f"#QuantLinkADay: {topic.strip()}",
                    "link": url, "pdf": f"https://arxiv.org/pdf/{m.group(1)}" if m else (url if url.lower().endswith(".pdf") else ""),
                    "idea": family(title), "source": "Turnleaf", "host": where(url)})
    return out


def collect_lists(root: Path, going=lambda: True, told=lambda t: None, years=None) -> int:
    """The yearly lists; a year already kept is read again only if it is this year's."""
    import requests

    have = kept(root)
    known = {p["id"] for p in have}
    done_years = {p["published"][:4] for p in have if p.get("source") == "Turnleaf"}
    new: list[dict] = []
    for year, url in LISTS.items():
        if years and year not in years or not going():
            continue
        if str(year) in done_years and year != max(LISTS):
            continue
        told(f"Reading Turnleaf's list of {year}")
        try:
            r = requests.get(url, headers=AGENT, timeout=60)
        except requests.RequestException as e:
            log.info("turnleaf: %s", e)
            continue
        if r.status_code == 200:
            fresh = [p for p in parse_list(r.text, year) if p["id"] not in known]
            new += fresh
            known |= {p["id"] for p in fresh}
        time.sleep(LIST_WAIT)
    if new:
        allp = sorted(new + kept(root), key=lambda p: p["published"], reverse=True)
        (folder(root) / "papers.json").write_text(json.dumps(allp, ensure_ascii=False), encoding="utf-8", errors="replace")
    return len(new)


# --------------------------------------------------------------------------- SSRN, through Crossref
# SSRN's own site turns scripts away, and is never read here. Crossref, the registry of DOIs, holds every SSRN paper (DOIs 10.2139/ssrn.N)
# with its title and usually its abstract, through an open API meant for this. So SSRN comes in as title and abstract, the text of the
# paper stays on SSRN (a link to its page is kept). Topics: risk, data, backtesting, factors, trading, portfolios.
CROSSREF = "https://api.crossref.org/works"
CROSSREF_WAIT = 1.5  # seconds between calls
SSRN_TOPICS = ["stock returns anomalies factor", "momentum trading strategy", "backtest overfitting out-of-sample", "portfolio optimization risk",
               "volatility forecasting risk management", "drawdown tail risk value at risk", "market microstructure liquidity order flow",
               "institutional investors fund flows", "insider trading short selling", "earnings announcement drift", "machine learning stock prediction",
               "emerging markets India stock market", "options implied volatility premium", "news sentiment stock returns", "data snooping multiple testing"]
SSRN_BACK = "2018-01-01"
SSRN_DEEP = 1000  # on the first run, the most relevant so many of each topic
FINANCE = re.compile(r"\b(stock|equit|return|portfolio|asset pric|factor|volatil|trading|investor|market|hedge|option|backtest|risk premi|anomal|alpha)", re.I)


def _abstract(x: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", x or "")).replace("Abstract", "", 1).strip()


def parse_crossref(items: list[dict]) -> list[dict]:
    out = []
    for w in items:
        doi = (w.get("DOI") or "").lower()
        m = re.fullmatch(r"10\.2139/ssrn\.(\d+)", doi)
        title = html.unescape(" ".join(w.get("title") or [])).strip()
        if not m or not title:
            continue
        summary = _abstract(w.get("abstract", ""))
        if not FINANCE.search(title + " " + summary):
            continue
        parts = ((w.get("created") or w.get("posted") or {}).get("date-parts") or [[None]])[0]
        when = "-".join(f"{v:02d}" if i else str(v) for i, v in enumerate(parts[:3]) if v) or ""
        if len(when) == 4:
            when += "-01-01"
        elif len(when) == 7:
            when += "-01"
        out.append({"id": f"ssrn:{m.group(1)}", "title": title, "summary": summary[:1500], "authors": [" ".join(filter(None, [a.get("given"), a.get("family")])) for a in (w.get("author") or [])][:6],
                    "published": when, "section": "SSRN", "link": f"https://papers.ssrn.com/sol3/papers.cfm?abstract_id={m.group(1)}", "pdf": "",
                    "idea": family(title + " " + summary), "source": "SSRN", "host": "ssrn.com", "doi": doi})
    return out


def _weigh(p: dict) -> dict[str, int]:
    """Signals of a paper known by title and abstract: named in the title, or twice in the abstract, counts as studied."""
    t, s = signals(p["title"]), signals(p.get("summary", ""))
    return {k: 3 if t.get(k) or s.get(k, 0) >= 2 else 1 for k in set(t) | set(s)}


def collect_ssrn(root: Path, going=lambda: True, told=lambda t: None) -> int:
    """New SSRN papers on the topics: the first time the most relevant of each since 2018, afterwards all that are new since the last look."""
    import requests

    have = kept(root)
    known = {p["id"] for p in have}
    mark = folder(root) / "ssrn.json"
    try:
        last = json.loads(mark.read_text())["since"]
    except (OSError, ValueError, KeyError):
        last = None
    since = last or SSRN_BACK
    today = time.strftime("%Y-%m-%d")
    new: list[dict] = []
    for topic in SSRN_TOPICS:
        if not going():
            break
        told(f"SSRN papers on {topic}")
        cursor, got = "*", 0
        while going():
            q = {"filter": f"prefix:10.2139,from-created-date:{since}", "query.bibliographic": topic, "rows": 500, "cursor": cursor,
                 "select": "DOI,title,abstract,created,posted,author,score"}
            if last is None:
                q["sort"] = "score"
            try:
                r = requests.get(CROSSREF, params=q, headers=AGENT, timeout=90)
            except requests.RequestException as e:
                log.info("crossref: %s", e)
                break
            time.sleep(CROSSREF_WAIT)
            if r.status_code != 200:
                log.info("crossref: %s", r.status_code)
                break
            msg = r.json()["message"]
            items = msg.get("items", [])
            if last is not None:  # a loose search: keep only what matches well
                items = [w for w in items if (w.get("score") or 0) >= 12]
            fresh = [p for p in parse_crossref(items) if p["id"] not in known]
            new += fresh
            known |= {p["id"] for p in fresh}
            got += len(msg.get("items", []))
            cursor = msg.get("next-cursor")
            if not msg.get("items") or not cursor or (last is None and got >= SSRN_DEEP) or (last is not None and got >= 5000):
                break
    if new:
        f = full_folder(root)
        f.mkdir(parents=True, exist_ok=True)
        for p in new:  # read as far as it can be: title and abstract
            (f / f"{key(p['link'])}.json").write_text(json.dumps({"id": p["id"], "title": p["title"], "chars": len(p["summary"]), "signals": _weigh(p), "kind": "abstract"}), encoding="utf-8", errors="replace")
        allp = sorted(new + kept(root), key=lambda p: p["published"], reverse=True)
        (folder(root) / "papers.json").write_text(json.dumps(allp, ensure_ascii=False), encoding="utf-8", errors="replace")
    if going():
        mark.write_text(json.dumps({"since": time.strftime("%Y-%m-%d", time.localtime(time.time() - 3 * 86400)), "at": today}))
    return len(new)


def to_text(data: bytes, kind: str) -> str:
    if data[:4] == b"%PDF" or "pdf" in kind:
        import io

        from pypdf import PdfReader

        try:
            r = PdfReader(io.BytesIO(data))
            return "\n".join((pg.extract_text() or "") for pg in r.pages[:60])
        except Exception as e:  # noqa: BLE001 - a broken PDF is skipped
            log.info("pdf: %s", e)
            return ""
    t = data.decode("utf-8", "replace")
    t = re.sub(r"(?is)<(script|style|nav|header|footer)[^>]*>.*?</\1>", " ", t)
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t)))


def signals(text: str) -> dict[str, int]:
    low = text.lower()
    return {k: n for k, rx in SIGNALS.items() if (n := len(re.findall(rx, low)))}


def wanted(root: Path) -> list[dict]:
    """Papers whose text may be fetched: Turnleaf's first, then arXiv papers on an idea, newest first. SSRN never."""
    have = kept(root)
    got = {p.name[:-5] for p in full_folder(root).glob("*.json")}
    out = []
    for p in have:
        url = p.get("pdf") or p.get("link") or ""
        if not url or "ssrn.com" in url or key(url) in got or p.get("source") == "Quantocracy":
            continue
        if p.get("source") == "Turnleaf" or p.get("idea"):
            out.append(p)
    return sorted(out, key=lambda p: (p.get("source") != "Turnleaf", p["published"]), reverse=False)


def fetch_texts(root: Path, going=lambda: True, told=lambda t: None, most: int = 10_000) -> int:
    import requests

    todo = wanted(root)[:most]
    done = 0
    for n, p in enumerate(todo):
        if not going():
            break
        url = p.get("pdf") or p["link"]
        arxiv = "arxiv.org" in url
        if arxiv:
            url = url.replace("://arxiv.org/", "://export.arxiv.org/")  # arXiv asks scripts to use this address
        told(f"Reading the papers: {n + 1:,} of {len(todo):,}")
        try:
            r = requests.get(url, headers=AGENT, timeout=90)
        except requests.RequestException as e:
            log.info("paper %s: %s", url, e)
            time.sleep(OTHER_WAIT)
            continue
        if r.status_code == 200 and len(r.content) < 40_000_000:
            text = to_text(r.content, r.headers.get("content-type", ""))[:300_000]
            if len(text) > 800:
                k = key(p.get("pdf") or p["link"])
                (full_folder(root) / f"{k}.txt").write_text(text, encoding="utf-8", errors="replace")
                (full_folder(root) / f"{k}.json").write_text(json.dumps({"id": p["id"], "title": p["title"], "chars": len(text), "signals": signals(text)}), encoding="utf-8", errors="replace")
                done += 1
        elif r.status_code in (403, 429):
            time.sleep(60)  # asked to slow down
        time.sleep(ARXIV_WAIT if arxiv else OTHER_WAIT)
    return done


def evidence(root: Path) -> dict:
    """What the read papers study: for each signal, how many papers and which ones. Counted again only when a paper was
    added or changed since the last count (tens of thousands of small files take seconds to read)."""
    import os

    folder = full_folder(root)
    try:
        with os.scandir(folder) as it:
            names = [(e.name, e.stat().st_mtime_ns) for e in it if e.name.endswith(".json")]
    except OSError:
        names = []
    mark = f"{len(names)}:{max((m for _, m in names), default=0)}:{len(SIGNALS)}"
    cache = folder.parent / "evidence.json"
    try:
        kept = json.loads(cache.read_text(encoding="utf-8"))
        if kept.get("mark") == mark:
            return kept["evidence"]
    except (OSError, ValueError, KeyError):
        pass
    got = _count_evidence(folder)
    try:
        cache.write_text(json.dumps({"mark": mark, "evidence": got}), encoding="utf-8")
    except OSError:
        pass
    return got


def _count_evidence(folder: Path) -> dict:
    out: dict[str, dict] = {k: {"papers": 0, "titles": []} for k in SIGNALS}
    read = 0
    for f in sorted(folder.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        read += 1
        for k, n in d.get("signals", {}).items():
            if n >= 3 and k in out:  # named a few times, not in passing
                out[k]["papers"] += 1
                if len(out[k]["titles"]) < 6:
                    out[k]["titles"].append(d["title"])
    return {"read": read, "signals": out}


def main(root: Path) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    print("lists:", collect_lists(root, told=print))
    print("texts:", fetch_texts(root, told=lambda t: None))
