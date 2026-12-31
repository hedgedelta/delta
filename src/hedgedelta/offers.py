"""The text of offer documents (prospectuses, letters of offer, placement documents), read when someone asks for it: `read 2`, `search risk factors`.

All of them together are about 50 GB of PDF, so only the text of those that were asked for is kept: data/offers/<document>.parquet, one row per page.
The PDF itself stays at NSE, behind its link."""
from __future__ import annotations

import io
import logging
import re
import zipfile
from datetime import datetime
from pathlib import Path

from rich.padding import Padding
from rich.text import Text

from . import app, waiting
from .clients import Clients
from .storage import Store
from .system import Later

pd = Later("pandas")

logging.getLogger("pypdf").setLevel(logging.ERROR)
LARGEST = 20_000_000  # bytes of one file
UNPACKED = 80_000_000  # bytes of the PDFs inside one zip
AT_ONCE = 6  # documents that one search fetches
EQUITY = "category = 'Offer document' AND title NOT LIKE 'Bond%' AND link IS NOT NULL"


class Unreadable(Exception):
    """Why there is no text."""


def file(store: Store, doc: str) -> Path:
    return store.path("offers", re.sub(r"[^\w.-]", "_", doc))


def pdfs(raw: bytes) -> list[bytes]:
    """The PDF, or those inside the zip."""
    if raw[:4] != b"PK\x03\x04":
        return [raw]
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        inside = [x for x in z.infolist() if x.filename.lower().endswith(".pdf")]
        if sum(x.file_size for x in inside) > UNPACKED:
            raise Unreadable("it is too large to unpack")
        return [z.read(x) for x in inside]


def pages(raw: bytes) -> list[str]:
    from pypdf import PdfReader

    out = []
    for one in pdfs(raw):
        try:
            for p in PdfReader(io.BytesIO(one)).pages:
                try:
                    said = p.extract_text() or ""
                except Exception:  # noqa: BLE001 - one broken page
                    said = ""
                out.append(re.sub(r"[ \t]+", " ", said).encode("utf-8", "ignore").decode().replace("\0", "").strip())
        except Exception as e:  # noqa: BLE001
            raise Unreadable("the file is damaged or not a PDF") from e
    if not out:
        raise Unreadable("there is no PDF in it")
    return out


def get(store: Store, doc: str, link: str, ticker: str, c: Clients | None = None) -> Path:
    """The saved text, fetched first if it is not here."""
    p = file(store, doc)
    if p.exists():
        return p
    own = c is None
    c = c or Clients(store.cache)
    try:
        with c.nse._transport._session.stream("GET", link, timeout=90) as r:  # never more than the limit, whatever the server says
            if r.status_code != 200:
                raise Unreadable(f"NSE answered with error {r.status_code}")
            raw = bytearray()
            for part in r.iter_bytes():
                raw += part
                if len(raw) > LARGEST:
                    raise Unreadable("it is larger than 20 MB; open it in the browser instead")
    except Unreadable:
        raise
    except Exception as e:  # noqa: BLE001
        raise Unreadable(f"NSE did not answer ({type(e).__name__})") from e
    finally:
        if own:
            c.close()
    said = pages(bytes(raw))
    store.write(pd.DataFrame({"doc_id": doc, "page": range(1, len(said) + 1), "text": said, "ticker": ticker}), "offers", p.stem)
    return p


def load(d) -> None:
    """New documents into the database."""
    def go(_):
        d._delete("offer_document_text", "doc_id IN (SELECT DISTINCT doc_id FROM src)")
        d._insert("offer_document_text", "SELECT doc_id, page::INTEGER AS page, text, ticker, fetched_at, fetched_approx FROM src", "")

    d._load("offers", go)


# --------------------------------------------------------------------------- on the screen
def listed(ticker: str) -> list[tuple]:
    """(document, link, type, filed on) of one company, newest first, in either database."""
    found: dict[str, tuple] = {}
    for p in (app.db_path(), app.data() / "live" / "market.duckdb"):
        if p.exists():
            for r in app.query(p, f"SELECT filing_id, link, title, filed_at FROM corporate_filings WHERE ticker = ? AND {EQUITY}", [ticker])[1]:
                found.setdefault(r[0], r)
    return sorted(found.values(), key=lambda r: r[3] or datetime(1990, 1, 1), reverse=True)


def _scanned(text: list[str]) -> bool:
    return sum(map(len, text)) < 40 * len(text)


def read(ticker: str, number: int, page: int | None = None) -> None:
    """`read 2` after the list of offer documents; `read 2 35` starts at page 35."""
    link = app.LINKS[number - 1] if 1 <= number <= len(app.LINKS) else None
    doc = next((r for r in listed(ticker) if link and r[1] in link.split()), None)
    if not doc:
        raise app.Stop("Show the list of offer documents first; then read 1 shows the text of number 1.")
    store = Store(app.data())
    try:
        with app.loading():
            df = pd.read_parquet(get(store, doc[0], doc[1], ticker))
    except Unreadable as e:
        raise app.Stop(f"The text cannot be shown: {e}. open {number} opens the document in your browser.") from None
    said = dict(zip(df["page"], df["text"]))
    if _scanned(list(said.values())):
        raise app.Stop(f"This document is a scan: pictures without text. open {number} opens it in your browser.")
    last = max(said)
    if page and not 1 <= page <= last:
        raise app.Stop(f"It has {last} pages.")

    def parts():
        yield Text(f"\n{doc[2]}, {doc[3]:%d %b %Y}: {ticker}", "bold")
        yield Text(f"{last} pages. read {number} 35 starts at page 35.", "dim")
        for n in range(page or 1, last + 1):
            if said[n]:
                yield Text(f"\nPage {n}", f"bold {app.LIME}")
                yield Text(said[n])

    app.emit(parts())


def search(ticker: str, words: str) -> None:
    """Where these words stand in the offer documents of one company. The newest ones are fetched first if they are not here."""
    docs, store, why = listed(ticker), Store(app.data()), []
    if not docs:
        raise app.Stop(f"{ticker} has no offer documents on NSE.")
    docs = [r for r in docs if not re.search(r"Advertisement|Allottees|Shareholding", r[2])] or docs
    need, have = [r for r in docs if not file(store, r[0]).exists()][:AT_ONCE], []
    if need:
        with app.loading():
            c = Clients(store.cache)
            try:
                for i, r in enumerate(need, 1):
                    waiting.step(i, len(need), "document")
                    try:
                        get(store, r[0], r[1], ticker, c)
                    except Unreadable as e:
                        why.append(f"{r[2]}, {r[3]:%d %b %Y}: {e}.")
            finally:
                c.close()
    look, hits = re.compile(r"\s+".join(map(re.escape, words.split())), re.I), []
    for r in docs:
        if not file(store, r[0]).exists():
            continue
        have.append(r)
        df = pd.read_parquet(file(store, r[0]))
        if _scanned(list(df["text"])):
            why.append(f"{r[2]}, {r[3]:%d %b %Y}: a scan, without text.")
        for n, said in zip(df["page"], df["text"]):
            if m := look.search(said):
                a, b = max(m.start() - 130, 0), min(m.end() + 170, len(said))
                hits.append((r, int(n), len(look.findall(said)), " ".join(said[a:m.start()].split()), " ".join(m.group().split()), " ".join(said[m.end():b].split())))
    number = {r[0]: i for r, i in zip(have, app.number_links([r[1] for r in have]))}

    def parts():
        yield Text(f"\n'{words}' in the offer documents: {ticker}", "bold")
        old = None
        for r, n, many, before, it, after in hits:
            if r[0] != old:
                old = r[0]
                yield Text.assemble("\n", (f"{number[r[0]]:>3}  ", f"bold {app.LIME}"), (f"{r[2]}, {r[3]:%d %b %Y}", "bold"))
            yield Padding(Text.assemble((f"Page {n}", app.LIME), f"  {'' if many == 1 else f'({many} times) '}... {before} ", (it, "bold"), f" {after} ..."), (0, 0, 0, 5))
        yield Text(f"\n{app.num(len(hits))} pages in {len({h[0][0] for h in hits})} of {len(have)} documents." + (f" read {number[hits[0][0][0]]} {hits[0][1]} shows that page." if hits else ""), "dim")
        for x in why:
            yield Text(x, "#d8c39a")
        if len(docs) > len(have) + len(why):
            yield Text(f"{len(docs) - len(have)} older documents are not searched yet; the same search again takes the next {AT_ONCE}.", "dim")

    app.emit(parts())


def sync(store: Store) -> None:
    from . import db

    db._sync_part(store, "offer_document_text", load)
