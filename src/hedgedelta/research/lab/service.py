"""What the page asks of the Lab: the settings, a test, a simulation, and the user's own files."""
from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path

from . import data, engine, languages, simulate, store

log = logging.getLogger("hedgedelta.research")
HERE = Path(__file__).resolve().parent
EXAMPLES = {"learning": "Learns by itself", "momentum": "What rose goes on rising", "reversal": "What fell comes back", "value": "Cheap and growing"}
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,50}\.(?:py|c|cpp|rs)")


def folder(root: Path) -> Path:
    p = Path(root) / "lab"
    p.mkdir(parents=True, exist_ok=True)
    return p


def mine(root: Path, name: str) -> Path:
    if not NAME.fullmatch(name):
        raise ValueError("A name may have letters, numbers, spaces, - and _, and must end in .py, .c, .cpp or .rs")
    return folder(root) / "files" / name


def start(root: Path) -> dict:
    """Everything the tab needs when it opens."""
    store.soon(root)
    d = folder(root) / "files"
    return {"fields": [{"name": k, "group": g, "says": s, "always": a} for k, (g, s, a) in data.FIELDS.items()], "ready": languages.ready(root), "says": languages.SAYS, "ends": languages.ENDS,
            "examples": [{"key": k, "name": n, "code": {lang: (HERE / "examples" / f"{k}.{e}").read_text(encoding="utf-8") for lang, e in languages.ENDS.items()}} for k, n in EXAMPLES.items()],
            "files": sorted(p.name for p in d.iterdir() if NAME.fullmatch(p.name)) if d.exists() else [], "folder": str(d), "runs": runs(root)[:60], **data.span(root)}


def runs(root: Path) -> list[dict]:
    try:
        return json.loads((folder(root) / "runs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def save(root: Path, name: str, code: str) -> dict:
    p = mine(root, name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(code, encoding="utf-8")
    return {"name": name, "path": str(p)}


def number(x: dict, key: str, low: float, high: float, usual: float) -> float:
    v = float(x.get(key, usual))
    if not low <= v <= high:
        raise ValueError(f"{key} must be between {low:g} and {high:g}")
    return v


def settings(x: dict) -> dict:
    """The choices of the user, checked."""
    lang = x["lang"]
    if lang not in languages.ENDS:
        raise ValueError("unknown language")
    code = str(x["code"])
    tickers = [t for t in re.split(r"[\s,;]+", str(x.get("tickers") or "").upper()) if t][:200]
    fields = {f for f in x.get("fields", []) if f in data.FIELDS} | set(data.ALWAYS) | set(languages.used(lang, code))
    out = {"lang": lang, "start": str(x["start"])[:10], "end": str(x["end"])[:10], "tickers": tickers, "top": int(number(x, "top", 5, 500, 200)), "every": int(number(x, "every", 1, 250, 21)), "places": int(number(x, "places", 1, 200, 20)), "least": number(x, "least", -100, 100, 0) / 100, "cost": number(x, "cost", 0, 5, 0.15) / 100, "fields": [f for f in data.FIELDS if f in fields]}
    if out["start"] >= out["end"]:
        raise ValueError("The first day must be before the last")
    return out


class Lab:
    """One test at a time; the newest takes the place of the one before."""

    def __init__(self, root: Path):
        self.root, self.lock, self.number = Path(root), threading.Lock(), 0
        self.kept: tuple = (None, None)  # the days of the last test: a change of the code does not need them read again
        self.last = None  # daily changes of the last tested predictor, for the simulation

    def days(self, s: dict, say) -> data.Days:
        p = self.root / "market.duckdb"
        key = (p.stat().st_mtime_ns, s["start"], s["end"], s["top"], tuple(s["tickers"]), tuple(s["fields"]))
        if self.kept[0] != key:
            self.kept = (None, None)
            days = store.load(self.root, s["fields"], s["start"], s["end"], s["top"], s["tickers"])
            if days is None:
                days = data.Days(*data.load(self.root, s["fields"], s["start"], s["end"], s["top"], s["tickers"], told=lambda t: say({"step": t})), s["start"])
            self.kept = (key, days)
        return self.kept[1]

    def test(self, x: dict, say, gone) -> None:
        self.number += 1
        my = self.number
        going = lambda: not gone() and self.number == my  # noqa: E731
        s, code = settings(x), str(x["code"])
        with self.lock:
            if not going():
                raise InterruptedError
            began, days = time.time(), self.days(s, say)
            missing = [t for t in s["tickers"] if t not in set(days.names)]
            ask = engine.decisions(days, s["every"])
            if len(ask) < 2:
                raise ValueError("The time is too short for two decisions")
            work = Path(tempfile.mkdtemp(prefix="hedgedelta-lab-"))
            try:
                p, printed, took = languages.predict(self.root, s["lang"], code, days, ask, s["every"], work, say, going)
            finally:
                shutil.rmtree(work, ignore_errors=True)
            out = engine.test(days, ask, p, s["every"], s["places"], s["least"], s["cost"], say)
            v = [r[1] for r in out["line"]]
            self.last = [b / a - 1 for a, b in zip(v, v[1:])]
            names = {}
            try:
                from .. import build

                con = build.market(self.root, 5)
                try:
                    names = dict(con.execute("SELECT ticker, company_name FROM companies WHERE ticker IN (SELECT unnest(?))", [[t for t, _ in out["often"] + out["now"]] or [""]]).fetchall())
                finally:
                    con.close()
            except Exception as e:  # noqa: BLE001 - the tickers do as well
                log.info("lab: %s", e)
            out |= {"settings": s, "names": names, "missing": missing, "printed": printed, "took": round(took, 2), "all_took": round(time.time() - began, 1), "asked": int(sum(days.pick[d].sum() for d in ask)), "universe": len(days.names), "tries": len(runs(self.root)) + 1}
            row = {"at": time.strftime("%Y-%m-%d %H:%M"), "name": str(x.get("name") or "")[:60], "lang": s["lang"], "start": s["start"], "end": s["end"], "top": s["top"], "tickers": s["tickers"][:12], "every": s["every"], "places": s["places"], "cost": s["cost"], "year": out["mine"]["year"], "total": out["mine"]["total"], "all": out["all"]["year"], "sharpe": out["mine"]["sharpe"], "fall": out["mine"]["fall"], "better": out["luck"]["better"], "ic": out["said"].get("ic")}
            p_ = folder(self.root) / "runs.json"
            p_.write_text(json.dumps([row, *runs(self.root)][:300]), encoding="utf-8")
            out["runs"] = runs(self.root)[:60]
            say({"done": out})

    def simulate(self, x: dict) -> dict:
        import numpy as np

        from .. import build

        days, many = int(number(x, "days", 5, 1250, 250)), int(number(x, "many", 100, 20000, 5000))
        if x.get("what") == "test":
            if not self.last:
                raise ValueError("Run a test first; then its results can be simulated")
            r, start, name, last = np.array(self.last), 100.0, "Your tested predictor", None
        else:
            t = str(x.get("ticker") or "").strip().upper()
            con = build.market(self.root, 5)
            try:
                rows = con.execute("SELECT ret, close, date FROM returns WHERE ticker = ? AND date > (SELECT max(date) FROM returns) - ? ORDER BY date", [t, int(number(x, "past", 100, 5000, 1100))]).fetchall()
                name = (con.execute("SELECT company_name FROM companies WHERE ticker = ?", [t]).fetchone() or [t])[0]
            finally:
                con.close()
            if not rows:
                raise ValueError(f"There are no prices of {t or 'this share'}")
            r, start, last = np.array([a if a is not None else np.nan for a, _, _ in rows], float), float(rows[-1][1]), str(rows[-1][2])
        drift = None if x.get("drift") in (None, "") else number(x, "drift", -90, 300, 0) / 100
        v = simulate.paths(r, days, many, "walk" if x.get("how") == "walk" else "past", drift, number(x, "wild", 0.1, 5, 1), number(x, "shock", -90, 200, 0) / 100, int(x.get("seed") or 0))
        price = lambda k: float(x[k]) if x.get(k) not in (None, "", 0) else None  # noqa: E731
        return {**simulate.tell(v, start, price("target"), price("stop")), "name": name, "last": last, "days": days, "from": int(np.isfinite(r).sum())}
