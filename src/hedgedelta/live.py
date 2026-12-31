"""One company's latest data, straight from the source, while the full download has not got to it.

Kept in its own folder (data/live) with its own small database: the running download skips any
company that already has a file in the main folders, so a few days of filings saved there would
cost that company its full history. The main database gets everything from the full download."""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from datetime import date, datetime, timedelta
from pathlib import Path

os.environ.setdefault("TQDM_DISABLE", "1")


from . import bse_extra, corp, db, more, news, system, update, waiting
from .clients import Clients, chunks
from .storage import Store, read_rows
from .text import stamp
from .system import Later

pd = Later("pandas")

FRESH = {"statements": 60, "news": 5, "filings": 5, "deals": 5, "company_deals": 5, "financials": 720, "meetings": 60, "results": 60, "holdings": 60, "governance": 60, "actions": 60, "reports": 1440, "papers": 1440}  # minutes before asking the source again
LONGEST = {"statements": 20000, "news": 365, "filings": 20000, "deals": 365, "company_deals": 20000, "financials": 3650, "meetings": 20000, "results": 20000, "holdings": 20000, "governance": 20000, "actions": 20000, "reports": 20000, "papers": 20000}  # days, to keep it to a few requests


def _news(c, store, co, start, today):
    name = re.sub(r"\s+(limited|ltd\.?)$", "", co["name"], flags=re.I).strip()
    # One answer holds 100 headlines at most, so a longer time is asked for month by month; otherwise the older ones are missing.
    days, got, failed = max((today - start).days, 1), [], None
    asks = [f"when:{days}d"] if days <= 31 else [f"after:{today - timedelta(days=d + 31)} before:{today - timedelta(days=d - 1)}" for d in range(0, days, 30)]
    for i, when in enumerate(asks):
        time.sleep(1.5 if i else 0)
        try:
            got.append(news.fetch(f'"{name}" {when}'))
        except Exception as e:  # noqa: BLE001 - keep the months that did come
            failed = e
            break
    if failed and not got:
        raise failed
    df = pd.concat([x for x in got if len(x)], ignore_index=True).drop_duplicates("link") if any(map(len, got)) else pd.DataFrame()
    if df.empty:
        return
    key = co["nse"] or co["bse"]
    df.insert(0, "symbol", key)
    p = store.path("news/google", key)
    if p.exists():
        old = read_rows(p)
        old["published"] = pd.to_datetime(old["published"], errors="coerce", utc=True)
        df = pd.concat([old, df]).drop_duplicates("link")
    store.write(df, "news/google", key)
    if failed:
        raise Partly(f"The news source stopped answering after {len(got)} of {len(asks)} months, so older headlines are missing. Try again in a few minutes.")


def _nse_filings(c, store, co, start, today):
    rows = c.nse.announcements(symbol=co["nse"], from_date=max(start, date(1995, 1, 1)), to_date=today) or []  # one company's whole history fits in one answer
    update.merge_by_company(store, [{**r, "symbol": co["nse"]} for r in rows], "filings/nse_announcements", "symbol", ["seq_id"])
    more.save(store, "announcement_summaries", [x for x in map(more.summary, rows) if x], f"co_{co['nse']}")


def _bse_filings(c, store, co, start, today):
    rows, empty = [], 0
    years = list(reversed(list(chunks(max(start, date(2000, 1, 1)), today, 365))))  # BSE answers for one year at a time
    for i, (s, e) in enumerate(years, 1):
        waiting.part(i, len(years), "year")
        page, got = 1, 0
        while True:
            at = [datetime.combine(d, datetime.min.time()) for d in (s, e)]
            data = c.bse.announcements(page_no=page, scripcode=co["bse"], from_date=at[0], to_date=at[1])
            table = data.get("Table") or []
            rows += table
            got += len(table)
            if not table or got >= int((data.get("Table1") or [{}])[0].get("ROWCNT") or 0):
                break
            page += 1
            time.sleep(0.3)
        empty = 0 if got else empty + 1
        if empty == 3 and rows:  # three years without a filing: before the listing
            break
        time.sleep(0.3)
    update._merge_bse(store, rows)


def _nse_deals(c, store, co, start, today):
    update._deals(c, store, start, today, {}, ("NSE",))


def _bse_deals(c, store, co, start, today):
    update._deals(c, store, start, today, {}, ("BSE",))


def _nse_company_deals(c, store, co, start, today):
    """Every block and bulk deal of one company: NSE answers for a year at a time."""
    from . import deals

    missed, last = [], None
    oldest = max(start.year, 2004)
    for y in range(today.year, oldest - 1, -1):
        waiting.part(today.year - y + 1, today.year - oldest + 1, "year")
        a, b = max(start, date(y, 1, 1)), min(today, date(y, 12, 31))
        try:
            for kind in ("block_deals", "bulk_deals"):
                update.add_missing_rows(store, deals._nse_deals(c, kind, a, b, co["nse"]), f"deals/nse_{kind}", y)
        except Exception as e:  # noqa: BLE001 - the other years are worth having
            missed, last = [*missed, str(y)], e
            if len(missed) == 2 and y >= today.year - 1:  # it does not answer at all
                raise
    if last:
        raise Partly(f"NSE did not answer for {', '.join(missed)}; look again later") from last


def _bse_company_deals(c, store, co, start, today):
    for kind in ("block", "bulk"):
        df = bse_extra.deals(c, kind, max(start, date(2004, 1, 1)), today, co["bse"])
        for y, part in df.groupby(df["DEAL_DATE"].str[:4]) if len(df) else ():
            update.add_missing_rows(store, part, f"deals/bse_{kind}", int(y))


def _results(c, store, co, start, today):
    update._bse_snapshot(c, store, co["bse"])


def _shareholding(c, store, co, start, today):
    rows = c.nse.shareholding(co["nse"]) or []
    update.merge_by_company(store, [{**r, "symbol": co["nse"]} for r in rows], "shareholding/nse", "symbol", ["recordId"])


def _nse_list(c, co, path, **more):
    return corp.ask(c, path, index="equities", symbol=co["nse"], **more)


def _meetings(c, store, co, start, today):
    rows = _nse_list(c, co, "corporate-board-meetings", **corp.between(date(2000, 1, 1), today + timedelta(days=90)))
    update.merge_by_company(store, [{**r, "symbol": co["nse"]} for r in rows], "filings/nse_board_meetings", "symbol", ["bm_date", "bm_timestamp", "bm_purpose"])


def _result_list(c, store, co, start, today):
    rows = [{**r, "_endpoint": f"financial-results/{p.lower()}"} for p in ("Quarterly", "Annual", "Half-Yearly") for r in _nse_list(c, co, "corporates-financial-results", period=p)]
    rows += [{**r, "_endpoint": "integrated-filing-results"} for r in _nse_list(c, co, "integrated-filing-results", type="Integrated Filing- Financials", size=500, page=1)]
    update.merge_by_company(store, [{**r, "symbol": co["nse"]} for r in rows], "financials/nse_filings", "symbol", ["seq_Id", "seqNumber"])


def _corporate(c, store, co, start, today):
    corp.save(store, list(corp.company(c, co["nse"], start, today)), co["nse"])


def _papers(c, store, co, start, today):
    corp.save(store, [r for cat in (corp.SCHEME, corp.OFFER) for r in corp.fetch(c, cat, start, today)])


def _reports(c, store, co, start, today):
    rows = c.nse.annual_reports(symbol=co["nse"]).get("data") or []
    update.merge_by_company(store, [{**r, "symbol": co["nse"]} for r in rows], "filings/nse_annual_reports", "symbol", ["fileName"])


def _nse_actions(c, store, co, start, today):
    rows = _nse_list(c, co, "corporates-corporateActions", **corp.between(date(1995, 1, 1), today + timedelta(days=90)))
    update.merge_by_company(store, rows, "actions/nse", "symbol", ["exDate", "subject"])


def _bse_actions(c, store, co, start, today):
    df = bse_extra.actions(c, date(1995, 1, 1), today + timedelta(days=90), co["bse"])
    update.merge_by_company(store, df.to_dict("records"), "actions/bse", "scrip_code", ["exdate", "Purpose"])


def _statements(c, store, co, start, today):
    from . import statements

    statements.fetch(c, store, co, today)


SOURCES = {"statements": [("the exchanges", None, _statements)], "news": [("the news source", None, _news)], "filings": [("NSE", "nse", _nse_filings), ("BSE", "bse", _bse_filings)],
           "deals": [("NSE", None, _nse_deals), ("BSE", None, _bse_deals)], "company_deals": [("NSE", "nse", _nse_company_deals), ("BSE", "bse", _bse_company_deals)],
           "financials": [("BSE", "bse", _results), ("NSE", "nse", _shareholding)],
           "meetings": [("NSE", "nse", _meetings)], "results": [("NSE", "nse", _result_list)], "holdings": [("NSE", "nse", _shareholding)], "governance": [("NSE", "nse", _corporate)],
           "papers": [("NSE", None, _papers)], "reports": [("NSE", "nse", _reports)], "actions": [("NSE", "nse", _nse_actions), ("BSE", "bse", _bse_actions)]}


def _more(kind, fn_exchange):
    def go(c, store, co, start, today):
        usual = dict(more.PATIENCE)
        more.PATIENCE.update(tries=1, timeout=15)  # somebody is waiting
        try:
            more.fetch_one(c, store, kind, co, today, fn_exchange)
        except more.NoAnswer as e:
            if e.rows:
                raise Partly(f"Some pages of {fn_exchange} did not answer; look again later") from e
            raise TimeoutError(f"{fn_exchange} gave no answer") from e
        finally:
            more.PATIENCE.update(usual)

    return go


for _k, _x in more.KINDS.items():
    SOURCES[_k] = [(name, needs, _more(_k, name)) for name, needs, _ in _x.one]
    FRESH[_k], LONGEST[_k] = (10 if _k == "trading_limits" else 60 if _x.group == "NSE" else 720), 20000

CALLED = {"statements": "financial statements", "company_deals": "deals of the company", "financials": "results and shareholding", "meetings": "board meetings", "results": "list of results", "holdings": "shareholding",
          "papers": "offer documents", "reports": "annual reports", "actions": "dividends and splits", "deals": "deals of the market"}
FROM = {"news": "the papers", "deals": "NSE and BSE", "company_deals": "NSE and BSE", "filings": "NSE and BSE"}


class Partly(Exception):
    """Some of it came, and is saved."""


def why(e: Exception) -> str:
    code = getattr(getattr(e, "response", None), "status_code", None)
    return f"it answered with error {code}" if code else type(e).__name__


def store_at(data: Path) -> Store:
    return Store(data / "live")


def _key(kind: str, ticker: str) -> str:
    return kind if kind in ("deals", "papers") else f"{'headlines' if kind == 'news' else kind}/{ticker}"


def _recent(seen: dict, kind: str, ticker: str, start: date) -> str | None:
    """What to say of the copy that is here already, if it goes back far enough and is new enough."""
    had, first = seen.get(_key(kind, ticker)), max(start, date.today() - timedelta(days=LONGEST[kind]))
    if had and had["from"] <= str(first) and datetime.now() - datetime.fromisoformat(had["at"]) < timedelta(minutes=FRESH[kind]):
        return f"Saved copy, fetched {stamp(had['at'])} from {FROM.get(kind, 'the exchanges')}."
    return None


def fresh(data: Path, kinds: list[str], ticker: str, start: date) -> dict[str, str] | None:
    """Like get, if nothing has to be fetched; otherwise None."""
    home = Path(data) / "live"
    book = home / "_cache" / "fetched.json"
    if not book.exists() or not (home / "market.duckdb").exists():
        return None
    seen = json.loads(book.read_text())
    said = {k: _recent(seen, k, ticker, start) for k in kinds}
    return said if all(said.values()) else None


def get(data: Path, kinds: list[str], ticker: str, co: dict, start: date) -> dict[str, str]:
    """Fetch what is not fresh yet into data/live, and say for each kind where the rows come from."""
    store, today, now = store_at(data), date.today(), datetime.now()
    book = store.cache / "fetched.json"
    said, changed = {}, False
    with _only(store, "lock"):
        new, uni = data / "universe" / "companies.parquet", store.path("universe", "companies")
        if not uni.exists() or uni.stat().st_mtime < new.stat().st_mtime or uni.stat().st_size != new.stat().st_size:
            shutil.copyfile(new, uni)
    # Windows that look at different companies need not wait for each other; the lists of the whole market are in shared files.
    done: dict[str, dict] = {}
    with _only(store, "co_" + re.sub(r"\W", "_", ticker)), _only(store, "market") if MARKET & set(kinds) else nullcontext(), _visitor(store) as cookies:
        seen = json.loads(book.read_text()) if book.exists() else {}
        c = Clients(cookies)
        try:
            jobs = []  # (kind, exchange, what fetches it, from which day); NSE and BSE are asked at the same time
            for kind in kinds:
                key = _key(kind, ticker)
                first = max(start, today - timedelta(days=LONGEST[kind]))
                had = seen.get(key)
                if recent := _recent(seen, kind, ticker, start):
                    said[kind] = recent
                    continue
                # What was fetched before is kept, so only the time since then is missing.
                begin = max(first, date.fromisoformat(had["at"][:10]) - timedelta(days=2)) if had and had["from"] <= str(first) else first
                jobs += [(kind, name, fn, begin) for name, needs, fn in SOURCES[kind] if not needs or co[needs]]
            of = {}
            for j in jobs:  # kinds that both exchanges write to the same file stay in one line, one after the other
                of.setdefault("more" if j[0] in more.KINDS else j[1], []).append(j)
            came: dict[tuple, Exception | None] = {}

            def line(mine: list[tuple]) -> None:
                for kind, name, fn, begin in mine:
                    with counting:
                        waiting.step(len(came) + 1, len(jobs) + 1, CALLED.get(kind, kind.replace("_", " ")))
                    try:
                        fn(c, store, co, begin, today)
                        e = None
                    except Exception as x:  # noqa: BLE001 - one source failing must not hide the other
                        e = x
                    with counting:
                        came[kind, name] = e

            counting = threading.Lock()
            if len(of) > 1:
                with ThreadPoolExecutor(len(of)) as pool:
                    list(pool.map(line, of.values()))
            else:
                [line(x) for x in of.values()]
            for kind in kinds:
                if kind in said:
                    continue
                key, had, first = _key(kind, ticker), seen.get(_key(kind, ticker)), max(start, today - timedelta(days=LONGEST[kind]))
                mine = [(name, came[kind, name], begin) for k, name, _, begin in jobs if k == kind]
                begin = mine[0][2] if mine else first
                good = [name for name, e, _ in mine if e is None or isinstance(e, Partly)]
                bad = [str(e).rstrip(".") if isinstance(e, Partly) else f"{name} did not answer ({why(e)})" for name, e, _ in mine if e]
                changed = changed or bool(good)
                said[kind] = (f"Fetched live {stamp()} from {' and '.join(good)}." if good else "Could not be fetched live.") + (f" {'; '.join(bad)}." if bad else "")
                if kind == "news" and first > start:
                    said[kind] += " Live news goes back one year."
                elif first > start and LONGEST[kind] < 20000:
                    said[kind] += f" Live data goes back {LONGEST[kind]} days; older rows come with the full download."
                if good and not bad:
                    done[key] = {"from": min(str(first), had["from"]) if had and begin > first else str(first), "at": now.isoformat(timespec="seconds")}
        finally:
            c.close()
        with _only(store, "lock"):
            if changed or not (store.root / "market.duckdb").exists():
                waiting.step(len(jobs) + 1, len(jobs) + 1, "putting it into the database")
                for _ in range(40):  # another window may be reading it just now
                    if db.sync(store) is not None:
                        break
                    time.sleep(0.5)
                else:
                    done = {}  # fetch and load it next time
            tmp = book.with_suffix(".tmp")
            tmp.write_text(json.dumps({**(json.loads(book.read_text()) if book.exists() else {}), **done}))
            system.replace(tmp, book)
    return said


MARKET = {"deals", "company_deals", "papers"}


@contextmanager
def _only(store: Store, name: str):
    """One window at a time."""
    with (store.cache / f"{name}.lock").open("w") as f:
        system.lock(f, wait=True)
        yield


@contextmanager
def _visitor(store: Store):
    """A folder for the cookies of the exchanges that no other window uses now."""
    n = 1
    while True:
        home = store.cache if n == 1 else store.cache / f"window{n}"
        home.mkdir(exist_ok=True)
        with (home / "cookies.lock").open("w") as f:
            if system.lock(f):
                yield home
                return
        n += 1
