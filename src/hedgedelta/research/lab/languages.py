"""Builds a program around the predictor of the user, and runs it as a program of its own, which can be stopped."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from ... import system
from .data import ALWAYS, FIELDS

HERE = Path(__file__).resolve().parent
ENDS = {"python": "py", "c": "c", "cpp": "cpp", "rust": "rs"}
SAYS = {"python": "Python", "c": "C", "cpp": "C++", "rust": "Rust"}
LONGEST = 900  # seconds
BUILT = 40  # compiled programs that are kept, so that the same code need not be compiled again
MSYS = [Path(r"C:\msys64\ucrt64\bin"), Path(r"C:\msys64\mingw64\bin")]


class Wrong(ValueError):
    """Something the user can mend: the text of the compiler or of the program."""


def tool(name: str, root: Path) -> str | None:
    """A compiler: delta's own folder first, then the usual places."""
    exe = name + (".exe" if system.WINDOWS else "")
    own = Path(root).resolve().parent / "tools" / "rust" / "bin" / exe
    if own.exists():
        return str(own)
    for p in MSYS if system.WINDOWS else []:
        if (p / exe).exists():
            return str(p / exe)
    return shutil.which(name)


def ready(root: Path) -> dict[str, bool]:
    return {"python": True, "c": bool(tool("gcc", root)), "cpp": bool(tool("g++", root)), "rust": bool(tool("rustc", root))}


def used(lang: str, code: str) -> list[str]:
    """The figures the code asks for: d.pe, d->pe."""
    bare = re.sub(r"#[^\n]*" if lang == "python" else r"//[^\n]*|/\*.*?\*/", "", code, flags=re.S if lang != "python" else 0)
    return [f for f in FIELDS if f not in ALWAYS and re.search(rf"(?:\.|->)\s*{f}\b", bare)]


def around(lang: str, code: str, fields: list[str]) -> str:
    """The whole program. The lines of the user keep their numbers in what the compiler says."""
    names, end = ["date", *fields], (HERE / "harness" / f"run.{'rs' if lang == 'rust' else 'c'}").read_text(encoding="utf-8")
    if lang == "rust":
        return (f"#![allow(dead_code, unused)]\npub struct Data<'a> {{ pub n: usize, pub share: usize, pub ticker: &'a str, pub today: i32, pub ahead: usize, {', '.join(f'pub {n}: &'"'"'a [f64]' for n in names)} }}\nconst LAB_FIELDS: usize = {len(fields)};\n"
                + "fn lab_bind<'a>(c: &'a [Vec<f64>], share: usize, ticker: &'a str, today: i32, ahead: usize) -> Data<'a> { Data { n: c[0].len(), share, ticker, today, ahead, " + ", ".join(f"{n}: &c[{i}]" for i, n in enumerate(names)) + " } }\n"
                + "mod user { use super::Data; include!(\"predictor.rs\"); pub fn lab_predict(d: &Data) -> f64 { predict(d) } }\nuse user::lab_predict as predict;\n" + end)
    cpp = lang == "cpp"
    head = ("#include <algorithm>\n#include <array>\n#include <cmath>\n#include <cstdio>\n#include <cstdlib>\n#include <cstring>\n#include <map>\n#include <numeric>\n#include <string>\n#include <vector>\n" if cpp else "#include <math.h>\n#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n")
    return (head + f"#define LAB_FIELDS {len(fields)}\ntypedef struct Data {{ int n, share, today, ahead; const char *ticker; const double {', '.join('*' + n for n in names)}; }} Data;\n"
            + "static void lab_bind(Data *d, double **c) { " + " ".join(f"d->{n} = c[{i}];" for i, n in enumerate(names)) + " }\n#line 1 \"predictor." + ENDS[lang] + "\"\n" + code
            + "\n#line 1 \"run.c\"\n" + ("extern \"C\" double lab_predict(const Data *d) { return predict(*d); }\nextern \"C\" {\n" if cpp else "") + (end if not cpp else end.replace("double lab_predict(const Data *d);\n", "}\n", 1))
            + ("" if cpp else "\ndouble lab_predict(const Data *d) { return predict(d); }\n"))


def path(root: Path) -> dict:
    """The compiler needs its own folder in PATH, and the program the libraries beside it."""
    env = system.environment()
    more = [str(p) for p in MSYS if p.exists()] if system.WINDOWS else []
    return {"OPENBLAS_NUM_THREADS": "4", **env, "PATH": os.pathsep.join([*more, env.get("PATH", "")])}


def make(root: Path, lang: str, code: str, fields: list[str], work: Path, going=lambda: True) -> list[str]:
    """The command that runs the predictor."""
    mine = work / f"predictor.{ENDS[lang]}"
    mine.write_text(code, encoding="utf-8")
    if lang == "python":
        try:
            compile(code, "predictor.py", "exec")
        except SyntaxError as e:
            raise Wrong(f"predictor.py, line {e.lineno}: {e.msg}") from None
        return [*system.python(), str(HERE / "harness" / "run.py"), str(mine)]
    cc = tool({"c": "gcc", "cpp": "g++", "rust": "rustc"}[lang], root)
    if not cc:
        raise Wrong(f"The compiler for {SAYS[lang]} is not installed on this computer")
    whole, exe = work / f"whole.{ENDS[lang]}", work / ("predictor.exe" if system.WINDOWS else "predictor")
    text = around(lang, code, fields)
    whole.write_text(text, encoding="utf-8")
    home = Path(root) / "lab" / "_built"
    had = home / (hashlib.sha256("\0".join((lang, cc, str(os.path.getmtime(cc)), text, code)).encode()).hexdigest()[:32] + exe.suffix)
    if had.exists():
        try:
            os.utime(had)
        except OSError:
            pass
        return [str(had)]
    cmd = [cc, "-O", "--edition", "2021", "-o", str(exe), str(whole)] if lang == "rust" else [cc, "-O2", *(["-std=c++20"] if lang == "cpp" else ["-std=c17"]), "-Wall", "-Wno-unused", "-o", str(exe), str(whole), "-static", "-lm"]
    if lang == "rust" and system.WINDOWS:
        cmd[1:1] = ["--target", "x86_64-pc-windows-gnu"]
    done, said, _ = run(cmd, work, path(root), going, 180)
    if done:
        raise Wrong(tidy(said, work) or "The compiler gave no reason")
    try:
        home.mkdir(parents=True, exist_ok=True)
        new = had.with_suffix(".new")
        shutil.copy2(exe, new)  # the work folder may be on another drive
        os.replace(new, had)
        for p in sorted(home.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[BUILT:]:
            p.unlink()
    except OSError:  # an old one that is still running, or a full drive
        pass
    return [str(had if had.exists() else exe)]


def tidy(text: str, work: Path) -> str:
    for p in (str(work), work.as_posix()):
        text = text.replace(p + os.sep, "").replace(p + "/", "")
    return text.strip()[:6000]


def run(cmd: list[str], work: Path, env: dict, going, most: float, progress=lambda a, b: None) -> tuple[int, str, str]:
    """Its exit code, what it wrote to the error channel, and what it printed. It ends when nobody waits for it any more."""
    own = {"creationflags": 0x08000000} if system.WINDOWS else {"start_new_session": True}  # no window; somebody waits for it, so it is not put behind other programs
    p = subprocess.Popen(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **own)
    said: dict[str, list[str]] = {"out": [], "err": []}

    def listen(pipe, name):
        size = 0
        for raw in pipe:
            text = raw.decode("utf-8", "replace")
            if text.startswith("\x01"):
                try:
                    progress(*map(int, text[1:].split()))
                except (TypeError, ValueError):
                    pass
            elif size < 20_000:
                size += len(text)
                said[name].append(text)

    parts = [threading.Thread(target=listen, args=x, daemon=True) for x in ((p.stdout, "out"), (p.stderr, "err"))]
    for x in parts:
        x.start()
    end = time.time() + most
    try:
        while p.poll() is None:
            if not going():
                raise InterruptedError
            if time.time() > end:
                raise Wrong(f"It was stopped after {most:.0f} seconds. Choose fewer shares, a shorter time or fewer decisions.")
            time.sleep(0.05)
    finally:
        if p.poll() is None:
            system.stop(p.pid)
            p.wait(10)
    for x in parts:
        x.join(5)
    return p.returncode, "".join(said["err"]), "".join(said["out"])


def predict(root: Path, lang: str, code: str, days, ask, ahead: int, work: Path, told, going) -> tuple:
    """What the predictor says, as a table of the days asked and the shares, and what it printed."""
    import numpy as np

    told({"step": f"Compiling {SAYS[lang]}" if lang != "python" else "Checking the code"})
    cmd = make(root, lang, code, days.fields, work, going)
    told({"step": "Writing the days for the program"})
    source, target = work / "days.bin", work / "said.bin"
    many = days.write(source, ask)
    if not many:
        raise Wrong("There is no day on which a share could be chosen")
    told({"step": f"Asking the predictor {many:,} times"})
    began = time.time()
    done, err, out = run([*cmd, str(source), str(target), str(ahead), *([",".join(days.fields)] if lang == "python" else [])], work, path(root), going, LONGEST, lambda a, b: told({"progress": a / b}))
    source.unlink(missing_ok=True)
    if done:
        code_ = done & 0xFFFFFFFF
        why = {0xC0000005: "It read or wrote memory that is not its own, for example before the first day: check that d->n is large enough.", 0xC0000094: "It divided a whole number by zero.", 0xC00000FD: "It ran out of stack."}.get(code_, "")
        raise Wrong("\n".join(x for x in (why, tidy(err, work)) if x) or f"The program ended with code {code_:#x}")
    y = np.fromfile(target, "<f8")
    if len(y) != many:
        raise Wrong(f"The program answered {len(y):,} of {many:,} questions")
    p = np.full((len(ask), len(days.names)), np.nan)
    k = 0
    for i, d in enumerate(ask):  # in the order in which the shares were written
        s = np.flatnonzero(days.pick[d] & (days.row[d] >= 0))
        p[i, s] = y[k:k + len(s)]
        k += len(s)
    return np.where(np.isfinite(p), p, np.nan), out, time.time() - began
