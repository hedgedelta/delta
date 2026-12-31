"""The whole model in the Lab: the default engine (HedgeDelta's predictor written out), the tables it can read, and running a changed copy.

A model is a Python program. It runs on this PC as its own process, with `import hd` for the tables (copied into memory as it names them),
a backtest and a way to show the result. The database is opened read-only. Each person keeps their own models; the default stays as shipped.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from ... import system
from .. import build, ram
from . import languages
from .languages import Wrong

HERE = Path(__file__).resolve().parent
ENDS = {"python": "py", "c": "c", "cpp": "cpp", "rust": "rs"}
DEFAULTS = {lang: HERE / "examples" / f"model.{e}" for lang, e in ENDS.items()}
DEFAULT = DEFAULTS["python"]
RUNNER = HERE / "harness" / "model_run.py"
PANEL = HERE / "harness" / "panel.py"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,50}")
LONGEST = 45 * 60  # seconds
_tables: dict = {}
_one = threading.Lock()  # one model at a time: each can take much memory


def folder(root: Path, user: str | None) -> Path:
    who = re.sub(r"[^A-Za-z0-9_.-]", "_", user or "everyone")[:64]
    return Path(root) / "lab" / "models" / who


def tables(root: Path) -> list[dict]:
    """Every table and view of the market database, with its columns and their kinds, and about how many rows; kept until the file changes."""
    at = ram.stamp(root)
    if _tables.get("at") == at and _tables.get("list"):
        return _tables["list"]
    con = build.market(root, 10)
    try:
        sizes = dict(con.execute("SELECT table_name, estimated_size FROM duckdb_tables() WHERE schema_name = 'main'").fetchall())
        cols: dict[str, list] = {}
        for t, c, k in con.execute("SELECT table_name, column_name, data_type FROM information_schema.columns WHERE table_schema = 'main' ORDER BY table_name, ordinal_position").fetchall():
            cols.setdefault(t, []).append([c, k])
        kinds = dict(con.execute("SELECT table_name, table_type FROM information_schema.tables WHERE table_schema = 'main'").fetchall())
    finally:
        con.close()
    out = [{"name": t, "view": kinds.get(t) == "VIEW", "rows": sizes.get(t), "columns": cols[t]} for t in sorted(cols) if t not in ("loaded_files", "fetch_times")]
    _tables.update(at=at, list=out)
    return out


def start(root: Path, user: str | None) -> dict:
    d = folder(root, user)
    return {"defaults": {lang: p.read_text(encoding="utf-8") for lang, p in DEFAULTS.items()}, "default": DEFAULT.read_text(encoding="utf-8"), "ready": languages.ready(root),
            "files": sorted(p.name for p in d.iterdir() if p.suffix[1:] in ENDS.values() and NAME.fullmatch(p.stem)) if d.exists() else [], "tables": tables(root)}


def mine(root: Path, user: str | None, name: str, lang: str | None = None) -> Path:
    name = str(name).strip()
    end = next((e for e in ENDS.values() if name.lower().endswith("." + e)), None)
    if end:
        name = name[: -len(end) - 1]
    end = ENDS.get(lang or "", end or "py")
    if not NAME.fullmatch(name):
        raise ValueError("A name may have letters, numbers, spaces, - and _")
    return folder(root, user) / f"{name}.{end}"


def save(root: Path, user: str | None, name: str, code: str, lang: str = "python") -> dict:
    p = mine(root, user, name, lang)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(code, encoding="utf-8")
    return {"name": p.name}


def load(root: Path, user: str | None, name: str) -> dict:
    p = mine(root, user, name)
    if not p.exists():
        raise ValueError("That model is not there any more")
    return {"name": p.name, "code": p.read_text(encoding="utf-8"), "lang": next(k for k, e in ENDS.items() if p.suffix == "." + e)}


def delete(root: Path, user: str | None, name: str) -> dict:
    mine(root, user, name).unlink(missing_ok=True)
    return {"ok": True}


def process(cmd: list[str], work: Path, say, gone, most: float, env: dict | None = None) -> tuple[int, str, list[str], dict]:
    """Runs one program: its steps (lines that start with \\x01) go to the page; its result (\\x02 and JSON) is returned with the rest it printed."""
    own = {"creationflags": 0x08000000} if system.WINDOWS else {"start_new_session": True}
    p = subprocess.Popen(cmd, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, **own)
    printed, err, result = [], [], {}

    def listen_out():
        for raw in p.stdout:
            text = raw.decode("utf-8", "replace").rstrip("\r\n")
            if text.startswith("\x01"):
                say({"step": text[1:]})
            elif text.startswith("\x02"):
                try:
                    result.update(json.loads(text[1:]))
                except ValueError:
                    pass
            elif sum(map(len, printed)) < 200_000:
                printed.append(text)

    def listen_err():
        for raw in p.stderr:
            if sum(map(len, err)) < 20_000:
                err.append(raw.decode("utf-8", "replace"))

    parts = [threading.Thread(target=f, daemon=True) for f in (listen_out, listen_err)]
    for x in parts:
        x.start()
    end = time.time() + most
    try:
        while p.poll() is None:
            if gone():
                raise InterruptedError
            if time.time() > end:
                raise Wrong(f"It was stopped after {most // 60:.0f} minutes.")
            time.sleep(0.1)
    finally:
        if p.poll() is None:
            system.stop(p.pid)
            p.wait(10)
    for x in parts:
        x.join(5)
    return p.returncode, "".join(err), printed, result


def compile_model(root: Path, lang: str, code: str, work: Path, say, gone) -> list[str]:
    """Compiles a model in C, C++ or Rust."""
    cc = languages.tool({"c": "gcc", "cpp": "g++", "rust": "rustc"}[lang], root)
    if not cc:
        raise Wrong(f"The compiler for {languages.SAYS[lang]} is not installed on this computer")
    src, exe = work / f"model.{ENDS[lang]}", work / ("model.exe" if system.WINDOWS else "model")
    src.write_text(code, encoding="utf-8")
    say({"step": f"Compiling {languages.SAYS[lang]}"})
    if lang == "rust":
        cmd = [cc, "-O", "--edition", "2021", *(["--target", "x86_64-pc-windows-gnu"] if system.WINDOWS else []), "-o", str(exe), str(src)]
    else:
        cmd = [cc, "-O2", "-march=native", *(["-std=c++20"] if lang == "cpp" else ["-std=c17"]), "-Wall", "-Wno-unused", "-Wno-unused-result", "-o", str(exe), str(src), "-static", "-lm"]
    done, said, _ = languages.run(cmd, work, languages.path(root), gone_not(gone), 300)
    if done:
        raise Wrong(languages.tidy(said, work) or "The compiler gave no reason")
    return [str(exe)]


def gone_not(gone):
    return lambda: not gone()


def run(root: Path, code: str, say, gone, lang: str = "python") -> None:
    """Run a model and pass on its steps, what it printed and its result."""
    if lang not in ENDS:
        raise ValueError("Python, C, C++ or Rust")
    if not _one.acquire(blocking=False):
        raise ValueError("Another model is running now. Wait for it, or stop it.")
    work = Path(tempfile.mkdtemp(prefix="hedgedelta-model-"))
    began = time.time()
    py = [sys.executable, "-I", "-X", "utf8"]
    try:
        if lang == "python":
            (work / "model.py").write_text(code, encoding="utf-8")
            say({"step": "Starting the model"})
            done, err, printed, result = process([*py, str(RUNNER), str(work / "model.py"), str(Path(root))], work, say, gone, LONGEST)
            trace = err.replace(str(work / "model.py"), "model.py")
            if done:
                raise Wrong("\n".join(x for x in (trace[-6000:], "\n".join(printed)[-3000:]) if x.strip()) or f"The model ended with code {done}")
        else:
            exe = compile_model(root, lang, code, work, say, gone)
            (work / "code.txt").write_text(code, encoding="utf-8")
            done, err, printed, _ = process([*py, str(PANEL), "make", str(work / "code.txt"), str(work), str(Path(root))], work, say, gone, LONGEST)
            if done:
                raise Wrong("Making the panels: " + err[-4000:])
            say({"step": f"Running the {languages.SAYS[lang]} model"})
            done, err, printed, _ = process([*exe, str(work / "panel.bin"), str(work / "scores.bin")], work, say, gone, LONGEST, languages.path(root))
            if done:
                code_ = done & 0xFFFFFFFF
                why = {0xC0000005: "It read or wrote memory that is not its own.", 0xC0000094: "It divided a whole number by zero.", 0xC00000FD: "It ran out of stack."}.get(code_, "")
                raise Wrong("\n".join(x for x in (why, err[-6000:], "\n".join(printed)[-3000:]) if x.strip()) or f"The model ended with code {code_:#x}")
            (work / "said.txt").write_text("\n".join(printed), encoding="utf-8")
            say({"step": "Backtesting its scores"})
            done, err, more, result = process([*py, str(PANEL), "score", str(work / "code.txt"), str(work), str(Path(root))], work, say, gone, LONGEST)
            if done:
                raise Wrong("Testing the scores: " + err[-4000:])
            printed = [x for x in printed if not x.startswith(("input ", "pick ", "places ", "note "))] + more
        if not result:
            raise Wrong("The model ended without a result. End it with hd.show(hd.backtest(scores)).\n" + "\n".join(printed)[-3000:])
        result |= {"printed": "\n".join(printed)[-8000:], "took": round(time.time() - began), "lang": lang}
        say({"done": result})
    finally:
        _one.release()
        shutil.rmtree(work, ignore_errors=True)
