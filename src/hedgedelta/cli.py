"""Command line entry point:  python -m hedgedelta <command> [options]

Commands
  universe     list of all NSE + BSE equities (joined on ISIN)
  prices       daily bhavcopies for the whole market (NSE, BSE)
  actions      corporate actions (splits, bonus, dividends) for price adjustment
  deals        bulk deals, block deals, short selling
  financials   results filings, XBRL statements, result summaries, shareholding
  filings      corporate announcements, board meetings, annual reports (+ PDFs)
  all          everything above, in that order
  sectors      sector and industry of every company
  db           load new files into the database <out>/market.duckdb
  update       only what is new since the last update (see README)
"""
from __future__ import annotations

import argparse
import logging
from datetime import date, timedelta

from . import actions, deals, filings, financials, prices, universe
from .clients import Clients, to_date
from .storage import Store

MARKET_WIDE = {"universe", "prices", "actions", "deals"}


def main(argv=None):
    p = argparse.ArgumentParser(prog="hedgedelta", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["universe", "prices", "actions", "deals", "financials", "filings", "all", "update", "sectors", "db", "listings"])
    p.add_argument("--out", default="data", help="output folder (default ./data)")
    p.add_argument("--from", dest="start", default=None, help="YYYY-MM-DD (default: 1 year ago)")
    p.add_argument("--to", dest="end", default=None, help="YYYY-MM-DD (default: today)")
    p.add_argument("--exchange", choices=["NSE", "BSE", "both"], default="both")
    p.add_argument("--symbols", default=None, help="comma list of NSE symbols or BSE codes, e.g. RELIANCE,TCS,500325")
    p.add_argument("--index", default=None, help='limit companies to an NSE index, e.g. "NIFTY 50", "NIFTY 500"')
    p.add_argument("--limit", type=int, default=None, help="only the first N companies (for testing)")
    p.add_argument("--no-delivery", action="store_true", help="skip NSE delivery %% with prices")
    p.add_argument("--no-xbrl", action="store_true", help="skip downloading/parsing XBRL statements")
    p.add_argument("--attachments", action="store_true", help="also download filing PDFs (large)")
    p.add_argument("--only", default=None, help="update: comma list of datasets, e.g. filings,deals")
    p.add_argument("--days", type=int, default=None, help="update: days to look back (default: since the last update)")
    p.add_argument("--quick", action="store_true", help="update: only new announcements, in a few requests")
    p.add_argument("--evening", action="store_true", help="update: after the market: company list, prices, actions and deals into the database, also during the full download")
    p.add_argument("--rebuild", action="store_true", help="db: build the database again from scratch")
    p.add_argument("--check", action="store_true", help="db: verify there are no duplicates or unlinked rows")
    p.add_argument("--refresh", action="store_true", help="re-fetch per-company data that already exists")
    p.add_argument("--csv", action="store_true", help="also write a CSV next to every parquet file")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if a.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    for noisy in ("httpx", "httpcore", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    end = to_date(a.end) or date.today()
    start = to_date(a.start) or end - timedelta(days=365)
    exchanges = ("NSE", "BSE") if a.exchange == "both" else (a.exchange,)
    store = Store(a.out, csv=a.csv)
    if a.command == "update" and a.quick:  # apart from the exchanges, so also while the full download runs
        from . import press, watcher

        try:
            n, wrong = (0, []) if watcher.alive(store.root) else press.poll(store.root)
            if not watcher.alive(store.root):
                press.documents(store.root)
            if n or wrong:
                logging.info("News: %d new%s", n, "; " + "; ".join(wrong) if wrong else "")
        except Exception as e:  # noqa: BLE001
            logging.warning("News: %s: %s", type(e).__name__, e)
    c = Clients(store.cache, None if a.command in ("update", "db") else store.cache)  # an update tries again the next time
    if a.command == "listings":  # a company new on the exchange: everything of it now
        from . import listings

        for r in listings.check(store.root):
            logging.info("New listing %s: %s", r["symbol"], r.get("error") or "fetched")
        try:  # the FII and DII figures of the day, kept day after day
            from . import institutions

            institutions.record_flows(store.root)
        except Exception as e:  # noqa: BLE001
            logging.info("FII and DII: %s", e)
        try:
            from . import app as _app, blockages

            _app.PROJECT = store.root.parent
            blockages.record(patience=120)
        except Exception as e:  # noqa: BLE001
            logging.info("blockages: %s", e)
        try:  # every mutual fund scheme, its NAV and returns, from AMFI
            from . import funds

            funds.record(store.root)
        except Exception as e:  # noqa: BLE001
            logging.info("mutual funds: %s", e)
        return
    if a.command == "db":
        from . import db

        db.sync(store, a.rebuild)
        if a.check:
            d = db.Database(store)
            bad = 0
            for t, (n, dup, orphan) in d.check().items():
                print(f"{t:22}{n:>12,} rows{dup:>6} duplicates{orphan:>6} unlinked")
                bad += dup + orphan
            raise SystemExit(1 if bad else 0)
        return
    if a.command == "sectors":
        from . import sectors

        try:
            sectors.collect(c, store, a.limit)
        finally:
            c.close()
        return
    if a.command == "update":
        from . import update

        only = [x.strip() for x in a.only.split(",")] if a.only else None
        if only and not set(only) <= set(update.DATASETS):
            p.error(f"--only takes: {', '.join(update.DATASETS)}")
        try:
            ok = update.run_quick(c, store) if a.quick else update.run_evening(c, store) if a.evening else update.run(c, store, only, a.days, a.symbols.split(",") if a.symbols else None, a.limit)
        finally:
            c.close()
        raise SystemExit(0 if ok else 1)
    cmds = ["universe", "prices", "actions", "deals", "financials", "filings"] if a.command == "all" else [a.command]

    try:
        companies = None
        for cmd in cmds:
            logging.info("=== %s (%s → %s, %s)", cmd, start, end, "+".join(exchanges))
            if cmd not in MARKET_WIDE and companies is None:
                syms = a.symbols.split(",") if a.symbols else None
                companies = universe.select(c, store, syms, a.index, a.limit)
                logging.info("%d companies selected", len(companies))
            if cmd == "universe":
                universe.build(c, store)
            elif cmd == "prices":
                prices.collect(c, store, start, end, exchanges, delivery=not a.no_delivery)
            elif cmd == "actions":
                actions.collect(c, store, start, end, exchanges)
            elif cmd == "deals":
                deals.collect(c, store, start, end, exchanges)
            elif cmd == "financials":
                financials.collect(c, store, companies, start, end, xbrl=not a.no_xbrl, refresh=a.refresh)
            elif cmd == "filings":
                filings.collect(c, store, companies, start, end, exchanges, a.attachments, a.refresh)
    finally:
        c.close()
    logging.info("Done. Data is in %s", store.root)


if __name__ == "__main__":
    main()
