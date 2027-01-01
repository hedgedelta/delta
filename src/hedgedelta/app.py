"""The `delta` terminal command: everything in one place.

  delta                              open the menu and the prompt

Download and updates
  delta status                       what is running, progress, schedule, database
  delta dashboard                    the same, live, with the latest filings (Ctrl+C to leave)
  delta download start|stop|log      the full download (it continues where it stopped)
  delta update [--only deals,filings]   fetch what is new now
  delta schedule on|off|status       automatic updates
  delta refresh                      load newly downloaded files into the database

Look things up
  delta search "tata"                find by ticker or name
  delta company TCS                  profile, price, results, filings, deals, news
  delta price TCS --from 2024-01-01  daily prices   [--adjusted] [--exchange BSE] [--csv out.csv]
  delta deals TCS --days 30          block and bulk deals
  delta filings TCS --days 30        company announcements, with links
  delta news TCS                     headlines about a company
  delta news live [TCS]              the news line by line, as it comes in   (also: news sources)
  delta news table [TCS]             company_name, company_ticker, company_news; --csv FILE saves it
  delta news on|off|check            root: the watcher that stores new stories at once
  delta quote TCS                    the price now, on NSE and BSE   [--json]
  delta live TCS                     the price second by second   (also: live delay-check TCS)
  delta results TCS                  every quarter and year   (also: shareholding, actions)

Transport (root)
  delta transport                    ports, flights and roads (number 32)   [sea oil india | air mumbai | road mumbai to delhi]

Work with the database
  delta sql "SELECT ..."             run one query   [--csv out.csv]
  delta db                           type queries one after another   [--check]
  delta tables                       list every table, with rows and size
  delta export deals out.csv         save a table (.csv, .xlsx, .parquet)   [--ticker TCS] [--from 2024-01-01]
  delta files                        the files you saved   (also: files show 1, files open 1, files delete 1)

Your companies
  delta mylist                       the companies you can open
  delta add TCS INFY                 put companies on your list   (also: remove TCS)
  delta list sagnik                  root: the list of a user   (also: assign, unassign, lock, unlock)

Advanced
  delta collect prices --from ...    the original collector commands (python -m hedgedelta ...)

Your login
  delta whoami                       who is logged in
  delta passwd                       change your password   (root: delta passwd sagnik)
  delta users                        all accounts, with their tier
  delta tiers                        the tiers 199, 299 and 599
  delta tier ravi 299 --until 2027-03-31   give a tier   (also: tier ravi, tier ravi none)
  delta mytier                       your own tier
  delta role ravi root               give an account the role root or user
  delta deluser ravi                 delete an account

Add -h after any command for its options, for example: delta price -h
hdelta and imc still work as older names for delta.
"""
from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
from rich.box import Box
from rich.cells import cell_len
from rich.console import Console, Group
from rich.segment import Segment
from rich.table import Table
from rich.text import Text

from . import auth, bse_market, files, lists, more, system, tiers, waiting
from .text import num, stamp
from .db import TIMES, with_times

HERE = Path(__file__).resolve().parents[1]
PROJECT = system.project_folder()
AGENTS = Path.home() / "Library" / "LaunchAgents"
JOBS = [("com.imc.update.filings", "New filings, every 5 min"), ("com.imc.update.intraday", "Deals, every 5 min"),
        ("com.imc.update.evening", "After the market: prices, deals, company list, 16:15 then hourly till 23:15"),
        ("com.imc.update", "Everything, 19:30"), ("com.imc.listings", "New listings, every 30 min")]
STEPS = ["universe", "prices", "actions", "deals", "financials", "filings", *([] if system.WINDOWS else ["news"])]  # the script for Windows fetches no news
STEP_NAMES = {"universe": "Company list", "prices": "Daily prices", "actions": "Splits, bonuses, dividends", "deals": "Block and bulk deals",
              "financials": "Financial statements", "filings": "Filings", "news": "News"}
TABLES = ["returns", "latest", "prices", "fundamentals", "events", "trading_calendar", "companies", "company_ids", "daily_prices", "daily_prices_adjusted", "corporate_actions", "price_adjustments", "index_prices", "futures", "options", "ipos", "bond_trades", "securities_lending", "gold_receipts", "deals", "short_selling",
          "financial_filings", "financial_facts", "financial_statements", "results_summary", "shareholding", "announcements", "board_meetings",
          "corporate_filings", "annual_reports", "nse_ir_announcements", "fetch_times", *more.KINDS, "offer_documents", "offer_document_text", *(x[0] for x in bse_market.TABLES.values())]

LIME = "#e0b46a"  # bronze gold, as on hedgedelta.io: the colour of titles, numbers and the prompt (the name stayed from the lime it once was)
GAIN, LOSS = "bold #4fd18b", "bold #ff6b68"  # money up or down, the same green and red as hedgedelta.io; zero stays plain
BUY, SELL = LOSS, GAIN  # buying is money going out (red), selling money coming in (green), the way Nik wants them
SIGNED = re.compile(r"^net\b|profit|loss|\bp/l\b|gain|change|\bchg\b|return|^(1d|1w|1m|3m|6m|1y|3y|5y|ytd|day|week|month|year|quarter)\b.*%|%\s*(1d|1w|1m|3m|6m|1y|ytd|day|week|month|year)", re.I)


def signed_colour(text: str) -> str:
    """Green above zero, red below, plain at zero or for a dash."""
    s = text.strip().replace(",", "").rstrip("%")
    try:
        x = float(s)
    except ValueError:
        return ""
    return GAIN if x > 0 else LOSS if x < 0 else ""
out = Console(highlight=False)
if not out.is_terminal:  # piped into a file or another command: do not squeeze columns
    out = Console(highlight=False, width=200)
err = Console(stderr=True, highlight=False, width=None if sys.stderr.isatty() else 200)


class Stop(Exception):
    """A problem to show as one plain line."""


def note(msg: str) -> None:
    err.print(Text(msg, style="#d8c39a"))


class loading:
    """What shows while something is being fetched or worked out; it goes away by itself. See waiting.py for how far it is."""

    def __init__(self):
        self.shown = err.status("Loading…", spinner_style=LIME)

    @property
    def status(self):
        return self.shown.status

    def __enter__(self):
        self.mine = waiting.begin(self.shown.update)
        if self.mine:
            self.shown.start()
        return self

    def __exit__(self, *_):
        if self.mine:
            self.shown.stop()
            waiting.end()


def still_coming() -> str:
    """How far the downloads are, for a screen whose data may not be here yet. Empty if nothing is being fetched."""
    from . import bse_now, patience
    from .storage import Store

    said, cache = [], data() / "_cache"
    if download_pids():
        s = parse_log(read_log())
        if s["current"]:
            b = s["bar"]
            said.append(f"{STEP_NAMES[s['current']].lower()}, step {STEPS.index(s['current']) + 1} of {len(STEPS)}" + (f": {num(b['done'])} of {num(b['total'])}" if b else "") + (" (waiting for NSE)" if patience.waiting(cache, "NSE") else ""))
    if (cache / "bse_state.json").exists() and bse_now.busy(Store(data())):
        s = bse_now.state(Store(data()))
        x = s.get("tasks", {}).get(s.get("now") or "")
        if x:
            said.append(f"{dict(bse_now.plan()).get(s['now'], 'BSE data')}: {num(x['done'])} of {num(x['total'])}")
    return "; ".join(said)


def data() -> Path:
    return PROJECT / "data"


def db_path() -> Path:
    return data() / "market.duckdb"


# --------------------------------------------------------------------------- the full download
def read_log() -> str:
    p = PROJECT / "logs" / "full_run.log"
    return p.read_text(errors="replace") if p.exists() else ""


def parse_log(text: str) -> dict:
    """Steps done, current step and its progress, from the log of run_full.sh."""
    text = text[max(text.rfind(m.group(0)) if (m := _last(r"##### [\d-]+ [\d:]+ START universe", text)) else 0, 0):]
    steps = dict.fromkeys(STEPS, "waiting")
    current = None
    for m in re.finditer(r"##### \S+ \S+ (START|END) (\w+)(?:.*?exit=(\d+))?", text):
        kind, name, code = m.groups()
        if kind == "START":
            steps[name], current = "running", (name, m.end())
        else:
            steps[name], current = ("done" if code == "0" else "failed"), None
    out_ = {"steps": steps, "current": None, "bar": None, "finished": "ALL STEPS FINISHED" in text[-500:]}
    if current:
        out_["current"] = current[0]
        tail = text[max(current[1], len(text) - 5000):]
        bar = _last(r"([\w ]+?):\s+(\d+)%\|[^|]*\| *(\d+)/(\d+) \[([\d:]+)<([\d:?]+)", tail)
        if bar:
            left = bar.group(6)
            secs = None
            if "?" not in left:
                secs = 0
                for part in left.split(":"):
                    secs = secs * 60 + int(part)
            out_["bar"] = {"name": bar.group(1).strip(), "done": int(bar.group(3)), "total": int(bar.group(4)), "left": secs}
    return out_


def _last(pattern: str, text: str):
    m = None
    for m in re.finditer(pattern, text):
        pass
    return m


def recent_problems(text: str, now: datetime, hours: int = 1) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    for m in re.finditer(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ (ERROR|WARNING|CRITICAL) ([^\r\n]*)", text):
        if now - datetime.fromisoformat(m.group(1)) > timedelta(hours=hours):
            continue
        msg = m.group(3)
        if price := re.match(r"hedgedelta\.prices: (NSE|BSE) (\d{4})-(\d\d)-(\d\d) failed", msg):
            ex, y, mo, d = price.groups()
            if (data() / "prices" / ex.lower() / y / f"{y}{mo}{d}.parquet").exists():
                continue  # fetched since
            shut = data() / "_cache" / f"no_bhavcopy_{'NSE' if ex == 'BSE' else 'BSE'}.txt"
            if shut.exists() and f"{y}{mo}{d}" in shut.read_text().split():
                continue  # a holiday: the other exchange was closed too
            msg = f"{ex} prices of {date(int(y), int(mo), int(d)):%d %b %Y} could not be fetched"
        (warnings if m.group(2) == "WARNING" else errors).append(f"{m.group(1)[11:16]}  {msg}")
    return errors, warnings


def download_pids() -> list[int]:
    """The processes of this project's full download (found by command and working folder)."""
    if system.WINDOWS:
        p = PROJECT / "logs" / "full_run.pid"
        return [int(p.read_text())] if system.held(data() / "_cache" / "full.lock") and p.exists() else []
    ps = subprocess.run(["ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True).stdout
    rows = [(int(a), int(b), c) for a, b, c in (x.split(None, 2) for x in ps.splitlines() if len(x.split(None, 2)) == 3)]
    step = re.compile(rf"-m hedgedelta ({'|'.join(STEPS)}|all)\b.*--out data$")
    found = [pid for pid, _, cmd in rows if re.search(r"(^|/)bash .*run_full\.sh$", cmd) or step.search(cmd)]
    mine = []
    for pid in found:
        cwd = subprocess.run(["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"], capture_output=True, text=True).stdout
        if f"n{PROJECT}" in cwd.splitlines():
            mine.append(pid)
    todo, tree = list(mine), []
    while todo:  # with their children, parents first
        pid = todo.pop(0)
        if pid not in tree:
            tree.append(pid)
            todo += [p for p, parent, _ in rows if parent == pid]
    return tree


_pids: tuple = (0.0, None, True)


def ready() -> bool:
    """True once automatic updates may run: no unfinished full download."""
    global _pids
    text = read_log()
    if text and "ALL STEPS FINISHED" not in text[-500:]:
        return False  # no need to look for its processes, which takes a tenth of a second
    if time.monotonic() - _pids[0] > 5 or _pids[1] is not download_pids or not _pids[0]:
        _pids = time.monotonic(), download_pids, bool(download_pids())
    return not _pids[2]


def duration(secs: float) -> str:
    m = int(secs // 60)
    if m < 1:
        return "under a minute"
    if m < 60:
        return f"{m} min"
    h, m = divmod(m, 60)
    return f"{h} h {m} min" if h < 24 else f"{h // 24} d {h % 24} h"


def cmd_download(a) -> None:
    action = a.action
    if action == "log":
        p = PROJECT / "logs" / "full_run.log"
        if not p.exists():
            raise Stop("There is no download log yet.")
        note("Following the log. Ctrl+C closes this view; the download carries on.")
        with p.open("rb") as f:
            f.seek(max(p.stat().st_size - 2000, 0))
            while True:
                sys.stdout.write(f.read().decode("utf-8", "replace"))
                sys.stdout.flush()
                time.sleep(0.5)
    if action in ("bse", "bse-stop"):
        from . import bse_now
        from .storage import Store

        store = Store(data())
        if action == "bse":
            BSE_PAUSED.unlink(missing_ok=True)
            if system.WINDOWS:
                system.resume_task(True)
            out.print("Fetching everything from BSE in the background, also while the full download runs. Type downloads to see how far it is." if bse_now.start(store) else "The BSE download is running already. Type downloads to see how far it is.")
        elif bse_now.busy(store) and (pid := bse_now.state(store).get("pid")):
            BSE_PAUSED.write_text("stopped by you\n")
            system.stop(pid)
            out.print("The BSE download is paused. Everything saved is kept; download bse goes on where it was.")
        else:
            out.print("The BSE download is not running.")
        return
    pids = download_pids()
    if action == "pause":
        action, a.yes = "stop", True
    if action == "stop":
        if not pids:
            raise Stop("The full download is not running.")
        if not a.yes and input("Pause the full download? Files already saved are kept. [y/N] ").strip().lower() not in ("y", "yes"):
            print("Nothing changed.")
            return
        PAUSED.write_text("stopped by you\n")  # so that it is not taken up again by itself at the next start
        for pid in pids:  # the script first, so that it does not go on to the next step
            system.stop(pid)
        for _ in range(20):
            time.sleep(0.5)
            if not download_pids():
                out.print("Paused. Everything saved is kept. Type download resume to go on from the last file saved.\n"
                          "Automatic updates stay paused until the full download has finished.")
                return
        raise Stop("It is still shutting down. Follow it with `delta download log`.")
    if pids:
        out.print("The full download is already running. Follow it with `delta download log`.")
        return
    last = parse_log(read_log())
    again = [s for s, v in last["steps"].items() if v == "failed"]
    if last["finished"] and not again:
        out.print("The full download has already finished. Use `delta update` to get what is new.")
        return
    if update_running():
        raise Stop("An update is running. Try again when it is done.")
    (PROJECT / "logs").mkdir(exist_ok=True)
    PAUSED.unlink(missing_ok=True)
    if system.WINDOWS and (bad := system.resume_task(True)):
        out.print(Text(f"It will not go on by itself after a restart: {bad}", "dim"))
    if last["finished"]:  # only the steps that ended with an error, then the database takes them in
        p = system.background(system.python("-m", "hedgedelta.full", *again), PROJECT)
        time.sleep(2)
        if p.poll() is not None:
            raise Stop("The download stopped straight away. See logs/full_run.log.")
        return out.print(f"Fetching again what ended with an error: {', '.join(again)}. It runs in the background; type downloads to see how far it is.")
    p = system.background(system.python("-m", "hedgedelta.full") if system.WINDOWS or not (PROJECT / "run_full.sh").exists() else ["bash", "run_full.sh"], PROJECT)
    time.sleep(2)
    if p.poll() is not None:
        raise Stop("The download stopped straight away. See logs/full_run.log.")
    if not system.WINDOWS:  # there it is written by the download itself
        (PROJECT / "logs" / "full_run.pid").write_text(f"{p.pid}\n")
    out.print("The full download is running in the background. You can close this window.\nFollow it with `delta download log`.")


PAUSED = PROJECT / "logs" / "full_run.paused"  # there when you stopped it: then it waits for you
BSE_PAUSED = PROJECT / "logs" / "bse_now.paused"


def resume_bse() -> str | None:
    """The same for the BSE download (download bse)."""
    from . import bse_now
    from .storage import Store

    store = Store(data())
    s = bse_now.state(store)
    if not s.get("started") or BSE_PAUSED.exists() or (s.get("finished") or "") >= s["started"] or bse_now.busy(store):
        return None
    return "The BSE download goes on where it stopped, in the background." if bse_now.start(store) else None


def resume_download() -> str | None:
    """Take up the full download where it stopped, if the computer was turned off or restarted in the middle of it (not if you stopped it).
    Files already saved are skipped, so it goes on from the last one saved. Returns what was done, or None."""
    bse = resume_bse()
    text = read_log()
    if not text or PAUSED.exists() or download_pids() or update_running():
        return bse
    last = parse_log(text)
    again = [s for s, v in last["steps"].items() if v == "failed"]
    if last["finished"]:
        return bse
    p = system.background(system.python("-m", "hedgedelta.full") if system.WINDOWS or not (PROJECT / "run_full.sh").exists() else ["bash", "run_full.sh"], PROJECT)
    if not system.WINDOWS:
        (PROJECT / "logs" / "full_run.pid").write_text(f"{p.pid}\n")
    return "The full download stopped when the computer was turned off; it goes on now from the last file saved, in the background." + (" " + bse if bse else "")


def bse_running() -> bool:
    from . import bse_now
    from .storage import Store

    return bse_now.busy(Store(data()))


# --------------------------------------------------------------------------- updates and schedule
def update_running() -> bool:
    return system.held(data() / "_cache" / "update.lock")


def collector(args: list[str]) -> int:
    """Run `python -m hedgedelta ...` on the live data folder."""
    cmd = system.awake(system.python("-m", "hedgedelta", *args, "--out", str(data())))
    return subprocess.run(cmd, env={k: v for k, v in system.environment().items() if k != "TQDM_DISABLE"}).returncode


def cmd_update(a) -> None:
    if not ready():
        raise Stop("The full download has not finished yet, so there is nothing to update. It fetches everything up to its start day,\n"
                   "and the first update after it picks up the rest. Follow the download with `delta download log`.")
    if update_running():
        note("Another update is running; this one starts when it is done.")
    args = ["update"]
    for flag, v in (("--only", a.only), ("--days", a.days)):
        if v is not None:
            args += [flag, str(v)]
    args += ["--quick"] if a.quick else []
    raise SystemExit(collector(args))


def cmd_collect(a) -> None:
    if not a.rest:
        raise Stop("Name a collector command, for example: delta collect prices --from 2024-01-01")
    if download_pids():
        raise Stop("The full download is running. Two at once would slow it down and can get you blocked by the exchanges.")
    raise SystemExit(collector(a.rest))


def job(label: str, now: datetime) -> dict:
    if system.WINDOWS:
        return system.task(label)
    r = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{label}"], capture_output=True, text=True)
    if r.returncode:
        return {"on": False}
    runs = re.search(r"^\s*runs = (\d+)", r.stdout, re.M)
    code = re.search(r"^\s*last exit code = (-?\d+)", r.stdout, re.M)
    p = AGENTS / f"{label}.plist"
    times = plistlib.loads(p.read_bytes())["StartCalendarInterval"] if p.exists() else []
    return {"on": True, "running": bool(re.search(r"^\tstate = running", r.stdout, re.M)), "runs": int(runs.group(1)) if runs else 0,
            "code": int(code.group(1)) if code else None, "next": next_run(times, now)}


def next_run(times: list[dict], now: datetime) -> datetime | None:
    best = None
    for add in range(8):
        d = now.date() + timedelta(days=add)
        for t in times:
            if t["Weekday"] == d.isoweekday() % 7:
                at = datetime(d.year, d.month, d.day, t["Hour"], t["Minute"])
                if at > now and (best is None or at < best):
                    best = at
        if best:
            break
    return best


def schedule_table(now: datetime) -> Group:
    t = table("Automatic update", "State", "Next check", "Last result")
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(len(JOBS)) as pool:
        found = [(label, name, j) for (label, name), j in zip(JOBS, pool.map(lambda x: job(x[0], now), JOBS))]
    for _, name, j in found:
        if not j["on"]:
            t.add_row(name, Text("off", "red"), "–", "–")
            continue
        last = "not run yet" if j["code"] is None else ("OK" if j["code"] == 0 else f"failed (code {j['code']})")
        t.add_row(name, Text("running now" if j["running"] else "on", "green"), f"{j['next']:%a %d %b %H:%M}" if j["next"] else "–",
                  Text(last, "red" if last.startswith("failed") else ""))
    extra = [Text("These checks do nothing until the full download has finished.", "#d8c39a")] if any(j["on"] for *_, j in found) and not ready() else []
    if not any(j["on"] for *_, j in found):
        extra = [Text("Automatic updates are off. Turn them on with `delta schedule on`.", "#d8c39a")]
    return Group(t, *extra)


def cmd_schedule(a) -> None:
    if a.action != "status":
        if system.WINDOWS:
            bad = system.schedule(a.action == "on", data())
        else:
            r = subprocess.run([str(HERE / "schedule.sh"), a.action], capture_output=True, text=True)
            bad = (r.stderr or r.stdout) if r.returncode else ""
        if bad:
            raise Stop(bad)
    out.print(schedule_table(datetime.now()))


# --------------------------------------------------------------------------- database access
@contextmanager
def connect(path: Path | None = None, wait: float = 20):
    """Read-only and short: an open connection would hold up the updates."""
    path = path or db_path()
    deadline = time.time() + wait
    told = False
    while True:
        try:
            con = duckdb.connect(str(path), read_only=True)
            break
        except duckdb.IOException as e:
            if not system.in_use(e):
                raise
            if time.time() > deadline:
                raise Stop("The database is being updated. Try again in a minute.") from e
            if not told and wait > 5:
                note("The database is being updated; waiting for it ...")
                told = True
            time.sleep(0.5)
    try:
        con.execute("SET memory_limit='1500MB'; SET threads=4")
        yield con
    finally:
        con.close()


EXTRAS = ("company_news", "news_items", "ticks", "bars_1s", "gnn_results", "gnn_predictions")  # in files of their own, which others may write to at any moment; made when asked for


def with_extras(con, sql: str) -> None:
    """Add those of these tables that the query names to this connection: the rows this user may see."""
    from . import gnn, live_stream, press

    have, sql = lists.mine(), sql.lower()
    for home in (press, live_stream, gnn):
        names = [t for t in home.TABLES if re.search(rf"\b{t}\b", sql)]
        if not names:
            continue
        if not home.path(data()).exists():
            with home.table(data()):
                pass
        for i in range(200):
            try:
                con.execute(f"ATTACH '{str(home.path(data())).replace(chr(39), chr(39) * 2)}' AS extra_ (READ_ONLY)")
                break
            except duckdb.IOException:
                if i == 199:
                    raise
                time.sleep(0.05)
        try:
            for t in names:
                rows = home.TABLES[t].format(db="extra_.")
                who = "TRUE" if have is None or t == "gnn_results" else "company_ticker IN (SELECT unnest(?))" if t == "company_news" else "list_has_any(string_split(coalesce(tickers, ''), ', '), ?::VARCHAR[])" if t == "news_items" else "ticker IN (SELECT unnest(?))"
                con.execute(f"CREATE OR REPLACE TEMP TABLE {t} AS " + (f"SELECT c.company_name, x.* FROM ({rows}) x LEFT JOIN companies c ON c.ticker = x.company_ticker" if t == "company_news" else f"SELECT * FROM ({rows})") + f" WHERE {who}", [have] if "?" in who else [])
        finally:
            con.execute("DETACH extra_")


def load_files(rebuild: bool = False) -> dict | None:
    """Put downloaded files into the database (safe while the full download runs)."""
    from . import db
    from .storage import Store

    if not (data() / "universe" / "companies.parquet").exists():
        raise Stop("Nothing has been downloaded yet. Start with `delta download start`.")
    store = Store(data())
    with (store.cache / "update.lock").open("w") as f:
        if not system.lock(f):
            raise Stop("An update is running; it loads the database itself.")
        early = db.early_marker(store)
        finished = ready()
        if not finished:
            early.touch()
        with loading():
            added = db.sync(store, rebuild or (finished and early.exists()))
        if finished and added is not None:
            early.unlink(missing_ok=True)
        return added


def steps_done() -> list[datetime]:
    """When each step of the full download ended."""
    return [datetime.fromisoformat(m.group(1)) for m in re.finditer(r"##### (\S+ \S+) END \w+ exit=0", read_log())]


def new_tables() -> None:
    """After an update of delta: make the tables that came with it in the databases that are here, empty for now. Nothing else changes."""
    from .db import Database
    from .storage import Store

    for root in (data(), data() / "live"):
        p = root / "market.duckdb"
        mark = root / "_cache" / "tables_made"
        if not p.exists() or mark.exists() and mark.read_text() == str(len(TABLES)):
            continue
        try:
            Database(Store(root)).con.close()
            mark.write_text(str(len(TABLES)))
        except duckdb.IOException:
            pass  # in use: the next command tries again


def cut_off() -> bool:
    return (data() / "_cache" / "database_unfinished").exists()


def all_loaded_at() -> float:
    """When the database last got every file."""
    p = data() / "_cache" / "database_loaded"
    return (p if p.exists() else db_path()).stat().st_mtime


def need_db() -> None:
    if not db_path().exists():
        note("The database does not exist yet. Building it from what has been downloaded so far (about a minute) ...")
        load_files()
    elif not ready() and (cut_off() or any(t.timestamp() > all_loaded_at() for t in steps_done())) and not update_running():
        from . import loader

        loader.start()
        note("New files are being added to the database in the background. Until that is done, in a few minutes, data may be missing.")
    from .db import LAYOUT

    global _right
    new_tables()
    now = db_path(), db_path().stat().st_mtime_ns
    if _right == now:
        return
    with connect() as con:
        old = not con.execute("SELECT 1 FROM loaded_files WHERE path = ?", [LAYOUT]).fetchall()
    if old:
        note("The tables have changed. Building the database again (about a minute, only once) ...")
        if load_files() is None:
            raise Stop("The database is open in another program. Close that and try again.")
    else:
        _right = now


_right = None  # the database that has been looked at, and its time


def partial_note() -> None:
    """Say so when the answer may be incomplete."""
    if not ready():
        coming = still_coming()
        note((f"Still downloading, so data may be missing ({coming})." if coming else "The full download is not finished, so data may be missing.") + f" Database loaded {stamp(db_path().stat().st_mtime)}"
             + ("; `delta refresh` adds what arrived since." if auth.allowed("refresh") else "."))


def loaded_at() -> str:
    if not db_path().exists():
        return "No database yet."
    return f"From the database, loaded {stamp(db_path().stat().st_mtime)}." + ("" if ready() else " The full download is not finished, so some may be missing.")


def cmd_cache(a) -> None:
    from . import warm

    where = warm.folder(data())
    if a.action == "clear":
        had = warm.clear(data())
        out.print(f"Removed {had / 1e6:,.1f} MB from {where}. It is fetched again when a screen needs it. The database and the saved files are as they were.")
        return
    out.print(f"{warm.size(data()) / 1e6:,.1f} MB in {where}: what was fetched live for single companies (most it may take: {warm.MOST / 1e6:,.0f} MB). `delta cache clear` removes it.")


def cmd_refresh(a) -> None:
    new = not db_path().exists()
    added = load_files(getattr(a, "rebuild", False))
    if added is None:
        raise Stop("The database is open in another program (for example a notebook). Close it there and try again.")
    if not any(added.values()):
        out.print("The database already has everything that has been downloaded.")
        return
    t = table("Table", "Rows" if new else "Rows added", right=(1,))
    for k, n in added.items():
        if n:
            t.add_row(k, f"{num(n)}")
    out.print(t)


def check_db() -> None:
    from . import db
    from .storage import Store

    load_files()
    with loading():
        d = db.Database(Store(data()))
        try:
            res = d.check()
        finally:
            d.con.close()
    t = table("Table", "Rows", "Duplicates", "Without a company", right=(1, 2, 3))
    for k, v in res.items():
        t.add_row(k, *(f"{num(x)}" for x in v))
    out.print(t)
    if sum(v[1] + v[2] for v in res.values()):
        raise Stop("Problems found. `delta refresh --rebuild` builds the database again from the downloaded files.")
    out.print(Text("No duplicates, and every row belongs to a company.", "green"))


# --------------------------------------------------------------------------- printing
FRAME = Box("╭──╮\n│  │\n├──┤\n│  │\n├──┤\n├──┤\n│  │\n╰──╯\n")  # the border of every table: the copper box of the menus (Nik, 1 Jan 2027)
EDGE, CHALK, QUIET = "#8a6f45", "#f0e2c0", "#b8a888"  # box lines, names, quiet words: as on the menus


def spaced(spare: int, columns: int) -> int:
    """Spaces between columns: as many as the window has room for, so that a table spreads over a wide window, from 2 up to 5."""
    return max(2, min(5, spare // max(1, columns - 1)))


def framed(gap: int = 3, **more) -> Table:
    """An empty table in a border of = on the screen. Without one in a file or a pipe, where other programs read it."""
    if not out.is_terminal:
        return Table(header_style=f"bold {LIME}", box=None, pad_edge=False, padding=(0, gap, 0, 0), **more)
    return Table(header_style=f"bold {LIME}", box=FRAME, border_style=EDGE, padding=(0, gap - 1, 0, 1), collapse_padding=True, **more)


class Part:
    """A piece of a long table: without the upper border, or without the lower one, where another piece follows."""

    def __init__(self, t: Table, first: bool, last: bool):
        self.t, self.first, self.last = t, first, last

    def __rich_console__(self, console, options):
        lines = console.render_lines(self.t, options, pad=False)
        for x in lines[0 if self.first or not self.t.box else 1:len(lines) if self.last or not self.t.box else -1]:
            yield from x
            yield Segment.line()


def table(*heads: str, right: tuple = (), title: str | None = None, wrap: tuple = ()) -> Table:
    t = framed(title=title, title_justify="left", title_style="bold")
    for i, h in enumerate(heads):
        t.add_column(h, justify="right" if i in right else "left", overflow="fold" if i in wrap else "ellipsis", no_wrap=i not in wrap)
    return t


def clock(v: datetime) -> str:
    """As exact as the source gave it: to the minute, the second, or parts of it."""
    return f"{v:%Y-%m-%d %H:%M}" + (f":{v:%S}" if v.second or v.microsecond else "") + (f".{v:%f}".rstrip("0") if v.microsecond else "")


def cell(v, col: str = "") -> str:
    if v is None or v != v:
        return "–"
    if isinstance(v, datetime):
        return clock(v) if v.time() != datetime.min.time() else f"{v:%Y-%m-%d}"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, int):
        return str(v) if "year" in col.lower() or col in ("expiry", "#") else num(v)
    if isinstance(v, float):
        return num(v, 2) if abs(v) >= 0.01 or v == 0 else f"{v:.4g}"
    return re.sub(r"\s+", " ", str(v)).strip()


def emit(parts, header: int = 0) -> None:
    """Print everything. What does not fit on the screen goes through `less`, page by page."""
    parts = iter(parts)
    if out.is_terminal and sys.stdin.isatty() and (system.WINDOWS or not shutil.which("less")):
        pages(parts)
        return
    if not (out.is_terminal and sys.stdin.isatty()):
        for x in parts:
            out.print(x, soft_wrap=isinstance(x, Text))
        return
    import io

    buf = io.StringIO()
    con = Console(file=buf, force_terminal=True, color_system=out.color_system, width=out.width, highlight=False)
    for x in parts:
        con.print(x, soft_wrap=isinstance(x, Text))
        if buf.getvalue().count("\n") >= out.height - 1:
            break
    else:
        out.file.write(buf.getvalue())
        out.file.flush()
        return
    prompt = "-PsSpace\\: next page   Up\\: back up   /word\\: find   b or q\\: close the list"
    cmd = ["less", "-R", "-X", prompt, *([f"--header={header}"] if header else [])]
    less = subprocess.Popen(cmd, stdin=subprocess.PIPE, bufsize=0,
                            env={**os.environ, "LESS": "", "LESSCHARSET": "utf-8", "LESSSECURE": "1",
                                 "LESSSECURE_ALLOW": "lesskey", "LESSKEY_CONTENT": "b quit;B quit"})
    old = signal.signal(signal.SIGINT, lambda *_: None)  # Ctrl+C belongs to less while it is open
    try:
        while True:
            text = memoryview(buf.getvalue().encode())
            while text:
                text = text[less.stdin.write(text):]
            x = next(parts, None)
            if x is None:
                break
            buf.seek(0)
            buf.truncate()
            con.print(x, soft_wrap=isinstance(x, Text))
    except BrokenPipeError:  # q before the end
        pass
    finally:
        less.stdin.close()
        less.wait()
        signal.signal(signal.SIGINT, old)


GO_HOME = False  # / was typed while a list was shown
def numbers(s: str, most: int, spaces: bool = True) -> list[int] | None:
    """1,2,4  1 2 4  1-3  2,5-7: the numbers, in the order typed, each once; None when it is not such a list or one is out of range.
    Without `spaces` only commas and dashes join them: where 3 10 means number 3 with 10 after it."""
    joined = r"\s*[, ]\s*" if spaces else r"\s*,\s*"
    if not re.fullmatch(rf"\s*\d+(\s*-\s*\d+)?({joined}\d+(\s*-\s*\d+)?)*\s*", s or ""):
        return None
    got = []
    for a, b in re.findall(r"(\d+)(?:\s*-\s*(\d+))?", s):
        lo, hi = int(a), int(b or a)
        got += range(lo, hi + 1) if lo <= hi else range(lo, hi - 1, -1)
    got = list(dict.fromkeys(got))
    return got if got and len(got) <= 50 and all(1 <= n <= most for n in got) else None


GO_SQL = False  # sql was typed while a list was shown: SQL mode once the list is closed
PAGE_PROMPT = "-- more -- "
PAGE_KEYS = ("Enter: next page   sort asc -column or sort dec -column   sql: SQL mode   select ... from here\n"
             "b or q: close   /: main menu   t: new tab   h or ?: these keys")


def pages(parts, left: int | None = None):
    """Page by page without `less`, which Windows does not have. `sort` at the prompt sorts the table on the screen.
    The lines still free on the screen at the end; None when the list was closed."""
    global GO_HOME
    import io

    left = out.height - 2 if left is None else left
    skip: set | None = None  # the parts of a table already shown again, sorted
    for x in parts:
        if skip is not None and id(x) in skip:
            continue
        skip = None
        buf = io.StringIO()
        Console(file=buf, force_terminal=True, color_system=out.color_system, width=out.width, highlight=False).print(x, soft_wrap=isinstance(x, Text))
        for line in buf.getvalue().splitlines():
            rows = max(1, -(-cell_len(Text.from_ansi(line).plain) // out.width))
            if left - rows < 0:
                try:
                    while True:
                        s = input(PAGE_PROMPT).strip()
                        low = s.lower()
                        if low in ("h", "?", "help"):  # the keys, only when asked, a few lines below the list
                            out.print("\n" * 3 + PAGE_KEYS, style="dim", highlight=False)
                            continue
                        if low in ("t", "tab"):
                            from . import shell

                            shell.open_tab(said="Opened a new tab. This list goes on here.")
                            continue
                        if re.match(r"(select|with|from)\b", low):  # SQL on the table on the screen
                            answer, said = ask_table(s)
                            out.print(Text(said, "#d8c39a"))
                            if answer and pages(answer, out.height - 3) is None:
                                return None
                            continue
                        if low == "sort" or low.startswith("sort "):
                            table = SORTABLE
                            if not table:
                                out.print(Text("There is no table on this page to sort.", "#d8c39a"))
                                continue
                            again, said = sorted_table(table, s[4:])
                            out.print(Text(said, "#d8c39a"))
                            if again is None:
                                continue
                            skip = table["ids"]
                            left = pages(again, out.height - 3)
                            if left is None:
                                return None
                            break
                        break
                    if skip is not None:
                        break  # the rest of this table: shown sorted already
                    if low == "sql":
                        global GO_SQL
                        GO_SQL = True
                        return None
                    if low in ("b", "q", "/"):
                        GO_HOME = low == "/"
                        return None
                except (EOFError, KeyboardInterrupt):
                    print()
                    return None
                left = out.height - 2
            out.file.write(line + "\n")
            left -= rows
        out.file.flush()
    return left


LINKS: list[str | None] = []  # of the last list, for `open 3`


def number_links(links: list[str | None]) -> range:
    """Remember the links of a list; the numbers its rows get."""
    first = len(LINKS) + 1
    LINKS.extend(links)
    return range(first, first + len(links))


def item(n: int, head: list[str], text: str, link: str | None = None):
    """One numbered headline or filing: where and when, the text below it, the links."""
    link = " ".join(x for x in (link or "").split() if x.startswith("http"))  # NSE writes "-" for no document
    from rich.padding import Padding

    pad = max(len(str(n)), 3) + 2
    body = [Text.assemble((f"{n:>{pad - 2}}  ", f"bold {LIME}"), (head[0], f"bold {LIME}"), "  " + "  ".join(x for x in head[1:] if x != "–")), Padding(Text(text), (0, 0, 0, pad))]
    return Group(*body, *(Text(" " * pad + x, "dim", no_wrap=True, overflow="ignore") for x in re.split(r"\s+(?=https?://)", link or "") if x))


def cmd_open(a) -> None:
    import webbrowser

    if not LINKS:
        raise Stop("Show news, filings or videos first, then open 3 opens number 3 of that list.")
    picked = numbers(" ".join(a.number), len(LINKS))
    if not picked:
        raise Stop(f"Type a number from 1 to {len(LINKS)}, or several like 1,3 or 2-4.")
    for n in picked:  # open 1,3: each in the browser
        link = next((x for x in (LINKS[n - 1] or "").split() if x.startswith(("https://", "http://"))), None)
        if not link and len(picked) == 1:
            raise Stop(f"Number {n} has no document.")
        if not link:
            err.print(Text(f"Number {n} has no document.", "red"))
            continue
        if not webbrowser.open(link):
            raise Stop(f"No browser could be opened. The link: {link}")
        out.print(f"Opened in your browser: {link}", soft_wrap=True, markup=False)


def grid(cols: list[str], rows: list[tuple], title: str | None = None, narrow: int = 20, paint: dict | None = None, answer: bool = False):
    """The rows as printable parts, nothing cut off: a plain table if it fits the screen, else a table
    with wrapped text, else one block per row. First value: header lines to keep in view.
    `paint` gives some columns a colour: {column: function from the text of a cell to a style}."""
    spec = {"cols": list(cols), "rows": list(rows), "title": title, "narrow": narrow, "paint": paint, "ids": set(), "answer": answer}
    num = [any(isinstance(r[i], (int, float)) and not isinstance(r[i], bool) for r in rows[:1000]) for i in range(len(cols))]
    auto = {c: signed_colour for c, n in zip(cols, num) if n and SIGNED.search(c.strip())}  # changes, profits and returns: green up, red down, also in sql
    paint = {**auto, **(paint or {})} or None
    body = [[cell(v, c) for v, c in zip(r, cols)] for r in rows]
    width = [max([cell_len(c), *(cell_len(r[i]) for r in body)]) for i, c in enumerate(cols)]
    edge = out.is_terminal  # in a border
    gap = spaced(out.width - 4 - sum(width), len(cols)) if edge else 2
    room = out.width - 2 * (len(cols) - 1) - (4 if edge else 0)
    top = [Text(title, "bold")] if title else []

    def line(r):
        s = (" " * gap).join((" " * (w - cell_len(v)) + v) if n else (v + " " * (w - cell_len(v))) for v, w, n in zip(r, width, num))
        return f"│ {s} │" if edge else s.rstrip()

    def plain():
        if not edge:
            yield from top
        wide = sum(width) + gap * (len(cols) - 1) + 4
        spec["wide"] = wide
        name = " · ".join(x for x in ((title or "").upper(), spec.get("name", "").upper(), f"{len(rows):,} ROWS" if spec.get("name") else "") if x)
        if len(name) + 6 > wide:
            name = spec.get("name", "").upper()
        head = f"─ {name} " if name and len(name) + 6 <= wide else ""
        if edge:
            yield Text.assemble(("╭", EDGE), (head[:2], EDGE), (head[2:-1], f"bold {LIME}"), (head[-1:], EDGE), ("─" * (wide - 2 - len(head)) + "╮", EDGE))
        yield Text.assemble(("│", EDGE), (line(cols)[1:-1], f"bold {LIME}"), ("│", EDGE)) if edge else Text(line(cols), "bold")
        if edge:
            yield Text("├" + "─" * (wide - 2) + "┤", EDGE)
        for i in range(0, len(body), 200):
            part, at = Text("\n".join(map(line, body[i:i + 200]))), 0
            for r in body[i:i + 200] if paint or edge else ():
                size = len(line(r))
                if edge:
                    part.stylize(EDGE, at, at + 1)
                    part.stylize(EDGE, at + size - 1, at + size)
                for k, c in enumerate(cols):
                    if paint and c in paint:  # where this cell starts: the columns before it, each with its gap
                        start = at + (2 if edge else 0) + sum(len(v) + w - cell_len(v) + gap for v, w in zip(r[:k], width)) + (width[k] - cell_len(r[k]) if num[k] else 0)
                        part.stylize(paint[c](r[k]), start, start + len(r[k]))
                at += size + 1
            yield part
        if edge:
            yield Text("╰" + "─" * (wide - 2) + "╯", EDGE)

    if sum(width) <= room or not out.is_terminal:
        return 3 if edge else len(top) + 1, _known(spec, plain())
    least = [w if n or w <= narrow or c in ("Deal", "Date") else max(narrow, cell_len(c)) for w, n, c in zip(width, num, cols)]
    if sum(least) <= room:
        while sum(width) > room:  # take from the widest text column
            i = max((i for i in range(len(cols)) if width[i] > least[i]), key=width.__getitem__)
            width[i] -= 1

        def wrapped():
            yield from top
            for i in range(0, len(body), 50):
                t = framed(2, show_header=i == 0)  # the widths above count two spaces
                for k, (c, w, n) in enumerate(zip(cols, width, num)):
                    t.add_column(Text(c), width=w + (edge and k == 0), justify="right" if n else "left", overflow="fold")
                for r in body[i:i + 50]:
                    t.add_row(*(Text(v, paint[c](v) if paint and c in paint else "") for v, c in zip(r, cols)))
                yield Part(t, i == 0, i + 50 >= len(body))

        return 0, _known(spec, wrapped())

    def blocks():
        """One card for each row, as many side by side as the window has room for, so that a wide window is filled."""
        from rich.columns import Columns
        from rich.console import Group

        yield from top
        pad = max(map(cell_len, cols))
        value = min(max(cell_len(v) for r in body for v in r), max(20, out.width - pad - 10))
        card = pad + value + 9  # the frame, the gaps
        across = max(1, (out.width + 2) // (card + 2))
        cards = []
        for k, r in enumerate(body, 1):
            t = framed(2, show_header=False)
            t.add_column(width=pad + edge)  # rich forgets the space before the first column when the width is given
            t.add_column(width=value, overflow="fold")
            for c, v in zip(cols, r):
                t.add_row(Text(c), Text(v, paint[c](v) if paint and c in paint else ""))
            cards.append(Group(Text(f"Row {k}", f"bold {LIME}"), t))
        if card + 2 > out.width:  # a narrow window: one under the other
            yield from cards
            return
        for i in range(0, len(cards), across * 4):  # a few rows of cards at a time, for the pages
            yield Columns(cards[i:i + across * 4], width=card, padding=(0, 2))

    return 0, _known(spec, blocks())


SORTABLE: dict | None = None  # the table last shown, for `sort` and for SQL on `here`
SHOWN: list[dict] = []  # the tables shown lately, t1, t2 ..., for SQL on them by name
HERE: dict | None = None  # the last table a screen showed: `here` in SQL. An answer to SQL is not one, so that here stays the same
SORT_HELP = "sort asc -column or sort dec -column, the column by its name or number: sort dec -worth now, sort asc -3"
UP, DOWN = ("asc", "up", "ascending"), ("desc", "dec", "down", "descending")


def _known(spec: dict, parts):
    """The parts of a table, each remembered as part of it; the table becomes the one `sort` sorts, and `here` in SQL, once its first
    part is shown. A table of more than one row gets its name above it, for SQL."""
    global SORTABLE, HERE
    first = True
    many = len(spec["rows"]) > 1
    if many and not spec.get("name"):  # its name first, for the top edge of its box
        spec["name"] = f"t{(SHOWN[-1]['n'] if SHOWN else 0) + 1}"
        spec["n"] = int(spec["name"][1:])
    for x in parts:
        if first and many:
            SORTABLE, first = spec, False
            if not spec.get("answer"):
                HERE = spec
            if spec not in SHOWN:
                SHOWN.append(spec)
                del SHOWN[:-30]
        spec["ids"].add(id(x))
        yield x
    if many:
        box = sql_box(spec)
        for x in box:
            spec["ids"].add(id(x))
            yield x


def sql_box(spec: dict) -> list[Text]:
    """Under every table, a box with the query that shows it again: select * from t3. ↑ at the prompt brings it back to change and run
    (Nik, 1 Jan 2027: "one box below every page for sql with default view of the table")."""
    query = f"select * from {spec['name']}"
    remember_query(query)
    if not out.is_terminal:
        return [Text(f"SQL: {query}   (here is {HERE['name'] if HERE else spec['name']})")]
    wide = min(out.width, max(spec.get("wide") or 0, 90))
    inner = wide - 4
    cols = ", ".join(re.sub(r"\s+", " ", c).strip() for c in spec["cols"])
    said = [Text.assemble(("sql> ", f"bold {LIME}"), (query, f"bold {CHALK}"), ("  ▏", LIME))]
    about = (f"The answer; here is still {HERE['name']}." if spec.get("answer") and HERE and HERE is not spec else f"here = {spec['name']}") + f" · {len(spec['cols'])} columns: {cols}"
    tips = "↑ brings this query back to change and run · sql: SQL mode on every table here and the database"
    import textwrap

    for words in (about, tips):
        said += [Text(x, QUIET) for x in textwrap.wrap(words, inner) or [""]]
    top = Text.assemble(("╭─ ", EDGE), ("SQL", f"bold {LIME}"), (" " + "─" * (wide - 8) + "╮", EDGE))
    body = [Text.assemble(("│ ", EDGE), x, (" " * max(0, inner - x.cell_len) + " │", EDGE)) for x in said]
    return [top, *body, Text("╰" + "─" * (wide - 2) + "╯", EDGE)]


def remember_query(query: str) -> None:
    """The query into the history of the line editor, so ↑ brings it back; nothing where there is no line editor."""
    try:
        import readline

        if readline.get_current_history_length() == 0 or readline.get_history_item(readline.get_current_history_length()) != query:
            readline.add_history(query)
    except Exception:  # no readline, or one without a history
        pass


def page_tables() -> list[tuple[str, int, list[str]]]:
    """The tables shown in this tab, newest first: (name, rows, columns)."""
    base = HERE or SORTABLE
    return [(f"here = {s['name']}" if s is base else s["name"], len(s["rows"]), [re.sub(r"\s+", " ", c).strip() for c in s["cols"]])
            for s in reversed(SHOWN) if s.get("name")][:12]


def ask_table(sql: str, database: bool = False):
    """SQL on the tables shown: here (the last one), t1, t2 ... (parts of the answer, what was done), or (None, why not).
    With database, the database's tables too, in the same query, for those who may use SQL there; the same read-only rules as `sql`.
    A misspelt column is taken as the nearest one, and "text" in double quotes that is no column as text, and the answer says so."""
    import difflib

    import pandas as _pd

    base = HERE or SORTABLE
    if not base and not database and not re.search(r"\bcommands\b", sql, re.I):
        return None, "Show a list first; then ask it in SQL: select * from here where ..."
    on_db = database and auth.allowed("sql") and db_path().exists()
    try:
        if on_db:
            with connect() as con:
                return _ask(con, sql, base, on_db, difflib, _pd)
        con = duckdb.connect()
        try:
            return _ask(con, sql, base, on_db, difflib, _pd)
        finally:
            con.close()
    except Stop as e:
        return None, str(e)
    except duckdb.Error as e:
        return None, f"The SQL did not run: {str(e).splitlines()[0]}"


def _ask(con, sql, base, on_db, difflib, _pd):
    from . import commands

    if re.search(r"\bcommands\b", sql, re.I):
        commands.register(con)
    if re.search(r"\b(fii_dii|mf_holdings|mf_changes|chokepoints|road_blockages|border_crossings)\b", sql, re.I):
        from . import institutions

        institutions.register(con)

        from . import blockages

        blockages.register(con)
    for s in [*SHOWN, *([base] if base else [])]:
        cols = list(dict.fromkeys(re.sub(r"\s+", " ", c).strip() or f"column {i}" for i, c in enumerate(s["cols"], 1)))
        df = _pd.DataFrame([list(r)[:len(cols)] for r in s["rows"]], columns=cols)
        con.register(s.get("name") or "here", df)
        if s is base:
            con.register("here", df)
    names = list(dict.fromkeys(re.sub(r"\s+", " ", c).strip() for c in base["cols"])) if base else []
    said, q = [], sql.strip().rstrip(";")
    if on_db:
        with_extras(con, q)
        tiers.lock_down(con, q)
    for _ in range(4):
        try:
            got = con.execute(q)
            if not got.description:
                return [], "Done."
            cols = [d[0] for d in got.description]
            rows = got.fetchmany(MOST + 1)
            if len(rows) > MOST:
                rows = rows[:MOST]
                said.append(f"the first {num(MOST)} rows; add a WHERE for the rest")
            break
        except duckdb.Error as e:
            m = re.search(r'Referenced column "([^"]+)" not found', str(e))
            if not m or not names:
                return None, f"The SQL did not run: {str(e).splitlines()[0]}" + (("  The columns of here: " + ", ".join(f'"{c}"' for c in names)) if names else "")
            bad = m[1]
            if re.search(r'=\s*"' + re.escape(bad) + '"|"' + re.escape(bad) + r'"\s*=|(?:like|in)\s*\(?\s*"' + re.escape(bad) + '"', q, re.I) and not difflib.get_close_matches(bad, names, 1, 0.8):
                q = q.replace(f'"{bad}"', "'" + bad.replace("'", "''") + "'")  # "SILLVERTON.NS": text, not a column
                said.append(f'"{bad}" taken as text')
                continue
            near = difflib.get_close_matches(bad, names, 1, 0.5) or difflib.get_close_matches(bad.lower(), [n.lower() for n in names], 1, 0.5)
            if not near:
                return None, f'No column "{bad}". The columns of here: ' + ", ".join(f'"{c}"' for c in names)
            right = next(n for n in names if n.lower() == near[0].lower())
            q = re.sub(r'(?<![\w"])"?' + re.escape(bad) + r'"?(?![\w"])', f'"{right}"', q)
            said.append(f"{bad} taken as {right}")
    else:
        return None, "The SQL did not run."
    head = f"{len(rows):,} rows" + (f" ({'; '.join(said)})" if said else "") + "."
    if not rows:
        return [], head
    return grid(cols, rows, answer=True)[1], head


def _key(v):
    """What a cell sorts by: numbers as numbers (also written as 2,58,355.47, ₹ 12 or 4.5%), dates as dates, the rest as text; empty last."""
    if v is None or v != v or v in ("–", "-", ""):
        return (2, 0, "")
    if isinstance(v, bool):
        return (0, float(v), "")
    if isinstance(v, (int, float)):
        return (0, float(v), "")
    if isinstance(v, datetime):
        return (0, v.timestamp(), "d")
    if isinstance(v, date):
        return (0, datetime(v.year, v.month, v.day).timestamp(), "d")
    s = str(v).strip()
    n = re.sub(r"[,₹%\s]|crore|cr|lakh", "", s, flags=re.I)
    try:
        return (0, float(n), "")
    except ValueError:
        pass
    for f in ("%d-%m-%y", "%d-%m-%Y", "%Y-%m-%d", "%d %b %Y", "%d %b %Y %H:%M", "%d %b %y", "%b %Y"):
        try:
            return (0, datetime.strptime(s.replace(" IST", ""), f).timestamp(), "d")
        except ValueError:
            continue
    m = re.match(r"^(-?[\d,]+(?:\.\d+)?)\b", s)  # "35.2 on 24 Jul": the number in front
    if m:
        return (0, float(m[1].replace(",", "")), "")
    return (1, 0.0, s.lower())


def sorted_table(spec: dict, said: str):
    """`sort worth desc` on a table: (its parts sorted, what was done), or (None, why not)."""
    words = said.replace("-", " - ", 1).split() if said.strip().startswith(("asc", "dec", "desc", "up", "down")) else said.split()
    order = next((w.lower() for w in words if w.lower() in UP + DOWN), "")
    what = " ".join(w for w in words if w.lower() not in UP + DOWN).strip().lstrip("-").strip().lower()  # sort dec -worth now
    cols = spec["cols"]
    if not what:
        return None, f"Which column? {SORT_HELP}. The columns: " + ", ".join(f"{i} {c}" for i, c in enumerate(cols, 1))
    if what.isdigit() and 1 <= int(what) <= len(cols):
        i = int(what) - 1
    else:
        names = [re.sub(r"\s+", " ", c).strip().lower() for c in cols]
        i = next((k for k, c in enumerate(names) if c == what), None)
        i = i if i is not None else next((k for k, c in enumerate(names) if c.startswith(what)), None)
        i = i if i is not None else next((k for k, c in enumerate(names) if what in c), None)
        if i is None:
            return None, f"No column called '{what}'. The columns: " + ", ".join(f"{k} {c}" for k, c in enumerate(cols, 1))
    keys = [_key(r[i]) for r in spec["rows"]]
    numeric = sum(k[0] == 0 for k in keys) >= sum(k[0] == 1 for k in keys)
    desc = order in DOWN or (not order and numeric)  # numbers: biggest first; words: A to Z
    filled = [r for r, k in zip(spec["rows"], keys) if k[0] != 2]
    empty = [r for r, k in zip(spec["rows"], keys) if k[0] == 2]
    filled.sort(key=lambda r: _key(r[i]), reverse=desc)
    header, parts = grid(spec["cols"], filled + empty, spec["title"], spec["narrow"], spec["paint"])
    dates = sum(k[2] == "d" for k in keys) > len(keys) / 2
    how = ("newest first" if desc else "oldest first") if dates else ("high to low" if desc else "low to high") if numeric else ("Z to A" if desc else "A to Z")
    return parts, f"Sorted by {cols[i].strip()}, {how}. Type sort and another column to sort again."


def show(cols: list[str], rows: list[tuple], title: str | None = None, end: str | None = None) -> None:
    header, parts = grid(cols, rows, title)
    emit(_then(parts, end), header)


def _then(parts, end):
    from rich.padding import Padding

    yield from parts
    for line in (end or "").splitlines():
        yield Padding(Text(line, "dim"), 0)


def target(path: str, force: bool) -> Path:
    return files.target(path, force)


def save(con, sql: str, params: list, p: Path) -> None:
    files.save(con, sql, params, p)


MOST = 100_000  # rows kept in memory for the screen


def run_query(sql: str, csv: str | None, limit: int | None, force: bool = False) -> None:
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        return
    most = limit or MOST
    p = target(csv, force) if csv else None
    with connect() as con:
        with_extras(con, sql)
        if re.search(r"\bcommands\b", sql, re.I):
            from . import commands

            commands.register(con)
        if re.search(r"\b(fii_dii|mf_holdings|mf_changes|chokepoints|road_blockages|border_crossings)\b", sql, re.I):
            from . import institutions

            institutions.register(con)

            from . import blockages

            blockages.register(con)
        tiers.lock_down(con, sql, *files.parts(p))
        if p:
            save(con, sql, [], p)
            return
        cur = con.execute(sql)
        if not cur.description:
            return
        cols = [d[0] for d in cur.description]
        rows = cur.fetchmany(most + 1)
        empty = [t for t in TABLES if not rows and re.search(rf"\b{t}\b", sql, re.I) and not con.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchall()]
    end = f"{num(len(rows))} row{'' if len(rows) == 1 else 's'}"
    if len(rows) > most:
        end = f"First {num(most)} rows; there are more. " + ("" if limit else "Add a WHERE or save them all with --csv FILE.")
    if rows:
        show(cols, rows[:most], end=end)
        return
    out.print("No rows.")
    if re.search(r"\b(ticks|bars_1s)\b", sql, re.I):
        note("ticks and bars_1s are filled while Live market (22) is open and the market trades.")
    for t in empty:
        step = STEP_OF.get(t, "financials")
        log = parse_log(read_log())
        if not log["finished"] and log["steps"][step] != "done":
            note(f"The table {t} is still empty: it comes with step {STEPS.index(step) + 1} of {len(STEPS)} of the full download"
                 + (f". `delta {LIVE_CMD[t]}` fetches one company live." if t in LIVE_CMD else "."))


STEP_OF = {"companies": "universe", "company_ids": "universe", "daily_prices": "prices", "daily_prices_adjusted": "prices", "corporate_actions": "actions",
           "price_adjustments": "actions", "deals": "deals", "short_selling": "deals", "announcements": "filings", "board_meetings": "filings",
           "annual_reports": "filings"}
LIVE_CMD = {"deals": "deals TCS", "announcements": "filings TCS", "results_summary": "company TCS", "financial_statements": "company TCS",
            "shareholding": "company TCS"}


def cmd_sql(a) -> None:
    need_db()
    partial_note()
    run_query(a.query if a.query != "-" else sys.stdin.read(), a.csv, a.limit, a.force)


def cmd_db(a) -> None:
    if a.check:
        if auth.role != "root":
            raise Stop(auth.DENIED)  # it loads files into the database first
        check_db()
        return
    need_db()
    partial_note()
    if sys.stdin.isatty():
        import readline

        system.rest_at_prompt(readline)

        hist = data() / "_cache" / ("sql_history" + ("" if auth.user == "root" else f"_{auth.user}"))
        try:
            readline.read_history_file(hist)
        except OSError:
            pass
        out.print("Type a query and end it with ;   (.tables  .schema deals  .help  .quit)\n"
                  "You can only read here, so nothing can be damaged, and updates carry on while this is open.")
    buf = ""
    while True:
        try:
            line = input("sql>> " if not buf else "  ... ") if sys.stdin.isatty() else input()
        except EOFError:
            break
        except KeyboardInterrupt:
            print()
            buf = ""
            continue
        s = line.strip()
        try:
            if not buf and s.startswith("."):
                word, _, arg = s.partition(" ")
                if word in (".quit", ".exit", ".q"):
                    break
                if word == ".tables":
                    print("\n".join([*TABLES, *EXTRAS]))
                elif word == ".schema" and arg.strip() in (*TABLES, *EXTRAS):
                    run_query(f"SELECT column_name, column_type FROM (DESCRIBE {arg.strip()})", None, 500)
                elif word == ".schema":
                    print("Name a table, for example: .schema deals")
                else:
                    print(".tables         list the tables\n.schema TABLE   columns of a table\n.quit           leave (or b, q, Ctrl+D)")
                continue
            if s.lower().rstrip(";") in ("q", "quit", "exit", "b", "back", ".."):
                break
            buf += line + "\n"
            if s.endswith(";"):
                q, buf = buf, ""
                run_query(q, None, None)
        except KeyboardInterrupt:
            print("Cancelled.")
            buf = ""
        except (Stop, duckdb.Error) as e:
            err.print(Text(str(e), "red"))
    if buf.strip():
        run_query(buf, None, None)
    if sys.stdin.isatty():
        readline.set_history_length(1000)
        readline.write_history_file(hist)


def cmd_tables(a) -> None:
    from . import tables

    need_db()
    partial_note()
    emit([*tables.listing(), Text("Show one: export 3   Save it: export 3 prices.csv", "dim")])


def cmd_export(a) -> None:
    from . import tables

    try:
        a.table = tables.pick(a.table)
    except ValueError as e:
        raise Stop(f"There is no table '{a.table}'. {e} `delta tables` shows the list.") from None
    if a.table == tables.USERS:
        if auth.role != "root":
            raise Stop(auth.DENIED)
        if a.file:
            raise Stop("The list of accounts cannot be saved to a file.")
        auth.show_users()
        return
    p = target(a.file, a.force) if a.file else None
    need_db()
    partial_note()
    t = None
    if a.ticker:
        with connect() as con:
            t = resolve(con, a.ticker)[0]
    if a.where and not auth.full():
        raise Stop("Only root and tier 599 can use --where. You can choose a company, dates and columns.")
    if not t and lists.mine() == []:
        raise Stop("Your list is empty. Add a company first, for example: add TCS")
    sql = tables.select(a.table, t, a.start, a.end, a.columns, a.where, a.limit)
    if not p:
        run_query(sql, None, None)
        return
    with connect() as con:
        with_extras(con, sql)
        if re.search(r"\bcommands\b", sql, re.I):
            from . import commands

            commands.register(con)
        if re.search(r"\b(fii_dii|mf_holdings|mf_changes|chokepoints|road_blockages|border_crossings)\b", sql, re.I):
            from . import institutions

            institutions.register(con)

            from . import blockages

            blockages.register(con)
        tiers.lock_down(con, sql, *files.parts(p))
        save(con, sql, [], p)


# --------------------------------------------------------------------------- shortcuts
def plain(text: str) -> str:
    """Lower case, punctuation as spaces, without Limited / Ltd: how names are compared."""
    return re.sub(r" (limited|ltd)$", "", re.sub(r"[^a-z0-9]+", " ", text.lower()).strip())


EXCHANGE_MARK = re.compile(r"^\s*(?:NSE|BSE)\s*:\s*|\.(?:NS|NSE|BO|BSE)\s*$", re.I)  # SILLVERTON.NS, TCS.BO, NSE:TCS: as other sites write them


def bare(text: str) -> str:
    return EXCHANGE_MARK.sub("", text or "").strip()


def by_id(con, text: str) -> tuple | None:
    """(ticker, name) for a ticker, NSE symbol, BSE code or ISIN, current or old."""
    q = bare(text).upper()
    for x in dict.fromkeys((q, q if " " in q else re.sub(r"[^A-Z0-9]", "", q))):  # L&T is listed as LT, but M&M as M&M
        for sql in ("SELECT ticker, company_name FROM companies WHERE ticker = ?",
                    "SELECT ticker, company_name FROM companies JOIN company_ids USING (ticker) WHERE id = ? ORDER BY currently_listed DESC"):
            r = con.execute(sql + " LIMIT 1", [x]).fetchall()
            if r:
                return r[0]
    return None


def resolve(con, text: str, free: bool = False) -> tuple:
    """(ticker, name) for an id, or for a name that can only mean one company.

    Everything that shows a company comes through here, so here a user is kept to the companies on their list."""
    text = bare(text)
    hits = [] if (r := by_id(con, text)) else find(con, text, 6)
    if r or (r := the_one(hits, text)):
        if not free:
            lists.guard(*r[:2])
        return r[:2]
    if hits:
        raise Stop(f"Several companies match '{text}': " + ", ".join(f"{h[0]} ({h[1]})" for h in hits[:5]) + ". Use the ticker.")
    if new := listed_since(text):
        raise Stop(new)
    near = similar(con, text, 3)
    raise Stop(f"There is no company '{text}'." + (" Suggestions: " + ", ".join(f"{h[0]} ({h[1]})" for h in near) + "." if near else ""))


def load_new_companies() -> bool:
    """A company list downloaded after the database was loaded: put it into the database now, only that (a few seconds), so new
    companies open at once. For those who may refresh; True when it was loaded."""
    got = data() / "universe" / "companies.parquet"
    if not auth.allowed("refresh") or not got.exists() or not db_path().exists() or got.stat().st_mtime <= db_path().stat().st_mtime:
        return False
    from . import db
    from .storage import Store

    try:
        with loading():
            return db._sync_part(Store(data()), "companies", lambda d: d.load_companies()) is not None
    except Exception:  # noqa: BLE001 - then refresh does it
        return False


def listed_since(text: str) -> str:
    """For a company not in the database: is it on NSE's lists of today (main board and SME)? Then it listed after the database was
    loaded, and the answer says so, with what NSE says of it. The lists are kept for 6 hours. "" when it is not there either."""
    import csv
    import io
    import time as _time

    q = bare(text).upper()
    if len(q) < 3:
        return ""
    since = stamp(db_path().stat().st_mtime) if db_path().exists() else "never"
    got = data() / "universe" / "companies.parquet"
    if got.exists() and (not db_path().exists() or got.stat().st_mtime > db_path().stat().st_mtime):
        try:  # downloaded already, only not loaded
            import pandas as _pd

            d = _pd.read_parquet(got)
            hit = _pd.Series(False, index=d.index)
            for c in ("nse_symbol", "bse_symbol", "isin", "bse_code"):
                if c in d:
                    hit |= d[c].fillna("").astype(str).str.upper().str.strip() == q
            for c in ("name", "bse_name"):
                if c in d and len(q) >= 5:
                    hit |= d[c].fillna("").astype(str).map(plain).str.upper().str.contains(plain(q).upper(), regex=False)
            if hit.any():
                r = d[hit].iloc[0]
                name = next((str(r[c]) for c in ("name", "bse_name") if c in d and isinstance(r[c], str) and r[c]), q)
                return (f"{name} is in the company list downloaded {stamp(got.stat().st_mtime)}, but the database was loaded {since}, before it. "
                        + ("Type refresh to load it, then open it again." if auth.allowed("refresh") else "It opens once the database is loaded again."))
        except Exception:  # noqa: BLE001 - then NSE's lists
            pass
    folder = data() / "_cache"
    folder.mkdir(parents=True, exist_ok=True)
    found = []
    for name, url in (("nse_equity_list.csv", "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"),
                      ("nse_sme_list.csv", "https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv")):
        f = folder / name
        if not f.exists() or _time.time() - f.stat().st_mtime > 6 * 3600:
            try:
                import requests

                r = requests.get(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.nseindia.com/"}, timeout=20)
                r.raise_for_status()
                if b"SYMBOL" in r.content[:200]:
                    f.write_bytes(r.content)
            except Exception:  # noqa: BLE001 - without the list, the plain answer
                pass
        if not f.exists():
            continue
        rows = list(csv.reader(io.StringIO(f.read_text(encoding="utf-8-sig", errors="replace"))))
        if not rows:
            continue
        head = [h.strip().upper() for h in rows[0]]
        at = lambda word: next((i for i, h in enumerate(head) if word in h), None)  # noqa: E731
        sym, nm, when, isin = at("SYMBOL"), at("NAME"), at("LISTING"), at("ISIN")
        for r in rows[1:]:
            if len(r) > max(x for x in (sym, nm) if x is not None) and (r[sym].strip().upper() == q or (len(q) >= 5 and q in plain(r[nm]).upper())):
                found.append((r[sym].strip(), r[nm].strip(), r[when].strip() if when is not None else "", r[isin].strip() if isin is not None else "",
                              "SME" if "sme" in name else "main board"))
    if not found:
        return ""
    s, n, when, isin, board = found[0]
    for f in ("%d-%b-%Y", "%d-%b-%y"):
        try:
            when = datetime.strptime(when, f).strftime("%d %b %Y")
            break
        except ValueError:
            continue
    return (f"{s} ({n}) is on the NSE {board}" + (f", listed {when}" if when else "") + (f", ISIN {isin}" if isin else "")
            + f". delta's database was loaded {since}, before it came on NSE's list, so it is not there yet. "
            + ("Type refresh to load what was downloaded since; the daily update brings its prices." if auth.allowed("refresh") else "It comes with the next update."))


def the_one(hits: list[tuple], text: str) -> tuple | None:
    """The only match, or the only one with exactly this name."""
    exact = [h for h in hits if plain(h[1]) == plain(text) and h[4]]
    if len(hits) > 1 and all(h[6] == hits[0][0] for h in hits[1:]):  # a company and only its own bonds, rights ...
        return hits[0]
    return hits[0] if len(hits) == 1 else exact[0] if len(exact) == 1 else None


HIT = "ticker, company_name, exchange_name, coalesce(sector, industry) AS sector, currently_listed, instrument_type, issuer_ticker, maturity"


def find(con, text: str, limit: int, kind: str | None = None) -> list[tuple]:
    """Companies, bonds, funds ... whose name, ticker or type has every word of the text; the best matches first."""
    if kind and not text.strip():
        return con.execute(f"SELECT {HIT} FROM companies WHERE instrument_type = ? ORDER BY currently_listed DESC, maturity, company_name LIMIT ?", [kind, limit]).fetchall()
    if r := by_id(con, text):
        first = con.execute("SELECT ticker FROM companies WHERE ticker = ?", [r[0]]).fetchall()[0][0]
    else:
        first = ""
    words_ = plain(text).split()
    if not words_:
        return []
    # A single letter (the L of L&T) must be a word of its own.
    has = " AND ".join("(contains(' ' || nt || ' ', ?) OR contains(lower(ticker), ?))" for _ in words_)
    params = [x for w in words_ for x in ((f" {w} " if len(w) == 1 else w), (w if len(w) > 1 else text.strip().lower()))]
    return con.execute(f"""WITH c AS (SELECT *, trim(regexp_replace(lower(company_name), '[^a-z0-9]+', ' ', 'g')) AS n,
            n || if(coalesce(instrument_type, 'Equity') = 'Equity', '', ' ' || lower(instrument_type)) AS nt FROM companies)
        SELECT {HIT} FROM c
        WHERE (ticker = ? OR ({has})) AND (? IS NULL OR instrument_type = ?)
        ORDER BY ticker = ? DESC, regexp_replace(n, ' (limited|ltd)$', '') = ? DESC, issuer_ticker IS NULL DESC, currently_listed DESC, security_type = 'Equity' DESC,
          starts_with(n, ?) DESC, contains(' ' || n, ' ' || ?) DESC, maturity, company_name LIMIT ?""",
                       [first, *params, kind, kind, first, plain(text), plain(text), plain(text), limit]).fetchall()


def similar(con, text: str, limit: int) -> list[tuple]:
    """Companies spelt almost like this, for typing mistakes."""
    from difflib import SequenceMatcher

    q = plain(text)
    if len(q) < 3:
        return []
    m, scored = SequenceMatcher(b=q), []
    for r in con.execute(f"SELECT {HIT} FROM companies WHERE issuer_ticker IS NULL").fetchall():
        name = " ".join(plain(r[1]).split()[:len(q.split())])  # compare as many words as were typed
        best = 0
        for x in {name, r[0].lower()}:
            m.set_seq1(x)
            if m.real_quick_ratio() > 0.7 and m.quick_ratio() > 0.7:
                best = max(best, m.ratio())
        if best > 0.7:
            scored.append((-best, not r[4], r[1], r))
    return [x[-1] for x in sorted(scored, key=lambda x: x[:3])[:limit]]


def cmd_search(a) -> None:
    from .instruments import CLASSES, TYPES

    text, kind = " ".join(a.text), TYPES[a.type] if a.type else None
    if not text and not kind:
        raise Stop("Search for what? For example: delta search tata, or: delta search --type sgb")
    need_db()
    with connect() as con:
        rows = find(con, text, a.limit, kind)
        near = [] if rows or kind else similar(con, text, 5)
    if not rows:
        if not near:
            raise Stop(f"No {kind} matches '{text}'." if kind else "No company matches.")
        note("There is no such company. Suggestions:")
        rows = near
    if (mine := lists.mine()) is not None:
        show(["Ticker", "Name", "Type", "On your list"], [(r[0], r[1], r[5], "yes" if r[0] in mine else "") for r in rows],
             end=f"{num(len(rows))} in total. To add one: add {rows[0][0]}")
    elif kind and CLASSES[kind] == "Debt":
        show(["Ticker", "Name", "Exchange", "Maturity", "Trading now"], [(r[0], r[1], r[2], r[7], r[4]) for r in rows], end=f"{num(len(rows))} in total")
    else:
        show(["Ticker", "Name", "Type", "Exchange", "Sector", "Trading now"], [(r[0], r[1], r[5], r[2], r[3], r[4]) for r in rows], end=f"{num(len(rows))} in total")


def not_for(con, t: str) -> str | None:
    """Why there are no results, shareholding and filings for this security; None for shares, REITs and InvITs."""
    from .instruments import REPORTS, SINGULAR

    kind, issuer = con.execute("SELECT instrument_type, issuer_ticker FROM companies WHERE ticker = ?", [t]).fetchall()[0]
    if kind in REPORTS or not kind:
        return None
    return f"Not applicable: {t} is {SINGULAR[kind]}." + (f" The company behind it is {issuer}." if issuer else "")


class Found:
    """Rows, a remark on where they come from, and the database they are in."""

    def __init__(self, cols, rows, why, path):
        from .db import TIME_NAMES

        self.why, self.path, self.times = why, path, []
        if tuple(cols[-2:]) == TIME_NAMES:  # shown below the list, not in it
            self.times = [r[-2:] for r in rows]
            cols, rows = cols[:-2], [r[:-2] for r in rows]
        self.cols, self.rows = cols, rows

    @property
    def fetched(self) -> str:
        """When the rows arrived, as one line."""
        known = [x for x in self.times if x[0]]
        if not known:
            return ""
        first, last = min(known)[0], max(known)[0]
        line = f"Fetched {first} IST." if first == last else f"Fetched between {first} and {last} IST."
        return line + (" Approximate for rows saved before delta noted the time: theirs is the time of the file." if any(x[1] for x in known) else "")


def query(path: Path, sql: str, params: list) -> tuple[list[str], list[tuple]]:
    with connect(path) as con:
        cur = con.execute(sql, params)
        return [d[0] for d in cur.description], cur.fetchall()


def live_data(kinds: list[str], ticker: str, start: date) -> dict[str, str]:
    """Until the updates run, get one company's latest directly. Empty if there is no need."""
    wanted = kinds
    if ready():  # the updates bring everything but news, and most filings since 2018
        kinds = [k for k in kinds if k in ("news", "statements") or k in ("filings", "meetings", "results", "holdings", "actions") and start.year < 2018]
    if "papers" in kinds and any(time.time() - f.stat().st_mtime < 86400 for f in (data() / "corporate" / "offer").glob("*")):
        kinds = [k for k in kinds if k != "papers"]  # the whole market's list is here, a day old at most

    if "filings" in wanted and "filings" not in kinds and not query(db_path(), "SELECT 1 FROM announcements WHERE ticker = ? LIMIT 1", [ticker])[1]:
        kinds = [*kinds, "filings"]  # the download of filings has not brought this company yet
    kinds = [k for k in wanted if k in more.KINDS and more.ask_live(data(), k, ticker)] + [k for k in kinds if k not in more.KINDS]
    if not kinds:
        return {}
    from . import live

    _, rows = query(db_path(), "SELECT company_name, nse_symbol, bse_code FROM companies WHERE ticker = ?", [ticker])
    co = dict(zip(("name", "nse", "bse"), rows[0] if rows else (None, None, None)))
    if (said := live.fresh(data(), kinds, ticker, start)) is not None:
        return said
    with loading():
        return live.get(data(), kinds, ticker, co, start)


def lookup(sql: str, params: list, said: str | None = None, live_params: list | None = None) -> Found:
    """Rows from the database, or from the live copy when that has at least as many."""
    cols, rows = query(db_path(), sql, params)
    live_db = data() / "live" / "market.duckdb"
    if said and live_db.exists():
        _, fresh = query(live_db, sql, live_params or params)
        if len(fresh) >= len(rows) and "Could not" not in said:
            return Found(cols, fresh, said, live_db)
        if len(fresh) > len(rows):
            return Found(cols, fresh, said + " This is the copy saved earlier.", live_db)
    return Found(cols, rows, said if said and "Could not" in said else None, db_path())


def section(title: str, res: Found, empty: str, parts=None):
    from rich.padding import Padding

    yield Text("")
    yield Padding(Text.assemble((title, "bold"), (f"   {res.why}" if res.why else "", "green" if res.why and "Could not" not in res.why else "#d8c39a")), 0)
    if res.rows:
        yield from (parts or grid(res.cols, res.rows)[1])
    elif not res.why and not ready() and (coming := still_coming()):
        yield Text(f"Not here yet. Still downloading: {coming}.", "#d8c39a")
    else:
        yield Text("Nothing is saved here yet, and the source did not answer just now. Please try again in a few minutes." if res.why and "Could not be fetched" in res.why else empty)


def unadjusted_note(con) -> None:
    if not con.execute("SELECT count(*) FROM corporate_actions").fetchall()[0][0]:
        note("Splits, bonuses and dividends are not loaded yet, so these prices are NOT adjusted for them.")


ANN = """SELECT announced_at AS "When", ticker AS "Ticker", exchange AS "Exchange", category AS "Category",
    CASE WHEN exchange = 'NSE' THEN coalesce(details, subject) WHEN length(details) >= 20 THEN details ELSE coalesce(subject, details) END
    || coalesce(chr(10) || 'AI summary by NSE: ' || (SELECT any_value(s.summary) FROM announcement_summaries s WHERE s.id = announcements.announcement_id AND announcements.exchange = 'NSE'), '') AS "What", attachment_url AS "Link", """ + TIMES + " FROM announcements"


def items(rows: list[tuple], links: bool = True):
    """Filings and news, one after another in full: when and where, the text, the link."""
    numbers = number_links([r[-1] for r in rows])
    ai = "AI summary by NSE: "  # on a line of its own
    said = lambda v: f"\n{ai}".join(cell(x) for x in str(v).split(f"\n{ai}")) if v else cell(v)  # noqa: E731
    return (item(n, [cell(v) for v in r[:-2]], said(r[-2]), r[-1] if links else None) for n, r in zip(numbers, rows))


def cmd_company(a) -> None:
    from . import feeds, headlines, press

    need_db()
    with connect() as con:
        t, name = resolve(con, a.ticker)
        why = not_for(con, t)
        r = con.execute("SELECT sector, coalesce(industry, basic_industry), exchange_name, isin, bse_code, listing_date, currently_listed, instrument_type, issued, maturity, coupon_pct, issuer_ticker, security_type, nse_symbol FROM companies WHERE ticker = ?", [t]).fetchall()[0]
        adjusted = con.execute("SELECT count(*) FROM corporate_actions").fetchall()[0][0]
    partial_note()
    said = live_data([] if why and r[12] != "Fund" else ["deals", "news"] if why else ["financials", "filings", "deals", "news"], t, since(30))
    sector = " / ".join(dict.fromkeys(x for x in r[:2] if x)) or "not loaded yet (added by the first update)"
    info = table("", "")
    about = [("Type", r[7])] + ([] if why else [("Sector", sector)])
    about += [(k, v) for k, v in (("Issued", r[8]), ("Matures", r[9]), ("Interest", f"{r[10]:g}% a year" if r[10] else "fixed by the RBI at issue, 2.5% a year for most; repaid at the gold price" if r[7] == "SGB" else None), ("Company", r[11])) if v]
    for k, v in (*about, ("Exchanges", (r[2] or "–").replace(",", ", ")), ("NSE symbol", r[13]), ("BSE code", r[4]), ("ISIN", r[3]), *([] if why else [("Listed since", r[5])]), ("Trading now", r[6])):
        info.add_row(k, Text(cell(v)))
    info.show_header = False

    def parts():
        yield Text(f"{name} ({t})", "bold")
        yield info
        yield from section("Price (₹)", lookup("""WITH p AS (SELECT *, max(date) OVER (PARTITION BY exchange) AS d FROM daily_prices_adjusted WHERE ticker = ?)
            SELECT exchange AS "Exchange", max(date) AS "Date", arg_max(close, date) AS "Close",
              arg_max(100 * (close / nullif(prev_close, 0) - 1), date) AS "Day %",
              max(high * adj_factor) FILTER (date > d - 365) AS "52-week high", min(low * adj_factor) FILTER (date > d - 365 AND low > 0) AS "52-week low",
              arg_max(volume, date) AS "Volume" FROM p GROUP BY exchange ORDER BY exchange DESC""", [t]), "No prices.")
        if not adjusted:
            yield Text("Splits and bonuses are not loaded yet, so the 52-week range is not adjusted for them.", "#d8c39a")
        if why:
            yield Text("")
            yield Text.assemble(("Results, shareholding, filings", "bold"))
            yield Text(why)
            if r[12] != "Fund":
                return
        fs = None if why else lookup("""WITH s AS (SELECT *, nature = 'Consolidated' AS con FROM financial_statements WHERE ticker = ? AND months IN (3, 12)),
            best AS (SELECT * FROM s WHERE con = (SELECT bool_or(con) FROM s))
            SELECT period_end AS "Period end", months AS "Months", nature AS "Accounts", coalesce(revenue, interest_earned, total_income) / 1e7 AS "Revenue",
              net_profit / 1e7 AS "Net profit", eps_basic AS "EPS (₹)" FROM best ORDER BY period_end DESC, months LIMIT 5""", [t])
        if fs and not fs.rows:
            fs = lookup("""SELECT period AS "Period", max(value) FILTER (metric = 'Revenue') AS "Revenue",
              max(value) FILTER (metric = 'Net Profit') AS "Net profit", max(value) FILTER (metric = 'EPS') AS "EPS (₹)" FROM results_summary
              WHERE ticker = ? AND unit = 'crores' GROUP BY period
              ORDER BY starts_with(period, 'FY'), try_strptime(period, '%b-%y') DESC""", [t], said.get("financials"))
        if not why:
            yield from reports(fs)
        res = lookup(feeds.DEALS.format(" AND ticker = ?") + " LIMIT 5", [since(ALL), t], said.get("deals"))
        if not res.rows and "deals" in said:  # none lately: look further back for this company alone
            said["deals"] = live_data(["company_deals"], t, since(3 * 365)).get("company_deals") or said["deals"]
            res = lookup(feeds.DEALS.format(" AND ticker = ?") + " LIMIT 5", [since(ALL), t], said["deals"])
        who, as_of = feeds.promoters(t) if res.rows else ([], "")
        yield from feeds.deal_parts("Latest 5 block and bulk deals", [(*r, "promoter group" if feeds.is_promoter(r[4], who) else None) for r in res.rows], t, said.get("deals"), as_of)
        res = feeds.read(t, since(ALL), said.get("news"))
        stories = headlines.join(headlines.tidy(res.rows, {t: name})[0], press.of_company(data(), t, datetime.combine(since(30), datetime.min.time())), {t: name})[:5]
        res.rows = res.rows or stories
        yield from section("Latest 5 headlines", res, "None in the last 30 days.", items([(s.at, s.source, s.title, s.link) for s in stories], links=False))
        yield from model_ranks(t)
        yield Text("\nAll of them: " + ", ".join(f"{x} {t}" for x in (("deals", "news") if why else ("filings", "deals", "news"))) + ". open 1 opens number 1 in your browser.", "dim")

    def reports(fs):
        yield from section("Latest results (₹ crore)", fs, "No results found.")
        yield from section("Shareholding (%)", lookup("""SELECT period_date AS "Date", promoter_pct AS "Promoters", public_pct AS "Public", employee_trust_pct AS "Employee trusts"
            FROM shareholding WHERE ticker = ? ORDER BY period_date DESC LIMIT 4""", [t], said.get("financials")), "Not available.")
        res = lookup(ANN + " WHERE ticker = ? ORDER BY announced_at DESC LIMIT 5", [t], said.get("filings"))
        yield from section("Latest 5 filings", res, "None in the last 30 days.", items([(r[0], *r[2:]) for r in res.rows]))

    emit(parts())


def model_ranks(t: str):
    """What each model deployed from the research notebook says of this share: its place out of 100 (Nik, 1 Jan 2027)."""
    try:
        from .research.lab import notebook

        ranks = notebook.ranks_of(data(), t)
    except Exception:  # noqa: BLE001  the notebook's libraries are not needed for the rest of delta
        return
    if ranks:
        yield Text("\nDeployed models", f"bold {LIME}")
        for r in ranks:
            yield Text.assemble(("  " + r["name"], CHALK), (f"   {r['place']} of 100", f"bold {LIME}"), (f"   month {r['month']}" + (f", tested rank correlation {r['ic']:.3f}" if r.get("ic") is not None else "") + ". A ranking, not advice.", QUIET))


def day(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{s}' is not a date; write it like 2024-01-31") from None


def cmd_price(a) -> None:
    p = target(a.csv, a.force) if a.csv else None
    need_db()
    with connect() as con:
        t, name = resolve(con, a.ticker)
        partial_note()
        have = [x for (x,) in con.execute("SELECT DISTINCT exchange FROM daily_prices WHERE ticker = ?", [t]).fetchall()]
        ex = a.exchange or ("NSE" if "NSE" in have or not have else have[0])
        if ex not in have:
            raise Stop(f"No {ex} prices for {t}" + (f"; try --exchange {have[0]}." if have else " yet."))
        price = "adj_close, total_return_close, close, adj_factor, adj_volume" if a.adjusted else "open, high, low, close, volume, deliv_pct"
        traded = ('' if a.adjusted else ', ROUND(turnover / 1e7, 2) AS "value ₹ cr", ROUND(turnover / NULLIF(volume, 0), 2) AS "avg price ₹", trades')  # what changed hands, and the average price paid per share
        where, params = "ticker = ? AND exchange = ?", [t, ex]
        for op, v in ((">=", a.start), ("<=", a.end)):
            if v:
                where += f" AND date {op} ?"
                params.append(v)
        if a.adjusted:
            unadjusted_note(con)
        if p:
            save(con, f"SELECT ticker, exchange, date, {price}, {TIMES} FROM {with_times('daily_prices_adjusted')} WHERE {where} ORDER BY date", params, p)
            return
        limit = f" LIMIT {int(a.rows)}" if a.rows else ""
        cur = con.execute(f"SELECT date, {price}{traded} FROM daily_prices_adjusted WHERE {where} ORDER BY date DESC{limit}", params)
        cols, rows = [d[0] for d in cur.description], cur.fetchall()
    if not rows:
        raise Stop("No prices in that period.")
    show(cols, rows, f"{name} ({t}), {ex}, newest first", f"{num(len(rows))} days")


ALL = 36500  # days: everything there is


def days(s: str) -> int:
    """A number of days, or `all`."""
    if s.lower() in ("all", "max"):
        return ALL
    if not s.isdigit() or int(s) < 1:
        raise argparse.ArgumentTypeError(f"'{s}' is not a number of days; write it like 30, or all")
    return min(int(s), ALL)


def period(n: int) -> str:
    return "all years" if n == ALL else "last day" if n == 1 else f"last {n // 365} years" if n > 365 and n % 365 == 0 else f"last {n} days"


def since(days: int) -> date:
    return date.today() - timedelta(days=days)


def feed(a, kind: str, sql: str, col: str, label: str, order: str = "", links: bool = True) -> None:
    """Filings: every row of the last N days, for one company or all."""
    p = target(a.csv, a.force) if a.csv else None
    need_db()
    t = None
    if a.ticker:
        with connect() as con:
            t = resolve(con, a.ticker)[0]
            why = not_for(con, t)
            fund = con.execute("SELECT security_type = 'Fund' FROM companies WHERE ticker = ?", [t]).fetchall()[0][0]
        if why and kind == "filings":
            if p:
                raise Stop(why)
            return emit([Text(why)])
    said = None if t and why and not fund else live_data([kind], t or "", since(a.days)).get(kind) if t or (kind == "deals" and not ready()) else None
    if not said:
        partial_note()
    own, have = ("", []) if t else lists.only()  # over all companies: a user gets those on their list
    sql += f" WHERE {col} >= ?{' AND ticker = ?' if t else own} ORDER BY {col} DESC{order}"
    params = [since(a.days), *([t] if t else have)]
    if have == [[]]:
        raise Stop("Your list is empty. Add a company first, for example: add TCS")
    if a.limit:
        sql += f" LIMIT {int(a.limit)}"
    res = lookup(sql, params, said)
    if p:
        if not res.rows:
            raise Stop("Nothing to save: there are no rows in this period.")
        if res.why:
            note(res.why)
        with connect(res.path) as con:
            save(con, sql, params, p)
        return
    empty = "None found." if a.days == ALL else f"None in the {period(a.days)}. Ask for more days, or all, to look further back."
    if not t and kind != "deals" and not ready():
        empty = f"Not downloaded for all companies yet. For one company I can fetch it live: delta {a.cmd} TCS"
    drop = 1 if t else None  # no need to repeat the ticker on every row
    rows = [tuple(v for i, v in enumerate(r) if i != drop) for r in res.rows]
    cols = [c for i, c in enumerate(res.cols) if i != drop]
    parts = items(rows, links)
    n = len(rows)
    emit(_then(section(f"{label}, {period(a.days)}" + (f": {t}" if t else ""), res, empty, parts), f"{num(n)} in total. Times are IST. open 1 opens a document in your browser.\n{res.fetched}" if n else None))


def cmd_summary(a) -> None:
    from . import digest

    digest.show(a)


def cmd_financials(a) -> None:
    from . import statements

    statements.show(a)


def cmd_investor(a) -> None:
    from . import investor

    investor.show(a)


def cmd_deals(a) -> None:
    from . import feeds

    feeds.deals(a)


def company_list(a, title: str, sqls: list[str], kinds: list[str], empty: str) -> None:
    """One company's whole history in one table: the first query that finds rows."""
    p = target(a.csv, a.force) if a.csv else None
    need_db()
    with connect() as con:
        t = resolve(con, a.ticker)[0]
        why = not_for(con, t) if kinds else None
    if why:
        if p:
            raise Stop(why)
        return emit([Text(why)])
    said = live_data(kinds, t, since(30)).get(kinds[0]) if kinds else None
    if not said:
        partial_note()
    for sql in sqls:
        res = lookup(sql, [t], said)
        if res.rows:
            break
    if p:
        if not res.rows:
            raise Stop("Nothing to save: there are no rows.")
        with connect(res.path) as con:
            save(con, sql, [t], p)
        return
    emit(_then(section(f"{title}: {t}", res, empty), f"{num(len(res.rows))} in total\n{res.fetched}" if res.rows else None))
    if kinds and not ready() and res.path != db_path():
        note("The full history comes with step 5 of the full download.")


def cmd_results(a) -> None:
    company_list(a, "Results (₹ crore)", ["""SELECT period_end AS "Period end", months AS "Months", nature AS "Accounts",
          coalesce(revenue, interest_earned, total_income) / 1e7 AS "Revenue", expenses / 1e7 AS "Expenses", profit_before_tax / 1e7 AS "Before tax",
          net_profit / 1e7 AS "Net profit", eps_basic AS "EPS (₹)", total_assets / 1e7 AS "Assets", operating_cash_flow / 1e7 AS "Operating cash", """ + TIMES + """
          FROM financial_statements WHERE ticker = ? ORDER BY nature, period_end DESC, months""",
        """SELECT period AS "Period", max(value) FILTER (metric = 'Revenue') AS "Revenue", max(value) FILTER (metric = 'Net Profit') AS "Net profit",
          max(value) FILTER (metric = 'EPS') AS "EPS (₹)", max(value) FILTER (metric = 'OPM %') AS "Operating margin %",
          max(value) FILTER (metric = 'NPM %') AS "Net margin %", """ + TIMES.replace("fetched_at", "max(fetched_at)").replace("fetched_approx", "bool_or(fetched_approx)") + """ FROM results_summary WHERE ticker = ? AND unit = 'crores' GROUP BY period
          ORDER BY starts_with(period, 'FY'), try_strptime(period, '%b-%y') DESC"""], ["financials"], "No results found.")


def cmd_shareholding(a) -> None:
    company_list(a, "Shareholding (%)", ["""SELECT period_date AS "Date", promoter_pct AS "Promoters", public_pct AS "Public", employee_trust_pct AS "Employee trusts",
        submitted_on AS "Filed on", """ + TIMES + """ FROM shareholding WHERE ticker = ? ORDER BY period_date DESC"""], ["financials"], "None found.")


def cmd_actions(a) -> None:
    company_list(a, "Dividends, splits and bonuses", ["""SELECT ex_date AS "Ex-date", exchange AS "Exchange", subject AS "What", dividend AS "Dividend (₹)",
        record_date AS "Record date", """ + TIMES + """ FROM corporate_actions WHERE ticker = ? ORDER BY ex_date DESC, exchange"""], [], "None found.")


def cmd_filings(a) -> None:
    from . import sections

    if a.type != "announcements":
        a.days = a.days or ALL
        if a.type == "offer" and (a.read or a.find) and a.ticker:
            from . import offers

            need_db()
            with connect() as con:
                t = resolve(con, a.ticker)[0]
            live_data(["papers"], t, since(ALL))
            if a.find:
                return offers.search(t, a.find)
            if not LINKS:  # `--read 1` without the list: number 1 is the newest
                number_links([r[1] for r in offers.listed(t)])
            return offers.read(t, a.read, a.page)
        return sections.show(a)
    a.days = a.days or 30
    feed(a, "filings", ANN, "announced_at", "Filings")


def cmd_bse(a) -> None:
    from . import sections

    a.days = a.days or ALL
    sections.show(a)


def cmd_news(a) -> None:
    from . import feeds

    feeds.news(a)


# --------------------------------------------------------------------------- status and dashboard
def battery() -> tuple[str, bool]:
    percent, on_battery = system.power() or (None, False)
    text = ("On battery" if on_battery else "Plugged in") + (f", {percent}%" if percent is not None else "")
    return text + (". Plug the computer in so the download is not cut off" if on_battery else ""), on_battery


def download_view(now: datetime) -> Group:
    text = read_log()
    if not text:
        return Group(Text("Full download", "bold"), Text("Not started. Run `delta download start`."))
    s, running = parse_log(text), bool(download_pids())
    if s["finished"] and not running:
        bad = [STEP_NAMES[k] for k, v in s["steps"].items() if v == "failed"]
        return Group(Text("Full download", "bold"), Text("Finished" + (f", but these steps ended with an error: {', '.join(bad)}" if bad else ""), "red" if bad else "green"))
    parts = [Text("Full download", "bold"), Text("Running" if running else "Stopped before the end. Continue with `delta download resume`.", "green" if running else "red"), Text(saved_so_far() + (". You can use delta while it runs." if running else "."), "dim")]
    marks = {"done": ("✓", "green"), "running": ("▶", LIME) if running else ("■", "red"), "failed": ("✗", "red"), "waiting": ("·", "dim")}
    for i, k in enumerate(STEPS, 1):
        state, detail = s["steps"][k], ""
        if k == s["current"] and s["bar"]:
            b = s["bar"]
            unit = "companies" if k in ("financials", "filings", "news") else ("days" if k == "prices" else "periods")
            label = b["name"].replace("bhavcopy", "prices")
            detail = f"{label}: {100 * b['done'] // max(b['total'], 1)}% ({num(b['done'])} of {num(b['total'])} {unit})"
            if running and b["left"] is not None:
                detail += f"\n{'':7}at the present speed done in {duration(b['left'])} (about {now + timedelta(seconds=b['left']):%a %H:%M})"
        mark, style = marks[state]
        parts.append(Text.assemble((f"{mark}  ", style), (f"{i}. {STEP_NAMES[k]}", style if state != "done" else ""), "\n" + " " * 7 + detail if detail else ""))
    if running and s["steps"]["financials"] == "waiting":
        parts.append(Text("Statements and filings take longest: rough total 2 to 2.5 days from the start.", "dim"))
    errors, warnings = recent_problems(text, now)
    parts.append(Text(f"Last hour: {len(errors)} errors, {len(warnings)} warnings" + (". Failed items are tried again after the download." if errors else ""), "#d8c39a" if errors else ""))
    parts += [Text("  " + e[:150], "dim") for e in errors[-3:]]
    return Group(*parts)


def download_line() -> Text | None:
    """The full download in one line, for everyone."""
    text = read_log()
    if not text or (s := parse_log(text))["finished"]:
        return None
    if not download_pids():
        return Text("Full download: stopped before the end." + (" Type download start to continue it." if auth.allowed("download") else " Root can continue it."), "red")
    step = s["current"]
    line = "Full download: running" + (f", step {STEPS.index(step) + 1} of {len(STEPS)}, {STEP_NAMES[step].lower()}" if step else "")
    if b := s["bar"]:
        line += f", {100 * b['done'] // max(b['total'], 1)}% ({num(b['done'])} of {num(b['total'])})" + (f", about {duration(b['left'])} left for this step at the present speed" if b["left"] is not None else "")
    return Text(line + ". You can use delta meanwhile.", LIME)


_saved: tuple = (0.0, None, "")


def saved_so_far() -> str:
    global _saved
    if _saved[1] != data() or time.monotonic() - _saved[0] > 60:
        _saved = time.monotonic(), data(), _add_up()
    return _saved[2]


def _add_up() -> str:
    total, todo = 0, [str(data())]
    while todo:
        with os.scandir(todo.pop()) as d:
            for f in d:
                if f.is_dir(follow_symlinks=False):
                    todo.append(f.path)
                elif f.is_file(follow_symlinks=False):
                    total += f.stat(follow_symlinks=False).st_size
    return f"{total / 1e9:.1f} GB saved so far, with the database"


def packs_view(now: datetime) -> Group | None:
    """The extra packs: where they are, when they should be done, why they wait."""
    from . import extra
    from .storage import Store

    p = data() / "_cache" / "extra_state.json"
    if not p.exists():
        return None
    s, store = json.loads(p.read_text()), Store(data())
    head = Text("Extra packs: older history, futures and options", "bold")
    if s.get("finished"):
        return Group(head, Text(f"Finished {s['finished'][:16].replace('T', ' ')}", "green"))
    on = extra.busy(store)
    parts = [head, Text((f"Paused: {s['paused']}" if s.get("paused") else s.get("now") or "Starting") if on else "Not running; it starts again with the next scheduled update.", "#d8c39a" if s.get("paused") or not on else LIME)]
    t = table("", "", "")
    t.show_header = False
    names = {"A": "older prices, deals, indices, bonds", "B": "futures and options since 2000", "E": "BSE as a whole: delivery to derivatives", "C": "filings before 2018", "D": "BSE pages and investor complaints"}
    for pack, what in names.items():
        ts = [(label, s["tasks"].get(n)) for k, n, label, *_ in extra.TASKS if k == pack]
        done = pack in s.get("packs_done", [])
        cur = next((f"{label}: {num(x['done'])} of {num(x['total'])}" for label, x in ts if x and label == s.get("now")), "")
        mark, style = ("✓", "green") if done else ("▶", LIME) if cur else ("·", "dim")
        t.add_row(Text(mark, style), Text(f"{pack}. {what}", "" if done else style), Text(cur or ("done" if done else "waiting")))
    secs = extra.left(s, store)
    when = f"About {duration(secs)} of work left"
    if s.get("tasks") and on and not s.get("paused"):
        when += f", done around {now + timedelta(seconds=secs):%a %d %b %H:%M}"
    return Group(*parts, t, Text(when + ("." if s.get("tasks") else " once the full download has finished."), "dim"))


def gnn_view() -> Group | None:
    from . import gnn

    s = gnn.state(data())
    if not s:
        return None
    head = Text("News GNN: do links between companies help to guess the next day?", "bold")
    if s.get("finished"):
        return Group(head, Text(f"Finished {s['finished'][:16].replace('T', ' ')}. Results: delta export gnn_results", "green"))
    if not gnn.busy(data()):
        return Group(head, Text((s.get("now") or "Not running") + ("" if s.get("tries", 0) >= 3 else ". It starts again with the next scheduled update."), "#d8c39a"))
    return Group(head, Text((s.get("now") or "Starting") + (f"; {s['done']} of {s['total']} years done" if s.get("total") else ""), LIME))


def counts(con) -> tuple[list, str | None, str | None]:
    """The rows of each table and the first and last day of prices; counted once for each state of the database."""
    p, now = data() / "_cache" / "status_counts.json", [db_path().stat().st_mtime_ns, db_path().stat().st_size]
    try:
        had = json.loads(p.read_text())
        if had["of"] == now and [t for t, _ in had["rows"]] == [t for t in TABLES if t not in ("daily_prices_adjusted", "options")]:
            return had["rows"], had["lo"], had["hi"]
    except (OSError, ValueError, KeyError):
        pass
    rows = [(t, con.execute(f"SELECT count(*) FROM {t}").fetchall()[0][0]) for t in TABLES if t not in ("daily_prices_adjusted", "options")]
    lo, hi = (d and str(d) for d in con.execute("SELECT min(date), max(date) FROM daily_prices").fetchall()[0])
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"of": now, "rows": rows, "lo": lo, "hi": hi}))
    except OSError:
        pass
    return rows, lo, hi


def db_view() -> Group:
    head = Text("Database", "bold")
    if not db_path().exists():
        return Group(head, Text("Not built yet. `delta refresh` builds it from what has been downloaded so far."))
    size = db_path().stat()
    try:
        with connect(wait=2) as con:
            rows, lo, hi = counts(con)
    except Stop:
        return Group(head, Text("Being updated right now.", "#d8c39a"))
    t = table("Table", "Rows", "   Table", "Rows", right=(1, 3))
    half = (len(rows) + 1) // 2
    for i in range(half):
        b = rows[i + half] if i + half < len(rows) else ("", None)
        t.add_row(rows[i][0], f"{num(rows[i][1])}", "   " + b[0], "" if b[1] is None else f"{num(b[1])}")
    info = f"{size.st_size / 1e6:,.0f} MB, loaded {stamp(size.st_mtime)}" + (f", prices {lo} to {hi}" if lo else "")
    return Group(head, Text(info), t)


def updates_view() -> Group:
    p = data() / "_cache" / "last_update.json"
    head = Text("Last update of each dataset", "bold")
    if not p.exists():
        return Group(head, Text("None yet." + ("" if ready() else " Updates begin when the full download has finished.")))
    t = table("Dataset", "Last success", "New rows", right=(2,))
    for k, v in json.loads(p.read_text()).items():
        t.add_row(k, v["last_success"].replace("T", " ")[:16], f"{num(v.get('added', 0))}")
    return Group(head, t)


def status_view() -> Group:
    now = datetime.now()
    power, bad = battery()
    free = shutil.disk_usage(PROJECT).free / 1e9
    mac = Text.assemble((power, "bold red" if bad else ""), f".  Free disk space: {free:.0f} GB", ("  (running low)" if free < 5 else "", "bold red"))
    busy = [Text("An update is running now.", LIME)] if update_running() else []
    gap = Text("")
    packs, net = packs_view(now), gnn_view()
    return Group(download_view(now), gap, *([packs, gap] if packs else []), *([net, gap] if net else []), schedule_table(now), *busy, gap, updates_view(), gap, db_view(), gap, *_services(), Text("This computer", "bold"), mac)


def _services() -> list:
    """The optional services (PostgreSQL, Qdrant, Neo4j, Kafka), each up or down; never an error."""
    try:
        from . import services
        return [*services.lines(), Text("")]
    except Exception:
        return []


def cmd_info(a) -> None:
    from . import shell

    shell.State.ticker = None
    shell.show_info(a.about)


def sites() -> list[str]:
    """Every website named in delta's own code, read from the code itself so that the list is always complete."""
    found = set()
    for f in system.HERE.joinpath("imc").rglob("*.py"):
        try:
            found |= set(re.findall(r"https?://([a-zA-Z0-9.-]+\.[a-z]{2,})", f.read_text(encoding="utf-8", errors="ignore")))
        except OSError:
            pass
    skip = {"www.w3.org", "schemas.microsoft.com", "purl.org", "example.com"}
    return sorted(h for h in found if h not in skip and not h.endswith((".example", "example.com")))


def cmd_paths(a) -> None:
    """Every folder delta uses and every website it reads: nothing is hidden."""
    from . import files

    t = Table(box=None, show_header=False, padding=(0, 2))
    t.add_column(style="bold")
    t.add_column()
    rows = [("delta's folder", PROJECT, "set HEDGEDELTA_HOME to move it"), ("The program", system.HERE / "imc", ""), ("Downloads", data(), "raw files from the exchanges"),
            ("The database", db_path(), "DuckDB, open it with any DuckDB tool"), ("Accounts", data() / "users.duckdb", "IDs and password hashes, never the passwords"),
            ("Research", data() / "research", "papers, predictor, page"), ("Saved files", files.folder(), "what you save with s or > file.csv"),
            ("Logs", PROJECT / "logs", "every download and error"), ("Python", Path(sys.executable), "")]
    for name, where, note in rows:
        t.add_row(name, str(where), Text(note, "dim"))
    out.print(t)
    hosts = sites()
    out.print(Text(f"\nWebsites delta reads from ({len(hosts)}), besides the NSE and BSE clients and the live price feed:", "bold"))
    out.print(", ".join(hosts))


def cmd_status(a) -> None:
    out.print(status_view())
    if out.is_terminal and "hedgedelta.shell" not in sys.modules:
        out.print(Text("\nType delta on its own to open the menu and the prompt, or delta info for all commands.", "dim"))


def dashboard_view() -> Group:
    now, gap = datetime.now(), Text("")
    parts = [Text(f"{now:%a %d %b %H:%M:%S}   Ctrl+C to leave", "dim"), gap, download_view(now), gap, schedule_table(now), gap]
    if db_path().exists():
        try:
            with connect(wait=1) as con:
                rows = con.execute("SELECT announced_at, ticker, left(coalesce(nullif(details, ''), subject), 160) FROM announcements ORDER BY announced_at DESC NULLS LAST LIMIT 10").fetchall()
        except Stop:
            rows = []
        t = table("When", "Ticker", "Filing")
        for r in rows:
            t.add_row(*(Text(cell(v)) for v in r))
        parts += [Text("Latest filings", "bold"), t if rows else Text("None loaded yet.")]
    return Group(*parts)


def cmd_dashboard(a) -> None:
    if not out.is_terminal:
        out.print(dashboard_view())
        return
    from rich.live import Live

    with Live(dashboard_view(), console=out, screen=True, auto_refresh=False) as live:
        while True:
            time.sleep(a.every)
            live.update(dashboard_view(), refresh=True)


# --------------------------------------------------------------------------- entry point
def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="delta", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, usage="delta <command> [options]", add_help=False)
    p.add_argument("-h", "--help", action="store_true")
    sub = p.add_subparsers(dest="cmd", metavar="")

    def add(name, fn, text):
        s = sub.add_parser(name, help=text, description=text)
        s.set_defaults(fn=fn)
        return s

    def saving(s):
        s.add_argument("--csv", metavar="FILE", help="save to FILE (.csv, .xlsx or .parquet) in your own folder instead of showing; a full path works too")
        s.add_argument("--force", action="store_true", help="replace FILE if it exists")

    add("help", None, "Show all commands")
    add("info", cmd_info, "All commands, or the details of one").add_argument("about", nargs="?", default="")
    from . import commands as _commands

    add("commands", _commands.show, "Every command as one table: what to type, what it does, options, examples, who may use it; in SQL the table commands").add_argument("text", nargs="*", help="only lines with these words")
    add("whoami", lambda a: (out.print(auth.user), tiers.show_mine()), "Show who is logged in, and the tier")
    add("mytier", lambda a: tiers.show_mine(), "Your tier and until when it counts")
    add("tiers", lambda a: tiers.show(), "The tiers: price, what they open, how many have them")
    s = add("tier", lambda a: tiers.give(a.user, a.tier, a.until, a.ref, a.note) if a.tier else tiers.history(a.user), "Give a user a tier, take it away, or show it with every change")
    s.add_argument("user")
    s.add_argument("tier", nargs="?", metavar="199|299|599|none")
    s.add_argument("--until", type=day, metavar="YYYY-MM-DD", help="the last day it counts (default: no end)")
    s.add_argument("--ref", help="payment reference, for your records; delta takes no payments")
    s.add_argument("--note", help="anything else to remember")
    add("passwd", lambda a: auth.change_password(a.user), "Change your password; root can change another user's").add_argument("user", nargs="?", default="")
    add("email", lambda a: auth.change_email(a.user), "See or change your email; root can change another user's").add_argument("user", nargs="?", default="")
    add("users", lambda a: auth.show_users(), "List the accounts: email, role, tier, companies, last login")
    s = add("role", lambda a: auth.set_role(a.user, a.role), "Give an account the role root (everything) or user")
    s.add_argument("user")
    s.add_argument("role", choices=auth.ROLES)
    add("deluser", lambda a: auth.delete_user(a.user), "Delete an account").add_argument("user")
    add("mylist", lambda a: lists.show(auth.user), "The companies on your list")
    for name, fn, text in (("add", lists.add, "Put companies on your list"), ("remove", lists.remove, "Take companies off your list")):
        add(name, lambda a, fn=fn: fn(auth.user, a.company), text).add_argument("company", nargs="+", help="ticker or name; several: TCS INFY")
    add("list", lambda a: lists.show(a.user), "The companies a user may see").add_argument("user")
    for name, fn, text in (("assign", lists.add, "Put companies on a user's list"), ("unassign", lists.remove, "Take companies off a user's list")):
        s = add(name, lambda a, fn=fn: fn(a.user, a.company), text)
        s.add_argument("user")
        s.add_argument("company", nargs="+", help="ticker or name; several: TCS INFY")
    add("lock", lambda a: lists.lock(a.user, True), "Keep a user from changing their list").add_argument("user")
    add("unlock", lambda a: lists.lock(a.user, False), "Let a user change their list again").add_argument("user")
    add("status", cmd_status, "What is running, progress, schedule and database")
    add("paths", cmd_paths, "Where delta keeps everything, and every website it reads from")
    add("dashboard", cmd_dashboard, "Live status and latest filings").add_argument("--every", type=float, default=5, help="seconds between refreshes")
    s = add("financials", cmd_financials, "Income statement, balance sheet and cash flow statement of a company")
    s.add_argument("ticker")
    s.add_argument("--type", choices=["all", "income", "balance", "cash", "quarters"], default="all", help="one statement only (default all)")
    s.add_argument("--standalone", action="store_true", help="the company alone, without its subsidiaries")
    saving(s)
    s = add("summary", cmd_summary, "Recent filings of a company, each in a sentence or two")
    s.add_argument("ticker")
    s.add_argument("--days", type=days, default=30, help="days to look back (default 30)")
    s.add_argument("--limit", type=int, default=15, help="filings to show (default 15)")
    for name, text in (("investor", "One investor across all companies: invested, withdrawn, what is held, every deal"), ("trades", "Every trade of one investor on its own line, the newest first"),
                       ("daily", "One investor day by day and company by company, with the price of the stock that day")):
        s = add(name, cmd_investor, text)
        s.set_defaults(view=name)
        s.add_argument("name", nargs="*", help="the name or a part of it")
        s.add_argument("--days", type=days, default=ALL, help="days to look back, or all (default all)")
        s.add_argument("--all", action="store_true", help="every investor with these words in the name, also if one has exactly this name")
        s.add_argument("--exact", action="append", default=[], help="this investor exactly, as listed; several --exact: these together")
        saving(s)
    s = add("infra", lambda a: __import__("hedgedelta.infra.screen", fromlist=["main"]).main(a), "Infrastructure projects of India, who builds them, and every project of a company")
    s.add_argument("words", nargs="*", help="a company or a question; nothing opens the menu")
    saving(s)
    s = add("research", lambda a: __import__("hedgedelta.research.screen", fromlist=["main"]).main(a), "News, companies, people, money and board meetings as one graph in the browser, with questions in plain words")
    s.add_argument("words", nargs="*", help="a company, person, firm or project to open")
    s.add_argument("--address", action="store_true", help="print the address of the page and do not open the browser")
    s.add_argument("--stop", action="store_true", help="end the page and the reading behind it")
    add("transport", lambda a: __import__("hedgedelta.transport", fromlist=["main"]).main(a), "Ports and ships, airports and flights, truck routes and live buses").add_argument("words", nargs="*", help="sea, air or road, and a place: air mumbai")
    s = add("weather", lambda a: __import__("hedgedelta.weather", fromlist=["show"]).show(a), "Weather of a town, state or country: the past 5 years, the next 24 months and 5 years, El Niño, storms, satellite events")
    s.add_argument("place", nargs="*", help="pune, or pune, india")
    s.add_argument("--learn", action="store_true", help="also the machine learning and deep learning forecast, trained on the place since 1981")
    add("downloads", lambda a: __import__("hedgedelta.progress", fromlist=["show"]).show(a), "What is being downloaded now, with bars and percentages").add_argument("--once", action="store_true", help="show it once, do not keep it up to date")
    s = add("download", cmd_download, "Start, stop, continue or follow the full download")
    s.add_argument("action", choices=["start", "pause", "resume", "stop", "log", "bse", "bse-stop"], help="bse: only what BSE has, also next to the full download")
    s.add_argument("--yes", "-y", action="store_true", help="stop without asking")
    s = add("update", cmd_update, "Fetch what is new now")
    s.add_argument("--only", help="comma list: universe,sectors,prices,actions,deals,filings,financials")
    s.add_argument("--days", type=int, help="look back this many days")
    s.add_argument("--quick", action="store_true", help="only new announcements")
    add("schedule", cmd_schedule, "Automatic updates").add_argument("action", nargs="?", default="status", choices=["on", "off", "status"])
    add("cache", cmd_cache, "What is kept to make delta quick; cache clear removes it").add_argument("action", nargs="?", choices=("show", "clear"), default="show")
    add("refresh", cmd_refresh, "Load downloaded files into the database").add_argument("--rebuild", action="store_true", help="build it again from scratch")
    s = add("search", cmd_search, "Find a company, bond, ETF ... by ticker, name, BSE code or ISIN")
    s.add_argument("text", nargs="*")
    from .instruments import TYPES
    s.add_argument("--type", type=str.lower, choices=list(TYPES), metavar="TYPE", help="only one type: " + ", ".join(TYPES))
    s.add_argument("--limit", type=int, default=100_000, help="show only this many")
    add("company", cmd_company, "Everything important about one company").add_argument("ticker", help="ticker, name, BSE code or ISIN")
    s = add("price", cmd_price, "Daily prices of one company")
    s.add_argument("ticker")
    s.add_argument("--from", dest="start", type=day, metavar="YYYY-MM-DD")
    s.add_argument("--to", dest="end", type=day, metavar="YYYY-MM-DD")
    s.add_argument("--adjusted", action="store_true", help="adjusted for splits and bonuses (adj_close) and dividends (total_return_close)")
    s.add_argument("--exchange", type=str.upper, choices=["NSE", "BSE"])
    s.add_argument("--rows", type=int, help="show only the latest N days (default: all)")
    saving(s)
    for name, fn, text, back in (("deals", cmd_deals, "Block and bulk deals", 7), ("filings", cmd_filings, "Company announcements", 30), ("news", cmd_news, "Headlines about a company; or the news line by line, and as a table", None),
                                 ("bse", cmd_bse, "What BSE has about a company: insider trading, pledges, large holders, ratings, votes, peers ...", None)):
        s = add(name, fn, text)
        s.add_argument("ticker", nargs="*" if name == "news" else "?", metavar="TICKER", help="leave out for all companies" if name != "news" else "ticker or name; or live, table, sources, check, on, off")
        s.add_argument("--days", type=days, default=back, help=f"days to look back, or all (default {back or 30})")
        s.add_argument("--limit", type=int, help="show only this many (default: all)")
        if name == "filings":
            from . import sections

            s.set_defaults(days=None)
            s.add_argument("--type", type=sections.kind, default="announcements", metavar="TYPE", help="another kind, every year unless you give --days: " + ", ".join(k for k in sections.ALL if k != "announcements"))
            s.add_argument("--read", type=int, metavar="N", help="with --type offer: the text of number N of the list")
            s.add_argument("--page", type=int, help="with --read: start at this page")
            s.add_argument("--find", metavar="WORDS", help="with --type offer: where these words stand in the documents")
        if name == "bse":
            from . import sections

            s.set_defaults(days=None)
            s.add_argument("--type", type=sections.bse_kind, default="insider", metavar="TYPE", help="what to show: " + ", ".join(sections.BSE))
        if name == "deals":
            s.add_argument("--symbol", help="same as giving the ticker")
            s.add_argument("--client", metavar="NAME", help="what this client bought and sold in all; part of the name is enough")
        if name == "news":
            s.add_argument("--links", action="store_true", help="show the links")
            s.add_argument("--all", action="store_true", help="also market round-ups, repeats, and headlines that do not name the company")
        saving(s)
    for name, text in (("quote", "The price of one company right now, on NSE and BSE"), ("live", "The price of one company second by second, while the market is open")):
        s = add(name, lambda a, name=name: getattr(__import__("hedgedelta.live_screen", fromlist=["x"]), name)(a), text)
        s.add_argument("ticker", nargs="+", help="ticker or name" + ("; or delay-check and a ticker, to measure how late the prices are" if name == "live" else ""))
        if name == "quote":
            s.add_argument("--json", action="store_true", help="for other programs")
        else:
            s.add_argument("--seconds", type=int, default=60, help="how long delay-check compares (default 60)")
    for name, fn, text in (("results", cmd_results, "Results of every quarter and year"), ("shareholding", cmd_shareholding, "Promoter and public holding, by quarter"),
                           ("actions", cmd_actions, "Dividends, splits and bonuses")):
        s = add(name, fn, text)
        s.add_argument("ticker")
        saving(s)
    from . import markets

    def dates(s):
        s.add_argument("--from", dest="start", type=day, metavar="YYYY-MM-DD")
        s.add_argument("--to", dest="end", type=day, metavar="YYYY-MM-DD")
        saving(s)

    for name, text in (("futures", "Futures of one company or index: the latest day, or --from"), ("options", "Options of one company or index: the latest day, or --from")):
        s = add(name, lambda a, name=name: markets.contract(a, name), text)
        s.add_argument("ticker", help="ticker, name, or NIFTY, BANKNIFTY ...")
        s.add_argument("--expiry", type=day, metavar="YYYY-MM-DD", help="only the contract that ends on this day")
        if name == "options":
            s.add_argument("--kind", type=str.upper, choices=["CE", "PE"], help="calls (CE) or puts (PE)")
            s.add_argument("--strike", type=float)
        dates(s)
    from . import indices as _indices

    add("indices", _indices.show, "Indian indices and how each did (returns, swing, falls, trend), one in full, side by side, or your own").add_argument(
        "words", nargs="*", help="leave out for all; a group (broad, sectors, themes, strategies, bonds, mine); an index; compare A, B; make; delete NAME")
    s = add("index", markets.index, "All indices, or the history of one with P/E")
    s.add_argument("name", nargs="*", help="for example nifty 50; leave out for the list")
    s.add_argument("--rows", type=int, help="show only the latest N days")
    dates(s)
    from . import fleet as _fleet, projects as _projects

    add("ships", _fleet.show, "Live ships: tankers and cargo ships heard now on the sea lanes and at India's ports; an MMSI for one ship's path").add_argument(
        "words", nargs="*", help="leave out for all; tankers, gas, cargo; a lane (hormuz, suez, malacca, rotterdam, mumbai, india ...); a name; 24h")
    s = add("projects", _projects.show, "Infrastructure projects in India: government and private, upcoming, ongoing and done")
    s.add_argument("words", nargs="*", help="upcoming, ongoing, completed; government, private; a sector; a state; delayed; any word")
    s.add_argument("--rows", type=int, help="list at most N projects (300 if left out)")
    from . import listings as _listings

    add("listings", _listings.show, "New listings: companies new on NSE or BSE, found and fetched in full by delta").add_argument(
        "--now", action="store_true", help="look at once and fetch everything of each new company")
    from . import investments as _investments

    add("investments", _investments.show, "Investments: who owns a company (promoters, mutual funds, insurers, banks, FPIs, HNIs, retail) and which way each is moving")\
        .add_argument("ticker")
    from . import blockages as _blockages

    add("blockages", _blockages.show, "Blockage routes: sea chokepoints by the ships through them, India's highways and border crossings shut or jammed")\
        .add_argument("which", nargs="*", help="sea, roads or borders for one part")
    from . import optdesk as _optdesk

    od = add("optdesk", _optdesk.run, "Options desk: live NSE option chain with IV and Greeks, the dashboard, a strategy builder with the odds, ideas for a view, and backtests")
    od.add_argument("what", nargs="*", help="[chain|build|ideas|backtest] SYMBOL, or paper [open SYMBOL|close N|history|reset]; nothing: a menu")
    od.add_argument("--expiry", help="1 for the nearest, 2 for the next, or YYYY-MM-DD")
    od.add_argument("--strategy", choices=list(_optdesk.PRESETS), help="a preset for build and backtest")
    od.add_argument("--legs", nargs="+", help="your own legs: +1 CE 25300 -1 CE 25500")
    od.add_argument("--lots", type=int, help="lots of each leg")
    od.add_argument("--capital", type=float, help="₹ you trade with, to size the trade")
    od.add_argument("--risk", type=float, default=2.0, help="%% of the capital to risk on the trade (2)")
    od.add_argument("--view", choices=["bullish", "bearish", "neutral", "volatile", "all"], help="for ideas")
    od.add_argument("--dte", type=int, default=7, help="days before expiry to open, for backtest (7)")
    od.add_argument("--months", type=int, default=12, help="months of NSE's option prices to backtest on (12)")
    from . import portfolio as _portfolio

    pf = add("portfolio", _portfolio.run, "Portfolio: who is long and short in a company; portfolios of your own, saved; and a test of one with real prices")
    pf.add_argument("what", nargs="?", help="holders TICKER, create, test NAME, show NAME, delete NAME; nothing: your portfolios")
    pf.add_argument("rest", nargs="*")
    pf.add_argument("--from", dest="since", help="test: as if bought then, with the same weights: 1y, 3y, 5y or a date such as 2022-04-01")
    from . import institutions as _institutions

    add("institutions", _institutions.show, "Institutions: FII and DII bought and sold each day, and what each mutual fund scheme bought and sold in the month, by name")\
        .add_argument("which", nargs="*", help="fii or mf for one section; a company or scheme for its changes")
    from . import market_sectors as _sectors
    from . import upcoming as _upcoming

    from . import candles as _candles

    cd = add("candles", _candles.show, "Live market: one share's candle chart in the terminal, from the session so far and then each live price as it comes")
    cd.add_argument("ticker", nargs="+", help="ticker or name, such as TCS")
    cd.add_argument("--every", choices=list(_candles.EVERY), default="1m", help="minutes a candle: 1m, 5m or 15m")
    cd.add_argument("--vs", nargs="+", metavar="WHAT", help="a line to compare with: an index (nifty, bank, it), another share, or portfolio NAME")
    from . import valuation as _val
    va = add("value", _val.show, "Value a company by discounted cash flow, computed in Python from its filings, with the sources, assumptions and formulas shown")
    va.add_argument("ticker", nargs="+", help="ticker or name, such as TCS")
    va.add_argument("--growth", type=float, help="free cash flow growth, % a year (default 8)")
    va.add_argument("--terminal-growth", type=float, help="growth after the projected years, % a year (default 5)")
    va.add_argument("--beta", type=float, help="beta (default 1.0)")
    va.add_argument("--wacc", type=float, help="use this discount rate, %, instead of working it out")
    va.add_argument("--years", type=int, help="years projected (default 5)")
    va.add_argument("--on", help="as known on this date, YYYY-MM-DD: only filings filed by then")
    from .connectors import screen as _macro
    mc = add("macro", lambda a: _macro.show(" ".join(a.country), a.fresh), "A country's yearly figures from the World Bank: growth, inflation, debt, trade, rupee, reserves")
    mc.add_argument("country", nargs="*", default=["india"], help="india (default), us, china, uk, japan, world, or a three-letter code")
    mc.add_argument("--fresh", action="store_true", help="fetch again now")
    from . import workspace as _ws
    wsp = add("ws", lambda a: _ws.show(" ".join(a.words)), "Workspaces: whole-screen views of panels, such as ws markets, ws research TCS, ws economics us")
    wsp.add_argument("words", nargs="*", help="the workspace and what it is about; nothing for the list")
    from . import hft as _hft

    h = add("hft", _hft.run, "HFT terminal: NSE's live order book of one share second by second, short-term strategies from the papers trading it with dummy money, latency and queue position, and replays")
    h.add_argument("ticker", nargs="*", help="the share, such as RELIANCE")
    h.add_argument("--replay", nargs="?", const="", default=None, help="replay a kept day (the newest without a date)")
    h.add_argument("--strategy", choices=list(_hft.STRATEGIES), help="the strategy to start with")

    add("sectors", _sectors.show, "Sectors: the whole market by sector, industry and basic industry, every company under its group with price, returns, size and results")\
        .add_argument("which", nargs="*", help="a number or name: that sector's companies; all for every sector")

    add("upcoming", _upcoming.show, "Upcoming: IPOs and FPOs open now, opening soon and filed with SEBI; each company in detail: owners, CEO, amount, investors")\
        .add_argument("which", nargs="*", help="a number or part of a name: that company in detail")
    s = add("ipos", markets.ipos, "Public issues since 2016")
    s.add_argument("year", nargs="?", type=int)
    saving(s)
    s = add("sql", cmd_sql, "Run one SQL query")
    s.add_argument("query", help="the query in quotes, or - to read it from a pipe")
    s.add_argument("--limit", type=int, help="show only this many rows")
    saving(s)
    add("db", cmd_db, "Type SQL queries one after another").add_argument("--check", action="store_true", help="count duplicates and rows without a company")
    add("tables", cmd_tables, "List every table: rows, size and what is in it")
    s = add("export", cmd_export, "Show a table, or save it to a file")
    s.add_argument("table", help="name or number from `delta tables`")
    s.add_argument("file", nargs="?", help="name ending in .csv, .xlsx or .parquet; leave out to see the rows here")
    s.add_argument("--ticker", help="only this company (ticker or name)")
    s.add_argument("--from", dest="start", type=day, metavar="YYYY-MM-DD", help="only since this day")
    s.add_argument("--to", dest="end", type=day, metavar="YYYY-MM-DD", help="only until this day")
    s.add_argument("--columns", help="only these, for example date,close")
    s.add_argument("--limit", type=int, help="only this many rows, newest first")
    s.add_argument("--where", help="""only some rows, for example "ticker = 'TCS'" """)
    s.add_argument("--force", action="store_true", help="replace the file if it exists")
    s = add("files", files.command, "The files you saved: list, show, open or delete them")
    s.add_argument("action", nargs="?", metavar="show|open|delete", help="leave out for the list")
    s.add_argument("which", nargs="?", help="number or name from the list")
    add("open", cmd_open, "Open a story or document of the last list in your browser; open 1,3 or open 2-4 for several").add_argument("number", nargs="+")
    add("collect", cmd_collect, "The original collector commands").add_argument("rest", nargs=argparse.REMAINDER)
    return p


def help_text() -> str:
    """The help, without what this user may not do. Before logging in it is the complete list."""
    if not auth.user or auth.role == "root":
        return __doc__.strip()
    lines = [x for x in __doc__.strip().split("\n") if not (m := re.match(r"  delta (\w+)", x)) or auth.allowed(m[1])]
    return re.sub(r"\n[A-Z][^\n.]*\n(?=\n)", "", "\n".join(lines))  # headings with nothing left under them


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("news", "filings", "company"):
        LINKS.clear()
    if not argv or argv[0] == "--tab" and len(argv) == 2:
        import atexit

        from . import shell, tabs, text

        text.window_colours(True)
        atexit.register(text.window_colours, False)

        try:
            return shell.run(tabs.wanted(argv[1]) if argv else None)
        except Stop as e:
            err.print(Text(str(e), "red"))
            return 1
    p = parser()
    commands = list(p._subparsers._group_actions[0].choices)
    if argv and not argv[0].startswith("-") and argv[0] not in commands:
        import difflib

        near = difflib.get_close_matches(argv[0], commands, 1)
        err.print(Text(f"There is no command '{argv[0]}'." + (f" Did you mean `delta {near[0]}`?" if near else "") + " `delta help` lists them all.", "red"))
        return 2
    a = p.parse_args(argv)
    if a.help or a.cmd == "help":
        print(help_text())
        return 0
    try:
        try:
            if not auth.user and not __import__("hedgedelta.tabs", fromlist=["x"]).join() and not auth.login():
                return 1
        except auth.Cancelled:
            return 130
        if not auth.allowed(a.cmd):
            raise Stop(auth.DENIED)
        a.fn(a)
    except Stop as e:
        err.print(Text(str(e), "red"))
        return 1
    except duckdb.Error as e:
        err.print(Text(str(e), "red"))
        return 1
    except KeyboardInterrupt:
        print()
        return 130
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    return 0


if __name__ == "__main__":
    from hedgedelta import app  # the same module the prompt and the login import, not a second copy

    sys.exit(app.main())
