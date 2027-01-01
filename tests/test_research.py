"""HedgeDelta Research (number 31), on small made-up data and without internet or Ollama."""
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hedgedelta import auth, info, shell  # noqa: E402
from hedgedelta.research import ask, board, build, forecast, graph, job, leads, net, reader, server, tone, who  # noqa: E402

E = "2026-09-30"


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    """A market of three companies, and the graph made of it."""
    root = tmp_path_factory.mktemp("research").resolve()
    days = [date(2026, 12, 18) - timedelta(days=i) for i in range(400) if (date(2026, 12, 18) - timedelta(days=i)).weekday() < 5]
    with duckdb.connect(str(root / "market.duckdb")) as con:
        con.execute("CREATE TABLE deals(ticker VARCHAR, exchange VARCHAR, deal_date DATE, deal_type VARCHAR, client_name VARCHAR, side VARCHAR, quantity BIGINT, price DOUBLE)")
        con.execute("INSERT INTO deals VALUES ('AAA', 'NSE', '2026-12-10', 'bulk', 'SHARP CAPITAL LLP', 'BUY', 1000000, 100), ('BBB', 'NSE', '2026-12-11', 'bulk', 'SHARP CAPITAL LLP', 'SELL', 1000000, 100)")
        con.execute("CREATE TABLE returns(date DATE, ticker VARCHAR, close DOUBLE, adj_close DOUBLE, ret FLOAT, gap_days SMALLINT, turnover BIGINT)")
        rows = [(d, t, 100, 100, 0.12 if t == "AAA" and d == date(2026, 12, 16) else 0.001 * ((d.day * k) % 7 - 3), 1, 10**9 if t == "AAA" and d == date(2026, 12, 16) else 10**8) for d in days for k, t in ((1, "AAA"), (2, "BBB"), (3, "CCC"))]
        con.executemany("INSERT INTO returns VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        con.execute("CREATE TABLE corporate_actions(ticker VARCHAR, exchange VARCHAR, ex_date DATE, subject VARCHAR)")
        con.execute("INSERT INTO corporate_actions VALUES ('AAA', 'NSE', '2026-12-17', 'Dividend - Rs 5')")
        con.execute("CREATE TABLE insider_trades(ticker VARCHAR, person VARCHAR, category VARCHAR, side VARCHAR, quantity DOUBLE, value DOUBLE, mode VARCHAR, link VARCHAR, traded_from DATE)")
        con.execute("INSERT INTO insider_trades VALUES ('AAA', 'Asha Verma', 'Director', 'Buy', 100000, 1e7, 'Market Purchase', NULL, '2026-12-01')")
        con.execute("CREATE TABLE credit_ratings(ticker VARCHAR, agency VARCHAR, rated_on DATE, rating VARCHAR, outlook VARCHAR, action VARCHAR, link VARCHAR)")
        con.execute("CREATE TABLE latest(ticker VARCHAR, close DOUBLE, date DATE, ret_1d DOUBLE, ret_1m DOUBLE, ret_1y DOUBLE, market_cap DOUBLE, pe DOUBLE, promoter_pct DOUBLE, revenue_12m DOUBLE, net_profit_12m DOUBLE, results_to DATE, sector VARCHAR)")
        con.execute("INSERT INTO latest VALUES ('AAA', 112, '2026-12-18', 0, 0, 0.1, 5e10, 20, 55, 1e10, 1e9, '2026-09-30', 'Steel')")
    m = build.Making()
    ids = {t: m.node(f"c:{t}", "company", n, t) for t, n in (("AAA", "Alpha Steel Limited"), ("BBB", "Beta Power Limited"), ("CCC", "Gamma Foods Limited"))}
    asha, trust, shell_ = m.node("p:ASHA VERMA", "person", "Asha Verma"), m.node("f:VERMA FAMILY TRUST", "firm", "Verma Family Trust"), m.node("f:ROUND TRADING", "firm", "Round Trading Private Limited")
    for t in ("AAA", "BBB"):
        m.link(asha, ids[t], "director", first="2020-01-01", last=E, facts=[build.fact(E, f"Director of {t}", source="Governance report, BSE", link="https://example.com/x")], label="Director")
    m.link(trust, ids["BBB"], "holds", last=E, facts=[build.fact(E, "Holds 8%", source="Holding")])
    m.link(trust, ids["CCC"], "holds", last=E, facts=[build.fact(E, "Holds 6%", source="Holding")])
    m.link(ids["AAA"], shell_, "loan", 1, 90e7, last=E, facts=[build.fact(E, "Loan, promoter controls it", 90e7, "Related-party filing")])
    m.link(ids["AAA"], shell_, "trade", -1, 80e7, last=E, facts=[build.fact(E, "Sale of goods, promoter controls it", 80e7, "Related-party filing")])
    found = leads.rounds(m, list(m.nodes.values()))
    for x in found:
        x["but"] = leads.BUT[x["kind"]]
    sat = [(t, d, "Board", a, b, 7, 8, None, None) for t, d, a, b in (("AAA", "2026-10-28", "11:00:00", "13:00:00"), ("BBB", "2026-10-28", "12:00:00", "14:00:00"), ("AAA", "2026-07-20", "11:00:00", "12:00:00"), ("BBB", "2026-07-25", None, None))]
    build.write(root, m, [], found, sat)
    from hedgedelta import press

    with press.table(root) as con:
        con.execute("INSERT INTO news BY NAME SELECT 'n1' AS news_id, 'Mint' AS source, 'press' AS kind, 'Alpha Steel jumps on big order from Beta Power' AS title, 'Shares rose.' AS summary, 'https://example.com/n1' AS url, TIMESTAMP '2026-12-16 10:00:00' AS published_at, TIMESTAMP '2026-12-16 10:01:00' AS fetched_at")
        con.executemany("INSERT INTO news_companies (news_id, ticker, matched_text, found_in) VALUES ('n1', ?, ?, 'title')", [["AAA", "Alpha Steel"], ["BBB", "Beta Power"]])
    return root


@pytest.fixture(scope="module")
def g(root):
    return graph.Graph(root)


def test_names():
    assert who.look("Mr. Mukul Agrawal") == who.look("AGRAWAL MUKUL")
    assert who.look("Tata Sons Pvt Ltd") == who.look("TATA SONS PRIVATE LIMITED") and who.look("Tata Sons Pvt Ltd")[0] == "f"
    assert who.look("Not applicable") is None


def test_what_a_related_party_deal_is():
    assert build.related_kind("Loan", "", True) == ("loan", 1)
    assert build.related_kind("Any other transaction", "Security Deposit received back", False) == ("repay", 0)
    assert build.related_kind("Any other transaction", "Loan limit approved", False) is None
    assert build.related_kind("Purchase of goods or services", "", False) == ("trade", 1) and build.related_kind("Sale of goods or services", "", False) == ("trade", -1)


def test_money_that_goes_round(g):
    x = next(x for x in g.leads if x["kind"] == "round")
    assert "lends to and sells to the same party" in x["title"] and "some companies fill in" in x["but"] and x["amount"] == 80e7


def test_everything_between_two_names(g):
    a, b, c = (g.at[f"c:{t}"] for t in ("AAA", "BBB", "CCC"))
    r = g.between(a, b)
    text = " ".join(d["text"] for d in r["dots"])
    assert "Asha Verma" in text and "sits on both boards" in text and "overlap (11:00 to 13:00 and 12:00 to 14:00)" in text
    assert "Sharp Capital LLP dealt in both within 1 days" in text and "Alpha Steel jumps" in text
    assert "no direct link in any filing, deal or story" in r["not_found"]
    far = g.between(a, c)
    assert any(d["group"] == "Over several steps" and "Verma Family Trust" in d["text"] for d in far["dots"])


def test_a_price_move_with_its_news(g):
    x = next(x for x in g.spikes("AAA") if x["day"] == "2026-12-16")
    assert {"News", "Dividend, bonus or split"} <= {y["kind"] for y in x["around"]} and x["early"][0]["text"].startswith("Asha Verma")
    move = g.at["m:AAA:2026-12-16"]
    assert any(g.nodes[o][1] == "news" for o, _ in g.near[move]) and "x:AAA:2026-12-17" in g.at


def test_profile_and_search(g):
    assert g.search("alpha steel")[0]["ticker"] == "AAA" and g.search("aaa")[0]["ticker"] == "AAA" and g.search("ashaa verma")[0]["name"] == "Asha Verma"
    p = g.profile(g.at["c:AAA"])
    assert p["facts"]["now"]["close"] == 112 and p["meetings"][0]["present"] == 7 and {"director", "loan", "mentions"} <= {k["kind"] for k in p["groups"]}


def test_the_model_cannot_make_up_names_or_links(monkeypatch):
    said = iter([{"names": [{"name": "Alpha Steel", "kind": "company"}, {"name": "Asha Verma", "kind": "person"}, {"name": "Infosys", "kind": "company"}], "links": [{"a": "Asha Verma", "link": "heads", "b": "Alpha Steel", "amount": ""}, {"a": "Asha Verma", "link": "invests in", "b": "Alpha Steel", "amount": "Rs 5 crore"}, {"a": "Infosys", "link": "acquires", "b": "Alpha Steel", "amount": ""}]}, {"answers": ["yes", "no"]}])
    monkeypatch.setattr(reader, "chat", lambda *a, **k: json.dumps(next(said)))
    got = reader.understand("m", "Alpha Steel names Asha Verma as chief executive")
    assert [n for n, _ in got["names"]] == ["Alpha Steel", "Asha Verma"] and got["links"] == [["Asha Verma", "heads", "Alpha Steel", ""]]


def test_ask_without_a_model(g, monkeypatch):
    monkeypatch.setattr(reader, "models", lambda: [])
    steps = []
    r = ask.answer(g, ask.Texts(g), "I want relationship between Alpha Steel and Beta Power", steps.append)
    assert [n["found"]["ticker"] for n in r["names"]] == ["AAA", "BBB"] and "Ollama is not running" in r["text"]
    assert any("both boards" in e["text"] for e in r["evidence"]) and any("found" in s for s in steps)
    assert ask.answer(g, ask.Texts(g), "who is Zzyzx Qwv", steps.append)["not_found"]


def test_references_are_checked():
    text = ask.check("It lent ₹90 crore [1][9]. It holds 12% [2, 1].", {1: "lent ₹90 crore", 2: "holds shares"})
    assert "[9]" not in text and "[2][1]" in text and text.endswith("so check it: 12%.")


def test_board_report():
    xml = b"""<x xmlns:i="u"><i:DateOfEndOfReportingPeriod contextRef="MainI">2026-09-30</i:DateOfEndOfReportingPeriod>
    <i:NameOftheDirector contextRef="D_CompBOD1">Asha Verma</i:NameOftheDirector><i:DirectorIdentificationNumberOfDirector contextRef="D_CompBOD1">01234567</i:DirectorIdentificationNumberOfDirector>
    <i:PositionOfDirectorInBoardOne contextRef="D_CompBOD1">Executive Director</i:PositionOfDirectorInBoardOne><i:DateOfAppointmentOfDirector contextRef="CompBOD1">2020-01-02</i:DateOfAppointmentOfDirector>
    <i:DatesOfMeetingIfAnyInTheRelevantQuarter contextRef="MeetingBOD1">2026-07-29</i:DatesOfMeetingIfAnyInTheRelevantQuarter><i:NumberOfDirectorsPresentInMeetingOfBoardOfDirectors contextRef="MeetingBOD1">7</i:NumberOfDirectorsPresentInMeetingOfBoardOfDirectors>
    <i:NameOfCommittee contextRef="MeetingComit1">Audit Committee</i:NameOfCommittee><i:DatesOfMeetingOfTheCommitteeInTheRelevantQuarter contextRef="MeetingComit1">2026-07-28</i:DatesOfMeetingOfTheCommitteeInTheRelevantQuarter></x>"""
    r = board.report("AAA", "l", xml)
    seat = r["seats"][0]
    assert seat[1] == "Asha Verma" and seat[4] == "2020-01-02" and "01234567" not in str(r) and seat[2] == board.mark("1234567")
    assert [x[1:4] for x in r["met"]] == [["2026-07-29", "Board", 7], ["2026-07-28", "Audit Committee", None]]
    html = "<tr><td>Date of board meeting considering dividend*</td><td>14-05-2026</td></tr><tr><td>Meeting commencement time*</td><td>11:00:00</td></tr><tr><td>Rate of Dividend</td><td><b>7.1</b></td></tr>"
    assert board.outcome("AAA", "l", html.encode())["decided"][0][1:5] == ["2026-05-14", "11:00:00", None, "Rate of Dividend: 7.1"]


def test_network_learns(tmp_path):
    """Companies of two groups, whose directors sit only on boards of their own group: the network must find the hidden links."""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(0)
    nodes = pd.DataFrame({"id": range(240), "kind": ["company"] * 80 + ["person"] * 160, "sector": [None] * 240})
    pairs = {(80 + i, int(c)) for i in range(160) for c in rng.choice(40, 5, replace=False) + 40 * (i % 2)}
    rows = [(a, b, "director", "2026-11-01" if k % 6 == 0 else "2024-01-01", "2026-11-01" if k % 6 == 0 else "2024-01-01", None, 1) for k, (a, b) in enumerate(sorted(pairs))]
    r = net.train(None, nodes=nodes, edges=pd.DataFrame(rows, columns=["a", "b", "kind", "first", "last", "amount", "times"]), steps=40, more=1)
    assert r["tested"] > 100 and r["auc"] > 0.65


def test_page_answers_only_with_the_secret(root, monkeypatch):
    monkeypatch.setattr(reader, "models", lambda: [])
    desk = server.Desk(root)
    desk.load()
    web = server.ThreadingHTTPServer(("127.0.0.1", 0), server.BaseHTTPRequestHandler)
    port = web.server_address[1]
    web.RequestHandlerClass = server.handler(desk, "secret", port)
    threading.Thread(target=web.serve_forever, daemon=True).start()

    def ask_(path, body=None, **headers):
        r = urllib.request.Request(f"http://127.0.0.1:{port}/{path}", data=body, headers=headers)
        try:
            with urllib.request.urlopen(r, timeout=10) as x:
                return x.status, x.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    try:
        assert ask_("")[0] == 404 and ask_("wrong/state")[0] == 404 and ask_("secret/state", Host="evil.example")[0] == 404 and ask_("secret/state", Origin="https://evil.example")[0] == 404
        assert "<title>HedgeDelta Research</title>" in ask_("secret/")[1] and json.loads(ask_("secret/search?q=alpha")[1])[0]["ticker"] == "AAA"
        assert json.loads(ask_("secret/state")[1])["ready"] and ask_("secret/profile?id=99999")[0] == 400
        assert ask_("secret/ask", b'{"q": "x"}', **{"Content-Type": "text/plain"})[0] == 404  # what a form of another site could send
        lines = [json.loads(x) for x in ask_("secret/ask", b'{"q": "relationship between AAA and BBB"}', **{"Content-Type": "application/json"})[1].splitlines()]
        assert "found" in lines[-2] or any("found" in x for x in lines) and "done" in lines[-1]
    finally:
        web.shutdown()


def test_the_page_opens_and_an_old_one_is_replaced(tmp_path):
    """Started as delta starts it: a program of its own."""
    from hedgedelta import system

    root = tmp_path / "data"
    root.mkdir()
    pid = lambda: json.loads(server.note(root).read_text())["pid"]  # noqa: E731
    try:
        first = server.open_page(root, show=False)
        with urllib.request.urlopen(first + "state", timeout=10) as r:
            assert json.loads(r.read())["ready"] is False
        old = pid()
        assert server.open_page(root, "tcs", show=False) == first + "#q=tcs"
        server.note(root).write_text(json.dumps({"address": first, "pid": old}))  # one from before an update
        assert server.open_page(root, show=False) != first and pid() != old
    finally:
        if server.note(root).exists():
            system.stop(pid())


def test_one_at_a_time(tmp_path):
    with job.alone(tmp_path, "graph") as mine:
        assert mine and job.running(tmp_path, "graph")
    assert not job.running(tmp_path, "graph") and job.told(tmp_path, "graph") is None


def story(at, effect, tells="event"):
    return {"id": 1, "at": at, "title": "x", "tells": tells, "effect": effect}


def test_news_and_price():
    now = time.strftime("%Y-%m-%d %H:%M")
    bad, price = [story(now, -2), story(now, -1), story(now, -1)], (-0.10, 0.01, 0.04, now[:10])
    assert tone.verdict(bad, price)["sure"] == "high" and "pulling the price down" in tone.verdict(bad, price)["says"]
    assert "yet the price went up" in tone.verdict(bad, (0.10, 0.01, 0.04, now[:10]))["says"]
    assert tone.verdict(bad, (-0.10, 0.01, 0.04, "2020-01-01"))["late"]  # a story after the last price cannot have moved it
    assert "no price of the last days" in tone.verdict(bad, None)["says"]
    assert tone.verdict([story(now, -2, "price already moved")], price)["news"] == 0  # a report of a fall is not its cause
    assert "No story" in tone.verdict([], price)["says"]


def test_stories_are_judged_once(root, monkeypatch):
    g = graph.Graph(root)
    g.fresh()
    monkeypatch.setattr(tone, "date", type("D", (date,), {"today": classmethod(lambda c: date(2026, 12, 20))}))
    left = tone.todo(g)
    assert {x[1] for x in left} == {"AAA", "BBB"} and len(tone.todo(g, ticker="AAA")) == 1
    monkeypatch.setattr(reader, "chat", lambda *a, **k: json.dumps({"answers": [{"n": 1, "tells": "event", "effect": "up", "strong": True, "why": "big order"}]}))
    assert tone.judge(g, "m", left) == 2 and not tone.todo(g)
    assert sorted(x[1] for x in tone.saved(root).values()) == [0, 2]  # the line the model left out counts as nothing
    assert [x["effect"] for x in tone.stories(g, left[0][1])] == [2]


@pytest.fixture(scope="module")
def past(tmp_path_factory):
    """Five years of forty shares, the last ten of which rise faster all the time."""
    import numpy as np

    days = [d for i in range(1900) if (d := date(2016, 1, 1) + timedelta(days=i)).weekday() < 5]

    def make(until):
        root = tmp_path_factory.mktemp("past")
        rng = np.random.default_rng(1)
        with duckdb.connect(str(root / "market.duckdb")) as con:
            con.execute("CREATE TABLE returns(date DATE, ticker VARCHAR, close DOUBLE, adj_close DOUBLE, ret FLOAT, turnover BIGINT)")
            con.execute("CREATE TABLE companies(ticker VARCHAR, security_type VARCHAR, instrument_type VARCHAR)")
            con.execute("CREATE TABLE fundamentals(ticker VARCHAR, period_end DATE, known_from TIMESTAMP, revenue DOUBLE, net_profit DOUBLE, total_equity DOUBLE, eps_basic DOUBLE, months INTEGER, nature VARCHAR)")
            con.execute("CREATE TABLE deals(ticker VARCHAR, deal_date DATE, client_name VARCHAR, side VARCHAR, quantity BIGINT, price DOUBLE)")
            con.execute("CREATE TABLE insider_trades(ticker VARCHAR, side VARCHAR, value DOUBLE, mode VARCHAR, traded_from DATE)")
            con.execute("CREATE TABLE bse_filings(ticker VARCHAR, filed_at TIMESTAMP)")
            import pandas as pd

            for k in range(40):
                r = rng.normal(0.002 if k >= 30 else 0.0, 0.01, len(days))
                p, t = 100 * np.exp(np.cumsum(r)), f"T{k}"
                d = pd.DataFrame({"date": pd.to_datetime(days), "ticker": t, "close": p, "adj_close": p, "ret": np.expm1(r), "turnover": 10**8})
                d = d[d["date"] <= pd.Timestamp(until)]  # noqa: F841 - read by the line below
                con.execute("INSERT INTO returns SELECT * FROM d")
                con.execute("INSERT INTO companies VALUES (?, 'Equity', 'Equity')", [t])
                for q in range(16):
                    end = date(2016 + q // 4, 3 * (q % 4) + 3, 28)
                    if (known := end + timedelta(days=40)) <= until:
                        con.execute("INSERT INTO fundamentals VALUES (?, ?, ?, 1e9, ?, 1e10, 10, 3, 'Consolidated')", [t, end, known, 1e8 * (1 + (k + q) % 5)])
        m = build.Making()
        for k in range(40):
            m.node(f"c:T{k}", "company", f"Test {k} Limited", f"T{k}")
        build.write(root, m, [], [], [])
        return root

    return make


def test_forecast_knows_nothing_of_later_days(past, monkeypatch):
    monkeypatch.setattr(forecast, "CROWD", 10)
    short, full = date(2019, 3, 29), date(2021, 1, 1)
    a, b = forecast.table(past(short), 1), forecast.table(past(full), 1)
    both = a.merge(b, on=["ticker", "date"], suffixes=("", "_later"))
    assert len(both) == len(a) > 10000
    for c in forecast.RANKED:
        assert ((both[c] - both[c + "_later"]).abs().fillna(0) < 1e-9).all() and (both[c].isna() == both[c + "_later"].isna()).all(), c


def test_forecast_is_tested_on_later_years(past, monkeypatch):
    monkeypatch.setattr(forecast, "CROWD", 10)
    root = past(date(2021, 1, 1))
    r = forecast.train(root)
    h = r["horizons"][60]
    assert h["right_side"] > 0.6 and 0.7 < h["inside"] < 0.9 and h["years"].startswith("2019")
    x = forecast.of(root, "T35")
    assert list(x["ahead"]) == ["5", "15", "30", "60", "90", "150"] and x["ahead"]["60"]["rank"] > 0.6 > forecast.of(root, "T3")["ahead"]["60"]["rank"] - 0.2
    low, _, _, high = x["ahead"]["150"]["range"]
    assert low < x["ahead"]["150"]["mid"] < high and forecast.of(root, "NOBODY")["ahead"] is None


def test_quick_questions():
    assert all(ask.FORETELL.search(q) for q in ("Where will TCS be in 30 days?", "predict infosys", "SBI next month")) and not ask.FORETELL.search("Is reliance undervalued?")


def test_in_the_menu(monkeypatch):
    monkeypatch.setattr(auth, "role", "root")
    monkeypatch.setattr(shell.State, "ticker", None)
    assert shell.typed("31") == ["research"] and shell.typed("31 mukul agrawal") == ["research", "mukul agrawal"] and shell.typed("research dr reddy's") == ["research", "dr reddy's"]
    assert "research" in info.EXAMPLES
    monkeypatch.setattr(auth, "role", "user")
    monkeypatch.setattr(auth, "tier", (100, None))
    assert auth.allowed("research") and 31 in shell.everything()  # the same as root




def test_the_globe(root, g):
    """Lines have a direction where there is one: a share that mirrors another, and good news."""
    from hedgedelta.research import globe

    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(2)
    a, noise = pd.Series(rng.normal(0, 0.02, 240)), pd.Series(rng.normal(0, 0.02, 240))
    pair = globe.Together.pair
    assert pair(a, a) == 1 and pair(a, -a + noise * 0.1) < -0.9 and pair(a[:100], a[:100]) is None
    assert pair(a, pd.concat([a[:120], -a[120:]])) is None  # it changed its direction: no tie

    class Both:
        last = "2026-12-18"

        def all(self, t):
            return [("BBB", 0.4), ("CCC", -0.3)], [("Energy", 0.7)]

        def shares(self, a, b):
            return -0.3

    i = g.at["c:AAA"]
    x = globe.around(g, Both(), i)
    assert {n["name"] for n in x["nodes"]} >= {"Beta Power Limited", "Gamma Foods Limited", "Energy", "Asha Verma"}
    assert sorted(l["r"] for l in x["links"] if l["kind"] == "price") == [-0.3, 0.4, 0.7]
    news = next(k for k, n in enumerate(g.nodes) if n and n[1] == "news")
    g.tones[(g.nodes[news][0], "AAA")] = ("event", -1, None)
    try:
        assert any(l.get("means") == "bad news" and l["r"] < 0 for l in globe.around(g, Both(), i)["links"])
    finally:
        g.tones.clear()
    assert all("r" not in l for l in globe.around(g, Both(), g.at["p:ASHA VERMA"])["links"])  # a seat on a board is neither good nor bad


def test_reliance_is_not_every_reliance():
    from hedgedelta import names

    k = names.Names([("RELIANCE", "Reliance Industries Limited", 1e10), ("RELINFRA", "Reliance Infrastructure Limited", 1e8)])
    assert k.find("NHAI ends contract with Reliance Infra", True) == {"RELINFRA": "Reliance Infra"} and k.find("Reliance Capital sold", True) == {} and "RELIANCE" in k.find("Reliance shares rise", True)


def test_a_share_without_a_change_does_not_stop_the_check(root):
    """The first day of a new share has a price but no change."""
    from types import SimpleNamespace

    with duckdb.connect(str(root / "market.duckdb")) as con:
        con.execute("INSERT INTO returns VALUES ('2026-12-17', 'NEW', 10, 10, NULL, NULL, 100)")
    keys = [f"n:{i}" for i in range(40)]
    g = SimpleNamespace(root=root, lock=threading.Lock(), at={k: i for i, k in enumerate(keys)}, tones={(k, "NEW" if i % 8 == 0 else "ABC"[i % 3] * 3): ("event", 1, "") for i, k in enumerate(keys)},
                        nodes=[(k, "news", k, None, json.dumps({"when": f"2026-{10 + i % 3}-{1 + i % 17:02d} 10:00"})) for i, k in enumerate(keys)])
    g.about = lambda i: json.loads(g.nodes[i][4])
    assert tone.check(g) is None or tone.check(g)["many"] >= 30


def test_the_copy_in_memory_answers_like_the_file_and_follows_it(root, tmp_path, monkeypatch):
    import os
    import shutil

    from hedgedelta.research import build as made, ram

    here = tmp_path / "data"
    here.mkdir()
    file = here / "market.duckdb"
    shutil.copy(root / "market.duckdb", file)
    monkeypatch.setattr(ram, "WANTED", {"returns": "ticker, date, ret"})
    asks = "SELECT ticker, date, ret FROM returns ORDER BY ALL"

    def rows(con):
        try:
            return con.execute(asks).fetchall()
        finally:
            con.close()

    try:
        old = rows(made.market(here, 1))
        assert old and ram.load(here) and rows(ram.market(here)) == old
        assert ram.kept.get(here, "x", lambda: 1) == 1 and ram.kept.get(here, "x", lambda: 2) == 1
        con = duckdb.connect(str(file))  # the copy does not hold the file: delta can write it
        con.execute("DELETE FROM returns WHERE ticker = 'AAA'")
        con.close()
        assert rows(ram.market(here)) == old  # the old copy answers until the new one is there
        long_ago = time.time() - 60
        os.utime(file, (long_ago, long_ago))
        ram.follow(here)
        assert rows(ram.market(here)) == [r for r in old if r[0] != "AAA"] and ram.kept.get(here, "x", lambda: 2) == 2
    finally:
        ram.drop(here)


def test_the_page_shows_the_last_state_before_the_graph_is_open(tmp_path):
    root = tmp_path / "data"
    (root / "research").mkdir(parents=True)
    server.start(root).write_text(json.dumps({"last": "AAA", "id": 1, "live": True, "globe": {"nodes": [], "links": []}, "news": [{"name": "</script><script>bad()"}]}), encoding="utf-8")
    web = server.ThreadingHTTPServer(("127.0.0.1", 0), server.BaseHTTPRequestHandler)
    web.RequestHandlerClass = server.handler(server.Desk(root), "secret", web.server_address[1])
    threading.Thread(target=web.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{web.server_address[1]}/secret/", timeout=10) as r:
            text = r.read().decode()
        given = text.split("window.START=")[1].split("</script>")[0]
        assert json.loads(given)["news"][0]["name"] == "</script><script>bad()" and "live" not in json.loads(given)  # and it cannot end the script
    finally:
        web.shutdown()


def test_a_trade_without_a_name_does_not_hide_the_price_moves(g, monkeypatch):
    jumps = g.jumps("AAA", 3, 40)
    monkeypatch.setattr(g, "jumps", lambda *a: (jumps[0], [*jumps[1], ("Insider trade", date(2026, 12, 14), None, None, 9e6)]))
    graph.ram.kept.of.clear()
    assert g.spikes("AAA")
    graph.ram.kept.of.clear()


def test_the_price_of_now_does_not_hold_up_the_page(monkeypatch):
    since, begun, go = tone.Since(Path("nowhere")), threading.Event(), threading.Event()
    monkeypatch.setattr(since, "of", lambda t, ask=True: (begun.set(), go.wait(5), since.got.update({t: (time.time(), 0.01)}))[-1])
    monkeypatch.setattr(since, "market", lambda ask=True: 0.0)
    assert since.soon("AAA") and begun.wait(5) and since.soon("AAA")  # asked behind the page, once
    go.set()
    end = time.time() + 5
    while since.soon("AAA") and time.time() < end:
        time.sleep(0.01)
    assert not since.soon("AAA")


def test_papers_from_arxiv_and_their_ideas():
    """Nik, 30 Dec 2026: research papers collected in the background, and trading ideas from them tested."""
    import numpy as np
    from hedgedelta.research import papers, strategies

    xml = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2612.01234v2</id><published>2026-12-29T10:00:00Z</published><updated>2026-12-29T10:00:00Z</updated>
      <title>Time-series momentum in emerging   markets</title><summary>We study cross-sectional momentum.</summary><author><name>A. Author</name></author>
      <category term="q-fin.PM"/><category term="q-fin.ST"/></entry></feed>"""
    (p,) = papers.parse(xml)
    assert p["id"] == "2612.01234" and p["title"] == "Time-series momentum in emerging markets" and p["section"] == "Portfolio management"
    assert p["idea"] == "momentum" and p["pdf"] == "https://arxiv.org/pdf/2612.01234"
    assert papers.family("A Kalman filter for trend detection") == "kalman" and papers.family("Option pricing under rough volatility") is None
    up = np.cumsum(np.full((300, 2), 0.001), axis=0) * np.array([1, -1])  # one share rising steadily, one falling
    up += np.random.default_rng(0).normal(0, 0.002, up.shape)
    s = strategies.kalman_slope(up)
    assert s[0] > 0 > s[1]


def test_quantocracy_daily_lists_are_read():
    from hedgedelta.research import papers

    xml = """<rss><channel><item><title>Recent Quant Links</title><pubDate>Tue, 29 Dec 2026 06:15:06 +0000</pubDate>
      <content:encoded xmlns:content="http://purl.org/rss/1.0/modules/content/"><![CDATA[<div class="qo-entry"><div class="qo-content-col"><a class="qo-title" href="https://alphaarchitect.com/vol-momentum/?x=1" target="_blank">Can Volatility Management Tame Momentum Crashes? [Alpha Architect]</a></p>
      <div class="qo-description">We look at momentum &amp; risk.</div></div></div>]]></content:encoded></item></channel></rss>"""
    (p,) = papers.parse_quanto(xml.replace('<rss>', '<rss xmlns:content="http://purl.org/rss/1.0/modules/content/">').replace(' xmlns:content="http://purl.org/rss/1.0/modules/content/"><![CDATA', '><![CDATA'))
    assert p["title"] == "Can Volatility Management Tame Momentum Crashes?" and p["authors"] == ["Alpha Architect"]
    assert p["published"] == "2026-12-29" and p["source"] == "Quantocracy" and p["idea"] == "momentum" and p["summary"] == "We look at momentum & risk."
    assert p["id"] == "q:https://alphaarchitect.com/vol-momentum"


def test_turnleaf_lists_and_signals_are_read():
    from hedgedelta.research import library, machine

    page = ('<p>01-Jan / Machine Learning / <a href="https://arxiv.org/abs/2512.24968" target="_blank">The Impact of LLMs &amp; News</a><br />\n'
            '02-Feb / Equities / <a href="https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1">Momentum Everywhere</a><br />')
    a, b = library.parse_list(page, 2026)
    assert a["id"] == "t:arxiv:2512.24968" and a["pdf"] == "https://arxiv.org/pdf/2512.24968" and a["published"] == "2026-01-01" and a["title"] == "The Impact of LLMs & News"
    assert b["host"] == "SSRN" and b["pdf"] == "" and b["idea"] == "momentum" and b["section"] == "#QuantLinkADay: Equities"
    s = library.signals("Insider purchases and short interest predict returns; momentum, momentum and more momentum.")
    assert s["momentum"] == 3 and s["insiders"] == 1 and s["short selling"] == 1
    assert machine.INSTITUTION.search("HDFC MUTUAL FUND A/C HDFC FLEXI CAP") and machine.INSTITUTION.search("ISHARES CORE MSCI EMERGING MARKETS ETF")
    assert not machine.INSTITUTION.search("GRAVITON RESEARCH CAPITAL LLP")


def test_portfolios_on_the_page_are_the_users_own(tmp_path, monkeypatch):
    """The page shows and saves only the portfolios of the delta user who opened it; prices are the market's, never typed."""
    from contextlib import contextmanager

    import duckdb

    from hedgedelta import auth
    from hedgedelta.research import folio, server

    db = tmp_path / "users.duckdb"

    @contextmanager
    def table(create=False):
        c = duckdb.connect(str(db))
        try:
            yield c
        finally:
            c.close()

    monkeypatch.setattr(auth, "table", table)
    monkeypatch.setattr(server.build, "folder", lambda root: tmp_path)
    t = server.ticket(tmp_path, "asha")
    assert server.who(tmp_path, t) == "asha" and server.who(tmp_path, "../x") is None and server.who(tmp_path, "A" * 30) is None
    with pytest.raises(PermissionError):
        folio.mine(tmp_path, None)
    with table() as con:
        portfolio_tables = __import__("hedgedelta.portfolio", fromlist=["_tables"])._tables
        portfolio_tables(con)
        con.execute("INSERT INTO portfolios (user_id, name, amount, risk) VALUES ('ravi', 'His', 100, 'low')")
    assert folio.mine(tmp_path, "asha") == [] and [p["name"] for p in folio.mine(tmp_path, "ravi")] == ["His"]
    folio.delete(tmp_path, "asha", "His")
    assert [p["name"] for p in folio.mine(tmp_path, "ravi")] == ["His"]
    with pytest.raises(ValueError):
        folio.save(tmp_path, "asha", {"name": "bad/name", "amount": 100, "risk": "low", "holdings": []})
    # every tab that offers the user's portfolios sees the same ones
    from hedgedelta import portfolio, shell
    with table() as con:
        con.execute("INSERT INTO portfolio_holdings (user_id, portfolio, ticker, shares, price, bought_on) VALUES ('ravi', 'His', 'TCS', 2, 50, DATE '2026-01-01'), ('ravi', 'His', 'INFY', 1, 10, DATE '2026-01-01')")
    assert portfolio.shares_of("ravi") == {"His": ["TCS", "INFY"]} and portfolio.held("ravi") == {"TCS": ["His"], "INFY": ["His"]}
    assert folio.holdings("ravi")["portfolios"] == {"His": ["TCS", "INFY"]} and folio.holdings("asha")["portfolios"] == {}
    assert shell.from_portfolio("2", ["TCS", "INFY"]) == "INFY" and shell.from_portfolio("500325", ["TCS"]) == "500325" and shell.from_portfolio("3", ["TCS"]) == "3"


def test_download_goes_on_after_a_restart_but_not_after_you_stop_it(tmp_path, monkeypatch):
    from hedgedelta import app, system

    started = []
    monkeypatch.setattr(app, "PROJECT", tmp_path)
    monkeypatch.setattr(app, "PAUSED", tmp_path / "logs" / "full_run.paused")
    monkeypatch.setattr(app, "resume_bse", lambda: None)
    monkeypatch.setattr(app, "download_pids", lambda: [])
    monkeypatch.setattr(app, "update_running", lambda: False)
    monkeypatch.setattr(system, "background", lambda cmd, cwd, log=None: started.append(cmd) or type("P", (), {"pid": 1})())
    monkeypatch.setattr(system, "resume_task", lambda on: "")
    (tmp_path / "logs").mkdir()
    log = tmp_path / "logs" / "full_run.log"
    log.write_text("##### 2026-12-30 10:00:00 START universe\n##### 2026-12-30 10:05:00 END universe exit=0\n##### 2026-12-30 10:05:01 START prices --from 2015-01-01\n")
    assert app.resume_download() and len(started) == 1  # the PC went off in the middle
    app.PAUSED.write_text("stopped by you\n")
    assert app.resume_download() is None and len(started) == 1  # you stopped it: it waits for you
    app.PAUSED.unlink()
    log.write_text(log.read_text() + "".join(f"##### 2026-12-30 11:00:00 END {s} exit=0\n" for s in app.STEPS) + "##### 2026-12-30 11:00:01 ALL STEPS FINISHED\n")
    assert app.resume_download() is None and len(started) == 1  # finished: nothing to take up


def test_suggested_portfolio_keeps_to_the_risk_and_the_amount():
    """The frontier suggestion on the real database: within the swing the risk allows, within the amount, spread over sectors."""
    from hedgedelta import app
    from hedgedelta.research import machine, suggest

    if not (app.data() / "market.duckdb").exists() or not (machine.result(app.data()) or {}).get("now"):
        pytest.skip("needs the market database and the predictor's ranks")
    x = suggest.suggest(app.data(), 1_000_000, "low", 15)
    assert x["put"] <= 1_000_000 and x["vol"] <= x["allowed_vol"] + 1e-3
    assert x["count"] >= 10 and max(p["weight"] for p in x["picks"]) <= x["assumptions"]["cap"] + 0.01
    assert sum(w for s, w in x["sectors"] if s in suggest.SAFE) >= suggest.FLOOR["low"] - 0.03
    assert all(a["vol"] <= b["vol"] + 1e-6 and a["ret"] <= b["ret"] + 1e-6 for a, b in zip(x["frontier"], x["frontier"][1:]))


def test_ssrn_papers_come_from_crossref_and_only_finance(tmp_path):
    from hedgedelta.research import library
    items = [{"DOI": "10.2139/ssrn.7820238", "title": ["Intraday Momentum on the Nasdaq-100"], "abstract": "<jats:p>Abstract We test momentum and momentum strategies in stock returns.</jats:p>",
              "created": {"date-parts": [[2026, 12, 22]]}, "author": [{"given": "A", "family": "B"}]},
             {"DOI": "10.2139/ssrn.1", "title": ["Peasant reserve zones"], "abstract": "Land and ecology.", "created": {"date-parts": [[2026, 12, 1]]}},
             {"DOI": "10.1016/x", "title": ["Stock returns"], "created": {"date-parts": [[2026, 1, 1]]}}]
    got = library.parse_crossref(items)
    assert [p["id"] for p in got] == ["ssrn:7820238"]
    p = got[0]
    assert p["published"] == "2026-12-22" and p["source"] == "SSRN" and p["pdf"] == "" and "abstract_id=7820238" in p["link"]
    assert library._weigh(p)["momentum"] == 3  # named in the title
    assert p not in library.wanted(tmp_path)  # its text is never fetched from SSRN


def test_whole_model_runs_with_tables_from_memory(tmp_path):
    import duckdb

    from hedgedelta.research.lab import model
    con = duckdb.connect(str(tmp_path / "market.duckdb"))
    con.execute("CREATE TABLE returns AS SELECT DATE '2024-01-01' + CAST(i AS INTEGER) AS date, t AS ticker, 100 * (1 + 0.001 * i * CAST(t = 'A' AS INTEGER) - 0.0005 * i * CAST(t = 'C' AS INTEGER)) AS adj_close, 1e6 AS turnover FROM range(400) r(i), (VALUES ('A'), ('B'), ('C')) s(t)")
    con.execute("CREATE TABLE bse_index_prices AS SELECT 'BSE SENSEX' AS index_name, DATE '2024-01-01' + CAST(i AS INTEGER) AS date, 1000.0 + i AS close FROM range(400) r(i)")
    con.close()
    assert [t["name"] for t in model.tables(tmp_path)] == ["bse_index_prices", "returns"]
    code = """import hd
px = hd.sql("SELECT date, ticker, adj_close FROM returns WHERE ticker <> 'B'")
s = px[px.date.astype(str).str.endswith('-01')].rename(columns={'adj_close': 'score'})
s['score'] = s.ticker.map({'A': 1.0, 'C': 0.0})
print('rows', len(px))
hd.show(hd.backtest(s, places=1, cost=0), inputs={'a': 2, 'b': 1})
"""
    said = []
    model.run(tmp_path, code, said.append, lambda: False)
    done = [x["done"] for x in said if "done" in x][0]
    assert done["year"] > done["all"] > 0 and done["hit"] == 1 and done["inputs"] == {"a": 2.0, "b": 1.0} and "rows 800" in done["printed"]
    assert any("Copying returns into memory" in x.get("step", "") for x in said)
    with pytest.raises(model.Wrong):
        model.run(tmp_path, "import hd\\nraise SystemExit(3)", said.append, lambda: False)
    model.save(tmp_path, "nik", "My model", "x = 1")
    assert model.start(tmp_path, "nik")["files"] == ["My model.py"] and model.start(tmp_path, "other")["files"] == []
    model.save(tmp_path, "nik", "My model", "int main(){}", "c")
    assert model.load(tmp_path, "nik", "My model.c")["lang"] == "c" and "My model.c" in model.start(tmp_path, "nik")["files"]
    with pytest.raises(ValueError):
        model.save(tmp_path, "nik", "../evil", "x")


def test_hft_paper_fills_wait_for_latency_and_queue():
    from datetime import datetime, timedelta

    from hedgedelta import hft
    t0 = datetime(2026, 12, 30, 10)
    look = lambda i, bid, ask, last, vol, bq=1000, aq=1000: hft.Book(t0 + timedelta(seconds=i), [(bid, bq)], [(ask, aq)], last, vol)  # noqa: E731

    class Once:  # buys once at the bid as a limit order
        key, done = "test", False

        def want(self, b, held, size):
            if self.done:
                return []
            self.done = True
            return [("buy", "limit", b.bid)]

    p = hft.Paper(Once())
    p.step(look(0, 100.0, 100.05, 100.0, 0))      # decides; the order is still travelling
    assert p.acct.held == 0 and p.orders and not p.orders[0].live
    p.step(look(1, 100.0, 100.05, 100.0, 0, bq=800))  # arrives behind 800 at its price
    assert p.orders[0].live and p.orders[0].ahead == 800
    p.step(look(2, 100.0, 100.05, 100.0, 500))      # 500 traded at its price: still 300 in front
    assert p.acct.held == 0 and p.orders[0].ahead == 300
    q = p.orders[0].qty
    p.step(look(3, 100.0, 100.05, 100.0, 500 + 300 + q))  # the queue in front is gone, then it fills
    assert p.acct.held == q and not p.orders and p.acct.paid > 0

    class Market:
        key = "test"

        def want(self, b, held, size):
            return [("buy", "market", None)] if not held else []

    m = hft.Paper(Market())
    m.step(look(0, 100.0, 100.05, 100.0, 0))
    m.step(look(1, 101.0, 101.05, 101.0, 0, aq=10))  # it arrives late, when the price has moved: it pays the new price, and only 10 are there
    assert m.acct.fills[0][3] == 101.05 and m.acct.held == 10 and m.acct.refused == 1


def test_hft_keeps_each_look_for_a_replay(tmp_path):
    from datetime import datetime

    from hedgedelta import hft
    con = hft.store(tmp_path)
    b = hft.Book(datetime(2026, 12, 30, 10, 0, 1), [(100.0, 5)], [(100.05, 7)], 100.0, 12, 99.9, 0.25)
    hft.keep(con, "X", b)
    con.close()
    assert hft.sessions(tmp_path, "X") == [("2026-12-30", 1)]
    back = hft.recorded(tmp_path, "X", "2026-12-30")[0]
    assert back.bids == [(100.0, 5)] and back.asks == [(100.05, 7)] and back.latency == 0.25 and back.volume == 12


def test_the_default_engine_compiles_in_c_cpp_and_rust(tmp_path):
    from hedgedelta.research.lab import languages, model
    ready = languages.ready(tmp_path)
    for lang in ("c", "cpp", "rust"):
        if not ready[lang]:
            continue
        work = tmp_path / lang
        work.mkdir()
        exe = model.compile_model(tmp_path, lang, model.DEFAULTS[lang].read_text(encoding="utf-8"), work, lambda x: None, lambda: False)
        assert Path(exe[0]).exists()


def test_profit_and_loss_by_day_month_and_year():
    from datetime import date

    from hedgedelta.research.folio import profit_and_loss

    r = profit_and_loss([(date(2025, 12, 30), 101000), (date(2025, 12, 31), 99000), (date(2026, 1, 2), 103000), (date(2026, 2, 3), 110000)], 100000)
    assert [d["rupees"] for d in r["daily"]] == [1000, -2000, 4000, 7000]
    assert [(m["when"], m["rupees"]) for m in r["monthly"]] == [("2025-12", -1000), ("2026-01", 4000), ("2026-02", 7000)]
    assert [(y["when"], y["rupees"]) for y in r["yearly"]] == [("2025", -1000), ("2026", 11000)] and r["total"] == 10000
    assert profit_and_loss([], 5)["daily"] == []


def test_cache_keeps_an_answer_until_its_files_change(tmp_path):
    from hedgedelta.research import cache

    f, made = tmp_path / "x.json", []
    f.write_text("1")
    make = lambda: made.append(1) or len(made)
    assert cache.get(tmp_path, "k", cache.stamp(f), make) == 1 and cache.get(tmp_path, "k", cache.stamp(f), make) == 1
    cache._mem.clear()
    assert cache.get(tmp_path, "k", cache.stamp(f), make) == 1 and len(made) == 1  # from disk after a restart
    f.write_text("22")
    assert cache.get(tmp_path, "k", cache.stamp(f), make) == 2


def test_every_menu_number_is_in_a_group():
    from hedgedelta import shell

    shown = {n for _, ns in shell.GROUPS for n in ns}
    assert set(range(1, 39)) - shell.MERGED <= shown and not shown & shell.MERGED  # merged numbers (Nik, 1 Jan 2027) leave the menu


def test_cache_gives_the_last_answer_while_it_makes_a_new_one(tmp_path):
    import threading
    import time as _t

    from hedgedelta.research import cache

    gate = threading.Event()
    assert cache.get(tmp_path, "s", 1, lambda: "old", stale=True) == "old"  # nothing kept: made at once
    assert cache.get(tmp_path, "s", 2, lambda: gate.wait(5) and "new", stale=True) == "old"  # kept one given while the new one is made
    gate.set()
    for _ in range(400):
        if cache.get(tmp_path, "s", 2, lambda: "again", stale=True) == "new":
            break
        _t.sleep(0.05)
    assert cache.get(tmp_path, "s", 2, lambda: "again", stale=True) == "new"


def test_moves_say_which_holding_gained_or_lost_in_each_period():
    from datetime import date, datetime

    from hedgedelta.research import moves

    hold = [{"ticker": "A", "shares": 10, "price": 100, "bought_on": date(2026, 1, 5)}, {"ticker": "B", "shares": 5, "price": 200, "bought_on": date(2026, 1, 5)}]
    data = {"A": [(date(2026, 1, 2), 100, 100), (date(2026, 1, 5), 100, 100), (date(2026, 1, 6), 110, 110)],
            "B": [(date(2026, 1, 2), 200, 200), (date(2026, 1, 5), 200, 200), (date(2026, 1, 6), 190, 190)]}
    days = moves.daily(hold, data, date(2026, 1, 5), "day")
    assert [d["when"] for d in days] == ["2026-01-05", "2026-01-06"] and days[-1]["rupees"] == 50
    assert [(f["ticker"], f["rupees"]) for f in days[-1]["firms"]] == [("A", 100), ("B", -50)] and not days[-1]["before"]
    pts = [(datetime(2026, 1, 6, 9, 15), {"A": 1000.0}), (datetime(2026, 1, 6, 9, 16), {"A": 1000.0}), (datetime(2026, 1, 6, 9, 17), {"A": 1010.0})]
    mins = moves._periods(pts, "minute", None, lambda m: m.strftime("%H:%M"))
    assert [m["when"] for m in mins] == ["09:17"]  # a minute when nothing moved is left out
