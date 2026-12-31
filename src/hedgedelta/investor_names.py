"""One name for each investor. The exchanges write the same one in many ways: RAKESH JHUNJHUNWALA and JHUNJHUNWALA RAKESH, HANS METALS LTD and
HANS METALS LIMITED. Names with exactly the same words, in any order, are one investor here; a name with a word more or less stays another one."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from . import app

SAME = {"LTD": "LIMITED", "PVT": "PRIVATE", "CO": "COMPANY", "CORPN": "CORPORATION", "AND": ""}
_books: dict[Path, tuple[int, dict[str, int]]] = {}
_made: tuple = ()


def tidy(name: str) -> str:
    """In capitals, with one space between the words."""
    return " ".join(str(name or "").upper().split())


def words(name: str) -> list[str]:
    plain = re.sub(r"[^\w]+|_", " ", re.sub(r"['’`]", "", tidy(name)))
    return [w for w in (SAME.get(w, w) for w in re.sub(r"\bL L P\b", "LLP", plain).split()) if w]


def key(name: str) -> str:
    return " ".join(sorted(words(name))) or tidy(name)


def _read(path: Path) -> dict[str, int]:
    """Every name in the deals of this database, and how often."""
    at = path.stat().st_mtime_ns
    if _books.get(path, (0,))[0] != at:
        count: Counter = Counter()
        for n, c in app.query(path, "SELECT client_name, count(*) FROM deals GROUP BY 1", [])[1]:
            count[tidy(n)] += c
        _books[path] = at, dict(count)
    return _books[path][1]


class Book:
    def __init__(self, used: Counter):
        self.spelled: dict[str, list[str]] = {}
        first, last = Counter(), Counter()
        for n in used:
            if n:
                self.spelled.setdefault(key(n), []).append(n)
                if len(w := words(n)) > 1:
                    first[w[0]] += 1
                    last[w[-1]] += 1

        def order(n: str) -> float:
            """How much this looks like the usual order: words that mostly start names at the start, surnames and LIMITED at the end."""
            w = words(n)
            return (first[w[0]] / (first[w[0]] + last[w[0]]) + last[w[-1]] / (first[w[-1]] + last[w[-1]])) if len(w) > 1 else 0.0

        self.names = {k: (v[0] if len(v) == 1 else max(v, key=lambda n: (round(order(n), 6), used[n], -len(n), n))) for k, v in self.spelled.items()}

    def standard(self, name: str) -> str:
        return self.names.get(key(name)) or tidy(name)

    def find(self, text: str) -> list[str]:
        """The standard names that have every one of these words or parts of words."""
        parts = [(w, SAME.get(w, w)) for w in words(text) or [tidy(text)]]
        return [n for k, n in self.names.items() if all(a in k or b in k for a, b in parts)]

    def spellings(self, names: list[str]) -> list[str]:
        """Every way in which the exchanges write these investors."""
        return sorted({x for n in names for x in self.spelled.get(key(n), [tidy(n)])})


def book() -> Book:
    """Of all deals, whatever days are looked at, so that an investor has the same name everywhere."""
    global _made
    at = [(p, p.stat().st_mtime_ns) for p in (app.db_path(), app.data() / "live" / "market.duckdb") if p.exists()]
    if not _made or _made[0] != at:
        _made = at, _saved(at)
    return _made[1]


def _saved(at: list) -> Book:
    """The book as it was last made, from data/_cache, while no database has changed since. Making it takes a second or more."""
    import pickle

    file = app.data() / "_cache" / "investor_names.pickle"
    stamp = [(str(p), t) for p, t in at]
    try:
        with open(file, "rb") as f:
            was, b = pickle.load(f)
        if was == stamp and isinstance(b, Book):
            return b
    except (OSError, EOFError, pickle.UnpicklingError, AttributeError, ValueError, TypeError, ImportError):
        pass
    used: Counter = Counter()
    for path, _ in at:
        used.update(_read(path))
    b = Book(used)
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        part = file.with_suffix(".part")
        with open(part, "wb") as f:
            pickle.dump((stamp, b), f, protocol=pickle.HIGHEST_PROTOCOL)
        part.replace(file)
    except OSError:
        pass
    return b
