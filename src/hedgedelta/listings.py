"""New listings: a company that comes on NSE or BSE gets everything at once.

`check` looks at NSE's lists of today (main board and SME, two small files) against the database. For a company that is new it
fetches the company list again (NSE and BSE), puts it into the database, and then fetches all there is of that company: profile,
filings, results and statements, shareholding, deals, board meetings, actions, offer documents, insiders, pledges, ratings, news ...
Its prices come with the evening update, from the exchanges' daily files.

It runs while delta is open (root, every 30 minutes) and as the scheduled job com.imc.listings (`schedule on`). What it found:
data/_cache/new_listings.json; `listings` shows it."""
from __future__ import annotations

import csv
import io
import json
import logging
import time
from datetime import date, datetime
from pathlib import Path

log = logging.getLogger("hedgedelta.listings")
LISTS = {"main board": "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
         "SME": "https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv"}
EVERY = 30 * 60
KINDS = ["company_details", "governance", "holdings", "financials", "statements", "results", "filings", "meetings", "actions", "company_deals",
         "papers", "reports", "insider_trades", "takeover_filings", "pledge_summary", "credit_ratings", "event_calendar", "peers", "news"]


def book(root: Path) -> Path:
    return Path(root) / "_cache" / "new_listings.json"


def seen(root: Path) -> dict:
    p = book(root)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def nse_lists() -> list[dict]:
    import requests

    got = []
    for board, url in LISTS.items():
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.nseindia.com/"}, timeout=30)
        r.raise_for_status()
        rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig", errors="replace"))))
        head = [h.strip().upper() for h in rows[0]]
        at = lambda word: next(i for i, h in enumerate(head) if word in h)  # noqa: E731
        s, n, d, i = at("SYMBOL"), at("NAME"), at("LISTING"), at("ISIN")
        got += [{"symbol": x[s].strip(), "name": x[n].strip(), "listed": x[d].strip(), "isin": x[i].strip(), "board": board} for x in rows[1:] if len(x) > i]
    return got


def _day(s: str) -> date | None:
    for f in ("%d-%b-%Y", "%d-%b-%y"):
        try:
            return datetime.strptime(s.strip().title(), f).date()
        except ValueError:
            continue
    return None


def missing(root: Path, rows: list[dict]) -> list[dict]:
    """The companies on NSE's lists that the database does not have: by ISIN and by symbol."""
    import duckdb

    path = Path(root) / "market.duckdb"
    if not path.exists():
        return []
    con = duckdb.connect(str(path), read_only=True)
    try:
        ids = {r[0] for r in con.execute("SELECT id FROM company_ids WHERE id_type IN ('isin', 'nse_symbol')").fetchall()}
    finally:
        con.close()
    return [r for r in rows if r["isin"] not in ids and r["symbol"] not in ids]


def check(root: Path, say=log.info) -> list[dict]:
    """Look once; fetch everything of each new company. The new ones, with what came of them."""
    from . import db, live, universe
    from .clients import Clients
    from .storage import Store

    root = Path(root)
    new = missing(root, nse_lists())
    done = seen(root)
    new = [r for r in new if r["isin"] not in done or not done[r["isin"]].get("fetched")]
    if not new:
        return []
    store = Store(root)
    say(f"New on NSE: {', '.join(r['symbol'] for r in new)}. Fetching the company list again ...")
    c = Clients(store.cache)
    try:
        universe.build(c, store)
    finally:
        c.close()
    db._sync_part(store, "companies", lambda d: d.load_companies())
    con = __import__("duckdb").connect(str(root / "market.duckdb"), read_only=True)
    try:
        for r in new:
            row = con.execute("SELECT c.ticker, c.company_name, c.nse_symbol, c.bse_code FROM company_ids i JOIN companies c USING (ticker) "
                              "WHERE (i.id_type = 'isin' AND i.id = ?) OR (i.id_type = 'nse_symbol' AND i.id = ?) LIMIT 1", [r["isin"], r["symbol"]]).fetchall()
            r["ticker"], r["co"] = (row[0][0], dict(zip(("name", "nse", "bse"), row[0][1:]))) if row else (r["symbol"], {"name": r["name"], "nse": r["symbol"], "bse": None})
    finally:
        con.close()
    for r in new:
        say(f"{r['symbol']} ({r['name']}): fetching all there is of it ...")
        listed = _day(r["listed"]) or date.today()
        try:
            got = live.get(root, KINDS, r["ticker"], r["co"], date(listed.year - 5, 1, 1))
            r["fetched"] = datetime.now().isoformat(timespec="minutes")
            r["sources"] = got
        except Exception as e:  # noqa: BLE001 - again at the next look
            r["error"] = f"{type(e).__name__}: {e}"[:200]
        done[r["isin"]] = {k: v for k, v in r.items() if k != "co"}
    book(root).write_text(json.dumps(done, indent=1, default=str), encoding="utf-8")
    return new


def watch_in_background(root: Path) -> None:
    """While delta is open: look now and every 30 minutes, without a word. In a process of its own: DuckDB lets one process
    open a database only one way at a time, and delta opens it read-only all the time."""
    import subprocess
    import sys
    import threading

    from . import system
    from .update import PROJECT

    def run():
        while True:
            try:
                (PROJECT / "logs").mkdir(exist_ok=True)
                with (PROJECT / "logs" / "listings.log").open("a", encoding="utf-8") as log_file:
                    subprocess.run([sys.executable, "-X", "utf8", "-m", "hedgedelta.cli", "listings", "--out", str(root)], cwd=str(system.HERE),
                                   stdout=log_file, stderr=log_file, stdin=subprocess.DEVNULL, timeout=25 * 60,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
            except Exception as e:  # noqa: BLE001 - the next look
                log.debug("new listings: %s", e)
            time.sleep(EVERY)

    threading.Thread(target=run, name="new listings", daemon=True).start()


def show(a=None) -> None:
    from . import app

    if a is not None and getattr(a, "now", False):
        with app.loading():
            got = check(app.data(), say=lambda s: app.out.print(s))
        if not got:
            app.out.print("Nothing new: every company on NSE's lists today is in the database.")
    done = seen(app.data())
    rows = sorted(((v.get("symbol"), v.get("name"), v.get("board"), _day(v.get("listed", "")), v.get("fetched") or "", v.get("error") or
                    ", ".join(sorted(k for k in (v.get("sources") or {})))) for v in done.values()), key=lambda r: r[3] or date.min, reverse=True)
    app.out.print("New listings found and fetched by delta. listings --now looks at once; it also runs every 30 minutes while delta is open, "
                  "and as a scheduled job after schedule on. Prices come with the evening update.")
    if rows:
        app.emit(app.grid(["Symbol", "Company", "Board", "Listed", "Fetched", "What came"], rows)[1])
    else:
        app.out.print("None yet.")
