"""The research notebook of the Lab (Nik, 1 Jan 2027): cells of Python that run one after another in one live Python (a Jupyter kernel) on
this PC, with their text, tables and charts under each cell, beside all the tables of the database.

One kernel for each user, started on the first run and kept while the page is open; `hd` is imported in it (tables, backtest, deploy).
Notebooks are saved as .ipynb, so JupyterLab or Visual Studio Code open them too; the default one is lab/examples/gnn_lab.py, written in the
"# %%" cells those editors know. Only root may run code here, as in the rest of the Lab: it runs with this PC's rights."""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger("hedgedelta.research")
HERE = Path(__file__).parent
DEFAULT = HERE / "examples" / "gnn_lab.py"
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_kernels: dict[str, "Kernel"] = {}
_lock = threading.Lock()
LOOK = """
import sys, warnings
from pathlib import Path
sys.path.insert(0, {harness!r})
import hd
hd.say = lambda text: print(str(text), flush=True)  # progress lines read plainly under the cell
warnings.filterwarnings("ignore", message=".*(IProgress|constant; the correlation).*")
hd.ROOT = Path({root!r})
import matplotlib
matplotlib.use("module://matplotlib_inline.backend_inline")
import matplotlib.pyplot as plt
from cycler import cycler
plt.rcParams.update({{"figure.facecolor": "#0a0f24", "axes.facecolor": "#0a0f24", "savefig.facecolor": "#0a0f24", "axes.edgecolor": "#3a4680",
    "axes.labelcolor": "#d3d7f2", "text.color": "#f4f5ff", "xtick.color": "#9fa6cf", "ytick.color": "#9fa6cf", "grid.color": "#2b3566",
    "axes.grid": True, "grid.alpha": .6, "font.size": 10, "axes.titlesize": 12, "axes.titleweight": "bold", "legend.frameon": False,
    "axes.spines.top": False, "axes.spines.right": False, "figure.dpi": 110,
    "axes.prop_cycle": cycler(color=["#ffb38a", "#8ccaff", "#8fe8b8", "#c6a8ff", "#ffe08a", "#ff9fbd", "#a9b8ff", "#7fd6d0"])}})
import pandas as pd
pd.set_option("display.max_rows", 60); pd.set_option("display.max_columns", 40); pd.set_option("display.width", 200)
warnings.filterwarnings("ignore", category=FutureWarning)
"""


def folder(root: Path, user: str | None) -> Path:
    who = re.sub(r"[^A-Za-z0-9_.-]", "_", user or "everyone")[:64]
    return Path(root) / "lab" / "notebooks" / who


def cells_of(text: str) -> list[dict]:
    """The cells of a "# %%" file: code, and markdown written as # comments."""
    out = []
    for part in re.split(r"^# %%", text, flags=re.M):
        if not part.strip():
            continue
        head, _, body = part.partition("\n")
        if "[markdown]" in head:
            out.append({"kind": "markdown", "text": "\n".join(re.sub(r"^# ?", "", x) for x in body.strip("\n").splitlines())})
        else:
            out.append({"kind": "code", "text": body.strip("\n")})
    return out


def to_ipynb(cells: list[dict]) -> dict:
    lines = lambda s: [x + "\n" for x in s.split("\n")[:-1]] + [s.split("\n")[-1]]  # noqa: E731
    return {"nbformat": 4, "nbformat_minor": 5, "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}, "language_info": {"name": "python"}},
            "cells": [{"cell_type": c["kind"], "id": f"c{i}", "metadata": {}, "source": lines(c["text"]), **({"outputs": [], "execution_count": None} if c["kind"] == "code" else {})} for i, c in enumerate(cells)]}


def from_ipynb(nb: dict) -> list[dict]:
    return [{"kind": "markdown" if c.get("cell_type") == "markdown" else "code", "text": "".join(c.get("source") or "")} for c in nb.get("cells", []) if c.get("cell_type") in ("code", "markdown")]


def start(root: Path, user: str | None) -> dict:
    from . import model

    d = folder(root, user)
    mine = sorted(p.stem for p in d.glob("*.ipynb")) if d.exists() else []
    k = _kernels.get(user or "")
    return {"tables": model.tables(root), "default": cells_of(DEFAULT.read_text(encoding="utf-8")), "mine": mine, "folder": str(d),
            "running": bool(k and k.alive()), "deployed": deployed(root)}


def load(root: Path, user: str | None, name: str) -> dict:
    p = folder(root, user) / f"{safe(name)}.ipynb"
    return {"name": p.stem, "cells": from_ipynb(json.loads(p.read_text(encoding="utf-8")))}


def save(root: Path, user: str | None, name: str, cells: list[dict]) -> dict:
    d = folder(root, user)
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{safe(name)}.ipynb"
    p.write_text(json.dumps(to_ipynb([{"kind": c.get("kind", "code"), "text": str(c.get("text", ""))} for c in cells][:400]), indent=1), encoding="utf-8")
    return {"name": p.stem, "file": str(p)}


def safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9 _.-]", "_", name).strip(" .")[:60] or "notebook"


def preview(root: Path, table: str, limit: int = 200) -> dict:
    """The first rows of a table, for the side panel."""
    from .. import build

    con = build.market(root, 10)
    try:
        names = {t.lower(): t for t, in con.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'").fetchall()}
        t = names.get(table.lower())
        if not t:
            raise ValueError(f"There is no table {table}")
        cur = con.execute(f'SELECT * FROM "{t}" LIMIT {int(limit)}')
        cols = [c[0] for c in cur.description]
        rows = [[None if v is None else v if isinstance(v, (int, float, bool)) else str(v) for v in r] for r in cur.fetchall()]
        return {"name": t, "cols": cols, "rows": rows}
    finally:
        con.close()


def deployed(root: Path) -> list[dict]:
    d = Path(root) / "lab" / "deployed"
    out = []
    for p in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            x = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        top = sorted(x.get("ranks", {}).items(), key=lambda kv: -kv[1]["score"])[:10]
        out.append({"name": x.get("name"), "key": x.get("key"), "at": x.get("at"), "month": x.get("month"), "metrics": x.get("metrics"), "params": x.get("params"), "shares": len(x.get("ranks", {})), "top": [t for t, _ in top]})
    return out


def ranks_of(root: Path, ticker: str) -> list[dict]:
    """What each deployed model says of one share: its place from 0 to 100."""
    d = Path(root) / "lab" / "deployed"
    out = []
    for p in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            x = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        r = x.get("ranks", {}).get(ticker)
        if r:
            out.append({"name": x.get("name"), "place": r["place"], "month": x.get("month"), "ic": (x.get("metrics") or {}).get("IC (rank corr.)")})
    return out


class Kernel:
    """One live Python, as Jupyter runs it."""

    def __init__(self, root: Path, user: str | None):
        from jupyter_client import KernelManager

        work = folder(root, user)
        work.mkdir(parents=True, exist_ok=True)
        (Path(root) / "lab" / "deployed").mkdir(parents=True, exist_ok=True)
        self.km = KernelManager(kernel_name="python3")
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(HERE.parents[2]), str(HERE / "harness"), os.environ.get("PYTHONPATH", "")]), "PYTHONUTF8": "1", "MPLBACKEND": "module://matplotlib_inline.backend_inline"}
        self.km.kernel_spec.argv[0] = sys.executable if Path(sys.executable).name.lower().startswith("python") else self.km.kernel_spec.argv[0]
        self.km.start_kernel(cwd=str(work), env=env)
        self.kc = self.km.client()
        self.kc.start_channels()
        self.kc.wait_for_ready(timeout=90)
        self.lock = threading.Lock()
        self.count = 0
        self.run(LOOK.format(harness=str(HERE / "harness"), root=str(Path(root))), lambda x: None, lambda: False, quiet=True)

    def alive(self) -> bool:
        try:
            return self.km.is_alive()
        except Exception:  # noqa: BLE001
            return False

    def run(self, code: str, say, gone, quiet: bool = False) -> None:
        """Run one cell; each output goes to `say` as it comes. Stopped (interrupted) when the page stops waiting."""
        with self.lock:
            mid = self.kc.execute(code, silent=quiet, store_history=not quiet)
            t0 = time.time()
            while True:
                if gone():
                    self.km.interrupt_kernel()
                try:
                    m = self.kc.get_iopub_msg(timeout=0.3)
                except queue.Empty:
                    if not self.alive():
                        say({"out": {"t": "error", "ename": "The kernel stopped", "evalue": "Restart it and run the cells again", "tb": ""}})
                        return
                    continue
                if m.get("parent_header", {}).get("msg_id") != mid:
                    continue
                kind, c = m["msg_type"], m["content"]
                if kind == "status" and c.get("execution_state") == "idle":
                    break
                if quiet:
                    continue
                if kind == "execute_input":
                    self.count = c.get("execution_count") or self.count
                    say({"count": self.count})
                elif kind == "stream":
                    say({"out": {"t": "stream", "name": c["name"], "text": c["text"]}})
                elif kind in ("execute_result", "display_data"):
                    d = c.get("data", {})
                    if "image/png" in d:
                        say({"out": {"t": "png", "data": d["image/png"]}})
                    elif "text/html" in d:
                        say({"out": {"t": "html", "html": d["text/html"][:2_000_000]}})
                    elif "text/plain" in d:
                        say({"out": {"t": "text", "text": d["text/plain"]}})
                elif kind == "error":
                    say({"out": {"t": "error", "ename": c["ename"], "evalue": c["evalue"], "tb": ANSI.sub("", "\n".join(c.get("traceback", [])))}})
                elif kind == "clear_output":
                    say({"clear": True})
            if not quiet:
                say({"done": {"seconds": round(time.time() - t0, 1), "count": self.count}})

    def stop(self) -> None:
        self.km.interrupt_kernel()

    def end(self) -> None:
        try:
            self.kc.stop_channels()
            self.km.shutdown_kernel(now=True)
        except Exception:  # noqa: BLE001
            pass


def kernel(root: Path, user: str | None, fresh: bool = False) -> Kernel:
    with _lock:
        k = _kernels.get(user or "")
        if k and (fresh or not k.alive()):
            k.end()
            k = None
        if k is None:
            k = _kernels[user or ""] = Kernel(root, user)
        return k


def run(root: Path, user: str | None, code: str, say, gone) -> None:
    say({"step": "Starting Python" if not (_kernels.get(user or "") and _kernels[user or ""].alive()) else "Running"})
    kernel(root, user).run(code, say, gone)


def stop(user: str | None) -> dict:
    k = _kernels.get(user or "")
    if k:
        k.stop()
    return {"stopped": bool(k)}


def restart(root: Path, user: str | None) -> dict:
    kernel(root, user, fresh=True)
    return {"restarted": True}


def end_all() -> None:
    for k in list(_kernels.values()):
        k.end()
    _kernels.clear()
