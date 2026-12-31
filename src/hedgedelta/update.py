"""Incremental update: fetch what is new since the last run and merge it in.

Filings and results come from the exchanges' market-wide feeds, so one run needs
a few dozen requests instead of looping over every company. New rows are merged
into the same per-company files the full download writes.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from datetime import date, datetime, timedelta
from pathlib import Path


from . import actions, bse_extra, corp, deals, filings, financials, more, nse_ir, prices, sectors, system, universe
from .clients import Clients, chunks
from .storage import Store, read_rows
from .system import Later

pd = Later("pandas")

log = logging.getLogger("hedgedelta.update")

DATASETS = ("universe", "sectors", "prices", "actions", "deals", "filings", "corporate", "financials", "markets", "nse_ir", "more")
_PARENTS = Path(__file__).resolve().parents
PROJECT = system.project_folder()
OVERLAP = 2  # days re-read before the last successful run
NSE_INDICES = ("equities", "sme")
# The market-wide BSE feed spells these differently from the per-company feed.
BSE_RENAME = {"BSENEWSID": "BSENewsid", "INVESTOR_PRESENTATION": "Investor_Presentation"}


from . import extra, gnn  # noqa: E402 - it uses this module too


# --------------------------------------------------------------------------- guards and state
def backfill_running() -> bool:
    """True while run_full.sh, or one of its steps, is alive."""
    if system.WINDOWS:
        return system.held(PROJECT / "data" / "_cache" / "full.lock")
    pat = r"bash .*run_full\.sh$|-m hedgedelta (universe|prices|actions|deals|financials|filings|news|all) .*--out (\.\./)?data$"
    return subprocess.run(["pgrep", "-f", pat], capture_output=True).returncode == 0


def backfill_finished() -> bool:
    """True if there was no full download, or its log ends with the closing line."""
    p = PROJECT / "logs" / "full_run.log"
    if not p.exists():
        return True
    with p.open("rb") as f:
        f.seek(max(p.stat().st_size - 500, 0))
        return b"ALL STEPS FINISHED" in f.read()


def _lock(store: Store, wait: int = 1800):
    """One update at a time; a second one waits for the first to finish."""
    f = (store.cache / "update.lock").open("w")
    deadline = time.time() + wait
    while True:
        if system.lock(f):
            return f
        if time.time() > deadline:
            f.close()
            return None
        time.sleep(5)


def _state_file(store: Store) -> Path:
    return store.cache / "last_update.json"


def load_state(store: Store) -> dict:
    p = _state_file(store)
    return json.loads(p.read_text()) if p.exists() else {}


def _save_state(store: Store, state: dict) -> None:
    tmp = _state_file(store).with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(_state_file(store))


def _backfill_start(store: Store) -> date | None:
    """Day the full download began: the first update must reach back to it."""
    p = PROJECT / "logs" / "full_run.log"
    if store.root != PROJECT / "data" or not p.exists():
        return None
    with p.open(errors="ignore") as f:
        m = re.search(r"##### (\d{4}-\d{2}-\d{2}) \S+ START", f.read(4096))
    return date.fromisoformat(m.group(1)) if m else None


def window_start(store: Store, state: dict, name: str, today: date, days: int | None) -> date:
    """Start of the window. Always reaches back to the last success, so gaps (Mac off) are filled."""
    last = state.get(name, {}).get("last_success")
    anchor = date.fromisoformat(last[:10]) if last else _backfill_start(store)
    if days is not None:
        start = today - timedelta(days=days)
        return min(start, anchor) if anchor else start
    return anchor - timedelta(days=OVERLAP) if anchor else today - timedelta(days=7)


# --------------------------------------------------------------------------- merging
def _norm(v) -> str:
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return repr(float(v))
    return str(v).strip()


def _keys(df: pd.DataFrame, cols: list[str]) -> pd.Series:
    parts = [df[c].map(_norm) if c in df.columns else pd.Series("", index=df.index) for c in cols]
    return pd.Series(["\x1f".join(t) for t in zip(*parts)], index=df.index, dtype=object)


def _concat(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    df = pd.concat([old, new], ignore_index=True)
    for c in df.columns[df.dtypes == object]:
        df[c] = df[c].where(df[c].notna(), None)
    return df


def merge(store: Store, df: pd.DataFrame, dataset: str, key: str, on: list[str]) -> int:
    """Add the rows of `df` whose `on` key is not in the company's file yet; return how many."""
    df = df[~_keys(df, on).duplicated()]
    p = store.path(dataset, key)
    if not p.exists():
        # No history yet: flag it, so that the full download still fetches this company.
        store.write(df, dataset, key, partial=True)
        return len(df)
    old = read_rows(p)
    new = df[~_keys(df, on).isin(set(_keys(old, on)))]
    if len(new):
        store.write(_concat(old, new), dataset, key, partial=store.is_partial(dataset, key))
    return len(new)


def merge_by_company(store: Store, rows: list[dict], dataset: str, company: str, on: list[str]) -> int:
    if not rows:
        return 0
    df = pd.DataFrame(rows)
    df = df[df[company].notna()]
    return sum(merge(store, g, dataset, str(k), on) for k, g in df.groupby(company) if k and "/" not in str(k))


def add_missing_rows(store: Store, df: pd.DataFrame, dataset: str, year: int) -> int:
    """For market-wide tables stored by date range: append rows found in no file yet.

    Identical rows can be genuine (same client, same deal twice), so copies are counted."""
    if df.empty:
        return 0
    old, cols = store.read(dataset), list(df.columns)
    k = _keys(df, cols)
    have = _keys(old, cols).value_counts() if len(old) else pd.Series(dtype=int)
    new = df[k.groupby(k).cumcount() >= k.map(have).fillna(0)]
    if len(new):
        key = f"updates_{year}"
        p = store.path(dataset, key)
        store.write(_concat(read_rows(p), new) if p.exists() else new, dataset, key)
    return len(new)


# --------------------------------------------------------------------------- datasets
def _universe(c: Clients, store: Store, start: date, today: date, opt: dict) -> int:
    old = universe.load(store)
    new = universe.build(c, store)
    if len(old) and ("bse_code" not in new.columns or len(new) < 0.9 * len(old)):
        store.write(old, "universe", "companies")
        raise RuntimeError("incomplete company list; kept the previous one")
    return len(new) - len(old)


def _prices(c: Clients, store: Store, start: date, today: date, opt: dict) -> int:
    def count():
        return sum(1 for _ in (store.root / "prices").glob("*se/*/*.parquet"))

    before = count()
    prices.collect(c, store, start, today)
    return count() - before


def _by_year(start: date, end: date):
    for y in range(start.year, end.year + 1):
        for s, e in chunks(max(start, date(y, 1, 1)), min(end, date(y, 12, 31)), 90):
            yield y, s, e


def _actions(c: Clients, store: Store, start: date, today: date, opt: dict) -> int:
    n = 0
    for y, s, e in _by_year(start, today):
        n += add_missing_rows(store, pd.DataFrame(c.nse.actions(segment="equities", from_date=s, to_date=e)), "actions/nse", y)
        if (store.root / "indices").exists():  # the older ones come with the extra packs
            n += add_missing_rows(store, pd.DataFrame(c.nse.actions(segment="sme", from_date=s, to_date=e)), "actions/nse", y)
        n += add_missing_rows(store, bse_extra.actions(c, s, e), "actions/bse", y)
    return n


def _deals(c: Clients, store: Store, start: date, today: date, opt: dict, exchanges: tuple = ("NSE", "BSE")) -> int:
    from . import waiting

    n, years = 0, list(_by_year(start, today))
    for i, (y, s, e) in enumerate(years, 1):
        waiting.part(i, len(years), "year")
        for kind in deals.NSE_TYPES if "NSE" in exchanges else ():
            n += add_missing_rows(store, deals._nse_deals(c, kind, s, e), f"deals/nse_{kind}", y)
        for kind in ("block", "bulk") if "BSE" in exchanges else ():
            n += add_missing_rows(store, bse_extra.deals(c, kind, s, e), f"deals/bse_{kind}", y)
    return n


def _bse_feed(c: Clients, day: date, seen: set[str] | None = None, **kw) -> list[dict]:
    """BSE announcements of one day, all companies (the feed only takes single days).

    Newest come first: with `seen`, stop at the first page that has nothing new."""
    at = datetime.combine(day, datetime.min.time())
    rows, page = [], 1
    while True:
        data = c.bse.announcements(page_no=page, from_date=at, to_date=at, **kw)
        if "Table" not in data:
            raise RuntimeError(f"BSE feed {day}: empty reply")
        table = data["Table"] or []
        rows += table
        if seen is not None and table and all(r["NEWSID"] in seen for r in table):
            return rows
        total = int((data.get("Table1") or [{}])[0].get("ROWCNT") or 0)
        if len(rows) >= total:
            return rows
        if not table:
            raise RuntimeError(f"BSE feed {day} stopped at {len(rows)} of {total} rows")
        page += 1


def _filings(c: Clients, store: Store, start: date, today: date, opt: dict) -> int:
    n = 0
    rows = []
    for s, e in chunks(start, today, 7):
        for index in (*NSE_INDICES, "invitsreits"):
            rows += c.nse.announcements(index=index, from_date=s, to_date=e) or []
    more.save(store, "announcement_summaries", [x for x in map(more.summary, rows) if x])
    n += merge_by_company(store, rows, "filings/nse_announcements", "symbol", ["seq_id"])
    n += _merge_bse(store, [r for i in range((today - start).days + 1) for r in _bse_feed(c, start + timedelta(days=i))])

    rows = []
    for index in NSE_INDICES:  # meetings are announced ahead, so look forward too
        rows += c.nse.board_meetings(index=index, from_date=start, to_date=today + timedelta(days=60)) or []
    rows = [{**r, "symbol": r.get("bm_symbol")} for r in rows]
    n += merge_by_company(store, rows, "filings/nse_board_meetings", "symbol", ["bm_date", "bm_timestamp", "bm_purpose"])
    return n


def _merge_bse(store: Store, rows: list[dict]) -> int:
    if not rows:
        return 0
    df = pd.DataFrame([{BSE_RENAME.get(k, k): v for k, v in r.items()} for r in rows])
    df["attachment_url"] = df["ATTACHMENTNAME"].map(lambda a: filings.BSE_ATTACH.format(a) if a else None)
    df["bse_code"] = df["SCRIP_CD"].astype(str)
    df = df.drop(columns=["TotalPageCnt", "RECORDID", "DataInsDate"], errors="ignore")
    return merge_by_company(store, df.to_dict("records"), "filings/bse_announcements", "bse_code", ["NEWSID"])


def _announcements(c: Clients, store: Store, start: date, today: date, opt: dict) -> int:
    """The 5-minute job: only announcements not seen yet, in a handful of requests.

    Ids already stored are kept in a small file. It is written after the merge, so a run
    that fails half-way is simply repeated."""
    p = store.cache / "seen_announcements.json"
    old = json.loads(p.read_text()) if p.exists() else {}
    seen = {x for ids in old.values() for x in ids}
    fresh: dict[str, list[str]] = {}
    nse = [r for index in (*NSE_INDICES, "invitsreits") for r in c.nse.announcements(index=index, from_date=start, to_date=today) or []]
    more.save(store, "announcement_summaries", [x for x in map(more.summary, nse) if x])  # also of those seen before: the summary can come later
    nse = [r for r in nse if str(r["seq_id"]) not in seen]
    bse = []
    for i in range((today - start).days + 1):
        day = today - timedelta(days=i)
        bse += [r for r in _bse_feed(c, day, seen) if r["NEWSID"] not in seen]
    n = merge_by_company(store, nse, "filings/nse_announcements", "symbol", ["seq_id"]) + _merge_bse(store, bse)
    fresh[str(today)] = old.get(str(today), []) + [str(r["seq_id"]) for r in nse] + [r["NEWSID"] for r in bse]
    keep = {d: ids for d, ids in old.items() if d >= str(today - timedelta(days=7))}  # older ids cannot come back
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({**keep, **fresh}))
    tmp.replace(p)
    return n


def _bse_snapshot(c: Clients, store: Store, code: str) -> int:
    frames = []
    for section, block in c.bse.resultsSnapshot(code).items():
        if isinstance(block, dict) and "fields" in block and block.get("data"):
            f = pd.DataFrame(block["data"], columns=block["fields"])
            frames.append(f.melt(id_vars="title", var_name="period", value_name="value").assign(section=section))
    if not frames:
        return 0
    df = pd.concat(frames, ignore_index=True).assign(bse_code=code)
    return merge(store, df, "financials/bse_results_snapshot", code, ["section", "title", "period"])


def _financials(c: Clients, store: Store, start: date, today: date, opt: dict) -> int:
    n = 0
    rows = []
    for index in NSE_INDICES:
        rows += [{**r, "_endpoint": "integrated-filing-results"}
                 for r in c.nse.iter_financial_results_with_xbrl(index=index, from_date=start, to_date=today)]
    n += merge_by_company(store, rows, "financials/nse_filings", "symbol", ["seq_Id", "xbrl"])
    for r in rows:  # already parsed files are skipped, earlier failures are retried
        for url in financials._xbrl_links(r):
            financials._download_and_parse(c, store, r["symbol"], url)

    rows = []
    for index in NSE_INDICES:
        r = c.nse._transport.request(
            f"{c.nse.base_url}/corporate-share-holdings-master",
            params={"index": index, "from_date": f"{start:%d-%m-%Y}", "to_date": f"{today:%d-%m-%Y}"},
        ).json()
        rows += r or []
    n += merge_by_company(store, rows, "shareholding/nse", "symbol", ["recordId"])

    codes = {str(r["SCRIP_CD"]) for i in range((today - start).days + 1)
             for r in _bse_feed(c, start + timedelta(days=i), category="Result")}
    for code in sorted(codes):
        try:
            n += _bse_snapshot(c, store, code)
        except Exception as e:  # noqa: BLE001
            log.warning("BSE resultsSnapshot %s: %s", code, e)
    return n


RUN = {"universe": _universe, "sectors": lambda c, store, start, today, opt: sectors.collect(c, store, opt["limit"]),
       "prices": _prices, "actions": _actions, "deals": _deals,
       "filings": _filings, "corporate": lambda c, store, start, today, opt: corp.collect(c, store, start, today),
       "markets": lambda c, store, start, today, opt: extra.follow(c, store), "financials": _financials,
       "nse_ir": lambda c, store, start, today, opt: nse_ir.collect(c, store),
       "more": lambda c, store, start, today, opt: more.update(c, store, start, today)}


def catch_up(c: Clients, store: Store) -> None:
    """Once, after the full download: repeat it, which fetches only what failed or is missing."""
    end = _backfill_start(store)  # same end date, so that the date ranges (file names) are the same
    prices.collect(c, store, date(2015, 1, 1), end)
    actions.collect(c, store, date(2015, 1, 1), end)
    deals.collect(c, store, date(2015, 1, 1), end)
    companies = universe.load(store)
    financials.collect(c, store, companies, date(2018, 1, 1), date.today())
    filings.collect(c, store, companies, date(2018, 1, 1), date.today())


EVENING = ("universe", "prices", "actions", "deals")


def full_step() -> str | None:
    """The step the full download is on now, from its log; None when it is not running."""
    if not backfill_running():
        return None
    p = PROJECT / "logs" / "full_run.log"
    try:
        with p.open("rb") as f:
            f.seek(max(p.stat().st_size - 2_000_000, 0))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    steps = re.findall(r"##### \S+ \S+ (START|END) (\w+)", text)
    return steps[-1][1] if steps and steps[-1][0] == "START" else None


def run_evening(c: Clients, store: Store) -> bool:
    """After the market closes: the company list, the day's prices, dividends and splits, and block and bulk deals, straight into
    the database; with them the FII and DII figures and the mutual funds' monthly portfolios. Also while the full download is
    still running, apart from the step it is on, so that each morning starts with yesterday's market."""
    lock = _lock(store, wait=-1)
    if lock is None:
        log.info("Another update is running; nothing done")
        return True
    busy = full_step() if store.root == PROJECT / "data" else None
    ok = True
    with lock:
        for name in EVENING:
            if name == busy:
                log.info("update %s: the full download is on it now; it saves these itself", name)
                continue
            state, started, today = load_state(store), datetime.now(), date.today()
            start = window_start(store, state, name, today, None)
            try:
                added = RUN[name](c, store, start, today, {"symbols": None, "limit": None})
            except Exception as e:  # noqa: BLE001
                ok = False
                log.error("update %s (%s → %s) failed, will be retried next run: %s: %s", name, start, today, type(e).__name__, e)
                continue
            state[name] = {"last_success": started.isoformat(timespec="seconds"), "from": str(start), "added": added}
            _save_state(store, state)
            log.info("update %s (%s → %s): %d new", name, start, today, added)
        try:
            from . import db

            def load(d):
                d.load_companies()
                d.load_securities()
                for x in ("bse", "nse"):
                    d._load(f"prices/{x}", d.load_prices, batch=200, newest_first=True)
                for x in ("NSE", "BSE"):
                    d._load(f"actions/{x.lower()}", lambda _, x=x: d.load_actions(x), whole=True)
                for x, ds, kind in (("NSE", "nse_block_deals", "block"), ("NSE", "nse_bulk_deals", "bulk"), ("NSE", "nse_short_selling", "short"),
                                    ("BSE", "bse_block", "block"), ("BSE", "bse_bulk", "bulk")):
                    d._load(f"deals/{ds}", lambda _, x=x, kind=kind: d.load_deals(x, kind), whole=True)

            if db._sync_part(store, "daily_prices", load) is None:
                log.info("database: not loaded now (busy or being rebuilt); the next run loads it")
        except Exception as e:  # noqa: BLE001
            ok = False
            log.error("database update failed, will be retried next run: %s: %s", type(e).__name__, e)
    for what, go in (("FII and DII", lambda: __import__("hedgedelta.institutions", fromlist=["x"]).record_flows(store.root)),):
        try:
            go()
        except Exception as e:  # noqa: BLE001
            log.info("%s: %s", what, e)
    return ok


def run_quick(c: Clients, store: Store) -> bool:
    """New announcements only, straight into the files and the database. Never waits for another run."""
    if store.root == PROJECT / "data" and gnn.pending(store.root):  # the Mac was restarted in between
        gnn.start(store.root)
    if store.root == PROJECT / "data" and (backfill_running() or not backfill_finished()):
        log.info("The full download is not finished; nothing done")
        more.keep_up(store)
        return True
    if extra.busy(store):
        log.info("The extra packs are being fetched; nothing done")
        more.keep_up(store)
        return True
    if store.root == PROJECT / "data" and extra.pending(store):  # the Mac was restarted in between
        extra.start(store)
        return True
    lock = _lock(store, wait=-1)
    if lock is None:
        log.info("Another update is running; nothing done")
        return True
    ok, name = True, "announcements"
    with lock:
        state, started, today = load_state(store), datetime.now(), date.today()
        # Continue from the last time announcements were fetched, by this job or by the evening one.
        last = max((state[k]["last_success"] for k in (name, "filings") if k in state), default=None)
        start = date.fromisoformat(last[:10]) if last else _backfill_start(store) or today
        try:
            added = _announcements(c, store, start, today, {})
            state[name] = {"last_success": started.isoformat(timespec="seconds"), "from": str(start), "added": added}
            _save_state(store, state)
            log.info("announcements (%s → %s): %d new", start, today, added)
        except Exception as e:  # noqa: BLE001
            ok = False
            log.error("announcements (%s → %s) failed, will be retried next run: %s: %s", start, today, type(e).__name__, e)
        try:
            from . import db

            db.sync_announcements(store)
            db.sync_more(store)
        except Exception as e:  # noqa: BLE001
            ok = False
            log.error("database update failed, will be retried next run: %s: %s", type(e).__name__, e)
    return ok


def run(c: Clients, store: Store, only=None, days: int | None = None,
        symbols: list[str] | None = None, limit: int | None = None, inside: bool = False) -> bool:
    """Update the datasets; a failure in one does not stop the others. False if any failed."""
    if store.root == PROJECT / "data" and backfill_running():
        log.info("The full download is still running; nothing done")
        return True
    if store.root == PROJECT / "data" and not backfill_finished():
        log.warning("The full download stopped before the end; start run_full.sh again. Nothing done")
        return True
    if not inside and extra.busy(store):
        log.info("The extra packs are being fetched, with an update every weekday evening; nothing done")
        return True
    lock = _lock(store)
    if lock is None:
        log.warning("Another update is still running; nothing done")
        return False
    ok = True
    opt = {"symbols": symbols, "limit": limit}
    with lock:
        for name in only or DATASETS:
            state = load_state(store)
            started, today = datetime.now(), date.today()
            start = window_start(store, state, name, today, days)
            try:
                added = RUN[name](c, store, start, today, opt)
            except Exception as e:  # noqa: BLE001
                ok = False
                log.error("update %s (%s → %s) failed, will be retried next run: %s: %s", name, start, today, type(e).__name__, e)
                continue
            state[name] = {"last_success": started.isoformat(timespec="seconds"), "from": str(start), "added": added}
            _save_state(store, state)
            log.info("update %s (%s → %s): %d new", name, start, today, added)
        state = load_state(store)
        if only is None and "catch_up" not in state and _backfill_start(store):
            try:
                log.info("retrying what the full download missed")
                catch_up(c, store)
                state["catch_up"] = {"last_success": datetime.now().isoformat(timespec="seconds")}
                _save_state(store, state)
            except Exception as e:  # noqa: BLE001
                ok = False
                log.error("retry of the full download failed, will be repeated next run: %s: %s", type(e).__name__, e)
        try:
            from . import db

            early = db.early_marker(store)
            if db.sync(store, rebuild=early.exists()) is not None:
                early.unlink(missing_ok=True)
        except Exception as e:  # noqa: BLE001
            ok = False
            log.error("database update failed, will be retried next run: %s: %s", type(e).__name__, e)
    return ok
