"""What the lists of news and deals say, saved files, and tables for a normal user."""
from datetime import date, datetime

import re
import pandas as pd
import pytest
from test_app import people, project  # noqa: F401

from hedgedelta import app, auth, feeds, files, headlines, tables
from hedgedelta.text import num, stamp


def test_each_investor_has_one_name():
    from collections import Counter

    from hedgedelta import investor_names as names

    b = names.Book(Counter({"RAKESH JHUNJHUNWALA": 6, "JHUNJHUNWALA RAKESH": 10, "RAKESH RADHEYSHYAM JHUNJHUNWALA": 13, "REKHA JHUNJHUNWALA": 1, "RAKESH JAIN": 1, "HANS METALS LTD.": 3, "LIMITED HANS METALS": 4,
                            "HANS METALS LIMITED": 2, "BIG STEEL LIMITED": 1, "A & B CO": 1, "B AND A COMPANY": 1, "D'SOUZA P": 1, "": 9}))
    assert b.standard("jhunjhunwala  Rakesh") == b.standard("RAKESH JHUNJHUNWALA") == "RAKESH JHUNJHUNWALA"  # first name first, also if the other way is used more
    assert b.standard("Rakesh Radheyshyam Jhunjhunwala") == "RAKESH RADHEYSHYAM JHUNJHUNWALA"  # one name more: not the same for certain
    assert b.standard("LIMITED HANS METALS") == "HANS METALS LTD." and b.spellings(["hans metals ltd"]) == ["HANS METALS LIMITED", "HANS METALS LTD.", "LIMITED HANS METALS"]
    assert names.key("A & B CO") == names.key("B AND A COMPANY") and b.find("dsouza") == ["D'SOUZA P"] and b.standard("Nobody  here") == "NOBODY HERE" and b.standard("") == ""
    assert sorted(b.find("jhunjhun rak")) == ["RAKESH JHUNJHUNWALA", "RAKESH RADHEYSHYAM JHUNJHUNWALA"]


def news(*rows):
    return [(datetime(2026, 12, d, h, m), "ADANIENT", src, title, f"https://x/{i}") for i, (d, h, m, src, title) in enumerate(rows)]


def test_headlines():
    rows = news((17, 18, 57, "Reuters", "Adani Enterprises in talks over airline venture - Reuters"),
                (17, 19, 5, "CNBC TV18", "Stocks to Watch: Adani Enterprises, Infosys - CNBC TV18"),
                (18, 11, 46, "Business Standard", "BSE seeks clarification from Adani Enterprises on airline report - Business Standard"),
                (18, 11, 38, "The Economic Times", "BSE seeks clarification from Adani Enterprises over report on airline venture with IndiGo co-founder Rakes - The Economic Times"),
                (18, 12, 0, "Mint", "Gangwal buys a house - Mint"))
    out, rounds, other, repeats = headlines.tidy(rows, {"ADANIENT": "Adani Enterprises Limited"})
    assert (rounds, other, repeats) == (1, 1, 1) and len(out) == 2
    assert out[0].source == "The Economic Times" and out[0].also == ["Business Standard"] and out[0].title.endswith("Rakes…")
    assert out[1].title == "Adani Enterprises in talks over airline venture"
    assert len(headlines.tidy(rows, {}, everything=True)[0]) == 5
    assert headlines.clean("A title - CNBC TV18 - LinkedIn", {"CNBC TV18", "LinkedIn"}) == "A title"


def test_numbers_and_times():
    assert [num(n) for n in (0, 999, 1000, 8600000, 16439984, -123456)] == ["0", "999", "1,000", "86,00,000", "1,64,39,984", "-1,23,456"]
    assert num(2498.3, 2) == "2,498.30" and num(-0.001, 2) == "0.00"
    assert stamp(datetime.fromisoformat("2026-12-19T09:37:00+00:00")) == "19 Dec 2026 15:07 IST"


def deal(kind, side, client, n, exchange="NSE", also=None, group=None):
    return (date(2026, 9, 25), "ADANIENT", kind, side, client, n, 2905.0, n * 2905 / 1e7, exchange, also, group)


def test_deals_count_once_and_name_the_group(capsys):
    g = "promoter group"
    rows = [deal("block", "SELL", "INFINITE", 8600000, also="bulk", group=g), deal("bulk", "SELL", "INFINITE", 8600000, also="block", group=g), deal("block", "BUY", "PROPERTIES", 8600000, group=g)]
    app.emit(feeds.deal_parts("Deals", rows, "ADANIENT", "Fetched live 19 Dec 2026 15:07 IST from NSE. BSE did not answer (Timeout).", "30 Sep 2026"))
    text = capsys.readouterr().out
    assert "86,00,000" in text and "bought ₹2,498.30 crore, sold ₹2,498.30 crore" in text and "Count it once" in text and "transfer inside the group" in text
    assert "BSE not checked" in text and "Both exchanges" not in text
    app.emit(feeds.deal_parts("Deals", [deal("block", "BUY", "FUND", 100), rows[0]], "ADANIENT", None))
    text = capsys.readouterr().out
    assert "transfer inside" not in text and "Both exchanges were checked" in text
    assert feeds.is_promoter("ADANI PROPERTIES PVT LTD", [feeds.plain("Adani Properties Private Limited")]) and not feeds.is_promoter("ADANI PROP FUND", ["adani properties private limited"])
    xml = '<a:NameOfTheShareholder contextRef="D_OthersIndianShareholders_1">Adani Infra (India) Limited</a:NameOfTheShareholder><a:NameOfTheShareholder contextRef="D_MutualFunds_1">Some Fund</a:NameOfTheShareholder>'
    assert feeds.PROMOTER.findall(xml) == ["Adani Infra (India) Limited"]


def test_saved_files(project, monkeypatch, capsys):  # noqa: F811
    assert files.place("a.csv") == project / "data" / "exports" / "root" / "a.csv"
    for bad in ("a.txt", "/nowhere/a.csv"):
        with pytest.raises(app.Stop):
            files.place(bad)
    for name in ("a.csv", "a.xlsx", "a.parquet"):
        assert app.main(["sql", "SELECT 'Tata ₹' AS what, 8600000 AS n", "--csv", name]) == 0
        assert app.main(["files", "show", name]) == 0
        assert "Tata ₹" in capsys.readouterr().out
    assert (files.folder() / "a.csv").read_bytes().startswith(b"\xef\xbb\xbf") and len(files.mine()) == 3 and len(list(files.folder().iterdir())) == 3
    assert app.main(["sql", "SELECT 1", "--csv", "a.csv"]) == 1  # exists already, and nobody to ask
    assert app.main(["files"]) == 0 and "a.parquet" in capsys.readouterr().out
    assert app.main(["files", "show", "../../users.duckdb"]) == 1
    opened = []
    monkeypatch.setattr(files.system, "open_file", opened.append)
    assert app.main(["files", "open", "a.xlsx"]) == 0 and opened == [files.folder() / "a.xlsx"]
    monkeypatch.setattr("builtins.input", lambda q="": "n")
    assert app.main(["files", "delete", "a.csv"]) == 0 and len(files.mine()) == 3
    monkeypatch.setattr("builtins.input", lambda q="": "y")
    assert app.main(["files", "delete", "a.csv"]) == 0 and len(files.mine()) == 2


def test_open(project, monkeypatch, capsys):  # noqa: F811
    import webbrowser

    went = []
    monkeypatch.setattr(webbrowser, "open", lambda u: went.append(u) or True)
    app.LINKS.clear()
    assert app.main(["open", "1"]) == 1
    app.number_links(["https://a/1", "-", "javascript:alert(1)"])
    assert [app.main(["open", str(n)]) for n in (1, 2, 3, 4)] == [0, 1, 1, 1] and went == ["https://a/1"]


def test_a_user_sees_only_their_companies_in_tables(people, project, capsys):  # noqa: F811
    from hedgedelta.storage import Store

    s = Store(project / "data")
    s.write(pd.DataFrame({"nse_symbol": ["TCS", "INFY"], "bse_code": ["532540", "500209"], "isin": ["INE467B01029", "INE009A01021"], "name": ["Tata Consultancy", "Infosys"], "bse_symbol": ["TCS", "INFY"], "bse_name": ["TCS", "INFY"]}), "universe", "companies")
    login = ("sagnik", "test-sagnik")
    people(*login, argv=["add", "TCS"])
    capsys.readouterr()
    assert people(*login, argv=["export", "companies"]) == 0
    text = capsys.readouterr().out
    assert "Tata" in text and "Infosys" in text  # every company, as for root
    assert people(*login, argv=["tables"]) == 0 and "users" not in capsys.readouterr().out  # but not the accounts
    assert people(*login, argv=["export", "users"]) == 1
    assert people("root", "test-root", argv=["export", "companies"]) == 0 and "Infosys" in capsys.readouterr().out


def test_numbers_mean_the_same_everywhere(project, monkeypatch):  # noqa: F811
    from hedgedelta import shell

    names = {n: {x[1] for x in who.values()} for n, who in shell.MENU.items()}
    assert all(len(x) == 1 for n, x in names.items() if n != 1)
    for role in ("root", "user"):
        monkeypatch.setattr(auth, "role", role)
        monkeypatch.setattr(shell.State, "ticker", None)
        outside = {n: x[1] for n, x in shell.place().items()}
        monkeypatch.setattr(shell.State, "ticker", "TCS")
        inside = {n: x[1] for n, x in shell.place().items()}
        assert inside.items() <= outside.items() and inside[7] == "News"
    assert tables.ALL


def test_buys_are_red_and_sells_green(monkeypatch):
    import io
    from datetime import date

    from rich.console import Console

    from hedgedelta import feeds

    rows = [(date(2026, 12, 18), "LENSKART", "block", side, client, 1152, 710.0, 817.94, "NSE", side == "SELL", False)
            for side, client in (("SELL", "BULK BUY ₹ TRADERS"), ("BUY", "A FUND WITH A RATHER LONG NAME, MAURITIUS LIMITED"))]
    for width in (200, 105, 70):  # a plain table, one with wrapped names, two lines for each deal
        monkeypatch.setattr(app, "out", Console(file=io.StringIO(), force_terminal=True, color_system="truecolor", width=width, highlight=False))
        for part in feeds.deal_parts("Deals", rows, None, None):
            app.out.print(part)
        text = app.out.file.getvalue()
        red, green = (re.findall(rf"\x1b\[1;38;2;{n}m([^\x1b]*)", text) for n in ("255;107;104", "79;209;139"))
        assert "buy" in " ".join(red).lower() and "sell" not in " ".join(red).lower(), width
        assert "sell" in " ".join(green).lower() and "buy" not in " ".join(green).lower() and "TRADERS" not in " ".join(green), width


def test_totals_of_a_client(people, project, monkeypatch, capsys):  # noqa: F811
    from hedgedelta import shell

    d = lambda kind, side, client, n, price=100.0, on="BSE": (date(2026, 12, 2), "LENSKART", kind, side, client, n, price, n * price / 1e7, on, None, None)  # noqa: E731
    rows = [d("bulk", "SELL", "SVF", 3_000_000), d("block", "SELL", "SVF", 1_000_000), d("block", "SELL", "SVF", 2_000_000),  # the bulk deal is the two block deals
            d("block", "BUY", "GOLDMAN EUROPE", 1_000_000), d("bulk", "BUY", "GOLDMAN EUROPE", 3_000_000, 200.0, "NSE"), d("block", "BUY", "GOLDMAN MAURITIUS", 500_000)]
    once, both, differ = feeds.counted(rows)
    assert sum(r[5] for r in once if r[4] == "SVF") == 3_000_000 and both == {0, 1, 2} and not differ
    more = [d("bulk", "SELL", "X", 5), d("block", "SELL", "X", 3)]
    assert feeds.counted(more)[0] == more[:1] and feeds.counted(more)[2]
    assert feeds.find_clients(rows, "goldman europe") == ["GOLDMAN EUROPE"] and len(feeds.find_clients(rows, "gold")) == 2 and not feeds.find_clients(rows, "zzz")
    app.emit(feeds.client_parts(["GOLDMAN EUROPE"], [r for r in rows if r[4] == "GOLDMAN EUROPE"], "LENSKART", None, 30))
    text = capsys.readouterr().out
    assert re.search(r"Bought +40,00,000 +175\.00 +70\.00 +NSE \+ BSE", text) and re.search(r"Bought +30,00,000 +200\.00 +60\.00 +NSE", text) and "bought 40,00,000 shares more" in text
    assert re.search(r"Price ₹ +100\.00 +200\.00 +175\.00 +100\.00", text) and re.search(r"Quantity +10,00,000 +30,00,000 +20,00,000 +20,00,000", text) and re.search(r"₹ crore +10\.00 +60\.00 +35\.00 +50\.00", text)
    app.emit(feeds.deal_parts("Deals", rows, "LENSKART", None))
    assert "sold ₹30.00 crore" in capsys.readouterr().out  # and not 60
    found = type("F", (), {"rows": rows})
    monkeypatch.setattr(feeds, "gather", lambda a: ("LENSKART", found, None))
    monkeypatch.setattr(shell.State, "last", ["deals", "LENSKART", "--days", "30", "--client", "OLD"])
    base = ["deals", "LENSKART", "--days", "30", "--client"]
    answers = iter(["1", "nobody", "gold", "3", "all"])
    monkeypatch.setattr(shell, "ask_line", lambda q: next(answers))
    assert shell.client_totals() == [*base, "GOLDMAN EUROPE"]  # the largest
    assert shell.client_totals() == [*base, "GOLDMAN MAURITIUS"] and shell.client_totals("gold") == [*base, "gold"] and shell.client_totals("svf") == [*base, "SVF"]
    assert shell.trail().endswith("c>>2>> ") and "c Another client" in shell.short()  # SVF keeps its number in a search
    assert shell.client_totals("3")[-1] == "GOLDMAN MAURITIUS" and shell.trail().endswith("c>>3>> ")
    monkeypatch.setattr(shell.State, "client", None)
    assert "c Client totals" in shell.short() and "c>>" not in shell.trail()
    monkeypatch.setattr(shell.State, "last", ["news", "TCS"])
    with pytest.raises(app.Stop):
        shell.client_totals()
    assert "c Client totals" not in shell.short()


def test_current_downloads(tmp_path, monkeypatch, capsys):
    from argparse import Namespace

    from hedgedelta import progress

    monkeypatch.setattr(app, "PROJECT", tmp_path)
    monkeypatch.setattr(app, "download_pids", lambda: [1])
    once = lambda: (progress.show(Namespace(once=True)), capsys.readouterr().out)[1]  # noqa: E731
    assert "Not started" in once()
    start = "##### 2026-12-18 10:00:00 START universe\n##### 2026-12-18 10:00:06 END universe exit=0\n##### 2026-12-18 10:00:06 START prices --from 2026-12-07\n"
    (tmp_path / "logs").mkdir()
    (tmp_path / "data" / "_cache").mkdir(parents=True)
    log = tmp_path / "logs" / "full_run.log"
    log.write_text(start)  # no bar in the log: the files tell
    (tmp_path / "data" / "prices" / "nse" / "2026").mkdir(parents=True)
    for d in ("07", "08", "09", "10"):
        (tmp_path / "data" / "prices" / "nse" / "2026" / f"202612{d}.parquet").write_text("x")
    (tmp_path / "data" / "_cache" / "no_bhavcopy_NSE.txt").write_text("20261211\n")
    text = once()
    assert "Downloading now: daily prices (step 2 of" in text and f"[{'=' * 15 + '>':<30}]  50.0%   5 of 10 days" in text and "BSE" in text and " 0.0%   0 of 10" in text and "Last saved: NSE prices of" in text
    log.write_text(start + "##### 2026-12-18 11:00:00 END prices exit=0\n##### 2026-12-18 11:00:00 START financials --from 2018-01-01\nfinancials:  25%|##   | 50/200 [10:00<30:00,  12s/co]")
    text = once()
    assert "financial statements" in text and " 25.0%   50 of 200 companies" in text and "About 30 min left" in text
    monkeypatch.setattr(app, "download_pids", lambda: [])
    assert "Stopped in: financial statements" in once() and "Number 18 continues it" in once()
    assert "100.0%" in progress.bar(3, 3).plain and "99.9%" in progress.bar(9999, 10000).plain and "0.0%" in progress.bar(0, 0).plain


def test_a_company_without_recent_deals_shows_its_earlier_ones(monkeypatch, capsys):
    from argparse import Namespace

    from hedgedelta import shell

    old = [(date(2026, 6, 24), "TCS", "block", side, client, 183328, 2059.6, 37.76, "NSE", None) for side, client in (("BUY", "FUND A"), ("SELL", "FUND B"))]
    asked = []

    def gather(a):
        asked.append(a.days)
        rows = [r for r in old if a.days > 365]
        return "TCS", app.Found(["Date", *feeds.TIME_NAMES], [(*r, "2026-12-19 23:00:00", False) for r in rows], None, None), "Fetched live from NSE and BSE."

    monkeypatch.setattr(feeds, "gather", gather)
    monkeypatch.setattr(feeds, "promoters", lambda t: ([], ""))
    a = {"symbol": None, "ticker": "TCS", "csv": None, "force": False, "client": None, "limit": None}
    feeds.deals(Namespace(**a, days=90))
    text = " ".join(capsys.readouterr().out.split())
    assert asked == [90, 5 * 365] and "TCS had no block or bulk deal in the last 90 days. The latest was on 24 Jun 2026." in text and "FUND A" in text and "0.5%" in text
    feeds.deals(Namespace(**{**a, "client": "fund b"}, days=90))
    assert "FUND B in TCS, last 5 years" in capsys.readouterr().out
    monkeypatch.setattr(shell.State, "last", ["deals", "TCS", "--days", "90"])
    assert shell.client_totals("fund a") == ["deals", "TCS", "--days", str(5 * 365), "--client", "FUND A"]


def test_a_filing_shows_its_own_summary():
    import duckdb

    con = duckdb.connect()
    con.execute("CREATE TABLE announcements (announced_at TIMESTAMP, ticker VARCHAR, exchange VARCHAR, category VARCHAR, details VARCHAR, subject VARCHAR, attachment_url VARCHAR, announcement_id VARCHAR, fetched_at TIMESTAMP, fetched_approx BOOLEAN)")
    con.execute("CREATE TABLE announcement_summaries (id VARCHAR, announcement_id VARCHAR, summary VARCHAR)")
    for i, t in (("1", "TCS"), ("2", "ITC"), ("3", "INFY")):
        con.execute("INSERT INTO announcements VALUES ('2026-12-18', ?, 'NSE', 'Updates', 'A filing', '', NULL, ?, now(), false)", [t, i])
        if t != "INFY":
            con.execute("INSERT INTO announcement_summaries VALUES (?, ?, ?)", [i, i, f"About {t}"])
    got = {r[1]: r[4] for r in con.execute(app.ANN).fetchall()}
    assert got["TCS"].endswith("About TCS") and got["ITC"].endswith("About ITC") and "summary" not in got["INFY"]


@pytest.mark.parametrize("width", [150, 100, 60, 30])
def test_tables_stand_in_a_border(monkeypatch, width):
    import io

    from rich.console import Console

    rows = [(date(2026, 12, 18), i, "words " * 12) for i in range(60)]
    out = Console(file=io.StringIO(), width=width, force_terminal=True, color_system=None, highlight=False, legacy_windows=False)
    monkeypatch.setattr(app, "out", out)
    for x in app.grid(["Date", "Number", "Long text"], rows)[1]:
        out.print(x, soft_wrap=isinstance(x, app.Text))
    text = out.file.getvalue().split("╭─ SQL")[0]  # the SQL box under it, on its own
    lines = [x for x in text.splitlines() if not x.startswith("Row ")]
    assert all(x[:1] in "╭│├╰" and x.rstrip()[-1:] in "╮│┤╯" and len(x.rstrip()) <= width for x in lines) and "2026-12-18" in lines[3 if width > 30 else 1]
    if width > 30:  # one copper box, also where it is printed in pieces: top, the rule under the header, bottom
        assert len({len(x.rstrip()) for x in lines}) == 1 and sum(x[:1] in "╭├╰" for x in lines) == 3
    assert "select * from t" in out.file.getvalue()
    assert out.file.getvalue().count("words") == 60 * 12


def test_no_border_in_a_pipe(capsys):
    app.emit(app.grid(["Ticker", "Price"], [("TCS", 1.5)])[1])
    assert "=" not in capsys.readouterr().out


def test_portfolio_of_an_investor(monkeypatch, tmp_path, capsys):
    from argparse import Namespace

    import duckdb

    from hedgedelta import investor, lists, shell

    (tmp_path / "data").mkdir()
    con = duckdb.connect(str(tmp_path / "data" / "market.duckdb"))
    con.execute("CREATE TABLE deals (ticker VARCHAR, exchange VARCHAR, deal_date DATE, deal_type VARCHAR, client_name VARCHAR, side VARCHAR, quantity BIGINT, price DOUBLE, fetched_at TIMESTAMP, fetched_approx BOOLEAN)")
    con.execute("CREATE TABLE price_adjustments (ticker VARCHAR, exchange VARCHAR, ex_date DATE, split_bonus_factor DOUBLE)")
    con.execute("CREATE TABLE latest (ticker VARCHAR, date DATE, close DOUBLE)")
    for x in (("TCS", "NSE", "2015-03-02", "bulk", "Big  Fund", "BUY", 1_000_000, 100), ("TCS", "NSE", "2020-03-02", "block", "BIG FUND", "SELL", 500_000, 200), ("TCS", "NSE", "2020-03-02", "bulk", "FUND, BIG", "SELL", 500_000, 200),
              ("INFY", "BSE", "2019-05-06", "bulk", "BIG FUND.", "SELL", 100_000, 1000), ("INFY", "BSE", "2021-05-06", "bulk", "BIG FUND ODI", "BUY", 100_000, 1000), ("ITC", "NSE", "2021-05-06", "bulk", "OTHER", "BUY", 1, 1)):
        con.execute("INSERT INTO deals VALUES (?, ?, ?, ?, ?, ?, ?, ?, now(), false)", x)
    con.execute("INSERT INTO price_adjustments VALUES ('TCS', 'NSE', '2018-06-01', 0.5), ('TCS', 'NSE', '2025-06-01', 1.0)")
    con.execute("INSERT INTO latest VALUES ('TCS', '2026-12-18', 300), ('INFY', '2026-12-18', 1500)")
    con.close()
    monkeypatch.setattr(app, "PROJECT", tmp_path)
    monkeypatch.setattr(app, "ready", lambda: True)
    monkeypatch.setattr(app, "need_db", lambda: None)
    monkeypatch.setattr(lists, "only", lambda column="ticker": ("", []))
    a = {"days": app.ALL, "csv": None, "force": False, "all": False}
    assert [x[0] for x in investor.search("fund", app.ALL)] == ["BIG FUND", "BIG FUND ODI"]
    assert investor.search("fund big", app.ALL)[0] == ("BIG FUND", 4, 2)  # the same words in another order are the same investor
    investor.show(Namespace(**a, name=["big", "fund"]))
    text = capsys.readouterr().out
    assert re.search(r"10\.00 +20\.00 +10\.00 +45\.00 +45\.00 +2 +3 +2015-03-02 +2020-03-02", text)  # the sale that is in both lists counts once
    assert re.search(r"TCS +10\.00 +100\.00 +10\.00 +200\.00 +0(\.00)? +1 → 2 +15,00,000 +45\.00 +45\.00 +2015-03-02 +2020-03-02", text)  # paid 100 a share; 10 lakh became 20 lakh, 5 lakh were sold
    assert re.search(r"INFY +0(\.00)? +– +10\.00 +1,000\.00 +10\.00 +– +-1,00,000", text) and "ITC" not in text and text.index("Block sell *") < text.index("2015-03-02  TCS")
    investor.show(Namespace(**{**a, "all": True}, name=["big", "fund"]))
    assert "2 names together" in capsys.readouterr().out
    with pytest.raises(app.Stop, match="Closest: OTHER"):
        investor.show(Namespace(**a, name=["othar"]))
    assert investor.gain("-1.00") == app.BUY and investor.gain("1.00") == app.SELL  # loss red, profit green
    capsys.readouterr()
    investor.show(Namespace(**a, view="trades", name=["big", "fund"]))
    text = capsys.readouterr().out
    days = re.findall(r"^(\d{4}-\d\d-\d\d)  (\w+) +(Buy|Sell)", text, re.M)
    assert [d[0] for d in days] == ["2020-03-02", "2020-03-02", "2019-05-06", "2015-03-02"] and "without a time" in text and "Sell block *" in text
    assert app.parser().parse_args(["trades", "big"]).view == "trades"
    with duckdb.connect(str(tmp_path / "data" / "market.duckdb")) as con:
        con.execute("CREATE TABLE daily_prices (ticker VARCHAR, exchange VARCHAR, date DATE, low DOUBLE, high DOUBLE, turnover DOUBLE, volume BIGINT)")
        con.execute("INSERT INTO daily_prices VALUES ('TCS', 'NSE', '2020-03-02', 190, 210, 20400, 100), ('TCS', 'BSE', '2020-03-02', 1, 999, 1, 1)")
        con.execute("INSERT INTO deals VALUES ('TCS', 'NSE', '2020-03-02', 'bulk', 'BIG FUND', 'BUY', 400000, 190, now(), false)")
    investor.show(Namespace(**a, view="daily", name=["big", "fund"]))
    text = capsys.readouterr().out
    # 4 lakh bought and 5 lakh sold (listed twice, counted once): 4 lakh x 10 rupees of profit; the price is that of NSE, where the deals were
    assert re.search(r"\d\d \w{3} \d{4} +TCS +7\.60 +4,00,000 +190\.00 +10\.00 +5,00,000 +200\.00 +2\.40 +0\.40 +-1,00,000 +190\.00 +210\.00 +204\.00", text)
    import io

    days = [(datetime(2026, 12, 18), [investor.Day(datetime(2026, 12, 18), t, [(None, t, "bulk", s, "", 18_021_720 + n, 212.21, 382.44, "NSE") for n, s in enumerate(("BUY", "SELL"))], {}) for t in ("SWIGGY", "PIIND")])]
    for width in (200, 120, 100, 80):  # nothing is cut off, and both numbers of shares are always there
        monkeypatch.setattr(app, "out", app.Console(file=io.StringIO(), width=width, force_terminal=True, color_system=None))
        lines = "\n".join(x.plain for x in investor.day_table(days)).splitlines()
        assert len({len(x) for x in lines}) == 1 and len(lines[0]) <= width and "1,80,21,720" in "".join(lines) and "1,80,21,721" in "".join(lines) and sum("18 Dec 2026" in x for x in lines) == 3 and (width < 200) == any("Sold " in x and "Bought" not in x for x in lines)
    assert text.rindex("02 Mar 2020") < text.rindex("06 May 2019") < text.rindex("02 Mar 2015") and "First deal" not in text
    monkeypatch.setattr(shell.State, "last", ["investor", "big", "--all"])
    monkeypatch.setattr(shell.State, "investor", "big")
    assert shell.investor(cmd="trades") == ["trades", "big", "--all"] and shell.investor(cmd="daily") == ["daily", "big", "--all"]  # the one that is open
    monkeypatch.setattr(shell.State, "last", None)
    answers = iter(["nobody at all", "fund", "2", "all"])
    asked = []
    monkeypatch.setattr(shell, "ask_line", lambda q: (asked.append(q), next(answers))[1])
    monkeypatch.setattr(shell.State, "ticker", None)
    monkeypatch.setattr(shell.State, "investor", None)
    assert shell.investor() == ["investor", "BIG FUND ODI"] and shell.trail().endswith("investor>>BIG FUND ODI>> ") and asked[0].endswith(">>investor>> ")
    assert shell.investor("fund") == ["investor", "fund", "--all"] and shell.investor("other") == ["investor", "OTHER"]


def test_a_company_that_does_not_exist(tmp_path, monkeypatch):
    """Suggestions, also while companies still have no type."""
    from hedgedelta import shell

    said = []
    hits = [("ACCENT-RE", "ACCENT-RE", "NSE", None, False, None, None, None)]
    monkeypatch.setattr(app, "need_db", lambda: None)
    monkeypatch.setattr(app, "connect", lambda *a, **k: __import__("contextlib").nullcontext())
    monkeypatch.setattr(app, "by_id", lambda con, t: None)
    monkeypatch.setattr(app, "find", lambda *a: [])
    monkeypatch.setattr(app, "similar", lambda *a: hits)
    monkeypatch.setattr(shell.out, "print", lambda *a, **k: said.append(str(a[0]) if a else ""))
    monkeypatch.setattr(shell, "choose", lambda *o, **k: (_ for _ in ()).throw(shell.Back()))
    with pytest.raises(shell.Back):
        shell.pick_company("ACCENTURE")
    assert "There is no company 'ACCENTURE'" in "".join(said)


def test_sort_any_table_by_a_column():
    from rich.console import Console

    from hedgedelta import app
    app.out = Console(width=120, height=40, force_terminal=False)
    rows = [("NAVINFLUOR", 332.40, "3,743.10", "39.23", "31-01-25"), ("CUB", 184.8, "125.69", "25.86", "22-10-24"), ("HFCL", 1471.78, "87.09", "–", "29-12-25")]
    for _ in app.grid(["Ticker", "Bought", "Avg buy ₹", "Worth now", "Last deal"], rows)[1]:
        pass
    def order(parts):
        text = "\n".join(getattr(x, "plain", "") for x in parts)
        return sorted(("NAVINFLUOR", "CUB", "HFCL"), key=text.index)
    again, said = app.sorted_table(app.SORTABLE, "worth")
    assert order(again) == ["NAVINFLUOR", "CUB", "HFCL"] and "high to low" in said  # the empty cell last
    again, said = app.sorted_table(app.SORTABLE, "avg buy asc")
    assert order(again) == ["HFCL", "CUB", "NAVINFLUOR"]
    again, said = app.sorted_table(app.SORTABLE, "last deal")
    assert order(again) == ["HFCL", "NAVINFLUOR", "CUB"] and "newest first" in said
    again, said = app.sorted_table(app.SORTABLE, "1")
    assert order(again) == ["CUB", "HFCL", "NAVINFLUOR"] and "A to Z" in said
    assert app.sorted_table(app.SORTABLE, "nothing")[0] is None
    assert order(app.sorted_table(app.SORTABLE, " asc -worth now")[0]) == ["CUB", "NAVINFLUOR", "HFCL"]
    assert order(app.sorted_table(app.SORTABLE, " dec -last deal")[0]) == ["HFCL", "NAVINFLUOR", "CUB"]
    assert order(app.sorted_table(app.SORTABLE, " asc -2")[0]) == ["CUB", "NAVINFLUOR", "HFCL"]


def test_exchange_endings_and_companies_listed_since_the_load(tmp_path, monkeypatch):
    from hedgedelta import app
    assert [app.bare(x) for x in ("SILLVERTON.NS", "TCS.BO", "NSE:RELIANCE", "bse: INFY", "M&M")] == ["SILLVERTON", "TCS", "RELIANCE", "INFY", "M&M"]
    (tmp_path / "_cache").mkdir()
    (tmp_path / "_cache" / "nse_equity_list.csv").write_text("SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
                                                             "SILLVERTON,Sillverton Industries Limited,EQ,23-DEC-2026,5,1,INE1C2101020,5\n")
    (tmp_path / "_cache" / "nse_sme_list.csv").write_text("SYMBOL,NAME_OF_COMPANY,SERIES,DATE_OF_LISTING,PAID_UP_VALUE,MARKET_LOT,ISIN_NUMBER,FACE_VALUE\n")
    monkeypatch.setattr(app, "data", lambda: tmp_path)
    said = app.listed_since("SILLVERTON.NS")
    assert "Sillverton Industries Limited" in said and "listed 23 Dec 2026" in said and "not there yet" in said
    assert app.listed_since("sillverton industries") and not app.listed_since("NOSUCHCO")


def test_sql_on_the_tables_shown():
    from rich.console import Console

    from hedgedelta import app
    app.out = Console(width=120, height=40, force_terminal=False)
    rows = [("2026-12-23", "SILLVERTON.NS", "Sell bulk", 10.35), ("2026-12-21", "ADANIENT", "Sell bulk", 4837.55)]
    shown = [x.plain for x in app.grid(["Date", "Ticker", "Deal", "₹ crore"], rows)[1] if hasattr(x, "plain")]
    name = app.SORTABLE["name"]
    assert any(f"select * from {name}" in x for x in shown)  # its name, in the SQL line under it
    parts, said = app.ask_table('select * from here where Tickr = "SILLVERTON.NS"')
    assert said.startswith("1 rows") and "Tickr taken as Ticker" in said and any("SILLVERTON.NS" in getattr(x, "plain", "") for x in parts)
    parts, said = app.ask_table(f'select sum("₹ crore") as total from {name}')
    assert any("4,847.90" in getattr(x, "plain", "") for x in parts)
    assert app.ask_table("select nope from here")[0] is None


def test_sql_mode_runs_each_query_on_the_page_tables(monkeypatch, tmp_path):
    from rich.console import Console

    from hedgedelta import app, shell
    app.out = shell.out = Console(width=120, height=40, force_terminal=False, record=True)
    monkeypatch.setattr(app, "data", lambda: tmp_path)
    list(app.grid(["Ticker", "₹ crore"], [("TCS", 1.5), ("INFY", 2.5), ("TCS", 4.0)])[1])
    said = iter(["select Ticker, sum(\"₹ crore\") as total", "from here group by 1 order by total desc", ".tables", "q"])
    monkeypatch.setattr(shell, "ask_line", lambda prompt: next(said))
    monkeypatch.setattr(app, "pages", lambda parts, left=None: [app.out.print(x) for x in parts] and 0)
    shell.sql_mode()
    text = app.out.export_text()
    assert "SQL mode" in text and "Tables on this page" in text and "TCS" in text and "5.50" in text and "Left SQL mode" in text


def test_every_command_is_in_the_commands_table():
    from hedgedelta import app, commands
    r = commands.rows()
    names = {x[3] for x in r if x[1] == "command"}
    assert {"deals", "sql", "weather", "investor", "commands", "refresh"} <= names
    assert all(len(x) == len(commands.COLUMNS) for x in r)
    sql = next(x for x in r if x[1] == "command" and x[3] == "sql")
    assert {x[0] for x in r} >= {"search", "download", "update", "sql", "help"}
    assert sql[4] == 17 and sql[-1] == "everyone"
    parts, said = app.ask_table("select count(*) from commands where kind = 'command'")
    assert said.startswith("1 rows")


def test_several_numbers_in_a_pick_list(monkeypatch):
    from hedgedelta import shell
    assert shell.numbers("1,2,4", 5) == [1, 2, 4] and shell.numbers("1-3", 5) == [1, 2, 3] and shell.numbers("2, 5 1", 5) == [2, 5, 1]
    assert shell.numbers("1,9", 5) is None and shell.numbers("tata", 5) is None and shell.numbers("2,2", 5) == [2]
    tabs = []
    monkeypatch.setattr(shell, "open_tab", lambda line="", said="", title=None: tabs.append(line))
    monkeypatch.setattr(shell, "open_it", lambda t, n, adding=False: t)
    monkeypatch.setattr(shell, "ask", lambda q, *a, check=None, **k: (check("1,2,4"), "1,2,4")[1])
    monkeypatch.setattr(shell.columns, "menu", lambda parts: [])
    hits = [(f"T{i}", f"Name {i}", "NSE", None, True, "Equity") for i in range(1, 6)]
    monkeypatch.setattr(shell.app, "need_db", lambda: None)
    import contextlib
    monkeypatch.setattr(shell.app, "connect", lambda: contextlib.nullcontext(None))
    monkeypatch.setattr(shell.app, "by_id", lambda con, t: None)
    monkeypatch.setattr(shell.app, "find", lambda con, t, n: hits)
    monkeypatch.setattr(shell.app, "the_one", lambda h, t: None)
    monkeypatch.setattr(shell.app, "listed_since", lambda t: "")
    assert shell.pick_company("name") == "T1" and tabs == ["T2", "T4"]


def test_upcoming_reads_names_and_dates():
    from datetime import date

    from hedgedelta import upcoming as u
    assert u.company_of("Chartered Speed Limited_Addendum to the DRHP") == "Chartered Speed Limited"
    assert u.company_of("Acko Technology & Services Limited - DRHP") == "Acko Technology & Services Limited"
    assert u.listing_day(date(2026, 12, 24)) == date(2026, 12, 29)  # Thursday: Friday, Monday, Tuesday
    text = "“Chairman” Chairman of our Company, namely, Puneet Talera. \\n“Managing Director” The managing director of our Company, namely Varun Dua. For details, see"
    assert u._namely(text, "“Chairman”") == "Puneet Talera" and u._namely(text, "“Managing Director”") == "Varun Dua"


def test_new_listings_are_the_ones_the_database_lacks(tmp_path):
    import duckdb

    from hedgedelta import listings
    con = duckdb.connect(str(tmp_path / "market.duckdb"))
    con.execute("CREATE TABLE company_ids (id_type VARCHAR, id VARCHAR, ticker VARCHAR)")
    con.execute("INSERT INTO company_ids VALUES ('isin', 'INE467B01029', 'TCS'), ('nse_symbol', 'INFY', 'INFY')")
    con.close()
    rows = [{"symbol": "TCS", "isin": "INE467B01029"}, {"symbol": "INFY", "isin": "X"}, {"symbol": "SILLVERTON", "isin": "INE1C2101020"}]
    assert [r["symbol"] for r in listings.missing(tmp_path, rows)] == ["SILLVERTON"]
    assert listings._day("23-DEC-2026").isoformat() == "2026-12-23" and listings._day("24-Dec-26").isoformat() == "2026-12-24"


def test_several_numbers_everywhere(monkeypatch):
    from hedgedelta import app, shell
    assert app.numbers("1,4,5", 9) == [1, 4, 5] and app.numbers("2-4", 9) == [2, 3, 4] and app.numbers("1 3", 9) == [1, 3]
    assert app.numbers("1,40", 9) is None and app.numbers("tcs", 9) is None and shell.numbers is app.numbers
    opened = []
    monkeypatch.setattr(app, "LINKS", ["https://a.example/1", None, "https://a.example/3"])
    monkeypatch.setattr("webbrowser.open", lambda link: opened.append(link) or True)
    app.cmd_open(app.parser().parse_args(["open", "1,3"]))
    assert opened == ["https://a.example/1", "https://a.example/3"]


def test_institutions_read_a_portfolio_and_see_what_changed():
    import io

    import pandas as pd

    from hedgedelta import institutions as I

    def book(qty):
        rows = [["", "Tata Small Cap Fund", "", "", "", ""], ["", "Portfolio as on 30-11-26", "", "", "", ""],
                ["", "NAME OF THE INSTRUMENT", "INDUSTRY", "ISIN CODE", "QUANTITY", "MKT VAL(Rs. Lacs)"],
                ["", "Infosys Limited", "IT", "INE009A01021", qty, qty * 1500 / 1e5], ["", "9% NCD", "", "INE262H08020", 10, 1000.0]]
        b = io.BytesIO()
        pd.DataFrame(rows).to_excel(b, header=False, index=False)
        return b.getvalue()

    one, two = I.parse(book(1000), "Tata"), I.parse(book(3000), "Tata")
    assert list(one["isin"]) == ["INE009A01021"] and one.loc[0, "scheme"] == "Tata Small Cap Fund"  # shares only, not the bond
    held = pd.concat([one.assign(month=pd.Timestamp("2026-10-01")), two.assign(month=pd.Timestamp("2026-11-01"))])
    moved = I.diff(held)
    assert moved.loc[0, "change"] == 2000 and moved.loc[0, "what"] == "bought" and abs(moved.loc[0, "crore"] - 0.3) < 1e-9  # 2,000 at 1,500
    assert I._when("PPFCF_PPFAS_Monthly_Portfolio_Report_November_30_2026.xlsx").month == 11 and I._when("Monthly%20Portfolio%20as%20on%2030th%20November%202026.xlsx").year == 2026


def test_investments_read_a_shareholding_pattern():
    from hedgedelta import investments as I

    x = b"""<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:s="http://www.bseindia.com/xbrl/shp/2025-10-31/in-bse-shp">
    <s:NumberOfShares contextRef="MutualFundsOrUTI_ContextI">500</s:NumberOfShares>
    <s:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="MutualFundsOrUTI_ContextI">0.05</s:ShareholdingAsAPercentageOfTotalNumberOfShares>
    <s:NumberOfShares contextRef="ShareholdingPattern_ContextI">10000</s:NumberOfShares>
    <s:NameOfTheShareholder contextRef="D_MutualFundsOrUTI_Context15">Sbi Nifty 50 Etf</s:NameOfTheShareholder>
    <s:NumberOfShares contextRef="MutualFundsOrUTI_Context15">300</s:NumberOfShares>
    <s:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="MutualFundsOrUTI_Context15">0.03</s:ShareholdingAsAPercentageOfTotalNumberOfShares>
    </xbrli:xbrl>"""
    p = I.read_xbrl(x)
    assert p["total"] == 10000 and I._kind(p, ["MutualFundsOrUTI"])[:2] == (500, 5.0) and p["named"] == [("MutualFundsOrUTI", "Sbi Nifty 50 Etf", 300, 0.03, "")]
    assert I.direction([30, 20, 10]) == "adding" and I.direction([None, 10]) == "under 1% now" and I.direction([10, None]) == "new" and I.direction([5, 5, 5]) == "steady"
    assert I.kind_of("DetailsOfSharesHeldByInstitutionsForeignPortfolioInvestorOne") == "FPI"


def test_portfolio_amounts_and_saving(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from datetime import date

    import duckdb

    from hedgedelta import auth, portfolio as P

    assert P._money("5 lakh") == 5e5 and P._money("₹2.5 crore") == 2.5e7 and P._money("1,00,000") == 1e5 and P._money("50k") == 5e4
    assert P.rs(1234567) == "12,34,567" and P.rs(-500, sign=True) == "-500"

    @contextmanager
    def table(create=False):
        c = duckdb.connect(str(tmp_path / "users.duckdb"))
        try:
            yield c
        finally:
            c.close()

    monkeypatch.setattr(auth, "table", table)
    monkeypatch.setattr(auth, "user", "someone")
    P.save({"name": "Growth", "amount": 1e6, "risk": "medium", "holdings": [{"ticker": "TCS", "shares": 10, "price": 3000, "bought_on": date(2025, 1, 2)}]})
    p = P.load("growth")
    assert p["name"] == "Growth" and p["holdings"][0]["shares"] == 10 and p["holdings"][0]["bought_on"] == date(2025, 1, 2)
    assert [n for n, *_ in P.saved()] == ["Growth"]


def test_blockage_news_is_read_the_right_way():
    from hedgedelta.blockages import _cause, _state, _what

    assert _what("Jammu-Srinagar highway remains shut on fourth day") == "shut"
    assert _what("Petrapole Trade Resumes After Two-Day Halt at Bangladesh Border") == "open again"
    assert _what("NH-44 partially restored, light vehicles allowed") == "partly open"
    assert _what("Doda landslides trap vehicles, tourists stranded on NH-244") == "queues"
    assert _cause("Heavy snowfall: 283 roads blocked in Himachal") == "snow" and _cause("SBI digital services restored") == ""
    assert _state("Over 200 roads shut in Himachal") == "Himachal Pradesh" and _state("J&K highway closed") == "Jammu and Kashmir"


def test_options_desk_prices_and_odds():
    import math
    from datetime import date, timedelta

    import pandas as pd

    from hedgedelta import optdesk as o

    f, k, t = 25000.0, 25000.0, 7 / 365
    c, p = o.price(f, k, t, 0.12, "CE"), o.price(f, k, t, 0.12, "PE")
    assert abs(c - p) < 1e-6  # at the money on the forward, a call and a put cost the same
    assert abs(o.implied(c, f, k, t, "CE") - 0.12) < 1e-4
    g = o.greeks(f, k, t, 0.12, "CE")
    assert 0.45 < g["delta"] < 0.55 and g["theta"] < 0 and g["vega"] > 0
    assert o.implied(0.0, f, k, t, "CE") is None
    assert o.parse_legs("+1 CE 25300 -2 p 25000") == [{"qty": 1, "kind": "CE", "strike": 25300.0}, {"qty": -2, "kind": "PE", "strike": 25000.0}]

    rows = []
    for s in range(24000, 26050, 50):
        for kind in ("CE", "PE"):
            m = o.price(f, s, t, 0.12, kind)
            rows.append({"strike": float(s), "kind": kind, "bid": max(m - 0.5, 0.05), "ask": m + 0.5, "ltp": m, "mid": m, "oi": 1, "doi": 0, "iv": 0.12,
                         **o.greeks(f, s, t, 0.12, kind)})
    years = t

    class C:  # a made-up chain priced at 12% everywhere, quoted a rupee wide
        symbol, lot, forward, spot, t, atm_iv, atm, expiry, stamp = "NIFTY", 65, f, f, years, 0.12, 25000.0, date.today() + timedelta(days=7), ""
        df = pd.DataFrame(rows)
        row, strikes, by_delta, move = o.Chain.row, o.Chain.strikes, o.Chain.by_delta, o.Chain.move

    ch = C()
    e = o.evaluate(ch, o.preset(ch, "iron-condor"))
    assert e["max_loss"] > -math.inf and e["max_profit"] > 0 and len(e["breakevens"]) == 2 and 0.5 < e["pop"] < 0.95
    assert e["ev"] < 0  # priced fairly, a trade loses on average what the spread and the charges take
    straddle = o.evaluate(ch, o.preset(ch, "short-straddle"))
    assert straddle["max_loss"] == -math.inf and straddle["net"]["theta"] > 0
    put = o.evaluate(ch, [{"qty": 1, "kind": "PE", "strike": 25000.0}])
    assert put["max_profit"] > 25000 * 65 * 0.9  # a put pays most if the price goes to nothing


def test_paper_trading_keeps_the_dummy_money_right(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from datetime import date, timedelta

    import duckdb
    import pandas as pd

    from hedgedelta import app, auth, optdesk as o, paper

    @contextmanager
    def table(create=False):
        c = duckdb.connect(str(tmp_path / "users.duckdb"))
        try:
            yield c
        finally:
            c.close()

    monkeypatch.setattr(auth, "table", table)
    monkeypatch.setattr(auth, "user", "someone")
    f, t = 25000.0, 7 / 365
    rows = []
    for s in range(24000, 26050, 50):
        for kind in ("CE", "PE"):
            m = o.price(f, s, t, 0.12, kind)
            rows.append({"strike": float(s), "kind": kind, "bid": max(m - 0.5, 0.05), "ask": m + 0.5, "ltp": m, "mid": m, "oi": 1, "doi": 0, "iv": 0.12, **o.greeks(f, s, t, 0.12, kind)})
    years = t

    class C:
        symbol, lot, forward, spot, t, atm_iv, atm, expiry, stamp = "NIFTY", 65, f, f, years, 0.12, 25000.0, date.today() + timedelta(days=7), ""
        df = pd.DataFrame(rows)
        row, strikes, by_delta, move = o.Chain.row, o.Chain.strikes, o.Chain.by_delta, o.Chain.move

    ch = C()
    monkeypatch.setattr(o, "Chain", lambda *a, **k: ch)
    assert paper.account()["cash"] == paper.START
    n = paper.open_trade(ch, "iron-condor", o.preset(ch, "iron-condor"), 2, ask=False)
    tr = paper.trades(True)[0]
    assert n == 1 and tr["margin"] > 0 and tr["premium"] > 0
    assert abs(paper.account()["cash"] - (paper.START + tr["premium"] - tr["charges"])) < 1e-6
    paper.close_trade(1)
    done = paper.trades(False)[0]
    pl = done["premium"] + done["exit_value"] - done["charges"]
    assert pl < 0  # in and out at once: the spread and the charges are lost
    assert abs(paper.account()["cash"] - (paper.START + pl)) < 1e-6 and not paper.trades(True)
    try:
        paper.open_trade(ch, "short-straddle", o.preset(ch, "short-straddle"), 500, ask=False)
        raise AssertionError("500 lots of a short straddle should not fit ₹10 lakh")
    except app.Stop as e:
        assert "Not enough dummy money" in str(e)


def test_a_portfolio_buys_at_the_market_price(monkeypatch):
    """Nik, 30 Dec 2026: only the number of shares is typed; the price is the market's, except for shares from an IPO."""
    from datetime import date

    from hedgedelta import lists, portfolio as P, shell

    asked = []
    answers = iter(["abc", "0", "1,000"])
    monkeypatch.setattr(shell, "ask", lambda q, *a, check=None, **k: asked.append(q) or next(x for x in answers if not (check and _fails(check, x))))
    monkeypatch.setattr(P, "company", lambda con, s: ("TCS", "Tata Consultancy Services Limited"))
    monkeypatch.setattr(lists, "missing", lambda t: False)
    monkeypatch.setattr(P, "price_now", lambda con, t, when: (2490.5, "live price on NSE at 12:11"))
    p = {"amount": 1e7, "risk": "high", "holdings": []}
    assert P.add_company(None, p, "TCS", None, 1e7) == 2490.5 * 1000
    assert asked == ["Shares (such as 100)"] and p["holdings"][0]["price"] == 2490.5 and p["holdings"][0]["bought_on"] == date.today()
    monkeypatch.setattr(P, "price_now", lambda con, t, when: None)  # not listed yet: the IPO price is asked
    answers, asked[:] = iter(["480", "50"]), []
    assert P.add_company(None, {"amount": 1e6, "risk": "low", "holdings": []}, "NEWCO", None, 1e6) == 480 * 50
    assert asked == ["IPO price per share, ₹", "Shares (such as 100)"]
    assert P._date("today") == date.today()


def _fails(check, x):
    try:
        check(x)
        return False
    except ValueError:
        return True


def test_sectors_group_every_company_by_the_exchanges_classes():
    """Nik, 30 Dec 2026: the whole market by sector, industry and basic industry, companies side by side."""
    from hedgedelta import market_sectors as m

    def co(t, sector, industry, basic, cap, y1):
        return {"ticker": t, "name": t, "macro": None, "sector": sector, "industry": industry, "basic": basic, "close": 100.0, "d1": 0.0,
                "m1": 0.0, "y1": y1, "cap": cap, "pe": 20.0, "revenue": 1e9, "profit": 1e8, "promoter": 50.0, "date": None}
    items = [co("A", "Cement", "Cement", "Cement", 3e11, 0.10), co("B", "Cement", "Cement", "Cement", 1e11, -0.10),
             co("C", "IT", "Software", "Consulting", 5e11, 0.0), co("D", m.UNSORTED, "Other", "Other", 9e11, 1.0)]
    groups = m.by(items, "sector")
    assert list(groups) == ["IT", "Cement", m.UNSORTED]  # the largest first, the unclassified last
    cols, rows = m.summary(groups, "Sector", sum(x["cap"] for x in items), numbered=True)
    cement = rows[1]
    assert cement[:3] == (2, "Cement", 2) and cement[cols.index("1y %")] == 5.0  # weighted by size: (0.1*3 - 0.1*1) / 4
    assert m.find(groups, "2") == ["Cement"] and m.find(groups, "consult") == ["IT"] and m.find(groups, "all") == list(groups)


def test_every_mutual_fund_is_read_from_amfi():
    from hedgedelta import funds

    text = """Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;Net Asset Value;Date

Open Ended Schemes(Equity Scheme - Small Cap Fund)

Axis Mutual Fund

125354;INF846K01K35;-;Axis Small Cap Fund;Direct Plan;Growth;137.85;29-Dec-2026
125355;INF846K01K43;-;Axis Small Cap Fund;Regular Plan;Growth;118.20;29-Dec-2026

Close Ended Schemes(Income)

Axis Mutual Fund

140000;-;-;Axis Fixed Term Plan 112;Direct Plan;Growth;N.A.;01-Jan-2024
"""
    rows = funds.parse_now(text)
    assert [(r["code"], r["asset_class"], r["category"], r["plan"], r["house"]) for r in rows][:2] == [
        (125354, "Equity", "Small Cap Fund", "Direct Plan", "Axis Mutual Fund"), (125355, "Equity", "Small Cap Fund", "Regular Plan", "Axis Mutual Fund")]
    assert rows[2]["nav"] is None and rows[2]["structure"] == "Close ended" and rows[2]["asset_class"] == "Debt"
    assert funds.kind("Open Ended Schemes(Other Scheme - Gold ETF)")[1] == "ETFs" and funds.kind("Open Ended Schemes(Exchange Traded Funds (ETFs) - Gold ETF)")[1] == "ETFs"
    assert funds.kind("Open Ended Schemes(Income/Debt Oriented Schemes - Liquid Fund)")[1:] == ("Debt", "Liquid Fund")
    assert funds.parse_day("119551;Fund;Direct;Growth;INF;-;45.67;30-Dec-2025\n") == {119551: 45.67}


def test_a_portfolio_can_hold_a_mutual_fund(monkeypatch):
    """Nik, 30 Dec 2026: companies, ETFs and mutual funds in one table, the total within the amount."""
    from datetime import date
    from hedgedelta import portfolio as P

    navs = [(date(2025, 1, 1), 10.0), (date(2025, 6, 2), 12.0), (date(2026, 12, 24), 15.0)]
    monkeypatch.setattr(P, "fund_history", lambda code: navs if code == 119551 else [])
    assert P.is_fund("MF:119551") and not P.is_fund("TCS")
    assert P.close_on(None, "MF:119551", date(2025, 7, 1)) == (date(2025, 6, 2), 12.0)
    assert [d for d, *_ in P.series(None, "MF:119551", date(2025, 6, 1))] == [date(2025, 6, 2), date(2026, 12, 24)]
    p = {"amount": 50000, "risk": "medium", "holdings": []}
    answers = iter(["30000"])
    monkeypatch.setattr("hedgedelta.shell.ask", lambda *a, **k: next(answers))
    monkeypatch.setattr(P, "fund_names", lambda t: {})
    assert P.add_fund(None, p, 119551, date(2025, 7, 1), 50000) == 30000
    assert p["holdings"][0]["ticker"] == "MF:119551" and p["holdings"][0]["shares"] == 2500
    answers = iter(["30000"])
    assert P.add_fund(None, p, 119551, date(2025, 7, 1), 20000) == 0  # more than is left: nothing goes in
    assert len(p["holdings"]) == 1


def test_yield_to_maturity_of_bonds_and_bills():
    """Nik, 30 Dec 2026: live prices for bonds, G-secs and state loans; the yield is worked out from them."""
    from datetime import date
    from hedgedelta import market_sectors as ms

    today = date(2026, 12, 30)
    assert ms.ytm(100, 7.0, date(2036, 12, 30), today) == 7.0  # at par the yield is the coupon
    assert 7.25 < ms.ytm(98, 7.0, date(2036, 12, 30), today) < 7.4  # below par: more
    assert ms.ytm(1000, 9.0, date(2030, 12, 30), today) == 9.0  # an NCD of face 1,000
    assert ms.ytm(98.5, None, date(2027, 3, 31), today) == 6.11  # a T-bill: simple yield under a year
    assert ms.ytm(None, 7.0, date(2030, 1, 1), today) is None and ms.ytm(100, 7.0, date(2026, 1, 1), today) is None
    assert ms.ytm(146408, 9.0, date(2030, 1, 1), today) is None  # face not known
    assert ms.matures("2027-02-25") == date(2027, 2, 25) and ms.matures("2031-12") == date(2031, 12, 15) and ms.matures("2036") == date(2036, 7, 1)
    assert ms.matures(None) is None


def test_a_name_not_found_says_it_applied_and_what_runs_in_the_background(tmp_path, monkeypatch):
    import pandas as pd

    from hedgedelta import app, background

    monkeypatch.setattr(app, "data", lambda: tmp_path)
    (tmp_path / "ipo_filings").mkdir()
    pd.DataFrame([{"filed": "2026-12-23", "company": "Shriram Food Industry Limited", "title": "x - RHP", "document": "Red herring", "page": "p"},
                  {"filed": "2025-09-23", "company": "Shriram Food Industry Limited", "title": "x", "document": "Draft", "page": "q"}]).to_parquet(tmp_path / "ipo_filings" / "a.parquet")
    (tmp_path / "market.duckdb").write_bytes(b"0" * 1000)
    (tmp_path / "market.building").write_bytes(b"0" * 650); (tmp_path / "_cache").mkdir(); (tmp_path / "_cache" / "last_build_size").write_text("1000")
    background._kept[:] = [0.0, []]
    monkeypatch.setattr(app, "download_pids", lambda: [])
    said = background.not_found("Shriram Food Industry")
    assert "has applied to list: red herring prospectus 23 Dec 2026; draft prospectus 23 Sep 2025" in said and "Rebuilding the database ▰▰▰▰▰▰▱▱▱▱ 65%" in said
    assert background.bar_note() == "⟳ Rebuilding the database ▰▰▰▰▰▰▱▱▱▱ 65%"
    assert background.not_found("nothing like it") .startswith("In the background now:")


def test_insurers_get_revenue_profit_and_shares_from_their_own_filings():
    """Life and general insurers file in their own taxonomy, with no EPS and no face value: their market cap comes from the listed face value."""
    import duckdb

    from hedgedelta import fast

    c = duckdb.connect()
    c.execute("CREATE TABLE financial_facts (ticker VARCHAR, source_file VARCHAR, nature VARCHAR, element VARCHAR, context VARCHAR, period_start DATE, period_end DATE, dimensions VARCHAR, value DOUBLE)")
    c.execute("""CREATE TABLE financial_statements (ticker VARCHAR, nature VARCHAR, period_end DATE, months INTEGER, source_file VARCHAR, filed_at TIMESTAMP, revenue DOUBLE,
                 total_income DOUBLE, net_profit DOUBLE, profit_before_tax DOUBLE, paid_up_equity DOUBLE, eps_basic DOUBLE, PRIMARY KEY (ticker, nature, period_end, months))""")
    gi = "INTEGRATED_FILING_GI_1_16102026073544_WEB.xml"
    c.executemany("INSERT INTO financial_facts VALUES ('GENINS', ?, NULL, ?, 'c', ?, '2026-09-30', NULL, ?)", [
        (gi, "PremiumEarned", "2026-07-01", 665e8), (gi, "ProfitLossAfterTax", "2026-07-01", 94.6e8), (gi, "PaidUpEquityCapital", None, 49.96e8)])
    for sql in fast.INSURERS * 2:
        c.execute(sql)
    assert c.execute("SELECT ticker, months, revenue, net_profit, paid_up_equity FROM financial_statements").fetchall() == [("GENINS", 3, 665e8, 94.6e8, 49.96e8)]
