"""The research page: a small web server that only this computer can reach.

The address has a secret in it that is made anew at each start; without it nothing is answered, and pages of other sites cannot ask either.
Behind it work, while the page is in use: the news feeds, the local model that reads new stories, and the search by meaning. That rests
half an hour after the page was closed; what is in memory stays for some hours more, so that the page opens at once the next time."""
from __future__ import annotations

import gc
import json
import logging
import os
import queue
import re
import secrets
import sys
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .. import live_quote, system
from . import ask, board, build, figures, forecast, globe, job, ram, reader, tone
from .graph import Graph
from .lab import languages, service, store

log = logging.getLogger("hedgedelta.research")
REST = 30 * 60  # seconds without the page until the work behind it rests
STAY = 8 * 3600 if system.WINDOWS else REST  # and until the program ends; on a Mac it would keep the computer awake
FILINGS = 30  # days back whose filings the model reads


class Desk:
    """What the page works with."""

    def __init__(self, root: Path):
        self.root, self.graph, self.texts, self.error = root, None, None, None
        self.seen, self.busy, self.reading, self.says, self.left = time.time(), threading.Lock(), True, {}, {}
        self.asked, self.dug, self.last_ask, self.number, self.foretold = 0, {}, 0.0, 0, 0.0
        self.pulling, self.papers_doing = threading.Lock(), ""
        self.both, self.lab = globe.Together(root), service.Lab(root)
        self.looked = None  # the company on the screen: its stories are judged first
        self.since = tone.Since(root)
        self.clicked, self.last, self.counted, self.moves_ = 0.0, None, None, None
        self.saved, self.sent = self.first(), threading.Event()
        self.last = self.saved.get("last")

    def awake(self) -> bool:
        return time.time() - self.seen < REST

    def stays(self) -> bool:
        return time.time() - self.seen < STAY

    def rest(self) -> bool:
        """Wait while nobody uses the page. False when the program is to end."""
        while self.stays() and not self.awake():
            time.sleep(1)
        return self.stays()

    # ---- what the page shows at once when it is opened
    def first(self) -> dict:
        """The globe and the news as they were the last time."""
        try:
            x = json.loads(start(self.root).read_text(encoding="utf-8"))
            x.pop("live", None)
            return x
        except (OSError, ValueError):
            return {}

    def now(self) -> dict:
        """The same from the graph, once everything is in memory."""
        g = self.graph
        if g is None or self.both.of is None:
            return self.saved
        i = g.at.get(f"c:{self.last or 'RELIANCE'}")
        out = {"last": self.last, "globe": globe.around(g, self.both, i) if i is not None else None, "id": i, "news": self.latest()}
        self.saved = out
        out = {**out, "live": True}  # the numbers of the entries hold only while this graph is open
        return out

    def latest(self) -> list[dict]:
        g = self.ready()
        return sorted((x for x in g.home()["nodes"] if x["kind"] == "news"), key=lambda x: str(x["about"].get("when")), reverse=True)[:80]

    def remember(self) -> None:
        """Keep what the page shows for the next start."""
        was, p = None, start(self.root)
        while self.rest():
            time.sleep(10)
            try:
                g = self.graph
                state = g and self.both.of and (self.last, len(g.nodes), len(g.edges), len(g.tones) // 20)
                if state and state != was:
                    new = p.with_suffix(".new")
                    self.now()
                    new.write_text(json.dumps(self.saved, default=str, ensure_ascii=False), encoding="utf-8")
                    os.replace(new, p)
                    was = state
            except Exception as e:  # noqa: BLE001 - only the next start is slower
                log.info("start: %s", e)

    def ready(self) -> Graph:
        if self.graph is None:
            raise NotYet(job.told(self.root, "graph") or self.error or "The graph is being opened")
        return self.graph

    def load(self) -> None:
        gc.disable()  # it would look through a million new things again and again, which takes as long as the reading itself
        try:
            made = build.path(self.root).stat().st_mtime
            g = Graph(self.root)
            g.tones = tone.saved(self.root)
            self.texts, self.graph, self.made = ask.Texts(g), g, made
            gc.collect()
            gc.freeze()
        finally:
            gc.enable()

    # ---- the work behind
    def warm(self) -> None:
        """Take the market data into memory, and work out what many answers need; again when the data is newer."""
        done = None
        self.sent.wait(1.5)
        while self.rest():
            try:
                if ram.state(self.root) != done or done is None:
                    if done is None:
                        ram.load(self.root)
                    self.both.read()
                    tone.moved(self.root)
                    forecast.of(self.root)
                    done = ram.state(self.root)
                ram.follow(self.root)
                if store.folder(self.root).exists():  # somebody uses the Lab
                    store.soon(self.root)
            except Exception as e:  # noqa: BLE001 - the file answers until then
                log.info("memory: %s", e)
            time.sleep(10)

    def connect(self) -> None:
        """Open the connections to the exchanges before the first price is wanted: that takes longer than the question."""
        self.sent.wait(1.5)
        for x in ("nse", "bse"):
            try:
                getattr(live_quote.clients(self.root), x)
            except Exception as e:  # noqa: BLE001 - the first price tries again
                log.info("%s: %s", x, e)

    def keep(self) -> None:
        """The graph: open it, and make it again when the market data is newer."""
        self.sent.wait(1.5)  # the page goes first; it has something to show already
        started = 0.0
        while self.rest():
            try:
                if job.old(self.root) and not job.running(self.root, "graph") and time.time() - started > 6 * 3600:
                    started = time.time()
                    job.start(self.root, "build")
                if job.forecast_old(self.root) and not any(job.running(self.root, x) for x in ("forecast", "graph")) and time.time() - self.foretold > 3600:
                    self.foretold = time.time()
                    job.start(self.root, "forecast")
                p = build.path(self.root)
                if p.exists() and (self.graph is None or p.stat().st_mtime != self.made or not self.graph.tested and (build.folder(self.root) / "net.npz").exists() and not job.running(self.root, "graph") and self.tries("net")):
                    self.load()
                self.error = None
            except Exception as e:  # noqa: BLE001
                log.exception("graph")
                self.error = f"The graph could not be opened: {e}"
            time.sleep(5)

    def tries(self, what: str) -> bool:
        """Once for each state of the file."""
        at = (build.folder(self.root) / "net.npz").stat().st_mtime
        new = getattr(self, what, None) != at
        setattr(self, what, at)
        return new

    def news(self) -> None:
        from .. import press, watcher

        while self.rest():
            try:
                if not watcher.alive(self.root):
                    press.poll(self.root)
                if self.graph:
                    self.graph.fresh()
                    self.since.market()
                    for x in self.pulls()["rows"][:40]:  # the companies most in the news
                        if self.awake():
                            self.since.of(x["ticker"])
            except Exception as e:  # noqa: BLE001 - the next time
                log.warning("news: %s", e)
            time.sleep(60)

    def read(self) -> None:
        """The model reads what is new, and rests while a question is answered."""
        while self.rest():
            time.sleep(1)
            g = self.graph
            if not g or not self.reading or self.asked or time.time() - self.last_ask < 45 or time.time() - self.clicked < 3 or self.lab.lock.locked():  # the next question often follows soon
                continue
            have = reader.models()
            model = reader.pick(reader.READS, have)
            if not model:
                self.says["reader"] = "Ollama is not running"
                time.sleep(20)
                continue
            try:
                left = sorted(tone.todo(g), key=lambda x: x[1] != self.looked)  # good or bad news comes first: the newest stories matter for the price
                self.left["tone"] = len(left)
                for k in range(0, min(len(left), 80), 8):
                    if self.asked or not self.reading or not self.awake():
                        break
                    try:
                        self.left["tone"] -= tone.judge(g, model, left[k:k + 8], lambda: not self.asked)
                    except (ValueError, KeyError) as e:
                        log.info("tone: %s", e)
                        for one in left[k:k + 8]:  # a line that breaks the answer must not hold up the others
                            g.tones.setdefault((one[0], one[1]), ("not read", 0, ""))
                if self.left["tone"] > 0:
                    continue
                todo = self.todo(g)
                if self.texts:
                    self.left["meaning"] = self.texts.learn(64)
                    if not self.left["meaning"] or time.time() % 60 < 5:
                        self.texts.save()
                self.left["reading"] = len(todo)
                for key, text in todo[:20]:
                    if self.asked or not self.reading or not self.awake():
                        break
                    try:
                        found = reader.understand(model, text, lambda: not self.asked)
                    except (ValueError, KeyError) as e:  # an answer that is no JSON: this one is left out
                        log.info("%s: %s", key, e)
                        found = None
                    reader.keep(self.root, key, model, found, text)
                    self.left["reading"] -= 1
                self.says["reader"] = None
                if todo:
                    g.fresh()
                else:
                    time.sleep(20)
            except reader.Stopped:
                pass
            except Exception as e:  # noqa: BLE001
                log.warning("reader: %s", e)
                self.says["reader"] = f"The model gave no answer: {type(e).__name__}"
                time.sleep(20)

    def todo(self, g: Graph) -> list[tuple[str, str]]:
        done, out, after = reader.tried(self.root), [], time.strftime("%Y-%m-%d", time.localtime(time.time() - FILINGS * 86400))
        with g.lock:
            for i, n in enumerate(g.nodes):
                if n[1] in ("news", "filing") and n[0] not in done:
                    a = g.about(i)
                    if n[1] == "news" and a.get("kind") != "filing" or str(a.get("when")) > after:
                        out.append((a.get("kind") == "press", str(a.get("when") or ""), n[0], f"{n[2]}. {a.get('says', '')}"[:1200]))
        return [(k, t) for _, _, k, t in sorted(out, reverse=True)]

    # ---- answers
    def state(self) -> dict:
        g = self.graph
        out = {"ready": g is not None, "making": job.told(self.root, "graph"), "board": job.told(self.root, "board"), "forecast": job.told(self.root, "forecast"), "error": self.error, "reader": self.says.get("reader"), "left": self.left, "reading": self.reading, "papers": self.papers_doing}
        if g:
            if self.counted is None or self.counted[0] != (id(g), len(g.nodes), len(g.known)):
                with g.lock:
                    self.counted = ((id(g), len(g.nodes), len(g.known)), dict(Counter(n[1] for n in g.nodes)), sum(k[1] == "read" for k in g.known))
            _, count, read = self.counted
            out |= {"count": count, "links": len(g.edges), "leads": len(g.leads), "made": g.meta["made"], "tested": g.tested, "read": read, "meetings": sum(map(len, g.meetings.values()))}
        return out

    def moves(self) -> list[dict]:
        """The strong moves, dividends and splits, the newest first."""
        g = self.ready()
        with g.lock:
            size = (id(g), len(g.nodes), len(g.edges))
            if self.moves_ is None or self.moves_[0] != size:
                rows = sorted((i for i, n in enumerate(g.nodes) if n[1] in ("move", "action")), key=lambda i: g.about(i)["when"], reverse=True)
                self.moves_ = (size, [{**g.node(i), "around": [g.node(o) for o, j in g.near[i] if g.edges[j][2] == "around"][:6]} for i in rows])
            return self.moves_[1]

    def pulls(self) -> dict:
        """News against prices. The last answer comes at once; one older than half a minute is made anew behind it."""
        g, got = self.ready(), getattr(self, "pulled", None)
        if got is None or got[1] is not g:
            with self.pulling:
                if getattr(self, "pulled", (0, None))[1] is not g:
                    self.pulled = (time.time(), g, tone.board(g, self.since))
        elif time.time() - got[0] > 30 and self.pulling.acquire(blocking=False):
            def again():
                try:
                    self.pulled = (time.time(), g, tone.board(g, self.since))
                except Exception as e:  # noqa: BLE001 - the last one stays
                    log.info("pulls: %s", e)
                finally:
                    self.pulling.release()

            threading.Thread(target=again, daemon=True).start()
        return self.pulled[2]

    def dig(self, i: int) -> dict:
        """Ask the sources now: news of the last weeks for this name, and all board reports of a company."""
        g = self.ready()
        n = g.node(i)
        if n["kind"] not in ("company", "firm", "person", "project"):
            raise ValueError("Only for a company, person, firm or project")
        if time.time() - self.dug.get(i, 0) < 600:
            return {"new": 0, "wrong": ["This was asked a moment ago"]}
        self.dug[i] = time.time()
        from .. import news

        new, wrong = 0, []
        try:
            d = news.fetch(f'"{re.sub(r"\b(?:limited|ltd)\b\.?", "", n["name"], flags=re.I).strip()}" India when:90d')
            for r in d.head(40).itertuples():
                key = "g:" + str(r.link)
                if key in g.at or not r.title:
                    continue
                at = str(r.published)[:16] if r.published == r.published else ""
                with g.lock:
                    k = g._node(key, "news", str(r.title), None, {"source": r.source, "kind": "press", "when": at, "link": r.link, "says": ""})
                    if ask.reader.flat(n["name"].replace(" Limited", "")) in reader.flat(str(r.title)) or n["kind"] != "person":
                        g._link(k, i, "mentions", 0, at[:10], facts=[[at[:10], str(r.title), None, str(r.source), r.link]])
                        new += 1
        except Exception as e:  # noqa: BLE001
            wrong.append(f"Google News gave no answer ({type(e).__name__})")
        if n["kind"] == "company" and not job.running(self.root, "board"):
            try:
                new += board.collect(self.root, [n["ticker"]])
            except Exception as e:  # noqa: BLE001
                wrong.append(f"BSE gave no answer ({type(e).__name__})")
        return {"new": new, "wrong": wrong}


class NotYet(Exception):
    pass


def handler(desk: Desk, secret: str, port: int):
    built = Path(__file__).parent / "page.html"
    kept_page = {"at": None, "bytes": b""}

    def page_now() -> bytes:
        """The page, read again when it was built again, so a new build shows without starting the program again."""
        at = built.stat().st_mtime
        if kept_page["at"] != at:
            kept_page.update(at=at, bytes=built.read_bytes())
        return kept_page["bytes"]
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def allowed(self) -> str | None:
            """The path behind the secret, or None."""
            origin = self.headers.get("Origin")
            if self.headers.get("Host") not in hosts or origin and urlsplit(origin).netloc not in hosts:
                return None
            first, _, rest = self.path.lstrip("/").partition("/")
            return rest if secrets.compare_digest(first.encode(), secret.encode()) else None

        def send(self, code: int, body: bytes, kind: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.guard()
            self.end_headers()
            self.wfile.write(body)

        def guard(self) -> None:
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")

        def json(self, x, code: int = 200) -> None:
            self.send(code, json.dumps(x, default=str, ensure_ascii=False).encode())

        def do_GET(self):  # noqa: N802
            path = self.allowed()
            if path is None:
                return self.send(404, b"{}")
            u = urlsplit(path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            desk.seen = time.time()
            if u.path == "":
                try:
                    here = json.dumps(desk.now(), default=str, ensure_ascii=False)
                except Exception as e:  # noqa: BLE001 - the page asks for it then
                    log.info("start: %s", e)
                    here = "{}"
                here = here.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")  # no story can end the script
                return self.send(200, page_now().replace(b'<div id="app"></div>', b'<div id="app"></div><script>window.START=' + here.encode() + b"</script>", 1), "text/html") or desk.sent.set()
            if u.path not in ("state", "quote"):
                desk.clicked = time.time()
            try:
                self.json(self.get(u.path, q))
            except NotYet as e:
                self.json({"wait": str(e)}, 503)
            except PermissionError as e:
                self.json({"error": str(e)}, 403)
            except (KeyError, ValueError, IndexError) as e:
                self.json({"error": str(e)}, 400)
            except (ConnectionError, TimeoutError):
                pass
            except Exception as e:  # noqa: BLE001
                log.exception("%s", u.path)
                self.json({"error": f"{type(e).__name__}: {e}"}, 500)

        def get(self, path: str, q: dict):
            if path == "state":
                return desk.state()
            if path == "lab":
                return service.start(desk.root)
            if path.startswith("nb"):  # the research notebook
                from .lab import notebook

                user = who(desk.root, self.headers.get("X-Who"))
                if path == "nb":
                    return notebook.start(desk.root, user)
                if path == "nb/file":
                    return notebook.load(desk.root, user, str(q["name"])[:60])
                if path == "nb/table":
                    return notebook.preview(desk.root, str(q["name"])[:80])
                if path == "nb/deployed":
                    return notebook.deployed(desk.root)
                if path == "nb/ranks":
                    return notebook.ranks_of(desk.root, str(q["ticker"])[:40])
            if path in ("model", "model/file"):
                from .lab import model

                user = who(desk.root, self.headers.get("X-Who"))
                return model.start(desk.root, user) if path == "model" else model.load(desk.root, user, str(q["name"])[:60])
            if path == "file":
                p = service.mine(desk.root, q["name"])
                if not p.exists():
                    raise ValueError("That file is not there any more")
                return {"name": p.name, "code": p.read_text(encoding="utf-8")}
            if path == "papers":
                from . import papers

                from . import cache

                qq, idea = str(q.get("q", ""))[:120], str(q.get("idea", ""))[:20]
                P = papers.folder(desk.root)
                return cache.get(desk.root, f"papers|{qq}|{idea}", cache.stamp(P / "papers.json", P / "tested.json", P / "machine.json"),
                                 lambda: papers.overview(desk.root, qq, idea), disk=not qq, stale=not qq)
            if path == "market/heat":
                from . import optimise

                return optimise.heat(desk.root)
            if path == "optimise":
                from . import optimise

                return optimise.for_page(desk.root, who(desk.root, self.headers.get("X-Who")), str(q.get("name", ""))[:40], str(q.get("tickers", ""))[:600],
                                         str(q.get("risk", "medium"))[:10], str(q.get("axes", ""))[:60])
            if path.startswith("folio/"):
                from . import folio

                user = who(desk.root, self.headers.get("X-Who"))
                if path == "folio/overview":
                    from . import personal

                    return personal.overview(desk.root, user, str(q.get("name", ""))[:40])
                if path == "folio/mine":
                    return {"user": user, "list": folio.mine(desk.root, user) if user else []}
                if path == "folio/moved":
                    return folio.moved(desk.root, user, str(q["name"])[:40], str(q.get("step", "day")))
                if path == "folio/pnl":
                    if not user:
                        return {"user": None, "portfolios": []}
                    out = folio.pnl_now(desk.root, user)
                    folio.warm_whatif(desk.root, user)  # ready, and stored, by the time it is opened
                    return out
                if path == "folio/whatif":
                    return folio.whatif(desk.root, user, str(q["name"])[:40], wait=False)
                if path == "folio/holdings":
                    return folio.holdings(user)
                if path == "folio/news":
                    return folio.news(desk, user)
                if path == "folio/one":
                    return folio.one_now(desk.root, user, str(q["name"])[:40]) or {"making": True}
                if path == "folio/find":
                    return folio.find(desk.root, str(q.get("q", ""))[:60])
                if path == "folio/suggest":
                    from . import suggest

                    return suggest.suggest(desk.root, float(q["amount"]), str(q.get("risk", "medium")), int(q["count"]) if q.get("count") else None,
                                           [s for s in str(q.get("avoid", "")).split("|") if s][:30])
                if path == "folio/price":
                    return folio.price(desk.root, str(q["ticker"])[:40], q.get("on") or None)
            if path == "machine":
                from . import machine

                from . import library

                from . import cache

                def made():
                    x = machine.result(desk.root) or {}
                    if x:  # the papers read since it learned count too
                        ev = library.evidence(desk.root)
                        x["read"] = ev["read"]
                        for i in x.get("inputs", []):
                            e = ev["signals"].get(i["signal"], {})
                            i["papers"], i["titles"] = e.get("papers", 0), e.get("titles", [])[:3]
                    return x

                # the count of papers read changes with every paper: counted again at most every half hour, and the last answer given meanwhile
                return cache.get(desk.root, "machine", (cache.stamp(machine.folder(desk.root) / "machine.json"), int(time.time() // 1800)), made, stale=True)
            if path == "idea":
                from . import strategies

                return strategies.results(desk.root).get(str(q["key"]))
            g = desk.ready()
            if path == "search":
                return g.search(q["q"][:100], 14)
            if path == "home":
                return {"news": desk.latest(), "last": desk.last}
            if path == "leads":
                return [x for x in g.leads if not q.get("kind") or x["kind"] == q["kind"]][:300]
            if path == "moves":
                return desk.moves()
            if path == "pulls":
                return desk.pulls()
            if path == "tested":
                return forecast.of(desk.root)
            if path == "atlas":  # the whole market as one map (in place of the globe)
                from . import atlas

                return atlas.atlas(g, desk.root, max(60, min(int(q.get("most", 420)), 1500)), str(q.get("sector", ""))[:80], str(q.get("kinds", ""))[:120])
            i = int(q["id"])
            if not 0 <= i < len(g.nodes):
                raise ValueError("no such entry")
            if path == "around":
                return globe.sign(g, desk.both, g.around(i, min(int(q.get("most", 70)), 250)))
            if path == "globe":
                if g.nodes[i][1] == "company":
                    desk.last = g.nodes[i][3]
                return globe.around(g, desk.both, i)
            if path == "profile":
                return g.profile(i)
            if path == "pull":
                desk.looked = g.nodes[i][3]
                return tone.of(g, g.nodes[i][3], desk.since, wait=False) if g.nodes[i][1] == "company" else None
            if path == "forecast":
                return forecast.of(desk.root, g.nodes[i][3]) if g.nodes[i][1] == "company" else None
            if path == "bench":
                return figures.bench(desk.root, str(q.get("name", "")))
            if path == "chart":
                return figures.chart(desk.root, g.nodes[i][3]) if g.nodes[i][1] == "company" else []
            if path == "quote":
                return figures.now(desk.root, g.nodes[i][3]) if g.nodes[i][1] == "company" else None
            if path == "between":
                return g.between(i, int(q["to"]))
            raise ValueError("unknown")

        def do_POST(self):  # noqa: N802
            path = self.allowed()
            size = int(self.headers.get("Content-Length") or 0)
            if path is None or size > (2_000_000 if path in ("test", "save", "model/run", "model/save", "nb/run", "nb/save") else 20_000) or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                self.close_connection = True
                return self.send(404, b"{}")
            desk.seen = time.time()
            try:
                x = json.loads(self.rfile.read(size) or b"{}")
                if path in RUNS_CODE and not is_root(who(desk.root, self.headers.get("X-Who"))):
                    raise PermissionError("Only root can run or save code in the Lab: it runs on this computer. You can read the code and the results.")
                if path == "test":
                    return self.stream(lambda say, gone: desk.lab.test(x, say, gone.is_set))
                if path == "simulate":
                    return self.json(desk.lab.simulate(x))
                if path == "save":
                    return self.json(service.save(desk.root, str(x["name"]), str(x["code"])))
                if path == "ask":
                    return self.ask(str(x["q"])[:600], bool(x.get("deep")))
                if path.startswith("nb/"):
                    from .lab import notebook

                    user = who(desk.root, self.headers.get("X-Who"))
                    if path == "nb/run":
                        return self.stream(lambda say, gone: notebook.run(desk.root, user, str(x["code"]), say, gone.is_set))
                    if path == "nb/stop":
                        return self.json(notebook.stop(user))
                    if path == "nb/restart":
                        return self.json(notebook.restart(desk.root, user))
                    if path == "nb/save":
                        return self.json(notebook.save(desk.root, user, str(x["name"]), list(x["cells"])))
                if path.startswith("model/"):
                    from .lab import model

                    user = who(desk.root, self.headers.get("X-Who"))
                    if path == "model/run":
                        return self.stream(lambda say, gone: model.run(desk.root, str(x["code"]), say, gone.is_set, str(x.get("lang") or "python")))
                    if path == "model/save":
                        return self.json(model.save(desk.root, user, str(x["name"]), str(x["code"]), str(x.get("lang") or "python")))
                    if path == "model/delete":
                        return self.json(model.delete(desk.root, user, str(x["name"])))
                if path in ("folio/save", "folio/delete"):
                    from . import folio

                    from . import personal

                    user = who(desk.root, self.headers.get("X-Who"))
                    personal.forget(user)  # Personal portfolio shows the change at once
                    return self.json(folio.save(desk.root, user, x) if path == "folio/save" else folio.delete(desk.root, user, str(x["name"])[:40]))
                if path == "dig":
                    return self.json(desk.dig(int(x["id"])))
                if path == "reading":
                    desk.reading = bool(x["on"])
                    return self.json(desk.state())
                if path == "rebuild":
                    if not job.running(desk.root, "graph"):
                        job.start(desk.root, "build")
                    return self.json({"ok": True})
                self.json({}, 404)
            except NotYet as e:
                self.json({"wait": str(e)}, 503)
            except PermissionError as e:
                self.json({"error": str(e)}, 403)
            except (KeyError, ValueError, TypeError) as e:
                self.json({"error": str(e)}, 400)
            except (ConnectionError, TimeoutError):
                pass

        def ask(self, q: str, deep: bool) -> None:
            g = desk.ready()
            if not q.strip():
                raise ValueError("no question")
            desk.number += 1
            mine = desk.number  # a newer question takes the place of this one, so that nobody waits behind an answer that is not wanted any more

            def work(say, gone):
                desk.asked += 1
                try:
                    with desk.busy:
                        going = lambda: not gone.is_set() and desk.number == mine  # noqa: E731
                        if going():
                            out = ask.answer(g, desk.texts, q, lambda x: say({"found": {**x["found"], "graph": globe.sign(g, desk.both, x["found"]["graph"])}} if "found" in x else x), deep, going, desk.dig, desk.since)
                    say({"done": {"text": out["text"], "model": out["model"]}} if going() else {"error": "a newer question was asked"})
                finally:
                    desk.asked -= 1
                    desk.last_ask = time.time()

            self.stream(work)

        def stream(self, work) -> None:
            """One line of JSON for each step and each piece of the answer. `gone` is set when the page does not wait any more."""
            line: queue.Queue = queue.Queue()
            gone = threading.Event()

            def run():
                try:
                    work(line.put, gone)
                except InterruptedError:
                    line.put({"error": "Stopped"})
                except languages.Wrong as e:
                    line.put({"wrong": str(e)})
                except (KeyError, ValueError) as e:
                    line.put({"error": str(e)})
                except Exception as e:  # noqa: BLE001
                    log.exception("stream")
                    line.put({"error": f"{type(e).__name__}: {e}"})
                finally:
                    line.put(None)

            threading.Thread(target=run, daemon=True).start()
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Connection", "close")
            self.guard()
            self.end_headers()
            self.close_connection = True
            try:
                while True:
                    try:
                        x = line.get(timeout=1)
                    except queue.Empty:
                        x = {"alive": True}  # also tells whether the page is still there
                    if x is None:
                        break
                    self.wfile.write((json.dumps(x, default=str, ensure_ascii=False) + "\n").encode())
                    self.wfile.flush()
            except (ConnectionError, TimeoutError):
                gone.set()

    return Handler


def start(root: Path) -> Path:
    return build.folder(root) / "start.json"


def note(root: Path) -> Path:
    return build.folder(root) / "server.json"


# Who opened the page: delta writes a ticket for the logged-in user and puts it in the address; the page sends it back with each
# question about portfolios. Only this computer can reach the page, and only delta can write the tickets.
TICKET = re.compile(r"^[A-Za-z0-9_-]{24,64}$")
TICKET_DAYS = 7


def ticket(root: Path, user: str) -> str:
    import secrets

    f = build.folder(root) / "who"
    f.mkdir(parents=True, exist_ok=True)
    for old in f.iterdir():
        if time.time() - old.stat().st_mtime > TICKET_DAYS * 86400:
            old.unlink(missing_ok=True)
    tok = secrets.token_urlsafe(24)
    (f / tok).write_text(user, encoding="utf-8")
    return tok


RUNS_CODE = {"test", "save", "model/run", "model/save", "nb/run", "nb/stop", "nb/restart", "nb/save"}  # code typed in the page runs on this computer: root's alone


def is_root(user: str | None) -> bool:
    """Is this account root? Asked of the accounts each time, so a changed role counts at once."""
    if not user:
        return False
    from .. import auth

    try:
        with auth.table() as con:
            r = con.execute("SELECT role FROM users WHERE user_id = ?", [user]).fetchone()
        return bool(r) and r[0] == "root"
    except Exception:  # noqa: BLE001 - unknown: not root
        return False


def who(root: Path, tok: str | None) -> str | None:
    if not tok or not TICKET.match(tok):
        return None
    p = build.folder(root) / "who" / tok
    try:
        if time.time() - p.stat().st_mtime > TICKET_DAYS * 86400:
            return None
        return p.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def version() -> float:
    """Changes with every change of this part of delta."""
    return max(p.stat().st_mtime for p in Path(__file__).parent.rglob("*") if p.suffix in (".py", ".html", ".c", ".cpp", ".rs") and "ui" not in p.relative_to(Path(__file__).parent).parts)


def papers_behind(root: Path, desk) -> None:
    """New papers from arXiv, Quantocracy, Turnleaf's lists and SSRN every 6 hours, 150 more full texts read each hour, and the ideas tested again when the market data is newer than the last test."""
    from . import library, machine, papers, strategies

    time.sleep(20)  # the page first
    while desk.stays():
        try:
            if papers.due(root):
                desk.papers_doing = "Collecting papers from arXiv"
                papers.collect(root, going=desk.stays, told=lambda t: setattr(desk, "papers_doing", t))
                library.collect_lists(root, going=desk.stays, told=lambda t: setattr(desk, "papers_doing", t))
                library.collect_ssrn(root, going=desk.stays, told=lambda t: setattr(desk, "papers_doing", t))
            library.fetch_texts(root, going=desk.stays, told=lambda t: setattr(desk, "papers_doing", t), most=150)
            m, tested = root / "market.duckdb", papers.folder(root) / "tested.json"
            if m.exists() and (not tested.exists() or tested.stat().st_mtime < m.stat().st_mtime):
                strategies.run(root, told=lambda t: setattr(desk, "papers_doing", t))
            made = papers.folder(root) / "machine.json"
            papers_new = (papers.folder(root) / "papers.json")
            # trained again when the prices are newer, or once a day when new papers came in (it then tries the changes they point to)
            if m.exists() and (not made.exists() or made.stat().st_mtime < m.stat().st_mtime
                               or (papers_new.exists() and papers_new.stat().st_mtime > made.stat().st_mtime and time.time() - made.stat().st_mtime > 86400)):
                machine.run(root, told=lambda t: setattr(desk, "papers_doing", t))
        except Exception as e:  # noqa: BLE001 - tried again in an hour
            log.warning("papers: %s", e)
        desk.papers_doing = ""
        for _ in range(720):
            if not desk.stays():
                return
            time.sleep(5)


def renew(root: Path) -> None:
    """A page that was opened before an update of delta ends, so that the new one takes its place."""
    try:
        x = json.loads(note(root).read_text())
        if x.get("version") != version() and job.running(root, "server"):
            system.stop(x["pid"])
            end = time.time() + 5
            while job.running(root, "server") and time.time() < end:
                time.sleep(0.1)
    except (OSError, ValueError, KeyError):
        pass


def running(root: Path) -> str | None:
    """The address of a page that is open already."""
    if not job.running(root, "server"):
        return None
    try:
        return json.loads(note(root).read_text())["address"]
    except (OSError, ValueError, KeyError):
        return None


def serve(root: Path) -> None:
    with job.alone(root, "server") as mine:
        if not mine:
            return
        note(root).parent.mkdir(parents=True, exist_ok=True)
        note(root).unlink(missing_ok=True)
        sys.setswitchinterval(0.0005)  # an answer to the page gets its turn quickly while the work behind goes on
        desk, secret = Desk(root), secrets.token_urlsafe(24)
        web = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        port = web.server_address[1]
        web.RequestHandlerClass, web.daemon_threads = handler(desk, secret, port), True
        def portfolios():  # the profit and loss of those signed in lately, worked out before they ask
            from . import folio

            time.sleep(20)  # after the page's own start
            f = build.folder(root) / "who"
            users = sorted({p.read_text(encoding="utf-8").strip() for p in f.iterdir() if time.time() - p.stat().st_mtime < TICKET_DAYS * 86400} - {""}) if f.exists() else []
            folio.warm_all(root, users)

        for part in (desk.warm, desk.connect, desk.keep, desk.news, desk.read, desk.remember, lambda: papers_behind(root, desk), portfolios):
            threading.Thread(target=part, daemon=True).start()
        threading.Thread(target=web.serve_forever, daemon=True).start()
        note(root).write_text(json.dumps({"address": f"http://127.0.0.1:{port}/{secret}/", "pid": os.getpid(), "version": version()}))
        log.info("the research page is open")
        if not job.running(root, "board"):
            try:
                if board.todo(root, most=1):
                    job.start(root, "board")
            except Exception as e:  # noqa: BLE001
                log.warning("board reports: %s", e)
        while desk.stays():
            time.sleep(5)
        if desk.texts:
            desk.texts.save()
        web.shutdown()
        note(root).unlink(missing_ok=True)


def open_page(root: Path, name: str = "", show: bool = True, user: str | None = None) -> str:
    """Start the server if it does not run, and show the page in the browser. Returns its address."""
    from urllib.parse import quote

    renew(root)
    address = running(root)
    if not address:
        job.start(root, "serve")
        end = time.time() + 25
        while not (address := running(root)) and time.time() < end:
            time.sleep(0.05)
        if not address:
            raise RuntimeError("The research page did not start. See logs/research.log")
    bits = ([f"q={quote(name)}"] if name else []) + ([f"t={ticket(root, user)}"] if user else [])
    full = address + ("#" + "&".join(bits) if bits else "")
    if show:
        import webbrowser

        webbrowser.open(full)
    return full
