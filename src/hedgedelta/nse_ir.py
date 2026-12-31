"""What NSE, as a company, tells its own investors: the list on its page Investor Relations > Announcements.

The page holds every entry in one piece of HTML, in four tabs. It gives a day but no time; the names of newer files end with the time they were uploaded."""
from __future__ import annotations

import logging
import re
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urljoin


from .clients import Clients
from .storage import Store, read_rows
from .system import Later

pd = Later("pandas")

log = logging.getLogger("hedgedelta.nse_ir")
PAGE = "https://www.nseindia.in/static/investor-relations/announcements"
ISIN = "INE721I01024"  # National Stock Exchange of India Ltd
TAB = re.compile(r"^#?(tab-\w+-\d+)$")


class _Page(HTMLParser):
    """The rows of the tables inside the tabs, with the name of their tab."""

    def __init__(self):
        super().__init__()
        self.names: dict[str, str] = {}  # id of a tab -> its name
        self.rows: list[tuple[str, list[dict]]] = []
        self.tab = self.row = self.cell = self.link = self.label = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "div" and TAB.match(a.get("id") or ""):
            self.tab = a["id"]
        elif tag == "a" and self.tab is None and (m := TAB.match(a.get("href") or a.get("data-bs-target") or "")):
            self.label = (m[1], [])
        elif tag == "tr" and self.tab:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = {"text": [], "links": [], "head": tag == "th"}
            self.row.append(self.cell)
        elif tag == "a" and self.cell is not None and a.get("href"):
            self.link = {"url": urljoin(PAGE, a["href"].strip()), "seen": False}
            self.cell["links"].append(self.link)
        elif tag == "img" and self.link:
            self.link["seen"] = True
        elif tag in ("br", "p") and self.cell is not None:
            self.cell["text"].append(" ")

    def handle_endtag(self, tag):
        if tag == "a":
            if self.label:
                self.names[self.label[0]] = " ".join("".join(self.label[1]).split())
            self.link = self.label = None
        elif tag in ("td", "th"):
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append((self.tab, self.row))
            self.row = None
        elif tag == "table":
            self.tab = None  # one table in each tab

    def handle_data(self, data):
        if self.label:
            self.label[1].append(data)
        if self.cell is not None:
            self.cell["text"].append(data)
            if self.link and data.strip():
                self.link["seen"] = True


def day(s: str) -> datetime | None:
    """18-Dec-2026, 8- Jul- 26, 27-July-23"""
    m = re.fullmatch(r"(\d{1,2})-([A-Za-z]{3})[a-z]*-(\d{4}|\d\d)", re.sub(r"\s", "", s))
    try:
        return datetime.strptime(f"{m[1]} {m[2]} {m[3][-2:]}", "%d %b %y") if m else None
    except ValueError:
        return None


def uploaded(url: str) -> datetime | None:
    """..._20261218214404.pdf"""
    m = re.search(r"_(20\d{12})\.\w+$", url)
    try:
        return datetime.strptime(m[1], "%Y%m%d%H%M%S") if m else None
    except ValueError:
        return None


def kilobytes(s: str) -> float | None:
    m = re.fullmatch(r"([\d.,]+)\s*([KM])B", s.strip(), re.I)
    return float(m[1].replace(",", "")) * (1024 if m[2].upper() == "M" else 1) if m else None


def read(html: str) -> pd.DataFrame:
    page = _Page()
    page.feed(html)
    out = []
    for tab, cells in page.rows:
        if len(cells) < 3 or any(c["head"] for c in cells):
            continue
        title, date, size = (" ".join("".join(c["text"]).split()) for c in (cells[0], cells[1], cells[3] if len(cells) > 3 else {"text": []}))
        if not title or title == "Subject":
            continue
        links = cells[2]["links"]
        url = next((x["url"] for x in links if x["seen"]), links[0]["url"] if links else None)  # the one that can be clicked
        others = list(dict.fromkeys(x["url"] for c in cells for x in c["links"] if x["url"] != url))  # earlier versions left in the page
        at = day(date)
        if at is None:
            log.warning("no date in %r (%s)", date, title)
        out.append({"category": page.names.get(tab) or tab, "title": title, "announcement_date": at, "date_text": date, "file_uploaded_at": uploaded(url or ""), "attachment_url": url,
                    "other_urls": "\n".join(others) or None, "file_size": size or None, "file_size_kb": kilobytes(size), "source_url": PAGE, "on_page": True})
    return pd.DataFrame(out)


def records(df: pd.DataFrame) -> list[dict]:
    return [{k: None if pd.isna(v) else v for k, v in r.items()} for r in df.to_dict("records")]


def combine(old: pd.DataFrame, new: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Each entry once, also after NSE moved it to the archive, changed its words or replaced its file. One that has left the page stays, marked."""
    rows = records(old)
    urls, names = {}, {}
    for i, r in enumerate(rows):
        for u in [r["attachment_url"], *(r["other_urls"] or "").split("\n")]:
            urls.setdefault(u, i)
        names.setdefault((r["title"], str(r["announcement_date"])), i)
        r["on_page"] = False
    added, taken, found = 0, set(), {}
    page = records(new)
    files = lambda n: [u for u in [n["attachment_url"], *(n["other_urls"] or "").split("\n")] if u]  # noqa: E731
    # First by file, then by words and day: two people can leave on one day, under the same title.
    for look in (lambda n: [urls[u] for u in files(n) if u in urls], lambda n: [names.get((n["title"], str(n["announcement_date"])))]):
        for k, n in enumerate(page):
            if k not in found and (i := next((i for i in look(n) if i is not None and i not in taken), None)) is not None:
                found[k] = i
                taken.add(i)
    for k, n in enumerate(page):
        if k not in found:
            found[k], added = len(rows), added + 1
            rows.append({"announcement_id": n["attachment_url"] or f"{n['announcement_date']:%Y-%m-%d} {n['title']}"})
        rows[found[k]].update(n)
    return pd.DataFrame(rows), added


def collect(c: Clients, store: Store) -> int:
    """New entries. An unreadable page is an error, and changes nothing."""
    new = read(c.nse._transport.request(PAGE).text)
    p = store.path("nse_ir", "announcements")
    old = read_rows(p) if p.exists() else pd.DataFrame()
    if new.empty or new["announcement_date"].isna().mean() > 0.05 or len(old) and len(new) < 0.9 * old["on_page"].sum():
        raise RuntimeError(f"NSE's page looks different: {len(new)} entries found, {len(old)} known")
    both, added = combine(old, new)
    if records(both[old.columns]) != records(old) if len(old) == len(both) else True:
        store.write(both, "nse_ir", "announcements")
    return added
