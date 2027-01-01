"""News feeds, live news, the news table; live prices; the menu grid."""
import json
import time
from datetime import datetime, timedelta

import pytest
from test_app import people, project  # noqa: F401

from hedgedelta import app, auth, cli, columns, feeds, headlines, live, live_quote, live_screen, live_stream, names, press, shell, tables, text as words_, watcher

NSE, BSE_NOTICE, PAPER, OTHER = "https://nsearchives.nseindia.com/ann.xml", "https://www.bseindia.com/n.xml", "https://paper.example/rss", "https://other.example/rss"
ROWS = [("TCS", "Tata Consultancy Services Limited", 9e9), ("NETWORK18", "Network18 Media & Investments Limited", 1e9), ("INFY", "Infosys Limited", 8e9)]


def rss(*items):
    one = lambda t, d, u, at: f"<item><title><![CDATA[{t}]]></title><description><![CDATA[{d}]]></description><link>{u}</link><pubDate>{at}</pubDate></item>"  # noqa: E731
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{"".join(one(*i) for i in items)}</channel></rss>'.encode()


@pytest.fixture
def web(monkeypatch):
    """The feeds, as far as delta asks them."""
    w, now = type("W", (), {})(), press.ist()
    w.asked, w.sent, w.down, w.code = [], {}, False, 200
    at = lambda m, f="%a, %d %b %Y %H:%M:%S +0530": (now - timedelta(minutes=m)).strftime(f)  # noqa: E731
    w.at = at
    w.feeds = {
        NSE: [("Tata Consultancy Services Limited", "Tata Consultancy Services Limited has informed the Exchange about a big order |SUBJECT: Bagging of orders", "https://nsearchives.nseindia.com/corporate/TCS_19122026190511_x.pdf", at(3, "%d-%b-%Y %H:%M:%S")),
              ("Old Name Limited", "General Updates |SUBJECT: General Updates", "-", at(4, "%d-%b-%Y %H:%M:%S"))],
        BSE_NOTICE: [("Daily Bulletin", "", "https://www.bseindia.com/a/1.pdf", at(600))],
        PAPER: [("TCS wins a large contract from a bank in Europe", "<img src='x'/>Shares of Tata Consultancy rose", "https://paper.example/a?utm_source=rss", at(5)), ("Rain in Delhi", "Wet", "https://paper.example/b", at(9))],
        OTHER: [("TCS wins a large contract from a bank in Europe!", "Its shares rose", "https://other.example/c", at(2))]}

    def get(address, headers=None):
        w.asked.append(address)
        w.sent[address] = headers or {}
        if w.down:
            raise ConnectionError("down")
        r = press.requests.Response()
        r.status_code = 304 if (headers or {}).get("If-None-Match") == str(len(w.feeds.get(address, ()))) and w.code == 200 else w.code
        r._content = rss(*w.feeds[address]) if address in w.feeds and w.code == 200 else b"not a pdf"
        r.headers.update({"ETag": str(len(w.feeds.get(address, ())))} if w.code == 200 else {"Retry-After": "900"})
        return r

    monkeypatch.setattr(press, "get", get)
    monkeypatch.setattr(press, "FEEDS", [(press.FILING, "announcements", "filing", NSE), (press.NOTICE, "notices", "official", BSE_NOTICE), ("Paper", "stocks", "press", PAPER), ("Other", "stocks", "press", OTHER)])
    monkeypatch.setattr(names, "companies", lambda root: ROWS)
    monkeypatch.setattr(names, "symbols", lambda root: {"TCS": "TCS"})
    monkeypatch.setattr(names, "_known", (None, None))
    return w


def titles(root, *a, **k):
    return [v["title"] for v in press.stream(root, *a, **k)]


def test_each_story_once(project, web):  # noqa: F811
    root = project / "data"
    assert press.poll(root) == (5, [])  # six, and one of them in two papers
    n = len(web.asked)
    assert press.poll(root) == (0, []) and len(web.asked) == n  # not due yet
    assert press.poll(root, force=True) == (0, []) and web.sent[PAPER] == {"If-None-Match": "2"}
    by = {v["title"]: v for v in press.stream(root)}
    filing = by["Tata Consultancy Services Limited: Bagging of orders: big order"]
    assert filing["tickers"] == ["TCS"] and filing["has_time"] and by["Old Name Limited: General Updates"]["link"] == ""
    story = next(v for t, v in by.items() if t.startswith("TCS wins"))
    assert story["tickers"] == ["TCS"] and {story["source"], *story["also"]} == {"Paper", "Other"} and by["Rain in Delhi"]["tickers"] == []
    assert press.read(root, "SELECT summary FROM news WHERE url LIKE '%paper.example/a%'") in ([("Shares of Tata Consultancy rose",)], [])
    web.feeds[PAPER][1] = ("Infosys shares in the rain", "", "https://paper.example/b", web.at(9))  # a new title is looked at again
    web.feeds[PAPER].append(("One more", "", "https://paper.example/d", web.at(1)))
    assert press.poll(root, force=True)[0] == 1 and len(press.of_company(root, "INFY", datetime(2000, 1, 1))) == 1
    assert press.of_company(root, "TCS", datetime(2000, 1, 1))[0]["source"] != press.FILING
    assert press.documents(root) == 1 and press.documents(root) == 0 and press.read(root, "SELECT document_state FROM news WHERE source = 'BSE notice'") == [("no text in it",)]


def test_trouble_and_dates(project, web):  # noqa: F811
    root = project / "data"
    press.poll(root)
    web.down = True
    new, wrong = press.poll(root, force=True)
    assert new == 0 and len(wrong) == 4 and "no answer" in wrong[0] and len(titles(root)) == 5
    web.down, web.code = False, 429
    assert "429" in press.poll(root, force=True)[1][0] and all(x["next_at"] > press.utc() + timedelta(minutes=14) and x["fails"] == 2 for x in press.sources(root))
    web.code = 200
    press.poll(root, force=True)
    assert all(x["fails"] == 0 and x["last_error"] is None for x in press.sources(root)) and {x["source"]: x["named"] for x in press.summary(root)}[press.FILING] == 1
    day = datetime(2026, 12, 18)
    assert press.when("18 Dec, 2026 +0530") == (day, False) and press.when("Fri, 18 Dec 2026 00:00:00 +0530") == (day, False) and press.when("") == (None, False)
    assert press.when("Fri, 18 Dec 2026 16:35:21 GMT") == (datetime(2026, 12, 18, 22, 5, 21), True) == press.when("2026-12-18T22:05:21+05:30") and press.when("18-Dec-2026 22:05:21")[1]
    with pytest.raises(ValueError):
        press.entries("x", "press", b"<!DOCTYPE html><html><body>go away</body></html>")
    with pytest.raises(ValueError):
        press._document(root, "https://evil.example/a.pdf")


def test_names():
    rows = [("RELIANCE", "Reliance Industries Limited", 9e9), ("INFY", "Infosys Limited", 8e9), ("SBIN", "State Bank of India", 7e9), ("BANKINDIA", "Bank of India", 6e9), ("TRENT", "Trent Limited", 5e9),
            ("ADANIPORTS", "Adani Ports and Special Economic Zone Limited", 4e9), ("ADANIENT", "Adani Enterprises Limited", 3e9), ("LT", "Larsen & Toubro Limited", 2e9), ("SMALL", "Small Cap Mills Limited", 1.0), ("ITC", "ITC Limited", 5e9)]
    f = names.Names(rows).find
    assert f("Infosys, Reliance and L&T shares: what next", True) == {"INFY": "Infosys", "RELIANCE": "Reliance", "LT": "L&T"}
    assert f("State Bank of India’s results", True) == {"SBIN": "State Bank of India"} and f("Reserve Bank of India holds rates", True) == {}
    assert f("Adani Ports gains, Adani group falls", True) == {"ADANIPORTS": "Adani Ports"} and f("the small cap mills in town", True) == {}
    assert f("ITC stock", True) and not f("BREAKING ITC HOTEL FIRE IN DELHI", True) and not f("Infosys founder at a wedding", False)
    assert f("Adani Ports and Trent on Larsen", True) == {"ADANIPORTS": "Adani Ports", "LT": "Larsen"} and not f("with Larsen on the stock show", True, False)
    assert f("see https://x.com/INFY or INFY@x.com", True) == {}
    n = names.Names(rows)
    assert n.full("INFOSYS LTD") == "INFY" and n.full("Larsen & Toubro Limited") == "LT" and n.full("Nobody Limited") is None


def test_the_commands(people, project, web, capsys, monkeypatch):  # noqa: F811
    root = lambda *argv: people("root", "test-root", argv=list(argv))  # noqa: E731
    user = lambda *argv: people("sagnik", "test-sagnik", argv=list(argv))  # noqa: E731
    assert root("news", "check") == 0 and "5 new" in capsys.readouterr().out
    assert root("news", "sources") == 0
    text = capsys.readouterr().out
    assert "Paper" in text and "works" in text and "Moneycontrol" in text and "off. Turn it on" in text
    assert root("news", "table") == 0
    text = capsys.readouterr().out
    assert all(x in text for x in ("company_name", "company_ticker", "company_news", "Tata Consultancy", "TCS wins")) and "Rain" not in text
    assert root("news", "table", "--csv", "n.csv") == 0 and root("news", "live", "--csv", "x.csv") == 1 and root("news", "TCS", "--csv", "x.csv") == 1
    saved = (project / "data/exports/root/n.csv").read_text("utf-8-sig").splitlines()
    assert saved[0] == "company_name,company_ticker,company_news,published_at,source,category,summary,url,matched_text" and len(saved) == 3
    assert root("sql", "SELECT company_ticker, count(*) AS n FROM company_news GROUP BY 1") == 0 and "TCS" in capsys.readouterr().out
    assert root("export", "news_items", "--ticker", "TCS") == 0 and "TCS wins" in capsys.readouterr().out
    monkeypatch.setattr(live.news, "fetch", lambda q: 1 / 0)
    assert root("news", "TCS") == 0
    text = capsys.readouterr().out
    assert "News: TCS" in text and "TCS wins" in text and "Google" not in text and "YouTube" not in text and "Bagging" not in text  # filings have their own list
    assert user("news", "check") == 1 and auth.DENIED in capsys.readouterr().err  # fetching: root's
    assert user("news", "table") == 0 and user("export", "news_items") == 0 and user("tables") == 0  # reading: the same as root
    assert "TCS wins" in capsys.readouterr().out
    assert people("1", "root", "test-root", "TCS", "21", "2", "s", "mine.csv", "q", "y") == 0 and (project / "data/exports/root/mine.csv").exists()
    assert "com.imc.news" in str(watcher.agent()) and not {"yt"} & set(shell.commands())


def test_live_feed(people, project, web, capsys, monkeypatch):  # noqa: F811
    root, rounds = project / "data", []
    press.poll(root)

    def wait(seconds):
        rounds.append(1)
        if len(rounds) == 1:
            web.feeds[PAPER] += [("TCS shares: company buys back", "", "https://paper.example/e", web.at(0)), ("Snow", "", "https://paper.example/f", web.at(0))]
            press.poll(root, force=True)
        return len(rounds) == 4

    monkeypatch.setattr(feeds, "stopped", wait)
    assert people("root", "test-root", argv=["news", "live"]) == 0
    before, after = capsys.readouterr().out.split("--- new ones appear below ---")
    assert "Rain in Delhi" in before and "TCS" in before and after.count("TCS shares") == 1 and after.count("Snow") == 1 and "  TCS  " in after and "Rain" not in after
    rounds[:] = [1]
    assert people("sagnik", "test-sagnik", argv=["news", "live"]) == 0  # the same feed as root
    text = capsys.readouterr().out
    assert "TCS wins" in text and "TCS shares" in text
    monkeypatch.setattr(shell.State, "ticker", None)
    assert shell.with_ticker(["news", "live"]) == ["news", "live"]
    monkeypatch.setattr(shell.State, "ticker", "TCS")
    assert shell.with_ticker(["news", "live"]) == ["news", "live", "TCS"] and shell.with_ticker(["news", "sources"]) == ["news", "sources"] and shell.with_ticker(["live", "delay-check"]) == ["live", "delay-check", "TCS"]


def test_one_list_of_google_and_feeds():
    old = headlines.Story(datetime(2026, 12, 18, 10), "TCS", "Reuters", "TCS wins a large contract from European bank", "https://g/1")
    v = {"at": datetime(2026, 12, 18, 11), "came": datetime(2026, 12, 18, 11, 1), "source": "Paper", "title": "TCS wins large contract from a bank in Europe", "link": "https://p/1", "has_time": True, "also": None}
    out = headlines.join([old, headlines.Story(datetime(2026, 12, 1, 12, 30), "TCS", "Mint", "TCS opens an office", "x")], [v], {"TCS": "Tata Consultancy Services Limited"})
    assert [s.source for s in out] == ["Paper", "Mint"] and out[0].also == ["Reuters"] and out[1].at == "2026-12-01" and out[0].at.endswith("11:00:00")


def test_the_five_minute_job_asks_the_feeds_first(project, web, monkeypatch):  # noqa: F811
    done = []
    monkeypatch.setattr(press, "poll", lambda root, force=False: done.append("news") or (0, []))
    monkeypatch.setattr("hedgedelta.update.run_quick", lambda c, s: done.append("filings") or True)
    with pytest.raises(SystemExit) as e:
        cli.main(["update", "--quick", "--out", str(project / "data")])
    assert e.value.code == 0 and done == ["news", "filings"]


def test_the_watcher_stores_at_once(project, web, monkeypatch):  # noqa: F811
    root, naps = project / "data", []

    class Enough(Exception):
        pass

    def nap(s):
        naps.append(s)
        assert watcher.alive(root)
        if len(naps) == 1:
            web.feeds[PAPER].append(("TCS shares jump", "", "https://paper.example/z", web.at(0)))
            with press.table(root) as con:
                con.execute("UPDATE sources SET next_at = NULL")
            return
        raise Enough

    monkeypatch.setattr(watcher.time, "sleep", nap)
    with pytest.raises(Enough):
        watcher.run(root)
    assert "TCS shares jump" in titles(root, ["TCS"]) and max(naps) <= watcher.TICK
    n = len(web.asked)
    assert feeds.new_stories() == (0, []) and len(web.asked) == n  # a list does not ask again while the watcher lives


# --------------------------------------------------------------------------- live prices
CO = {"ticker": "TCS", "name": "Tata Consultancy Services Limited", "nse": "TCS", "bse": "532540", "bse_symbol": "TCS", "isin": "x", "series": "EQ"}


def message(price, ms, volume, i="TCS.NS", **more):
    return {"id": i, "price": price, "time": str(ms), "day_volume": str(volume), **more}


def test_yahoo_ticks(project):  # noqa: F811
    root, got, start = project / "data", [], 1797651000000  # 2026-12-19 09:00 IST
    y = live_stream.Yahoo([CO], got.append)
    assert y.symbols == {"TCS.NS": ("TCS", "NSE"), "TCS.BO": ("TCS", "BSE")}
    assert live_stream.yahoo_symbols({"ticker": "1STCUS", "nse": None, "bse": "511122", "bse_symbol": "1STCUS"}) == {"1STCUS.BO": ("1STCUS", "BSE")}
    for m in (message(2540.10009765625, start, 100, last_size="5", bid=2540.0, ask=2540.2), message(2540.10009765625, start, 100), message(2541, start + 400, 130), message(2539.5, start + 900, 160), message(2542, start + 1000, 200),
              message(1, start, 1, "OTHER.NS"), {"id": "TCS.NS"}, message(2538, start, 10, "TCS.BO")):
        y._got(m)
    assert [(t.exchange, t.ltp) for t in got] == [("NSE", 2540.1), ("NSE", 2541), ("NSE", 2539.5), ("NSE", 2542), ("BSE", 2538)] and got[0].ltq == 5 and got[0].source == "yahoo"
    live_stream.store(root, got)
    live_stream.store(root, got)  # once only
    with live_stream.table(root) as con:
        assert con.execute("SELECT count(*), any_value(typeof(ts)) FROM ticks").fetchone() == (5, "TIMESTAMP_NS")
        bars = con.execute("SELECT open, high, low, close, volume, ticks FROM (" + live_stream.TABLES["bars_1s"].format(db="") + ") WHERE exchange = 'NSE' ORDER BY second").fetchall()
    assert bars == [(2540.1, 2541, 2539.5, 2539.5, None, 3), (2542, 2542, 2542, 2542, 40, 1)]
    assert live_stream.measured([t.ts for t in got[:4]]) == 0.4


class Net:
    """The two exchanges."""

    def __init__(self):
        self.nse = self.bse = self
        self.api_url, self.down = "x", ()

    def quote(self, symbol, series="EQ"):
        if "NSE" in self.down:
            raise TimeoutError
        return {"orderBook": {"lastPrice": 2540, "buyPrice1": 2539.9, "buyQuantity1": 7}, "metaData": {"open": 2511, "dayHigh": 2540, "dayLow": 2468.3, "previousClose": 2495, "averagePrice": 2513.81},
                "tradeInfo": {"totalTradedVolume": 4418554, "totalTradedValue": 11107405230.74}, "priceInfo": {"yearHigh": 3350, "yearLow": 1976.8, "priceBand": "2245.50-2744.50"}, "lastUpdateTime": "18-Dec-2026 16:00:00"}

    def _BSE__req(self, url, params):
        said = {"getScripHeaderData": {"Header": {"LTP": "2,540.00", "PrevClose": "2495.00", "Open": "2507.85", "High": "2540.00", "Low": "2467.90", "Ason": "18 Dec 26 | 16:00"}},
                "StockTrading": {"WAP": "2,503.41", "TTQ": "1.15", "TTQin": "(Lakh)", "Turnover": "28.73", "Turnoverin": "(Cr.)", "CktLimit": "1,14,754.00/2,286.00"}, "MarketDepth": {"BPrice1": "--"}}[url.split("/")[1]]
        return type("R", (), {"json": lambda self: said})()

    def quoteWeeklyHL(self, code):
        return {"fifty2WeekHigh": 3336.7, "fifty2WeekLow": 1976.0}


@pytest.fixture
def net(monkeypatch):
    x = Net()
    monkeypatch.setattr(live_quote, "clients", lambda root: x)
    monkeypatch.setattr(live_quote, "company", lambda root, t: dict(CO))
    monkeypatch.setattr(live_quote, "_said", {})
    monkeypatch.setattr(live_quote, "market", lambda root: x.market)
    x.market = "closed"
    return x


def test_a_quote(people, project, net, capsys):  # noqa: F811
    q = live_quote.get_live_quote("TCS", project / "data")
    assert (q["NSE"]["change"], q["NSE"]["change_pct"], q["NSE"]["upper"], q["NSE"]["lower"], q["NSE"]["bid_qty"]) == (45, 1.8, 2744.5, 2245.5, 7) and q["NSE"]["updated"] == datetime(2026, 12, 18, 16)
    assert (q["BSE"]["last"], round(q["BSE"]["volume"]), q["BSE"]["upper"], q["BSE"]["lower"], q["BSE"]["bid"]) == (2540, 115000, None, 2286, None) and live_quote.get_live_quote("TCS", project / "data") is q
    root = lambda *argv: people("root", "test-root", argv=list(argv))  # noqa: E731
    for cmd in ("quote", "live"):
        assert root(cmd, "TCS") == 0
        text = capsys.readouterr().out
        assert "Market closed. Last close 18 Dec 2026" in text and "+45.00 (+1.80%)" in text and "44,18,554" in text and "3,350.00 / 1,976.80" in text
    assert root("quote", "TCS", "--json") == 0 and json.loads(capsys.readouterr().out)["NSE"]["last"] == 2540
    live_quote._said.clear()
    net.down = ("NSE",)
    assert root("quote", "TCS") == 0 and "NSE did not answer (TimeoutError)" in capsys.readouterr().out
    assert people("sagnik", "test-sagnik", argv=["live", "TCS"]) == 0  # every company, as for root
    for when, what in ((datetime(2026, 12, 19, 11), "closed"), (datetime(2026, 12, 21, 9, 5), "pre-open"), (datetime(2026, 12, 21, 11), "open"), (datetime(2026, 12, 21, 18), "closed")):
        assert live_quote.by_clock(when) == what


def test_the_live_screen(people, project, net, capsys, monkeypatch):  # noqa: F811
    net.market, rounds = "open", []

    class Fake(live_stream.Yahoo):
        def start(self):
            Fake.now = self

        def stop(self):
            pass

    real = live_screen.Watching
    monkeypatch.setattr(live_screen, "Watching", lambda t, co: real(t, co, Fake))

    def wait(seconds):
        rounds.append(1)
        Fake.now._got(message(2540 + len(rounds), int(datetime.now().timestamp() * 1000) + len(rounds), 5000000 + len(rounds)))
        return len(rounds) == 4

    monkeypatch.setattr(feeds, "stopped", wait)
    assert people("root", "test-root", argv=["live", "TCS"]) == 0
    text = capsys.readouterr().out
    assert "Market open" in text and "2,543.00" in text and "+1.00" in text and "Live feed: streaming" in text and "ticks and bars_1s" in text
    assert people("root", "test-root", argv=["sql", "SELECT count(*) AS n, max(ltp) AS top FROM ticks"]) == 0 and "2544" in capsys.readouterr().out.replace(",", "")
    at = datetime(2026, 12, 21, 11)
    ticks = [live_stream.Tick("TCS", "NSE", at + timedelta(seconds=i), 2540 + i, received_at=at + timedelta(seconds=i + 3)) for i in range(5)]
    app.out.print(live_screen.report("TCS", ticks, [(at + timedelta(seconds=6), {"last": 2541, "updated": at + timedelta(seconds=1)})]))
    text = capsys.readouterr().out
    assert "3.0 s" in text and "5.0 s" in text and "₹2.00" in text


def test_the_colour_is_only_for_a_terminal(monkeypatch):
    said = []
    monkeypatch.setattr("builtins.input", lambda prompt="": said.append(prompt) or "x")
    for f in ("stdin", "stdout"):
        monkeypatch.setattr(f"sys.{f}", type("T", (), {"isatty": lambda self: True, "write": lambda self, s: said.append(s), "flush": lambda self: None})())
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert words_.ask("delta>> ") == "x" and said == [words_.ACCENT_CODE, "delta>> ", "\033[0m"]
    said.clear()
    monkeypatch.setenv("NO_COLOR", "1")
    assert words_.ask("delta>> ") == "x" and said == ["delta>> "]


def test_every_menu_is_the_same_grid(monkeypatch):
    for role in ("root", "user"):
        monkeypatch.setattr(auth, "role", role)
        monkeypatch.setattr(auth, "user", role)
        monkeypatch.setattr(auth, "full", lambda: role == "root")
        monkeypatch.setattr(shell.tiers, "mine", lambda: role)
        monkeypatch.setattr(shell.lists, "header", lambda: "")
        monkeypatch.setattr(shell.State, "papers", False)
        for width, cols in ((50, 1), (80, 2), (120, 3), (180, 4), (240, 5)):  # spread over the window, up to 5; at 180 four, for the long names of the trading row
            monkeypatch.setattr(app, "out", app.Console(width=width, height=60))
            seen = []
            for t in (None, "TCS"):
                monkeypatch.setattr(shell.State, "ticker", t)
                monkeypatch.setattr(shell.State, "name", "x")
                monkeypatch.setattr(shell.State, "ids", "")
                lines = [x.plain.rstrip() for x in shell.menu_parts()]
                lines = lines[lines.index("") + 1:]
                if t:  # with a company open, only what is about it, and a line on how to reach the rest
                    assert "Search" not in "\n".join(lines) and "Investor" not in "\n".join(lines) and "/ goes to the main menu" in lines[-1]
                    lines = lines[:-1]
                assert all(len(x) <= width for x in lines) and "\n".join(lines).count("Live market") == 1
                # each section in a box of its own (Nik, 1 Jan 2027): the boxes fill the window, as many columns of them as fit
                tops = lines[0].count("╭") or lines[0].count("── ")
                assert 1 <= tops <= 6 and (width < 100 or tops >= 2) and (width > 60 or tops == 1)
                assert all(len(x) == len(lines[0]) for x in lines if x.startswith(("│", "╭", "╰"))) and len(lines[0]) >= width - 2
    long = [("", [(str(i), "A company with a very long name indeed, of forty-eight letters and more " + str(i)) for i in range(1, 5)])]
    assert all("more" in x.plain for x in columns.menu(long)) and columns.commands([("A", [("x", "run " * 30)])]) and tables.ALL["company_news"]


def test_the_quick_price(project, monkeypatch):  # noqa: F811
    """NSE alone when it answers; BSE when it fails or is slow; and one slow share does not hold up another."""
    asked = []

    def nse(c, co):
        asked.append("NSE")
        time.sleep(co.get("slow", 0))
        if co.get("down"):
            raise TimeoutError
        return {"last": 10.0}

    monkeypatch.setattr(live_quote, "clients", lambda root: None)
    monkeypatch.setattr(live_quote, "nse_quote", nse)
    monkeypatch.setattr(live_quote, "bse_quote", lambda c, co, short=False: asked.append("BSE") or {"last": 9.0})
    monkeypatch.setattr(live_quote, "_quick", {})
    both, ask = {"nse": "X", "bse": "1"}, lambda t, **k: live_quote.quick(t, project, {"nse": "X", "bse": "1", **k}, patience=0.1)
    assert ask("A")["exchange"] == "NSE" and ask("A")["last"] == 10 and asked == ["NSE"]
    assert ask("B", down=True)["exchange"] == "BSE" and ask("C", nse=None)["exchange"] == "BSE"
    began = time.time()
    assert ask("D", slow=1)["exchange"] == "BSE" and ask("E", bse=None, slow=0)["last"] == 10 and time.time() - began < 3
    assert live_quote.quick("F", project, {**both, "nse": None, "bse": None}) is None
