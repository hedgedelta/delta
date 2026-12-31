"""The graph in memory: search, the full profile of a name, and everything that ties two names together.

The saved graph (graph.duckdb) is read once. News comes on top while the page is open: each story is a node that is linked to the companies
that it names and, once the local model has read it, to the people and firms in it and the ties that it states."""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb

from . import build, net, ram, reader, who

log = logging.getLogger("hedgedelta.research")
OWN = ("insider", "director", "holds", "group", "loan", "repay", "invest", "guarantee", "funds", "lends", "trade", "pay", "other", "order", "deal", "swap", "pledge", "auditor", "builds", "rates", "says", "dispute")
WORTH = {"group": 3, "director": 3, "insider": 3, "holds": 2.5, "loan": 3, "repay": 3, "invest": 3, "guarantee": 3, "funds": 2.5, "says": 2, "dispute": 2.5, "trade": 2, "order": 2, "other": 1.5, "pay": 1.5, "builds": 1.5, "swap": 1.2, "deal": 0.7, "pledge": 1.5, "lends": 1.2, "auditor": 1, "rates": 0.4, "mentions": 0.8, "names": 1, "filed": 0.6, "meeting": 0.6, "moved": 0.6, "action": 0.6, "around": 0.8}
KIND = {**{k: v[0] for k, v in build.KINDS.items()}, "mentions": "Named in the news", "names": "Named in the text", "says": "Said in the news", "moved": "Strong move", "action": "Dividend, bonus or split", "around": "Within days of it"}
crore = build.crore


_jumps = """WITH r AS (SELECT ticker, date, max(ret) AS ret, max(turnover) AS turnover FROM returns WHERE {who} date > ? AND ret IS NOT NULL AND gap_days < 12 GROUP BY 1, 2),
    m AS (SELECT date, median(ret) AS market FROM {all} GROUP BY 1),
    w AS (SELECT r.*, market, turnover / nullif(median(turnover) OVER p, 0) AS times, stddev(ret) OVER p AS sd FROM r JOIN m USING (date) WINDOW p AS (PARTITION BY ticker ORDER BY date ROWS BETWEEN 60 PRECEDING AND 1 PRECEDING))
    SELECT ticker, date, ret, times, turnover, market FROM w WHERE abs(ret) < 3 AND (abs(ret - market) > greatest(0.05, 2.5 * sd) OR times > 6 AND abs(ret - market) > greatest(0.025, 1.2 * sd))"""
JUMPS, JUMPS_ONE = _jumps.format(who="", all="r"), _jumps.format(who="ticker = ? AND", all="(SELECT date, ret FROM returns WHERE date > ? AND ret IS NOT NULL)")  # a day far outside what is usual for the share


def nice(d) -> str:
    try:
        return f"{date.fromisoformat(str(d)[:10]):%d %b %Y}".lstrip("0")
    except ValueError:
        return str(d or "")


def stories(root: Path, sql: str) -> list[tuple]:
    """Read the news; another part of this program may just be writing it."""
    from .. import press

    for again in range(40):
        try:
            return press.read(root, sql)
        except duckdb.ConnectionException:
            time.sleep(0.1)
    return press.read(root, sql)


class Graph:
    def __init__(self, root: Path):
        self.root, self.lock, self.kept, self.told = Path(root), threading.RLock(), {}, {}
        self.load()

    def about(self, i: int) -> dict:
        """What is known of an entry besides its name. Read once; do not change it."""
        x = self.told.get(i)
        if x is None:
            x = self.told[i] = json.loads(self.nodes[i][4])
        return x

    def keep(self, what: str, i: int, work):
        """A result that holds until the entry gets another link."""
        k, many = (what, i), len(self.near[i])
        got = self.kept.get(k)
        if got and got[0] == many:
            return got[1]
        if len(self.kept) > 2000:
            self.kept.clear()
        out = work()
        self.kept[k] = (many, out)
        return out

    # ---- reading
    def load(self) -> None:
        with duckdb.connect(str(build.path(self.root)), read_only=True) as con:
            nodes = con.execute("SELECT id, key, kind, name, ticker, about FROM nodes ORDER BY id").fetchall()
            edges = con.execute("SELECT a, b, kind, money, first, last, amount, times, label, facts FROM edges").fetchall()
            self.leads = [dict(zip(("id", "kind", "title", "score", "amount", "first", "last", "nodes", "steps", "why", "but"), r)) for r in con.execute("SELECT * FROM leads ORDER BY score DESC").fetchall()]
            self.meta = dict(zip(("made", "market"), con.execute("SELECT made, market FROM meta").fetchone()))
            self.spelled = defaultdict(list)
            for i, s in con.execute("SELECT id, spelling FROM spelled ORDER BY times DESC").fetchall():
                self.spelled[i].append(s)
            self.meetings = defaultdict(list)
            for r in con.execute("SELECT ticker, day, body, starts, ends, present, total, quarter, link FROM meetings ORDER BY day DESC").fetchall():
                self.meetings[r[0]].append(r[1:])
        for x in self.leads:
            x["nodes"], x["steps"] = json.loads(x["nodes"]), json.loads(x["steps"])
        self.names = None
        self.tones: dict = {}  # (story, ticker): (what it tells, effect, why)
        self.nodes = [list(n[1:]) for n in nodes]  # key, kind, name, ticker, about
        self.edges = [list(e) for e in edges]
        self.near: list[list] = [[] for _ in nodes]
        self.at = {n[0]: i for i, n in enumerate(self.nodes)}
        for j, e in enumerate(self.edges):
            self.near[e[0]].append((e[1], j))
            self.near[e[1]].append((e[0], j))
        self.led = defaultdict(list)
        for x in self.leads:
            for i in x["nodes"]:
                self.led[i].append(x["id"])
        self.low = [n[2].lower() for n in self.nodes]
        self.fixed, self.known, self.news = len(self.nodes), set(), {}
        self.h = self.rel = None
        self.tested: dict = {}
        if net.path(self.root).exists():
            import numpy as np

            with np.load(net.path(self.root), allow_pickle=False) as z:
                if str(z["made"]) == self.meta["made"]:
                    self.h, self.rel, self.bias, self.tested = z["h"], z["rel"], z["bias"], json.loads(str(z["result"]))
        self.fresh()
        try:
            self.events()
        except Exception:  # the graph is there without them
            log.exception("events")

    def events(self, days: int = 45) -> int:
        """The strong moves of the last weeks, and dividends, bonuses and splits: each an entry, linked to its company and to the news of those days that names it."""
        con = ram.market(self.root, 5)
        try:
            last = con.execute("SELECT max(date) FROM returns").fetchone()[0]
            jumps = con.execute(f"SELECT * FROM ({JUMPS}) WHERE date > ? AND turnover > 5e7 ORDER BY abs(ret - market) * log10(turnover) DESC LIMIT 900", [last - timedelta(days=430), last - timedelta(days=days)]).fetchall()
            acts = con.execute("SELECT ticker, ex_date, string_agg(DISTINCT subject, '; ') FROM corporate_actions WHERE ex_date > ? GROUP BY 1, 2", [last - timedelta(days=days)]).fetchall()
        finally:
            con.close()
        with self.lock:
            new = []
            for t, day, ret, times, turnover, market in jumps:
                c = self.at.get("c:" + t)
                if c is not None and (key := f"m:{t}:{day}") not in self.at:
                    text = f"{t} {ret:+.1%} on {nice(day)}" + (f", {times:.0f} times the usual trading" if times and times >= 2 else "")
                    n = self._node(key, "move", text, t, {"when": str(day), "ret": ret, "times": times, "market": market, "turnover": turnover})
                    self._link(n, c, "moved", 0, str(day), facts=[[str(day), f"{text}. The market as a whole moved {market:+.1%}", None, "Prices, NSE and BSE", None]])
                    new.append((n, c, day))
            for t, day, subject in acts:
                c = self.at.get("c:" + t)
                if c is not None and (key := f"x:{t}:{day}") not in self.at:
                    n = self._node(key, "action", f"{t}: {subject}"[:160], t, {"when": str(day), "says": subject})
                    self._link(n, c, "action", 0, str(day), facts=[[str(day), f"{subject}, ex-date {nice(day)}", None, "Corporate actions, NSE and BSE", None]])
                    new.append((n, c, day))
            self.recent = getattr(self, "recent", []) + new
            self.tie_news()
        return len(new)

    def tie_news(self) -> None:
        """Link moves and dividends to what was published or filed about the company from three days before to two days after."""
        about = defaultdict(list)
        for i, n in enumerate(self.nodes):
            if n[1] in ("news", "filing", "meeting") and (w := str(self.about(i).get("when") or "")[:10]):
                about[w].append(i)
        for n, c, day in getattr(self, "recent", []):
            have = {o for o, _ in self.near[n]}
            mine = {o for o, _ in self.near[c]}
            for k in range(-3, 3):
                for i in about.get(str(day + timedelta(days=k)), ()):
                    if i in mine and i not in have:
                        self._link(n, i, "around", 0, str(day + timedelta(days=k)), facts=[[str(day + timedelta(days=k)), self.name(i), None, "Published or filed within days of it; that does not prove that it was the cause", self.about(i).get("link")]])

    def jumps(self, t: str, years: int, most: int) -> tuple[list, list]:
        """The strongest days of a share, and the deals, trades, dividends and ratings that it had."""
        con = ram.market(self.root, 5)
        try:
            last = con.execute("SELECT max(date) FROM returns").fetchone()[0]
            got = con.execute(f"SELECT * FROM ({JUMPS_ONE}) WHERE date > ? ORDER BY abs(ret - market) DESC LIMIT {most}", [t, last - timedelta(days=365 * years + 120), last - timedelta(days=365 * years + 120), last - timedelta(days=365 * years)]).fetchall()
            near = []
            if got:
                near = con.execute("""SELECT 'Large deal' AS k, deal_date AS d, client_name || ' ' || lower(side) || ' ' || format('{:,}', quantity) || ' at ' || price AS says, NULL AS link, quantity * price AS v FROM deals WHERE ticker = ? AND quantity * price > 1e7
                    UNION ALL SELECT 'Insider trade', traded_from, person || ' (' || coalesce(category, 'insider') || ') ' || CASE side WHEN 'Buy' THEN 'bought' WHEN 'Sell' THEN 'sold' ELSE lower(coalesce(side, 'dealt')) END, link, value FROM insider_trades WHERE ticker = ? AND value > 1e6 AND category NOT ILIKE '%relative%' AND traded_from IS NOT NULL
                    UNION ALL SELECT 'Dividend, bonus or split', ex_date, any_value(subject), NULL, NULL FROM corporate_actions WHERE ticker = ? GROUP BY ex_date, lower(subject)
                    UNION ALL SELECT 'Credit rating', rated_on, agency || ': ' || coalesce(rating, '') || ' ' || coalesce(action, ''), any_value(link), NULL FROM credit_ratings WHERE ticker = ? GROUP BY 2, 3
""", [t] * 4).fetchall()
        finally:
            con.close()
        return got, near

    def spikes(self, t: str, years: int = 3, most: int = 40) -> list[dict]:
        """The strongest days of a share, each with everything known from the days around it."""
        c = self.at.get("c:" + t)
        got, near = ram.kept.get(self.root, ("jumps", t, years, most), lambda: self.jumps(t, years, most))
        near = [x for x in near if x[2]]  # a trade without a name says nothing
        near += [("Board meeting", date.fromisoformat(d), ("Results of the quarter to " + nice(q) if q else "Board meeting") + (f", {a[:5]} to {(b or '')[:5]}" if a else ""), link, None) for d, body, a, b, _, _, q, link in self.meetings.get(t, []) if body == "Board"]
        with self.lock:
            for o, _ in self.near[c] if c is not None else ():
                kind = self.nodes[o][1]
                if kind in ("news", "filing"):
                    x = self.about(o)
                    if re.match(r"\d{4}-\d\d-\d\d", str(x.get("when"))):
                        near.append(("News" if kind == "news" and x.get("kind") != "filing" else "Filing", date.fromisoformat(x["when"][:10]), self.name(o), x.get("link"), None))
        order = {k: i for i, k in enumerate(("News", "Board meeting", "Filing", "Dividend, bonus or split", "Credit rating", "Insider trade", "Large deal"))}
        out = []
        for _, d, ret, times, turnover, market in got:
            around = sorted((x for x in near if x[1] and -4 <= (x[1] - d).days <= 2), key=lambda x: (order[x[0]], -(x[4] or 0)))
            early = [x for x in near if x[0] == "Insider trade" and x[1] and 1 <= (d - x[1]).days <= 30 and (x[4] or 0) >= 5e6 and (("bought" in x[2]) if ret > 0 else ("sold" in x[2]))]
            why = [{"kind": k, "at": str(w), "text": says, "link": link, "amount": v} for k, w, says, link, v in around[:10]]
            out.append({"day": str(d), "ret": ret, "times": times, "turnover": turnover, "market": market, "around": why, "early": [{"at": str(x[1]), "text": x[2], "amount": x[4], "link": x[3]} for x in early[:4]]})
        return sorted(out, key=lambda x: x["day"], reverse=True)

    def _node(self, key, kind, name, ticker=None, about=None) -> int:
        i = self.at.get(key)
        if i is None:
            i = self.at[key] = len(self.nodes)
            self.nodes.append([key, kind, name, ticker, json.dumps(about or {}, default=str)])
            self.near.append([])
            self.low.append(name.lower())
        return i

    def _link(self, a, b, kind, money=0, last=None, amount=None, label=None, facts=()) -> None:
        if a == b:
            return
        self.edges.append([a, b, kind, money, last, last, amount, 1, label, json.dumps(facts, default=str)])
        self.near[a].append((b, len(self.edges) - 1))
        self.near[b].append((a, len(self.edges) - 1))

    def fresh(self) -> int:
        """Take in the news and what the model has read since the last time. How many stories are new."""
        try:
            rows = stories(self.root, "SELECT news_id, source, kind, title, summary, url, coalesce(published_at, fetched_at) FROM news")
            tags = defaultdict(list)
            for i, t in stories(self.root, "SELECT news_id, ticker FROM news_companies"):
                tags[i].append(t)
        except Exception as e:  # noqa: BLE001 - no news yet
            log.info("news: %s", e)
            rows, tags = [], {}
        read, new = reader.done(self.root), 0
        try:
            from .. import names

            self.names = names.known(self.root)
        except Exception as e:  # noqa: BLE001 - asked again for each name
            log.info("names: %s", e)
        with self.lock:
            for i, source, kind, title, summary, url, at in rows:
                key = "n:" + i
                if key not in self.at:
                    new += 1
                    self.stale = True
                n = self._node(key, "news", title, None, {"source": source, "kind": kind, "when": str(at)[:16], "link": url, "says": (summary or "")[:600]})
                for t in tags.get(i, ()):
                    c = self.at.get("c:" + t)
                    if c is not None and (key, t) not in self.known:
                        self.known.add((key, t))
                        self._link(n, c, "mentions", 0, str(at)[:10], facts=[[str(at)[:10], title, None, source, url]])
                if key in read and (key, "read") not in self.known:
                    self.known.add((key, "read"))
                    self._read(n, read[key], str(at)[:10], title, source, url)
            for key, found in read.items():
                if key.startswith("d:") and key in self.at and (key, "read") not in self.known:
                    self.known.add((key, "read"))
                    about = self.about(self.at[key])
                    self._read(self.at[key], found, str(about.get("when"))[:10], self.nodes[self.at[key]][2], "Filing with the exchange", about.get("link"))
        if getattr(self, "stale", False) and hasattr(self, "recent"):
            with self.lock:
                self.tie_news()
            self.stale = False
        return new

    def named(self, name: str, kind: str | None = None) -> int:
        """The entry that a name in a text means; a new one if there is none."""
        from .. import names

        if kind != "person":
            try:
                known = self.names or names.known(self.root)
                got = known.find(name, name)
                # SpiceJet is too little traded to be found by one word, but it is the whole name; TCS alone is no headline. Meta is not Meta Infotech.
                one = known.full(name) or (name.isupper() and (known.by.get((name.lower(),)) or (None,))[0])
                got = got or ({one: name} if one else {})
            except Exception:  # noqa: BLE001
                got = {}
            if len(got) == 1 and (i := self.at.get("c:" + next(iter(got)))) is not None and len(name.split()) <= 6:
                return i
        x = who.look(name)
        if x:
            for k in (f"{x[0]}:{x[1]}", f"{'f' if x[0] == 'p' else 'p'}:{x[1]}"):
                if k in self.at:
                    return self.at[k]
        return self._node(f"{'p' if kind == 'person' else 'f'}:{x[1] if x else name.upper()}", "person" if kind == "person" else "firm", name)

    def _read(self, n: int, found: dict, at: str, title: str, source: str, url) -> None:
        ids = {}
        for name, kind in found.get("names", []):
            i = ids[name] = self.named(name, kind)
            if not any(o == i for o, _ in self.near[n]):
                self._link(n, i, "names", 0, at, facts=[[at, title, None, source, url]])
        for a, k, b, amount in found.get("links", []):
            if a in ids and b in ids and k in reader.SAYS:
                self._link(ids[a], ids[b], "says", reader.SAYS[k][1], at, None, k, [[at, reader.SAYS[k][0].format(a=a, b=b) + (f" ({amount})" if amount else "") + f". Read by the local AI in: {title}", None, source, url]])

    # ---- telling
    def node(self, i: int) -> dict:
        key, kind, name, ticker, about = self.nodes[i]
        about = self.about(i)
        if kind == "news" and key in self.mood:
            about = {**about, "tone": self.mood[key]}
        return {"id": i, "kind": kind, "name": name, "ticker": ticker, "links": len(self.near[i]), "leads": len(self.led.get(i, ())), "about": {k: v for k, v in about.items() if v not in (None, "")}}

    @property
    def mood(self) -> dict[str, int]:
        """{story: 1 good, -1 bad} for the companies in it, of stories that tell of an event."""
        if getattr(self, "_mood", (None,))[0] != len(self.tones):
            sums: dict[str, int] = {}
            for (key, _), (tells, effect, _) in list(self.tones.items()):
                if tells == "event" and effect:
                    sums[key] = sums.get(key, 0) + effect
            self._mood = (len(self.tones), {k: 1 if v > 0 else -1 for k, v in sums.items() if v})
        return self._mood[1]

    def name(self, i: int) -> str:
        return self.nodes[i][2]

    def edge(self, j: int) -> dict:
        a, b, kind, money, first, last, amount, times, label, facts = self.edges[j]
        return {"id": j, "a": a, "b": b, "kind": kind, "says": KIND.get(kind, kind), "money": money, "first": first, "last": last, "amount": amount, "times": times, "label": label, "facts": [dict(zip(("at", "text", "amount", "source", "link"), f)) for f in json.loads(facts)]}

    def line(self, j: int) -> str:
        """One link in words."""
        a, b, kind, money, first, last, amount, times, label, _ = self.edges[j]
        x, y = self.name(a), self.name(b)
        what = {"says": reader.SAYS.get(label, ("{a} and {b}",))[0].format(a=x, b=y), "mentions": f"the news names {y}", "moved": x, "action": x, "around": f"{x}; within days of it: {y}", "names": f"the text names {y}"}.get(kind) or f"{x} and {y}: {label or KIND.get(kind, kind)}"
        if kind in ("director", "insider"):
            what = f"{x}: {label or KIND[kind]} of {y}"
        elif kind == "auditor":
            what = f"{x} audits {y}"
        elif kind == "rates":
            what = f"{x} rates {y}: {label}"
        elif money and kind != "says":
            g, t = (x, y) if money > 0 else (y, x)
            what = f"{KIND.get(kind, kind)}, money from {g} to {t}" + (f": {label}" if label else "")
        return what + (f", {crore(amount)}" if amount else "") + (f" in {times} entries" if times > 1 else "") + (f", last {nice(last)}" if last else "")

    def search(self, q: str, most: int = 12, kinds=None) -> list[dict]:
        q = re.sub(r"\s+", " ", q).strip().lower()
        if not q:
            return []
        words, hits = [w for w in re.split(r"[^\w&]+", q) if w], []
        with self.lock:
            top = self.at.get("c:" + q.upper())
            low, rare = self.low, max(words, key=len, default="")
            for i in [i for i, s in enumerate(low) if rare in s]:
                s = low[i]
                if all(w in s for w in words):
                    kind = self.nodes[i][1]
                    if kinds and kind not in kinds:
                        continue
                    whole = set(re.split(r"[^\w&]+", s))
                    v = (6 if s == q else 0) + (3 if s.startswith(q) else 0) + 2 * sum(w in whole for w in words) / len(words) - len(s) / 60 + math.log1p(len(self.near[i])) * 0.6 + {"company": 2, "person": 0.5, "firm": 0.5, "project": 0, "news": -4, "filing": -5, "meeting": -5, "move": -5, "action": -5}[kind]
                    hits.append((v, i))
            if top is not None and (not kinds or "company" in kinds):
                hits.append((99, top))
            if not hits:
                hits = self.like(q, kinds)
            seen, out = set(), []
            for _, i in sorted(hits, reverse=True):
                if i not in seen:
                    seen.add(i)
                    out.append(self.node(i))
                if len(out) >= most:
                    break
        return out

    def like(self, q: str, kinds=None) -> list:
        """For a name typed wrong: names that share most groups of three letters."""
        tri = lambda s: {s[i:i + 3] for i in range(len(s) - 2)}  # noqa: E731
        want = tri(f" {q} ")
        out = []
        for i, s in enumerate(self.low[:self.fixed]):
            if self.nodes[i][1] in (kinds or ("company", "firm", "person")) and abs(len(s) - len(q)) < 25:
                got = tri(f" {s} ")
                both = len(want & got)
                if both * 2 > len(want):
                    out.append((both / len(want | got) * 10 + 0.1 * math.log1p(len(self.near[i])), i))
        return sorted(out, reverse=True)[:12]

    def around(self, i: int, most: int = 70, kinds=None) -> dict:
        """The part of the graph next to one entry: the closest first, and the links between them."""
        with self.lock:
            by: dict[int, float] = defaultdict(float)
            groups: Counter = Counter()
            for o, j in self.near[i]:
                e = self.edges[j]
                if not kinds or e[2] in kinds:
                    by[o] += self.weight(j)
            keep = []
            for o, _ in sorted(by.items(), key=lambda x: -x[1]):
                k = self.nodes[o][1]
                if groups[k] < (most * 0.45 if k not in ("filing", "meeting", "news", "move", "action") else most * 0.18):
                    groups[k] += 1
                    keep.append(o)
                if len(keep) >= most:
                    break
            return self.part([i, *keep], len(by))

    def weight(self, j: int) -> float:
        _, _, kind, _, _, last, amount, times, _, _ = self.edges[j]
        try:
            age = max(0, (datetime.now().date() - date.fromisoformat(last[:10])).days / 365) if last else 5
        except ValueError:
            age = 5
        return WORTH.get(kind, 1) * (0.25 + math.exp(-age / 3)) * (1 + 0.25 * math.log10(1 + (amount or 0) / 1e7)) * (1 + 0.1 * math.log1p(times))

    def part(self, ids: list[int], total: int | None = None) -> dict:
        inside, links = set(ids), {}
        for a in ids:
            for b, j in self.near[a]:
                if b in inside:
                    links[j] = None
        return {"nodes": [self.node(i) for i in dict.fromkeys(ids)], "links": [self.edge(j) for j in list(links)[:900]], "total": total}

    def home(self, most: int = 110) -> dict:
        """The latest news with whom it names."""
        with self.lock:
            stories = sorted((i for i in range(self.fixed, len(self.nodes)) if self.nodes[i][1] == "news" and self.near[i]), key=lambda i: self.about(i).get("when") or "", reverse=True)
            press_, other = ([i for i in stories if (self.about(i).get("kind") == "filing") == f] for f in (False, True))
            ids: dict[int, None] = {}
            for i in [*press_[:most], *other[:most // 3]]:
                ids[i] = None
                for o, _ in self.near[i][:6]:
                    ids[o] = None
                    if self.nodes[o][1] == "company":
                        for p, _ in self.near[o][-6:]:
                            if self.nodes[p][1] in ("move", "action"):
                                ids[p] = None
                if len(ids) > most * 2:
                    break
            return self.part(list(ids))

    # ---- one name
    def profile(self, i: int) -> dict:
        with self.lock:
            me, groups = self.node(i), defaultdict(list)
            for o, j in sorted(self.near[i], key=lambda x: -self.weight(x[1])):
                k = self.edges[j][2]
                if len(groups[k]) < 60:
                    groups[k].append({"other": self.node(o), **self.edge(j)})
            count = Counter(self.edges[j][2] for _, j in self.near[i])
            out = {"node": me, "spelled": self.spelled.get(i, [])[:8], "groups": [{"kind": k, "says": KIND.get(k, k), "count": count[k], "links": v} for k, v in sorted(groups.items(), key=lambda x: -WORTH.get(x[0], 1))], "leads": [self.leads[k] for k in self.led.get(i, [])[:20]], "similar": self.keep("similar", i, lambda: self.similar(i)), "missing": self.keep("missing", i, lambda: self.missing(i))}
            t = me["ticker"] if me["kind"] == "company" else None
            if t:
                out["meetings"] = [self.meeting(t, x) for x in self.meetings.get(t, [])[:60]]
        if t:  # the database is asked while nobody waits for the graph
            try:
                out["spikes"] = self.spikes(t)
            except Exception:  # noqa: BLE001
                log.exception("spikes")
        out["facts"] = self.facts(i, t)
        return out

    @staticmethod
    def meeting(t: str, x) -> dict:
        day, body, starts, ends, present, total, quarter, link = x
        return {"ticker": t, "day": day, "body": body, "starts": (starts or "")[:5], "ends": (ends or "")[:5], "present": None if present != present or present is None else int(present), "total": None if total != total or total is None else int(total), "quarter": quarter, "link": link}

    def facts(self, i: int, t: str | None) -> dict:
        """Straight from the database: the numbers of a company, or the trades of a person or firm."""
        try:
            con = ram.market(self.root, 5)
        except Exception as e:  # noqa: BLE001
            return {"busy": str(e)[:200]}
        try:
            ask = lambda sql, *a: [dict(zip([d[0] for d in c.description], r)) for c in [con.execute(sql, list(a))] for r in c.fetchall()]  # noqa: E731
            if t:
                return {"now": (ask("SELECT close, date, ret_1d, ret_1m, ret_1y, market_cap, pe, promoter_pct, revenue_12m, net_profit_12m, results_to, sector FROM latest WHERE ticker = ?", t) or [None])[0],
                        "trades": ask("SELECT traded_from AS at, person AS who, category AS as_, side, quantity, value, mode, link FROM insider_trades WHERE ticker = ? ORDER BY traded_from DESC LIMIT 40", t), "deals": ask("SELECT deal_date AS at, client_name AS who, deal_type AS as_, side, quantity, quantity * price AS value, exchange AS mode FROM deals WHERE ticker = ? ORDER BY deal_date DESC, value DESC LIMIT 40", t),
                        "ratings": ask("SELECT rated_on AS at, agency, rating, outlook, action, link FROM credit_ratings WHERE ticker = ? ORDER BY rated_on DESC LIMIT 15", t), "actions": ask("SELECT ex_date AS at, subject FROM corporate_actions WHERE ticker = ? ORDER BY ex_date DESC LIMIT 12", t)}
            n = self.spelled.get(i, [])[:12]
            if not n or self.nodes[i][1] not in ("person", "firm"):
                return {}
            only = self.nodes[i][0].partition("@")[2]  # a name that several people have: only the company of this one
            here = "AND ticker = ?" if only else ""
            more = [only] if only else []
            return {"trades": ask(f"SELECT traded_from AS at, ticker AS who, category AS as_, side, quantity, value, mode, link FROM insider_trades WHERE person IN (SELECT unnest(?)) {here} AND category NOT ILIKE '%relative%' ORDER BY traded_from DESC LIMIT 60", n, *more), "deals": ask(f"SELECT deal_date AS at, ticker AS who, deal_type AS as_, side, quantity, quantity * price AS value, exchange AS mode FROM deals WHERE client_name IN (SELECT unnest(?)) {here} ORDER BY deal_date DESC LIMIT 60", n, *more)}
        except Exception as e:  # noqa: BLE001
            log.exception("facts")
            return {"busy": str(e)[:200]}
        finally:
            con.close()

    # ---- the graph network
    def similar(self, i: int, most: int = 8) -> list[dict]:
        """Entries of the same kind that stand in a similar place of the graph."""
        if self.h is None or i >= len(self.h) or len(self.near[i]) < 3:
            return []
        import numpy as np

        if not hasattr(self, "unit") or self.unit[0] is not self.h:
            self.unit = (self.h, self.h / (np.linalg.norm(self.h, axis=1, keepdims=True) + 1e-6), np.array([n[1] for n in self.nodes[:self.fixed]]), np.array([len(x) for x in self.near[:self.fixed]]))
        _, u, kinds, many = self.unit
        s = u @ u[i]
        s[(kinds != self.nodes[i][1]) | (many < 3)] = -1
        s[i] = -1
        return [{**self.node(int(k)), "score": round(float(s[k]), 3)} for k in np.argsort(-s)[:most] if s[k] > 0.3]

    def tie(self, a: int, b: int) -> dict | None:
        """How likely the network finds a link between two entries: for each kind the share of random pairs of the same sort that score lower."""
        if self.h is None or max(a, b) >= len(self.h):
            return None
        import numpy as np

        rng = np.random.default_rng(3)
        if not hasattr(self, "sort"):
            self.sort = defaultdict(list)
            for i in range(self.fixed):
                if len(self.near[i]) >= 3:
                    self.sort[self.nodes[i][1]].append(i)
        x, y = (rng.choice(self.sort[self.nodes[i][1]] or [i], 4000) for i in (a, b))
        best = None
        for f, name in enumerate(net.NAMES):
            for p, q, r, s in ((a, b, x, y), (b, a, y, x)):
                v = float((self.h[p] * self.rel[f] * self.h[q]).sum())
                higher = float(((self.h[r] * self.rel[f] * self.h[s]).sum(1) < v).mean())
                if name in ("group", "loan or investment", "business", "director", "holding", "insider") and (best is None or higher > best["above"]):
                    best = {"kind": name, "above": higher}
        return best

    def missing(self, i: int, most: int = 6) -> list[dict]:
        """Ties that the network would expect here and that no filing shows."""
        if self.h is None or i >= len(self.h) or len(self.near[i]) < 5:
            return []
        import numpy as np

        have, two = {o for o, _ in self.near[i]} | {i}, Counter()
        for o in have - {i}:
            if len(self.near[o]) < 300:
                two.update({p for p, _ in self.near[o] if p < len(self.h) and p not in have and self.nodes[p][1] in ("company", "firm", "person")})
        if not two:
            return []
        ids = np.array([p for p, _ in two.most_common(3000)])
        s = np.max([(self.h[i] * self.rel[f] * self.h[ids]).sum(1) + self.bias[f, 0] for f in (0, 1, 2, 3, 4, 5)], axis=0)
        out = []
        for k in np.argsort(-s)[:most]:
            p = int(ids[k])
            mid = max((o for o in have if any(q == p for q, _ in self.near[o]) and o != i), key=lambda o: 1 / (2 + len(self.near[o])), default=None)
            out.append({**self.node(p), "via": self.name(mid) if mid is not None else None, "score": round(float(1 / (1 + np.exp(-s[k]))), 2)})
        return out

    # ---- two names
    def between(self, a: int, b: int, told=lambda text: None) -> dict:
        """Everything that ties two entries together, each with its evidence, and what was looked for and not found."""
        with self.lock:
            A, B, dots, no = self.node(a), self.node(b), [], []
            add = lambda group, text, worth, ids=(), links=(), sources=(): dots.append({"group": group, "text": text, "worth": worth, "nodes": list(ids), "links": list(links), "sources": list(sources)})  # noqa: E731
            quote = lambda j: [f for f in self.edge(j)["facts"][:3]]  # noqa: E731
            told("Direct links")
            direct = [j for o, j in self.near[a] if o == b]
            for j in sorted(direct, key=lambda j: -self.weight(j)):
                add("Direct", self.line(j), 10 + self.weight(j), [a, b], [j], quote(j))
            if not direct:
                no.append("no direct link in any filing, deal or story")
            told("People and firms they share")
            na, nb = defaultdict(list), defaultdict(list)
            for me, n in ((a, na), (b, nb)):
                for o, j in self.near[me]:
                    n[o].append(j)
            shared = [o for o in na if o in nb and o not in (a, b)]
            traders = [o for o in shared if self.nodes[o][1] in ("firm", "person") and all(self.edges[j][2] in ("deal", "swap") for j in na[o] + nb[o])]
            if traders:
                traders.sort(key=lambda o: len(self.near[o]))
                add("Shared traders", f"{len(traders)} names had large deals in both at some time, among them {', '.join(self.name(o) for o in traders[:6])}. Funds and trading firms deal in hundreds of shares, so this alone says little.", 1.5, [a, *traders[:6], b], [], quote(na[traders[0]][0])[:2] + quote(nb[traders[0]][0])[:2])
            for o in sorted(set(shared) - set(traders), key=lambda o: -self.via(o, na[o], nb[o]))[:60]:
                x, y = max(na[o], key=self.weight), max(nb[o], key=self.weight)
                group = "In one story" if self.nodes[o][1] == "news" else "Shared person" if self.nodes[o][1] == "person" else "Shared project" if self.nodes[o][1] == "project" else "Shared firm"
                add(group, f"{self.name(o)}: {self.line(x)}; and {self.line(y)}" if group != "In one story" else f"Both are named in: {self.name(o)}", 4 + 6 * self.via(o, na[o], nb[o]), [a, o, b], [*na[o][:3], *nb[o][:3]], quote(x)[:2] + quote(y)[:2])
            if not shared:
                no.append("nobody and nothing that is linked to both")
            told("Longer ways")
            ways = self.ways(a, b, set(shared))
            for p in ways:
                add("Over several steps", "; then ".join(self.line(j) for _, j in p["steps"]), 3 * p["worth"], p["nodes"], [j for _, j in p["steps"]], [f for _, j in p["steps"] for f in quote(j)[:1]])
            if not ways and not shared and not direct:
                no.append("no way over up to four steps either")
            told("Leads")
            for k in sorted(set(self.led.get(a, ())) & set(self.led.get(b, ()))):
                x = self.leads[k]
                add("Pattern", f"{x['title']}. {x['why']} {x['but']}", 12, x["nodes"], [], [{"at": s["last"], "text": s["text"], "amount": s["amount"], "source": s["source"], "link": s["link"]} for s in x["steps"]])
            tie = self.tie(a, b)
        told("Board meetings")
        self.met(a, b, shared, add, no)
        told("Trades and prices")
        self.moves(a, b, shared, add, no)
        if tie and tie["above"] > 0.97 and not direct:
            add("Hidden", f"The graph network sees no filed link, but places the two so close that a tie of the kind '{tie['kind']}' would fit better than for {tie['above']:.1%} of random pairs. This is a guess from the shape of the graph.", 5, [a, b])
        elif tie and not direct:
            no.append(f"the graph network finds nothing unusual (closer than {tie['above']:.0%} of random pairs)")
        dots.sort(key=lambda d: -d["worth"])
        ids = dict.fromkeys([a, b])
        for d in dots[:40]:
            ids.update(dict.fromkeys(d["nodes"]))
        with self.lock:
            return {"a": A, "b": B, "dots": dots, "not_found": no, "graph": self.part(list(ids)[:120]), "tie": tie}

    def via(self, o: int, x: list, y: list) -> float:
        """How much it says that two names share this one: little for a bank or a rating agency that has links to everybody."""
        return (max(map(self.weight, x)) * max(map(self.weight, y))) ** 0.5 / math.log2(3 + len(self.near[o])) if x and y else 0

    def ways(self, a: int, b: int, skip: set, most: int = 14) -> list[dict]:
        """Ways over three or four links that do not run over hubs."""
        def next_to(i, limit):
            best: dict[int, tuple] = {}
            for o, j in self.near[i]:
                if o in (a, b) or o in skip or len(self.near[o]) > 400 or self.edges[j][2] in ("rates", "filed", "meeting", "moved", "action", "around"):
                    continue
                w = self.weight(j) / math.log2(3 + len(self.near[o]))
                if o not in best or best[o][0] < w:
                    best[o] = (w, j)
            return dict(sorted(best.items(), key=lambda x: -x[1][0])[:limit])

        A, B, out = next_to(a, 500), next_to(b, 500), []
        for x, (w1, j1) in A.items():
            for y, j in self.near[x]:
                if y in B and y != x and self.edges[j][2] not in ("rates",):
                    out.append(((w1 * self.weight(j) * B[y][0]) ** (1 / 3), [a, x, y, b], [j1, j, B[y][1]]))
        if len(out) < 6:
            mid: dict[int, tuple] = {}
            for x, (w, j) in list(A.items())[:150]:
                for m, (w2, j2) in next_to(x, 60).items():
                    if m not in mid or mid[m][0] < w * w2:
                        mid[m] = (w * w2, x, j, j2)
            for y, (w, j) in list(B.items())[:150]:
                for m, (w2, j2) in next_to(y, 60).items():
                    if m in mid and mid[m][1] != y and m not in (a, b):
                        v, x, p, q = mid[m]
                        out.append(((v * w * w2) ** 0.25 * 0.7, [a, x, m, y, b], [p, q, j2, j]))
        used, kept = Counter(), []
        for w, nodes, links in sorted(out, key=lambda x: -x[0]):
            if max(used[i] for i in nodes[1:-1]) < 2:
                used.update(nodes[1:-1])
                kept.append({"worth": w, "nodes": nodes, "steps": list(zip(nodes[1:], links))})
            if len(kept) >= most:
                break
        return kept

    def met(self, a: int, b: int, shared: list[int], add, no: list) -> None:
        """What the board meetings of two companies have in common."""
        ta, tb = (self.nodes[i][3] if self.nodes[i][1] == "company" else None for i in (a, b))
        if not ta or not tb:
            return
        A, B = ({x[0]: x for x in self.meetings.get(t, []) if x[1] == "Board"} for t in (ta, tb))
        if not A or not B:
            no.append("board meetings could not be compared, because they are not known for both")
            return
        same = sorted(set(A) & set(B), reverse=True)
        def seat(i, o):
            """(first day, last day) on the board, or None."""
            e = [self.edges[j] for p, j in self.near[i] if p == o and self.edges[j][2] == "director"]
            return (min((x[4] or "9999" for x in e), default="9999"), max((x[5] or "" for x in e), default=""), any("ormer" in (x[8] or "") for x in e)) if e else None

        for i in shared:
            if self.nodes[i][1] != "person" or not (x := seat(i, a)) or not (y := seat(i, b)):
                continue
            start, end = max(x[0], y[0]), min(x[1] if x[2] else "9999", y[1] if y[2] else "9999")
            days = [d for d in same if start <= d <= end]
            now = not x[2] and not y[2]
            text = f"{self.name(i)} {'sits' if now else 'sat'} on both boards" + (f", since {nice(start)}" if start < "9999" and now else "")
            if days:
                clash = [d for d in days if A[d][2] and B[d][2] and A[d][2][:5] < (B[d][3] or "24") and B[d][2][:5] < (A[d][3] or "24")]
                text += f". In the meetings known here, the two boards met on the same day {len(days)} {'time' if len(days) == 1 else 'times'} while this person sat on both, last on {nice(days[0])}"
                text += f"; on {nice(clash[0])} the filed times even overlap ({A[clash[0]][2][:5]} to {(A[clash[0]][3] or '')[:5]} and {B[clash[0]][2][:5]} to {(B[clash[0]][3] or '')[:5]})" if clash else ""
            add("Board meetings", text + ".", 11, [a, i, b], [], [{"at": d, "text": f"Board meetings of {ta} and {tb}", "amount": None, "source": "Governance reports and results", "link": A[d][7] or B[d][7]} for d in days[:3]])
        if same:
            others = [len(set(A) & {x[0] for x in v if x[1] == "Board"}) / max(1, sum(x[1] == "Board" for x in v)) for t, v in self.meetings.items() if t not in (ta, tb) and sum(x[1] == "Board" for x in v) >= 5]
            mine = len(same) / len(B)
            rank = sum(x < mine for x in others) / max(len(others), 1)
            text = f"The boards met on the same day {len(same)} {'time' if len(same) == 1 else 'times'} ({len(A)} and {len(B)} meetings are known), last on {nice(same[0])}. "
            text += ("That is a larger share than for nearly every other company" if rank > 0.99 else f"That is a larger share than for {rank:.0%} of other companies") + (", so their calendars may be set together." if rank > 0.97 and len(same) >= 4 else "; many boards meet on the same days for the results.")
            add("Board meetings", text, 6 if rank > 0.97 and len(same) >= 4 else 0.6, [a, b], [], [{"at": d, "text": f"{ta} {A[d][2][:5] if A[d][2] else ''}, {tb} {B[d][2][:5] if B[d][2] else ''}", "amount": None, "source": "Governance reports and results", "link": A[d][7] or B[d][7]} for d in same[:4]])
        else:
            no.append("the two boards never met on the same day")

    def moves(self, a: int, b: int, shared: list[int], add, no: list) -> None:
        """The same traders in both shares within days, and prices that move together."""
        ta, tb = (self.nodes[i][3] if self.nodes[i][1] == "company" else None for i in (a, b))
        if not ta or not tb:
            return
        try:
            con = ram.market(self.root, 5)
        except Exception as e:  # noqa: BLE001
            no.append(f"trades could not be compared now: {str(e)[:80]}")
            return
        try:
            rows = con.execute("""WITH d AS (SELECT client_name AS w, ticker, deal_date AS day, side, sum(quantity * price) AS v FROM deals WHERE ticker IN (?, ?) GROUP BY ALL), n AS (SELECT client_name AS w, count(DISTINCT ticker) AS many FROM deals WHERE client_name IN (SELECT w FROM d GROUP BY w HAVING count(DISTINCT ticker) = 2) GROUP BY 1)
                SELECT x.w, x.day, x.side, x.v, y.day, y.side, y.v, many FROM d x JOIN d y ON x.w = y.w AND x.ticker = ? AND y.ticker = ? AND abs(x.day - y.day) <= 5 JOIN n ON n.w = x.w WHERE many <= 60 ORDER BY many, least(x.v, y.v) DESC LIMIT 200""", [ta, tb, ta, tb]).fetchall()
            by = defaultdict(list)
            for r in rows:
                by[r[0]].append(r)
            for w, rs in list(by.items())[:8]:
                _, d1, s1, v1, d2, s2, v2, many = rs[0]
                add("Trades", f"{who.shown(w)} dealt in both within {abs((d1 - d2).days)} days: {'bought' if s1 == 'BUY' else 'sold'} {ta} for {crore(v1)} on {nice(d1)} and {'bought' if s2 == 'BUY' else 'sold'} {tb} for {crore(v2)} on {nice(d2)}" + (f"; {len(rs)} such pairs of deals" if len(rs) > 1 else "") + f". This name dealt in {many} shares in all.", 2 + 8 / math.log2(2 + many), [a, b], [], [{"at": str(d1), "text": "Bulk and block deals", "amount": v1, "source": "NSE and BSE", "link": None}])
            if not by:
                no.append("no trader with large deals in both shares within five days")
            for person, n1, n2, l1, l2 in con.execute("""SELECT person, count(*) FILTER (ticker = ?), count(*) FILTER (ticker = ?), max(traded_from) FILTER (ticker = ?), max(traded_from) FILTER (ticker = ?) FROM insider_trades WHERE ticker IN (?, ?) AND category NOT ILIKE '%relative%' GROUP BY 1 HAVING count(DISTINCT ticker) = 2 ORDER BY 2 + 3 DESC LIMIT 8""", [ta, tb, ta, tb, ta, tb]).fetchall():
                add("Trades", f"{who.shown(person)} is an insider with disclosed trades in both: {n1} in {ta}, last {nice(l1)}, and {n2} in {tb}, last {nice(l2)}.", 7, [a, b], [], [{"at": str(max(l1, l2)), "text": "Insider disclosures", "amount": None, "source": "NSE and BSE", "link": None}])
            for agency, day, r1, r2 in con.execute("""SELECT x.agency, x.rated_on, any_value(x.rating), any_value(y.rating) FROM credit_ratings x JOIN credit_ratings y ON x.agency = y.agency AND x.rated_on = y.rated_on WHERE x.ticker = ? AND y.ticker = ? GROUP BY 1, 2 ORDER BY 2 DESC LIMIT 3""", [ta, tb]).fetchall():
                add("Ratings", f"{agency} rated both on {nice(day)}: {r1} and {r2}. Agencies often do so for companies that they treat as one group.", 3, [a, b], [], [{"at": str(day), "text": "Credit ratings", "amount": None, "source": "Credit rating", "link": None}])
            c = self.together(con, ta, tb)
            if c:
                text = f"Over the last year the daily moves of the two shares, without the move of the whole market, have a correlation of {c[0]:+.2f}. For {ta}, that is closer than {c[1]:.1%} of all shares."
                add("Prices", text, 6 if c[1] > 0.995 and c[0] > 0.3 else 2 if c[1] > 0.97 else 0.5, [a, b], [], [{"at": None, "text": "Worked out from the daily prices of delta", "amount": None, "source": "Prices, NSE and BSE", "link": None}])
        except Exception:
            log.exception("moves")
            no.append("trades and prices could not be compared")
        finally:
            con.close()

    def together(self, con, ta: str, tb: str) -> tuple[float, float] | None:
        import numpy as np

        if not hasattr(self, "daily"):
            d = con.execute("""WITH r AS (SELECT ticker, date, max(ret) AS ret FROM returns WHERE date > (SELECT max(date) FROM returns) - 370 AND ret IS NOT NULL AND abs(ret) < 0.6 GROUP BY 1, 2)
                SELECT ticker, date, ret FROM r WHERE ticker IN (SELECT ticker FROM r GROUP BY 1 HAVING count(*) > 180)""").df()
            p = d.pivot(index="date", columns="ticker", values="ret").astype("float32")
            p = p[p.notna().sum(axis=1) > p.shape[1] * 0.3]
            x = p.sub(p.median(axis=1), axis=0).clip(-0.15, 0.15).fillna(0)
            x = x - x.mean()
            self.daily = (list(x.columns), (x / (np.sqrt((x**2).sum()) + 1e-9)).to_numpy())
        names, x = self.daily
        if ta not in names or tb not in names:
            return None
        i, j = names.index(ta), names.index(tb)
        c = x[:, i] @ x
        return float(c[j]), float((np.delete(c, [i, j]) < c[j]).mean())
