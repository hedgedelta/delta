"""What a user saved: every user has a folder of their own, data/exports/<user>."""
from __future__ import annotations

import os
import shutil
from datetime import datetime
from pathlib import Path

from . import app, auth, system
from .text import num, stamp

KINDS = {".csv": "CSV, opens in Excel", ".xlsx": "Excel", ".parquet": "Parquet, for Python"}
EXCEL_ROWS = 1_048_575


def folder() -> Path:
    p = app.data() / "exports" / ((auth.user or "").strip(".") or "user")
    p.mkdir(parents=True, exist_ok=True)
    return p


def place(name: str) -> Path:
    """`news.csv` goes to the user's own folder; a full path, or one that starts with ./ or ~, stays as it is."""
    p = Path(name).expanduser()
    if not p.is_absolute() and not name.startswith(("./", "../", ".\\", "..\\")):
        p = folder() / p
    p = p.resolve()
    if p.suffix.lower() not in KINDS:
        raise app.Stop("The file name must end in .csv, .xlsx or .parquet.")
    if not p.parent.is_dir():
        raise app.Stop(f"The folder {p.parent} does not exist.")
    return p


def target(name: str, force: bool) -> Path:
    """Where to save. A file that is there already is replaced only after a yes."""
    import sys

    p = place(name)
    if p.exists() and not force:
        if not sys.stdin.isatty():
            raise app.Stop(f"{p} already exists. Choose another name, or add --force to replace it.")
        try:
            yes = input(f"{p.name} already exists. Replace it? (y/N): ").strip().lower() in ("y", "yes")
        except EOFError:
            yes = False
        if not yes:
            raise app.Stop("Nothing saved.")
    return p


def said(n: int, p: Path) -> None:
    app.out.print(f"Saved {num(n)} rows to {p}\n({KINDS[p.suffix.lower()]}" + (", UTF-8" if p.suffix.lower() == ".csv" else "") + ")", soft_wrap=True, markup=False)
    if p.parent == folder():
        app.out.print("Type files to see everything you saved.", style="dim")


def parts(p: Path | None) -> list[Path]:
    """The file that a query writes before it gets its name."""
    return [p.with_name(f".{p.name}.part")] if p else []


def save(con, sql: str, params: list, p: Path) -> None:
    """The result of a query as a file."""
    if p.suffix.lower() == ".xlsx":
        cur = con.execute(sql, params)
        return save_rows([d[0] for d in cur.description], cur.fetchmany(EXCEL_ROWS + 1), p)
    tmp = parts(p)[0]
    try:
        fmt = "FORMAT parquet" if p.suffix.lower() == ".parquet" else "FORMAT csv, HEADER"
        n = con.execute(f"COPY ({sql}\n) TO '{str(tmp).replace(chr(39), chr(39) * 2)}' ({fmt})", params).fetchall()[0][0]
        if p.suffix.lower() == ".csv":
            _mark(tmp)
        system.replace(tmp, p, 0)
    except PermissionError:
        raise app.Stop(f"{p.name} is open in another program. Close it there and try again.") from None
    finally:
        tmp.unlink(missing_ok=True)
    said(n, p)


def _mark(p: Path) -> None:
    """The three bytes by which Excel knows that a CSV is UTF-8; without them ₹ turns into signs."""
    whole = p.with_name(p.name + "2")
    with p.open("rb") as a, whole.open("wb") as b:
        b.write(b"\xef\xbb\xbf")
        shutil.copyfileobj(a, b, 1 << 20)
    whole.replace(p)


def save_rows(cols: list[str], rows: list[tuple], p: Path) -> None:
    """Rows that were worked out here, not by a query."""
    import pandas as pd

    if p.suffix.lower() == ".xlsx":
        if len(rows) > EXCEL_ROWS:
            raise app.Stop("Excel takes about 10 lakh rows at most. Save it as .csv or .parquet instead.")
        import openpyxl

        book = openpyxl.Workbook(write_only=True)
        sheet = book.create_sheet("data")
        sheet.append(cols)
        for r in rows:
            sheet.append([v if v is None or isinstance(v, (int, float, str, bool, datetime)) or hasattr(v, "year") else str(v) for v in r])
        tmp = p.with_name(f".{p.name}.part")
        book.save(tmp)
    else:
        tmp = p.with_name(f".{p.name}.part")
        df = pd.DataFrame(rows, columns=cols)
        df.to_parquet(tmp, index=False) if p.suffix.lower() == ".parquet" else df.to_csv(tmp, index=False, encoding="utf-8-sig")
    try:
        system.replace(tmp, p, 0)
    except PermissionError:
        raise app.Stop(f"{p.name} is open in another program. Close it there and try again.") from None
    finally:
        tmp.unlink(missing_ok=True)
    said(len(rows), p)


def mine() -> list[Path]:
    """Newest first."""
    return sorted((f for f in folder().iterdir() if f.suffix.lower() in KINDS and not f.name.startswith(".")), key=lambda f: f.stat().st_mtime, reverse=True)


def pick(which: str | None) -> Path:
    have = mine()
    if not have:
        raise app.Stop("You have not saved anything yet.")
    if which and which.isdigit() and 1 <= int(which) <= len(have):
        return have[int(which) - 1]
    if hit := next((f for f in have if which and f.name.lower() == which.lower()), None):
        return hit
    raise app.Stop(f"Type the number of a file from 1 to {len(have)}, for example: files show 1" if which else "Which one? For example: files show 1")


def size(n: int) -> str:
    return f"{n / 1e6:,.1f} MB" if n >= 1e6 else f"{max(n // 1000, 1)} KB"


def command(a) -> None:
    """files, files show 2, files open 2, files delete 2"""
    what, which = a.action, a.which
    if what and what not in ("show", "open", "delete"):
        what, which = "show", what  # files 2
    if not what:
        have = mine()
        if not have:
            app.out.print(f"You have not saved anything yet. After any list, s saves it.\nYour folder: {folder()}", soft_wrap=True, markup=False)
            return
        app.show(["#", "File", "Size", "Saved"], [(i, f.name, size(f.stat().st_size), stamp(f.stat().st_mtime)) for i, f in enumerate(have, 1)],
                 end=f"{len(have)} in {folder()}\nfiles show 1   files open 1   files delete 1")
        return
    if which and (several := app.numbers(which, len(mine()))) and len(several) > 1:  # files show 1,3
        have = mine()
        for n in several:
            command(type(a)(action=what or "show", which=str(n) if what != "delete" else have[n - 1].name))  # by name: deleting moves the numbers
        return
    p = pick(which)
    if what == "open":
        system.open_file(p)
        app.out.print(f"Opened {p.name}.", markup=False)
    elif what == "delete":
        try:
            yes = input(f"Delete {p.name}? This cannot be undone. (y/N): ").strip().lower() in ("y", "yes")
        except (EOFError, KeyboardInterrupt):
            yes = False
        if yes:
            p.unlink()
        app.out.print(f"{p.name} deleted." if yes else "Nothing deleted.", markup=False)
    else:
        show(p)


def show(p: Path, rows: int = 20) -> None:
    """The first rows of a saved file."""
    import duckdb

    if p.suffix.lower() == ".xlsx":
        import openpyxl

        book = openpyxl.load_workbook(p, read_only=True)
        got = list(book.worksheets[0].iter_rows(max_row=rows + 1, values_only=True))
        cols, data, total = [str(x) for x in got[0]] if got else [], got[1:], (book.worksheets[0].max_row or 1) - 1
        book.close()
    else:
        read = "read_parquet(?)" if p.suffix.lower() == ".parquet" else "read_csv(?, header = true, all_varchar = true)"
        with duckdb.connect() as con:
            cur = con.execute(f"SELECT * FROM {read} LIMIT {rows}", [os.fspath(p)])
            cols, data = [d[0] for d in cur.description], cur.fetchall()
            total = con.execute(f"SELECT count(*) FROM {read}", [os.fspath(p)]).fetchall()[0][0]
    app.show(cols, data, p.name, f"First {len(data)} of {num(total)} rows. files open shows all of them in Excel." if total > len(data) else f"{num(total)} rows")
