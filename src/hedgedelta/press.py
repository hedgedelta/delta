"""News of papers, regulators and exchanges, from the feeds (RSS) that they publish themselves.

Only the feeds are read: title, summary, link and time. Articles stay on the sites of the papers; none is opened here. Of the regulators and exchanges
(RBI, SEBI, NSE, BSE) the official PDF is read as well: its first words are kept, to see which companies it names. Papers whose terms forbid automatic
reading or keeping are not asked: see LEFT_OUT. Everything is in data/news.duckdb, apart from the market database, so that the watcher may write at any moment.

news            one row per story; the same address, or the same title in another paper, counts once
news_companies  which companies a title or text names, and by which words
sources         when each feed was asked last, and when it is asked again"""
from __future__ import annotations

import html
import io
import logging
import random
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import duckdb

from . import names, system
from .text import IST
from .system import Later

feedparser = Later("feedparser")
requests = Later("requests")

log = logging.getLogger("hedgedelta.press")
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) delta feed reader"}
ET, TOI, MINT, HBL, HINDU, IE = "Economic Times", "Times of India", "Mint", "BusinessLine", "The Hindu", "Indian Express"
RBI, SEBI, CIRCULAR, NOTICE, FILING = "RBI", "SEBI", "NSE circular", "BSE notice", "NSE filing"
# source, what it is about, kind (press, official, filing), address. The first that has a story keeps it.
FEEDS = [
    (FILING, "announcements", "filing", "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml"),
    (FILING, "board meetings", "filing", "https://nsearchives.nseindia.com/content/RSS/Board_Meetings.xml"),
    (FILING, "dividends, splits", "filing", "https://nsearchives.nseindia.com/content/RSS/Corporate_action.xml"),
    (RBI, "press releases", "official", "https://www.rbi.org.in/pressreleases_rss.xml"),
    (RBI, "notifications", "official", "https://www.rbi.org.in/notifications_rss.xml"),
    (SEBI, "orders, press releases", "official", "https://www.sebi.gov.in/sebirss.xml"),
    (CIRCULAR, "circulars", "official", "https://nsearchives.nseindia.com/content/RSS/Circulars.xml"),
    (NOTICE, "notices", "official", "https://www.bseindia.com/data/xml/notices.xml"),
    (ET, "stocks", "press", "https://economictimes.indiatimes.com/markets/stocks/news/rssfeeds/2146843.cms"),
    (ET, "earnings", "press", "https://economictimes.indiatimes.com/markets/stocks/earnings/rssfeeds/2146846.cms"),
    (ET, "markets", "press", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"),
    (ET, "companies", "press", "https://economictimes.indiatimes.com/news/company/rssfeeds/2143429.cms"),
    (ET, "industry", "press", "https://economictimes.indiatimes.com/industry/rssfeeds/13352306.cms"),
    (TOI, "business", "press", "https://timesofindia.indiatimes.com/rssfeeds/1898055.cms"),
    (MINT, "markets", "press", "https://www.livemint.com/rss/markets"),
    (MINT, "companies", "press", "https://www.livemint.com/rss/companies"),
    (MINT, "money", "press", "https://www.livemint.com/rss/money"),
    (HBL, "stocks", "press", "https://www.thehindubusinessline.com/markets/stock-markets/feeder/default.rss"),
    (HBL, "markets", "press", "https://www.thehindubusinessline.com/markets/feeder/default.rss"),
    (HBL, "companies", "press", "https://www.thehindubusinessline.com/companies/feeder/default.rss"),
    (HINDU, "markets", "press", "https://www.thehindu.com/business/markets/feeder/default.rss"),
    (HINDU, "business", "press", "https://www.thehindu.com/business/feeder/default.rss"),
    (IE, "business", "press", "https://indianexpress.com/section/business/feed/"),
]
LEFT_OUT = [("Moneycontrol", "its terms forbid programs, and its feeds stopped in April 2024"), ("Business Standard", "its terms forbid programs and keeping a copy"),
            ("CNBC-TV18", "its terms forbid collecting and keeping its content"), ("Financial Express", "its terms forbid programs, and its feed addresses give a web page"),
            ("NDTV Profit", "its site refuses programs, also for its terms"), ("PIB", "its feed is only in Hindi and gives no time")]
CHARS = 2000  # kept of a PDF or a press release
SMALL = 2_000_000  # bytes: a PDF up to this size is kept in data/pdf


# --------------------------------------------------------------------------- the database
def path(root: Path) -> Path:
    return Path(root) / "news.duckdb"


def _open(root: Path, **how):
    """A short connection, waiting while another delta window or the watcher writes."""
    deadline = time.time() + 10
    while True:
        try:
            return duckdb.connect(str(path(root)), **how)
        except duckdb.ConnectionException:  # another part of this same program has it open the other way (to read, to write)
            if time.time() > deadline:
                raise
            time.sleep(0.05)
        except duckdb.IOException as e:
            if not system.in_use(e) or time.time() > deadline:
                raise
            time.sleep(0.05)


@contextmanager
def table(root: Path):
    con = _open(root)
    try:
        # published_at is IST (NULL: not given) and only a day where has_time is false; fetched_at is UTC like everywhere in delta
        con.execute("""CREATE TABLE IF NOT EXISTS news (news_id VARCHAR PRIMARY KEY, source VARCHAR NOT NULL, category VARCHAR, kind VARCHAR NOT NULL, title VARCHAR NOT NULL, title_key VARCHAR, summary VARCHAR,
            url VARCHAR, published_at TIMESTAMP_NS, has_time BOOLEAN, fetched_at TIMESTAMP_NS NOT NULL, other_sources VARCHAR[], symbol VARCHAR, document VARCHAR, document_state VARCHAR, matched BOOLEAN NOT NULL DEFAULT false)""")
        con.execute("CREATE TABLE IF NOT EXISTS news_companies (news_id VARCHAR, ticker VARCHAR, matched_text VARCHAR, found_in VARCHAR, PRIMARY KEY (news_id, ticker))")
        con.execute("CREATE TABLE IF NOT EXISTS sources (feed VARCHAR PRIMARY KEY, next_at TIMESTAMP, etag VARCHAR, modified VARCHAR, fails INTEGER, last_ok TIMESTAMP, last_error VARCHAR, first_ok TIMESTAMP)")
        yield con
    finally:
        con.close()


def read(root: Path, sql: str, values: list = ()) -> list[tuple]:
    """Only reading: it changes nothing in the file, so others can tell by its time whether something is new."""
    if not path(root).exists():
        return []
    con = _open(root, read_only=True)
    try:
        return con.execute(sql, values).fetchall()
    finally:
        con.close()


def utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def ist() -> datetime:
    return datetime.now(IST).replace(tzinfo=None)


# --------------------------------------------------------------------------- one feed
def get(address: str, headers: dict | None = None) -> requests.Response:
    return requests.get(address, headers={**UA, **(headers or {})}, timeout=25)


def plain(text: str | None) -> str:
    """Words only, without HTML, pictures and double spaces."""
    text = re.sub(r"(?is)<(script|style).*?</\1>|<[^>]+>", " ", html.unescape(text or ""))
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def when(s: str | None) -> tuple[datetime | None, bool]:
    """(the moment in IST, is there a time?). Feeds write dates in five ways; without a zone they mean IST."""
    s, at = re.sub(r"\s+", " ", s or "").strip(), None
    for read_ in (datetime.fromisoformat, parsedate_to_datetime, lambda x: datetime.strptime(x, "%d-%b-%Y %H:%M:%S"), lambda x: datetime.strptime(re.sub(r" ?\+0530$", "", x), "%d %b, %Y")):
        try:
            at = read_(s)
            break
        except (TypeError, ValueError, IndexError):
            pass
    if at is None:
        return None, False
    at = at.astimezone(IST).replace(tzinfo=None) if at.tzinfo else at
    return at, (at.hour, at.minute, at.second) != (0, 0, 0)


def address(link: str) -> str:
    """One spelling of an address, so that the same story is found again."""
    u = urlsplit(link)
    host = (u.hostname or "").removeprefix("www.")
    return (host.replace("nsearchives.nseindia.in", "nsearchives.nseindia.com") + u.path.rstrip("/") + ("?" + u.query if u.query and not re.search(r"utm_|from=|source=", u.query) else "")).lower()


def title_key(title: str) -> str | None:
    """The same headline in two papers. Short ones, such as `Daily Bulletin`, say too little."""
    words = re.findall(r"\w+", title.lower())
    return " ".join(words) if len(words) > 5 else None


SAID = re.compile(r"^.{0,160}?\b(?:has|have) (?:informed|submitted to) the Exchange\s*(?:,|about|regarding|that|of)?\s*(?:the |a )?", re.I)


def entries(source: str, kind: str, content: bytes) -> list[dict]:
    d = feedparser.parse(content)
    if not d.entries and (d.bozo and not d.feed or b"<rss" not in content[:2000].lower() and b"<feed" not in content[:2000].lower()):
        raise ValueError("the answer is not a feed")
    out = []
    for e in d.entries:
        title, said, link = plain(e.get("title")), plain(e.get("summary")), (e.get("link") or "").strip()
        link = link if link.startswith("http") else ""  # some filings come without a document
        if not title or not link and kind != "filing":
            continue
        at, has_time = when(e.get("published") or e.get("updated"))
        x = {"title": title, "summary": said[:600], "url": link, "at": at, "has_time": has_time, "symbol": None, "document": None, "state": None}
        if kind == "filing":  # the title is the company, what it says is in the description
            name = title.split(" - Ex-Date")[0].strip()
            about, _, subject = said.partition("|SUBJECT:")
            about = SAID.sub("", about).strip(" .|")
            subject = subject.strip()
            told = f"{subject}: {about}" if subject and about and subject.lower() not in about.lower() else about or subject or title.removeprefix(name).strip(" -")
            x["title"], x["name"] = f"{name}: {told[:1].upper() + told[1:]}"[:400], name
            m = re.search(r"/([A-Z0-9&-]+)_\d{14}_", link)
            x["symbol"] = m and m[1]
        elif source == RBI:  # the feed has the whole text
            x["document"], x["state"] = said[:CHARS], "feed"
        elif kind == "official":
            x["state"] = "wanted"
        out.append(x)
    return out


# --------------------------------------------------------------------------- fetching what is new
def pace() -> int:
    """Seconds between two looks: one minute while markets and papers are at work, else five."""
    now = datetime.now(IST)
    return 60 if now.weekday() < 5 and (8, 30) <= (now.hour, now.minute) < (20, 30) else 300


def sources(root: Path) -> list[dict]:
    state = {}
    if path(root).exists():
        with table(root) as con:
            state = {r[0]: r[1:] for r in con.execute("SELECT feed, next_at, etag, modified, fails, last_ok, last_error, first_ok FROM sources").fetchall()}
    cols = ("next_at", "etag", "modified", "fails", "last_ok", "last_error", "first_ok")
    return [{"feed": u, "source": s, "about": about, "kind": kind, **dict(zip(cols, state.get(u, (None, None, None, 0, None, None, None))))} for s, about, kind, u in FEEDS]


def _ask(x: dict) -> dict:
    """The answer of one feed, when to ask again, or what went wrong."""
    now = utc()
    try:
        r = get(x["feed"], {k: v for k, v in (("If-None-Match", x["etag"]), ("If-Modified-Since", x["modified"])) if v})
        if r.status_code == 304:
            return {"items": [], "marks": (x["etag"], x["modified"]), "again": now + timedelta(seconds=pace()), "at": time.time()}
        if r.status_code != 200:
            wait = int(r.headers["Retry-After"]) if (r.headers.get("Retry-After") or "").isdigit() else 0
            raise Refused(f"it answered with error {r.status_code}", wait)
        return {"items": entries(x["source"], x["kind"], r.content), "marks": (r.headers.get("ETag"), r.headers.get("Last-Modified")), "again": now + timedelta(seconds=pace()), "at": time.time()}
    except Exception as e:  # noqa: BLE001 - one source must not stop the others
        wait = max(getattr(e, "wait", 0), min(pace() * 2 ** min(x["fails"] or 0, 10), 3600))
        return {"error": str(e) if isinstance(e, (Refused, ValueError)) else f"no answer ({type(e).__name__})", "again": now + timedelta(seconds=wait)}


class Refused(Exception):
    def __init__(self, text: str, wait: int = 0):
        super().__init__(text)
        self.wait = wait


def _store(root: Path, x: dict, got: dict) -> int:
    """Write one answer at once. Returns the number of new stories."""
    new, now, error = 0, utc(), got.get("error")
    again = min(got["again"], now + timedelta(hours=6)) + timedelta(seconds=random.uniform(0, 3))  # not all in the same second
    with table(root) as con:
        etag, modified = got.get("marks") or (x["etag"], x["modified"])
        con.execute("BEGIN")
        con.execute("""INSERT INTO sources VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET next_at = excluded.next_at, etag = excluded.etag, modified = excluded.modified, fails = excluded.fails,
            last_ok = coalesce(excluded.last_ok, last_ok), last_error = excluded.last_error, first_ok = coalesce(first_ok, excluded.first_ok)""",
                    [x["feed"], again, etag, modified, (x["fails"] or 0) + 1 if error else 0, None if error else now, error, None if error else now])
        items = {address(v["url"]) if v["url"] else f"{v['title']}|{v['at']}": v for v in reversed(got.get("items") or [])}
        have = {r[0]: r[1:] for r in con.execute("SELECT news_id, title, summary FROM news WHERE news_id IN (SELECT unnest(?::VARCHAR[]))", [list(items)]).fetchall()}
        for i, v in items.items():
            if i in have:
                if x["kind"] == "press" and have[i] != (v["title"], v["summary"]) and con.execute("SELECT source FROM news WHERE news_id = ?", [i]).fetchone()[0] == x["source"]:  # reworded since
                    con.execute("UPDATE news SET title = ?, title_key = ?, summary = ?, matched = false WHERE news_id = ?", [v["title"], title_key(v["title"]), v["summary"], i])
                continue
            k = title_key(v["title"]) if x["kind"] == "press" else None
            same = k and con.execute("SELECT news_id, source, other_sources FROM news WHERE title_key = ? AND kind = 'press' AND abs(date_diff('hour', coalesce(published_at, fetched_at)::TIMESTAMP, ?::TIMESTAMP)) < 72 LIMIT 1",
                                     [k, v["at"] or ist()]).fetchone()
            if same:
                if x["source"] != same[1] and x["source"] not in (same[2] or []):
                    con.execute("UPDATE news SET other_sources = list_append(coalesce(other_sources, []), ?) WHERE news_id = ?", [x["source"], same[0]])
                continue
            con.execute("INSERT INTO news VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, (now() AT TIME ZONE 'UTC')::TIMESTAMP_NS, NULL, ?, ?, ?, false)",
                        [i, x["source"], x["about"], x["kind"], v["title"], k, v["summary"], v["url"], v["at"], v["has_time"], v["symbol"], v["document"], v["state"]])
            new += 1
        con.execute("COMMIT")
    return new


def poll(root: Path, force: bool = False, told=None) -> tuple[int, list[str]]:
    """Ask every feed that is due, and store each answer the moment it comes. (new stories, what went wrong)"""
    from . import waiting

    now, new, wrong, asked = utc(), 0, [], 0
    due = [x for x in sources(root) if force or x["next_at"] is None or x["next_at"] <= now]
    if due:
        with ThreadPoolExecutor(4) as pool:
            for job in as_completed(jobs := {pool.submit(_ask, x): x for x in due}):
                x, got = jobs[job], job.result()
                asked += 1
                waiting.part(asked, len(due), "news feed")
                n = _store(root, x, got)
                if n:
                    match(root)
                if told and n:
                    told(x, n, time.time() - got["at"])
                new += n
                if got.get("error"):
                    wrong.append(f"{x['source']}, {x['about']}: {got['error']}")
    match(root)
    return new, wrong


# --------------------------------------------------------------------------- the official PDFs
def documents(root: Path, most: int = 4) -> int:
    """Read some of the official papers that are still waiting. Returns how many were done."""
    todo = read(root, "SELECT news_id, source, url FROM news WHERE document_state = 'wanted' ORDER BY published_at DESC NULLS LAST LIMIT ?", [most])
    for i, source, url in todo:
        try:
            text, state = _document(root, url), "read"
        except Exception as e:  # noqa: BLE001 - the title and the link are there anyway
            text, state = None, f"not read: {type(e).__name__}"
            log.info("%s %s: %s", source, url, e)
        with table(root) as con:
            con.execute("UPDATE news SET document = ?, document_state = ?, matched = false WHERE news_id = ?", [text, state if text or state != "read" else "no text in it", i])
    if todo:
        match(root)
    return len(todo)


OFFICIAL = ("sebi.gov.in", "rbi.org.in", "nseindia.com", "nseindia.in", "bseindia.com")


def _document(root: Path, url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    if not host.endswith(OFFICIAL):
        raise ValueError("not an official address")
    r = get(url)
    r.raise_for_status()
    if r.content[:4] != b"%PDF" and b"<html" in r.content[:3000].lower():  # SEBI: a page around the PDF
        m = re.search(r"""(?:file=|src=['"]|href=['"])([^'"<>]*?\.pdf)""", r.text, re.I)
        if not m:
            return plain(r.text)[:CHARS]
        link = urljoin(url, m[1].split("file=")[-1])
        if not (urlsplit(link).hostname or "").lower().endswith(OFFICIAL):
            raise ValueError("not an official address")
        r, url = get(link), link
        r.raise_for_status()
    if r.content[:4] != b"%PDF":
        return ""
    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)
    text = ""
    for page in PdfReader(io.BytesIO(r.content)).pages[:5]:
        text += " " + (page.extract_text() or "")
        if len(text) > CHARS * 2:
            break
    if len(r.content) < SMALL:
        keep = Path(root) / "pdf" / re.sub(r"[^\w.-]+", "_", f"{host.split('.')[-2 if host.endswith('.com') or host.endswith('.in') and not host.endswith(('.gov.in', '.org.in')) else -3]}_{Path(urlsplit(url).path).name}")[-150:]
        keep.parent.mkdir(exist_ok=True)
        keep.write_bytes(r.content)
    return re.sub(r"\s+", " ", text.encode("utf-8", "replace").decode("utf-8")).strip()[:CHARS]


# --------------------------------------------------------------------------- which companies a story names
def match(root: Path, again: bool = False) -> int:
    """Note the companies of the stories not looked at yet. If the market database is busy, next time."""
    if not path(root).exists():
        return 0
    with table(root) as con:
        if again:
            con.execute("UPDATE news SET matched = false WHERE fetched_at > now() AT TIME ZONE 'UTC' - INTERVAL 30 DAY")
        todo = con.execute("SELECT news_id, kind, title, summary, symbol, document FROM news WHERE NOT matched").fetchall()
    who, found = names.known(root) if todo else None, []
    if not who:
        return 0
    known_symbols = getattr(who, "symbols", {})
    for i, kind, title, summary, symbol, document in todo:
        if kind == "filing":  # it is about the company that filed it, whoever else it names
            name = title.split(": ")[0]
            t = known_symbols.get(symbol) or who.full(name)
            found += [(i, t, symbol if symbol in known_symbols else name, "filed by")] if t else []
            continue
        text = "\n".join(x for x in (summary, document) if x)
        context = bool(names.CONTEXT.search(f"{title}\n{summary or ''}"))
        a, b = who.find(title or "", context), who.find(text, context, False)
        found += [(i, t, w, "title") for t, w in a.items()] + [(i, t, w, "text") for t, w in b.items() if t not in a]
    with table(root) as con:
        con.execute("BEGIN")
        ids = [r[0] for r in todo]
        con.execute("DELETE FROM news_companies WHERE news_id IN (SELECT unnest(?))", [ids])
        for k in range(0, len(found), 200):
            part = found[k:k + 200]
            con.execute("INSERT INTO news_companies SELECT unnest(?), unnest(?), unnest(?), unnest(?) ON CONFLICT DO NOTHING", [list(c) for c in zip(*part)])
        con.execute("UPDATE news SET matched = true WHERE news_id IN (SELECT unnest(?))", [ids])
        con.execute("COMMIT")
    return len(found)


# --------------------------------------------------------------------------- reading it back
CAME = "(n.fetched_at::TIMESTAMP + INTERVAL 330 MINUTE)"  # IST
_ROWS = f"""SELECT n.news_id, n.source, n.category, n.kind, n.title, n.url, n.published_at::TIMESTAMP, n.has_time, {CAME}, n.other_sources,
    list(m.ticker ORDER BY m.found_in DESC, m.ticker) FILTER (m.ticker IS NOT NULL) AS tickers FROM news n LEFT JOIN news_companies m USING (news_id)"""
_COLS = ("id", "source", "category", "kind", "title", "link", "at", "has_time", "came", "also", "tickers")


def stream(root: Path, tickers: list[str] | None = None, after: datetime | None = None, limit: int = 1000) -> list[dict]:
    """For the live feed, oldest first: the newest stories, or those that came in after a moment (IST)."""
    rows = read(root, f"""{_ROWS} WHERE {CAME} > ? AND (n.matched OR {CAME} < ?) GROUP BY ALL HAVING ?::VARCHAR[] IS NULL OR list_has_any(tickers, ?::VARCHAR[])
        ORDER BY coalesce(least(any_value(n.published_at::TIMESTAMP), any_value({CAME})), any_value({CAME})) DESC, n.news_id LIMIT ?""", [after or datetime(2000, 1, 1), ist() - timedelta(seconds=8), tickers, tickers, limit])
    return [{**dict(zip(_COLS, r)), "tickers": r[-1] or []} for r in reversed(rows)]


def of_company(root: Path, ticker: str, since: datetime) -> list[dict]:
    """What papers, regulators and exchanges wrote about one company, newest first. Its own filings have a list of their own."""
    rows = read(root, f"{_ROWS} WHERE n.kind <> 'filing' AND n.news_id IN (SELECT news_id FROM news_companies WHERE ticker = ?) AND coalesce(n.published_at::TIMESTAMP, {CAME}) >= ? GROUP BY ALL ORDER BY 7 DESC NULLS LAST", [ticker, since])
    return [{**dict(zip(_COLS, r)), "tickers": r[-1] or []} for r in rows]


def summary(root: Path) -> list[dict]:
    """One row per source, for `news sources`."""
    day = ist().replace(hour=0, minute=0, second=0, microsecond=0)
    # Speed: only stories that were published after their feed was first asked; what was there before says nothing.
    rows = {r[0]: r[1:] for r in read(root, f"""SELECT n.source, count(*), count(*) FILTER (coalesce(n.published_at::TIMESTAMP, {CAME}) >= ?), count(*) FILTER (EXISTS (SELECT 1 FROM news_companies m WHERE m.news_id = n.news_id)),
            median(epoch({CAME} - n.published_at::TIMESTAMP)) FILTER (n.has_time AND n.published_at::TIMESTAMP > s.first + INTERVAL 330 MINUTE AND {CAME} > n.published_at::TIMESTAMP) / 60,
            count(*) FILTER (n.has_time AND n.published_at::TIMESTAMP > s.first + INTERVAL 330 MINUTE)
        FROM news n, (SELECT min(first_ok) AS first FROM sources) s GROUP BY 1""", [day])}
    out, all_ = [], sources(root)
    for s in dict.fromkeys(x["source"] for x in all_):
        mine = [x for x in all_ if x["source"] == s]
        total, today, named, delay, measured = rows.get(s, (0, 0, 0, None, 0))
        out.append({"source": s, "feeds": len(mine), "about": ", ".join(x["about"] for x in mine), "last_ok": max((x["last_ok"] for x in mine if x["last_ok"]), default=None),
                    "error": "; ".join(dict.fromkeys(x["last_error"] for x in mine if x["last_error"])) or None, "total": total, "today": today, "named": named, "delay": delay, "measured": measured})
    return out


TABLES = {  # for Tables and SQL: see app.with_extras
    "company_news": """SELECT m.ticker AS company_ticker, n.title AS company_news, n.published_at::TIMESTAMP AS published_at, n.source, n.category, n.summary, n.url, m.matched_text
        FROM {db}news_companies m JOIN {db}news n USING (news_id)""",
    "news_items": """SELECT n.published_at::TIMESTAMP AS published_at, n.source, n.category, n.title, n.summary, n.url, (SELECT string_agg(m.ticker, ', ' ORDER BY m.ticker) FROM {db}news_companies m WHERE m.news_id = n.news_id) AS tickers,
        array_to_string(n.other_sources, ', ') AS also_in, n.document AS document_text, n.fetched_at::TIMESTAMP_NS AS fetched_at FROM {db}news n"""}
