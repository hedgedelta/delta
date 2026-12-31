"""Makes a readable list of the headlines Google News returns: clean titles, one entry per story, no market round-ups."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

COPIES = ("linkedin", "tradingview", "msn", "dailyhunt", "x.com", "facebook", "youtube", "rediff")  # they repeat what others wrote
ROUNDUP = re.compile(r"\bstocks\b|\bstock (picks|market)\b|\bbuzzing\b|\btrade setup\b|\bmarkets? (live|wrap|today|closing|updates?)\b|^(sensex|nifty)\b|^compare\b", re.I)
PLAIN = {"a", "an", "the", "to", "of", "in", "on", "at", "for", "by", "as", "and", "or", "with", "from", "over", "up", "is", "are", "its", "it", "after", "this", "that", "rs", "cr", "crore",
         "via", "what", "how", "why", "should", "you", "your", "new", "says", "say", "will", "be", "more", "than", "ltd", "limited", "inr"}


class Story:
    def __init__(self, when: datetime, ticker: str | None, source: str, title: str, link: str | None, day_only: bool | None = None):
        self.when, self.ticker, self.source, self.title, self.link = when, ticker, source or "unknown source", title, link
        self.day_only = (when.hour, when.minute, when.second) in ((12, 30, 0), (13, 30, 0)) if day_only is None else day_only
        self.also: list[str] = []  # the other papers with the same story

    @property
    def at(self) -> str:
        """Where a paper gives only the day, Google says midnight in California; that is no time worth showing."""
        return f"{self.when:%Y-%m-%d}" if self.day_only else f"{self.when:%Y-%m-%d %H:%M:%S}"


def clean(title: str, sources: set[str]) -> str:
    """Without the ` - Publisher` at the end, also when there are two of them."""
    t = re.sub(r"\s+", " ", title).strip()
    again = True
    while again:
        again = False
        for s in sources:
            if s and re.search(rf"\s[-–—|]\s{re.escape(s)}$", t, re.I):
                t, again = re.sub(rf"\s[-–—|]\s{re.escape(s)}$", "", t, flags=re.I).strip(), True
    if t.endswith("..."):
        return t[:-3].rstrip() + "…"
    # The Economic Times cuts its titles at about 100 characters, in the middle of a word.
    return t + "…" if 98 <= len(t) <= 110 and re.search(r"[A-Za-z]$", t) and len(t.split()[-1]) <= 6 and not t.split()[-1].islower() else t


def words(title: str, names: set[str]) -> set[str]:
    """What a title is about: without small words and the name of the company, plurals as singulars."""
    t = re.sub(r"(?<=\d),(?=\d)", "", re.sub(r"[’']s?\b", "", title.lower())).replace("co-founder", "cofounder")
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9.]+", t) if w not in PLAIN and w not in names and len(w.strip(".")) > 1}


def names_of(name: str, ticker: str) -> list[str]:
    """What a headline may call the company: its name, the first word of it, the ticker, the initials."""
    n = re.sub(r"\s+(limited|ltd\.?)$", "", name, flags=re.I).lower()
    w = [x for x in re.findall(r"[a-z0-9&]+", n)]
    initials = "".join(x[0] for x in w if x not in ("of", "and", "the", "&"))
    return [x for x in dict.fromkeys((n, *(w[:1] if w and len(w[0]) > 3 else [" ".join(w[:2])]), ticker.lower(), initials)) if len(x) > 2]


def tidy(rows: list[tuple], names: dict[str, str], everything: bool = False) -> tuple[list[Story], int, int, int]:
    """(stories, left out as round-ups, left out because they do not name the company, repeats folded in). Rows: when, ticker, source, title, link."""
    sources = {r[2] for r in rows if r[2]}
    stories = [Story(w, t, s, clean(title, sources), link) for w, t, s, title, link in rows]
    if everything:
        return stories, 0, 0, 0
    known = {t: names_of(names.get(t, t), t) for t in {s.ticker for s in stories if s.ticker}}
    keep, rounds, other = [], 0, 0
    for s in stories:
        low = s.title.lower()
        if ROUNDUP.search(s.title):
            rounds += 1
        elif s.ticker and not any(re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", low) for n in known[s.ticker]):
            other += 1
        else:
            keep.append(s)
    groups: list[tuple[list[Story], list[set[str]]]] = []
    for s in sorted(keep, key=lambda s: s.when):
        mine = words(s.title, {w for n in known.get(s.ticker, ()) for w in n.split()})
        for members, bags in groups:
            if members[0].ticker == s.ticker and s.when - members[0].when <= timedelta(hours=36) and any(alike(mine, b) for b in bags):
                members.append(s)
                bags.append(mine)
                break
        else:
            groups.append(([s], [mine]))
    out = []
    for members, _ in groups:
        first = next((m for m in members if not m.source.lower().startswith(COPIES)), members[0])
        first.also = list(dict.fromkeys(m.source for m in members if m is not first))
        out.append(first)
    out.sort(key=lambda s: s.when, reverse=True)
    return out, rounds, other, len(keep) - len(out)


def join(stories: list[Story], feeds: list[dict], names: dict[str, str]) -> list[Story]:
    """These stories and those of the news feeds, newest first. Where both have one, the link straight to the paper wins."""
    out, small = [], {w for t, n in names.items() for x in names_of(n, t) for w in x.split()}
    bags = [words(s.title, small) for s in stories]
    gone: set[int] = set()
    for v in feeds:
        new = Story(v["at"] or v["came"], None, v["source"], v["title"], v["link"], bool(v["at"]) and not v["has_time"])
        new.also, mine = list(v["also"] or []), words(v["title"], small)
        for i, s in enumerate(stories):
            if i not in gone and abs(s.when - new.when) <= timedelta(hours=36) and alike(mine, bags[i]):
                gone.add(i)
                new.also += [x for x in (s.source, *s.also) if x != new.source and x not in new.also]
        out.append(new)
    return sorted([*out, *(s for i, s in enumerate(stories) if i not in gone)], key=lambda s: s.when, reverse=True)


def alike(a: set[str], b: set[str]) -> bool:
    both = len(a & b)
    return both >= 3 and both / min(len(a), len(b)) >= 0.6 or both >= 2 and both / len(a | b) >= 0.45
