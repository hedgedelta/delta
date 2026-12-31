"""Recent filings of a company, each in a sentence or two: `delta summary TCS`, number 27.

NSE writes an AI summary for many filings; that is shortened. For the others the sentences that matter are taken from the document itself, word for word."""
from __future__ import annotations

import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

from rich.text import Text

from . import app, waiting

READ, WORDS = 12, 48  # documents that are opened for one list, words of a summary
LARGEST = 15_000_000  # bytes
HOSTS = ("bseindia.com", "nseindia.com", "nseindia.in")
ROUTINE = re.compile(r"newspaper|publication of|trading window|duplicate (share )?certificate|loss of (share )?certificate|reg(ulation|\.)? ?74|demat(erialisation)? certificate|compliance certificate|investor complaints|"
                     r"reconciliation of share capital|transcript|audio recording|recording of", re.I)
LEAD = re.compile(r"^(please find (enclosed|attached)|this is to (inform|intimate|notify)( you)?( that)?|we (wish|would like|hereby wish|are pleased|hereby) to (inform|intimate)( you)?( that)?|we hereby (inform|intimate)( you)?( that)?|"
                  r"kindly note( that)?|.{0,90}? has (informed|submitted to|intimated) the exchanges? (about|regarding|that|a copy of|the)|pursuant to [^,]{5,170},|in (terms of|compliance with|accordance with|continuation (of|to)) [^,]{5,170},|"
                  r"further to [^,]{5,170},|with reference to [^,]{5,170},|announcement under regulation \d+ ?\(lodr\)[- ]*)[\s,:'\"-]*", re.I)
DULL = re.compile(r"net worth of|unpublished price|other material reason|as applicable|\bviz\b|subject to change|may be revised|exigenc|unforeseen|the exchange has received|impact of the order is|details? (required|of the (said|above))|disclosure requirements? details|commenced at|concluded at|dear sir|madam|yours (faithfully|sincerely|truly)|take (the same|this|the above|it)? ?(information )?on (your )?record|dissemin|scrip code|symbol|registered office|corporate (office|identity)|\bCIN\b|tel(ephone)?[ :.]|e-?mail|www\.|"
                  r"listing department|dalal street|bandra|company secretary|compliance officer|digitally signed|available on (the )?(company'?s )?website|regulation 30|SEBI/HO|annexure|hosted on|membership no|undersigned", re.I)
TELLS = re.compile(r"\b(approv|declar|recommend|appoint|resign|acqui|award|order|contract|dividend|bonus|split|buy-?back|revenue|profit|income|growth|grew|increase|decreas|launch|commission|agreement|allot|raise|issue|penalt|fine|rating|upgrad|downgrad|"
                   r"reaffirm|invest|subsidiar|merger|demerger|amalgamat|sale|sold|capacity|plant|record date|meeting|worth|crore|lakh|million|stake|default|insolven|litigation|GST|tax demand|cessation|retire|dissol|wound up|winding up|strike off|incorporat|liquidat|closure|shut|strike|fire|accident|meet with|investors)", re.I)


def plain(s: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def sentences(text: str) -> list[str]:
    text = re.sub(r"(?<=[\d%])(?=crore|lakh|million)", " ", text)
    text = re.sub(r"\b(Rs|No|Nos|Ltd|Pvt|Mr|Mrs|Ms|Dr|Co|Inc|viz|i\.e|e\.g|Reg|approx|St|w\.e\.f|Smt|Shri|Cr|vs)\.", r"\1․", text)  # these dots end no sentence
    return [x.replace("․", ".").strip() for x in re.split(r"(?<=[.;!?])\s+(?=[A-Z\"“(₹•\d])|\s[•▪●➢]\s", text) if x and x.strip()]


def cut(text: str, words: int = WORDS) -> str:
    """Whole sentences as far as they fit, at least one; a very long one ends with dots."""
    out, n = [], 0
    for s in sentences(text):
        size = len(s.split())
        if out and n + size > words:
            break
        out.append(s)
        n += size
    said = " ".join(" ".join(out).split()[: words + 12])
    return said + (" ..." if n > words + 12 else "")


def lead(text: str) -> str:
    """Without the phrases every filing begins with."""
    text = re.sub(r"^(?:\(?(?:\d{1,2}|[a-z]|[ivx]{1,4})[).]\s+)+", "", text)
    for _ in range(3):
        new = LEAD.sub("", text, count=1).strip(" .,'\"-")
        if new == text or len(new) < 12:
            break
        text = new
    return text[:1].upper() + text[1:]


def gist(text: str) -> str | None:
    """The one or two sentences of a document that say most."""
    found = []
    for i, s in enumerate(sentences(plain(text))[:90]):
        s = lead(s)
        n = len(s.split())
        letters = sum(ch.isalpha() for ch in s) / max(len(s), 1)
        if not 7 <= n <= 75 or DULL.search(s) or letters < 0.6 or s.isupper():
            continue
        found.append((len(set(x.lower() for x in TELLS.findall(s))) * 2 + min(len(re.findall(r"(?:₹|Rs\.?|INR|USD)\s?[\d,.]+|\d[\d,.]* ?(?:%|crore|lakh|million|billion|MW)", s)), 3) * 2 - i * 0.12 - max(n - 40, 0) * 0.1, i, s))
    best = sorted(sorted(found, reverse=True)[:2], key=lambda x: x[1])
    if not best or max(x[0] for x in best) < 1:
        return None
    return cut(" ".join(s.rstrip(".;") + "." for score, _, s in best if score >= max(x[0] for x in best) * 0.6))


def read(root: Path, url: str, session) -> str | None:
    """The text of the first pages of a filing, kept for the next time. None if it cannot be had, empty if it is only pictures."""
    from urllib.parse import urlsplit

    p = root / "live" / "_cache" / "filing_text" / f"{hashlib.sha1(url.encode()).hexdigest()}.txt"
    if p.exists():
        return p.read_text(encoding="utf-8")
    host = (urlsplit(url).hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in HOSTS) or not url.lower().endswith(".pdf"):
        return None
    import io
    import logging

    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)
    try:
        with session.get(url, timeout=20, stream=True) as r:
            r.raise_for_status()
            raw = bytearray()
            for part in r.iter_content(65536):
                raw += part
                if len(raw) > LARGEST:
                    return None
        text = " ".join(x.extract_text() or "" for x in PdfReader(io.BytesIO(bytes(raw))).pages[:6])
    except Exception:  # noqa: BLE001 - one filing that cannot be read leaves the others
        return None
    text = plain(text).encode("utf-8", "ignore").decode()[:40_000]
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return text


WORD = re.compile(r"[a-z]{4,}|\d{2,}")
COMMON = set("limited exchange informed regarding pursuant regulation regulations securities board india sebi announcement under intimation company submitted about listing obligations disclosure requirements with this that".split())


def same(a: str, b: str) -> bool:
    x, y = (set(WORD.findall(s.lower())) - COMMON for s in (a, b))
    return bool(x and y) and len(x & y) / min(len(x), len(y)) >= 0.5


SQL = """SELECT announced_at, exchange, category, subject, details, attachment_url,
    CASE WHEN exchange = 'NSE' THEN (SELECT any_value(s.summary) FROM announcement_summaries s WHERE s.id = announcements.announcement_id) END AS ai, fetched_at, fetched_approx
    FROM announcements WHERE ticker = ? AND announced_at >= ? ORDER BY announced_at DESC"""


def together(rows: list[tuple]) -> list[dict]:
    """Companies send each filing to both exchanges: one entry, with NSE's text and summary if there is one."""
    out: list[dict] = []
    for at, x, category, subject, details, link, ai, *_ in rows:
        said = plain(details) if len(plain(details)) >= 20 else plain(subject) or plain(details)
        if x == "NSE":
            said = plain(details) or plain(subject)
        new = {"at": at, "on": [x], "kind": plain(category if x == "NSE" else category), "text": said, "subject": plain(subject), "link": link, "ai": plain(ai)}
        for old in out:
            if x not in old["on"] and abs(old["at"] - at) <= timedelta(minutes=45) and same(f"{old['kind']} {old['subject']} {old['text']}", f"{new['kind']} {new['subject']} {new['text']}"):
                old["on"].append(x)
                keep = new if x == "NSE" else old
                old.update(text=keep["text"], kind=keep["kind"], ai=old["ai"] or new["ai"], links=[old["link"], new["link"]])
                break
        else:
            out.append(new)
    return out


def short(f: dict, root: Path, session) -> tuple[str, str]:
    """(summary, where it is from)"""
    if f["ai"]:
        return cut(f["ai"]), "NSE's AI summary, shortened"
    own = lead(re.sub(r"(Ltd|Limited)has\b", r"\1 has", f["text"]).replace("''", "'"))
    if ROUTINE.search(f"{f['kind']} {f['subject']} {f['text']}"):
        return cut(own), ""
    for url in dict.fromkeys(x for x in (f.get("links") or [f["link"]]) if x):
        text = read(root, url, session) if f.get("open") else None
        if text and (said := gist(text)):
            title = own if 3 <= len(own.split()) <= 30 and not re.match(r"(disclosures?|announcement|intimation|updates?|submission|outcome)\b", own, re.I) and not same(own, said) else ""
            return (title.rstrip(".") + ". " if title else "") + said, "from the document"
    return cut(own), ""


def show(a) -> None:
    import requests

    app.need_db()
    with app.connect() as con:
        t, name = app.resolve(con, a.ticker)[:2]
        why = app.not_for(con, t)
    if why:
        raise app.Stop(why)
    start = app.since(a.days)
    said = app.live_data(["filings"], t, start).get("filings")
    res = app.lookup(SQL, [t, start], said)
    filings = together(res.rows)
    shown = filings[: a.limit]
    todo = [f for f in shown if not f["ai"]][:READ]
    for f in todo:
        f["open"] = True
    with app.loading(), requests.Session() as s:
        s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36", "Referer": "https://www.bseindia.com/"})
        with ThreadPoolExecutor(3) as pool:
            done = []
            waiting.step(1, len(shown), "filing")
            for x in pool.map(lambda f: short(f, app.data(), s), shown):
                done.append(x)
                waiting.step(min(len(done) + 1, len(shown)), len(shown), "filing")

    once: list[tuple[dict, tuple[str, str]]] = []  # the two exchanges describe a filing differently, but the document says the same
    for f, x in zip(shown, done):
        twin = next((g for g, y in once if x[1] and y == x and abs(g["at"] - f["at"]) <= timedelta(hours=2)), None)
        if twin:
            twin["on"] = sorted({*twin["on"], *f["on"]})
        else:
            once.append((f, x))
    shown, done, twice = [f for f, _ in once], [x for _, x in once], len(shown) - len(once)

    def parts():
        yield Text("")
        yield Text(f"Recent filings in short: {name} ({t}), {app.period(a.days)}", "bold")
        if said:
            yield Text(said, "dim")
        if not shown:
            yield Text(f"None in the {app.period(a.days)}." + ("" if a.days == app.ALL else f" Ask for more days, or all: summary {t} --days {'all' if a.days >= 365 else 365}"))
            return
        numbers = app.number_links([f["link"] for f in shown])
        for n, f, (text, source) in zip(numbers, shown, done):
            yield Text("")
            yield app.item(n, [f"{f['at']:%d %b %Y}", f["kind"] or "Filing", " and ".join(sorted(f["on"], reverse=True))], text)
            if source:
                yield Text(f"     {source}", "dim")
        yield Text("")
        left = len(filings) - len(shown) - twice
        more = f" {left} older ones: summary {t} --limit {len(filings)}." if left > 0 else ""
        yield Text(f"{len(shown)} filings, the newest first. open 1 opens the document of number 1.{more} In full, with links: filings {t}", "dim")
        yield Text("A summary can miss something. Before you rely on one, read the document.", "dim")

    app.emit(parts())
