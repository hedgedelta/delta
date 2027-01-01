import re
"""Offline tests for the `delta` terminal command."""
from datetime import datetime

import os
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from hedgedelta import app, auth, db, update
from hedgedelta.storage import Store

LOG = """##### 2026-12-18 10:00:00 START universe
##### 2026-12-18 10:00:06 END universe exit=0
##### 2026-12-18 10:00:06 START prices --from 2015-01-01
NSE bhavcopy:   5%|▌  | 5/100 [00:05<01:35,  1.0day/s]
##### 2026-12-19 11:51:17 START universe
##### 2026-12-19 11:51:23 END universe exit=0
##### 2026-12-19 11:51:23 START prices --from 2015-01-01
2026-12-19 12:19:27,871 ERROR hedgedelta.prices: NSE 2020-07-13 failed
NSE bhavcopy: 100%|███| 3122/3122 [55:00<00:00,  1.0day/s]
BSE bhavcopy:  10%|▉  | 300/3122 [02:48<1:21:04,  2.23day/s]\rBSE bhavcopy:  10%|▉  | 301/3122 [02:48<1:21:04,  2.23day/s]"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    (root / "logs").mkdir()
    for m in (app, update):
        monkeypatch.setattr(m, "PROJECT", root)
    monkeypatch.setattr(auth, "SHORTEST", 4)  # the older tests use short passwords; test_security_rules checks the real length
    monkeypatch.setattr(auth, "protect", lambda p: None)  # no Windows permissions on temporary files
    monkeypatch.setattr(app, "download_pids", lambda: [])
    monkeypatch.setattr(auth, "user", "root")
    monkeypatch.setattr(auth, "role", "root")
    monkeypatch.setattr(auth, "real_start", auth.start, raising=False)
    monkeypatch.setattr(auth, "start", lambda: vars(auth).update(user="root", role="root") or True)
    monkeypatch.setattr(auth, "real_logout", auth.logout, raising=False)
    monkeypatch.setattr(auth, "logout", lambda: None)
    monkeypatch.setattr(update, "backfill_running", lambda: False)
    s = Store(root / "data")
    s.write(pd.DataFrame({"nse_symbol": ["TCS"], "bse_code": ["532540"], "isin": ["INE467B01029"], "name": ["Tata Consultancy"], "bse_symbol": ["TCS"], "bse_name": ["TCS"]}), "universe", "companies")
    return root


def test_log_progress_uses_the_latest_run(project):
    s = app.parse_log(LOG)
    assert s["current"] == "prices" and s["steps"]["universe"] == "done" and s["steps"]["deals"] == "waiting" and not s["finished"]
    assert s["bar"] == {"name": "BSE bhavcopy", "done": 301, "total": 3122, "left": 4864}
    assert len(app.recent_problems(LOG, datetime(2026, 12, 19, 13))[0]) == 1
    assert app.recent_problems(LOG, datetime(2026, 12, 19, 14))[0] == []
    Store(project / "data").write(pd.DataFrame({"close": [1]}), "prices/nse/2020", "20200713")  # fetched since: no longer a problem
    assert app.recent_problems(LOG, datetime(2026, 12, 19, 13))[0] == []
    assert app.parse_log(LOG + "\n##### 2026-12-21 01:00:00 END news exit=0\n##### 2026-12-21 01:00:00 ALL STEPS FINISHED\n")["finished"]


def test_next_run_skips_the_weekend():
    times = [{"Weekday": d, "Hour": 19, "Minute": 30} for d in range(1, 6)]
    assert app.next_run(times, datetime(2026, 12, 18, 19, 30)) == datetime(2026, 12, 21, 19, 30)
    assert app.next_run(times, datetime(2026, 12, 18, 9)) == datetime(2026, 12, 18, 19, 30)


def test_database_built_early_is_built_again_after_the_download(project, monkeypatch):
    s, log = Store(project / "data"), project / "logs" / "full_run.log"
    log.write_text(LOG)
    assert app.main(["search", "tata"]) == 0  # builds the database
    assert db.early_marker(s).exists()
    assert db.sync_announcements(s) is None
    with duckdb.connect(str(app.db_path())) as con:
        con.execute("INSERT INTO companies (ticker, company_name) VALUES ('STALE', 'x')")
    log.write_text(LOG + "\n##### 2026-12-21 01:00:00 ALL STEPS FINISHED\n")
    monkeypatch.setitem(update.RUN, "deals", lambda *a: 0)
    assert update.run(None, s, only=["deals"])
    assert not db.early_marker(s).exists()
    with app.connect() as con:
        assert con.execute("SELECT ticker FROM companies").fetchall() == [("TCS",)]


def test_files_are_not_overwritten(project, capsys):
    (project / "x.csv").write_text("keep")
    assert app.main(["export", "companies", str(project / "x.csv")]) == 1
    assert (project / "x.csv").read_text() == "keep"
    assert app.main(["export", "companies", str(project / "x.csv"), "--force"]) == 0
    assert (project / "x.csv").read_bytes().startswith(b"\xef\xbb\xbfticker,")


def test_sql_cannot_change_the_database(project):
    assert app.main(["sql", "DELETE FROM companies"]) == 1
    assert app.main(["sql", "SELECT * FROM companies"]) == 0
    assert app.main(["company", "532540"]) == 0 and app.main(["company", "NOPE"]) == 1


def test_prompt(project, monkeypatch, capsys):
    from hedgedelta import shell

    assert shell.words("sql SELECT 'a b' AS x --csv \"my file.csv\"") == ["sql", "SELECT 'a b' AS x", "--csv", "my file.csv"]
    assert shell.words('sql "SELECT 1" --limit 5') == ["sql", "SELECT 1", "--limit", "5"]
    assert shell.words("search dr reddy's") == ["search", "dr", "reddy's"]
    asked = []

    def answers(*lines):
        it = iter(lines)
        monkeypatch.setattr("builtins.input", lambda prompt="": (asked.append(prompt), next(it))[1])

    answers("2", "tata", "price", "nonsense", "b", "99", "sql SELECT 41 + 1 AS n", "imc search tata", "statsu", "zzzz", "5", "", "x", "7", "q", "n", "q", "y")
    assert app.main([]) == 0  # errors and bad answers never leave the prompt
    text = capsys.readouterr()
    assert "42" in text.out and text.out.count("Tata Consultancy") >= 2 and "Did you mean status?" in text.err and "company 'zzzz'" in text.err


def test_company_prompt_asks_for_the_ticker_once(project, monkeypatch):
    from hedgedelta import shell

    ran, asked = [], []
    monkeypatch.setattr(shell, "execute", ran.append)
    monkeypatch.setattr("builtins.input", lambda prompt="": (asked.append(prompt), next(it))[1])
    monkeypatch.chdir(project)
    # news gets 2 days; deals keeps its own 30; at the end news offers its 2 days again
    # 7 and 6 first ask which of their two (news or the feed; filings by section or in short): 1 each time
    it = iter(["tcs", "7", "1", "2", "6", "1", "1", "", "2 all", "b", "news 7", "s", "prices --from 2024-01-01", "4 2025-01-01", "b", "5", "all", "", "news tcs", "..", "tata", "6", "1", "4", "365", "b", "8 > r.csv", "3 10", "7", "1", "", "", "q", "y"])
    assert app.main([]) == 0
    assert ran == [["news", "TCS", "--days", "2"], ["filings", "TCS", "--type", "announcements", "--days", "all"], ["filings", "TCS", "--type", "board", "--days", "all"], ["news", "TCS", "--days", "7"],
                   ["price", "TCS", "--from", "2024-01-01"], ["price", "TCS", "--from", "2025-01-01"], ["deals", "--days", "30"], ["news", "TCS"], ["filings", "TCS", "--type", "results", "--days", "365"],
                   ["results", "TCS", "--csv", "r.csv"], ["news", "TCS", "--days", "2"]]
    assert any("[2, your last choice]" in q for q in asked) and any("[30]" in q for q in asked)
    assert "delta(root)>>TCS>> " in asked and not any("Ticker" in q for q in asked if "or all" not in q)


def test_live_rows_stay_out_of_the_main_folders(project, monkeypatch, capsys):
    """The running download skips companies that have a file, so a short live fetch must not create one."""
    from hedgedelta import live

    (project / "logs" / "full_run.log").write_text(LOG)
    calls = []

    def fetch(q):
        calls.append(q)
        return pd.DataFrame({"title": ["Tata wins a [bold] order"], "link": ["http://x/1"], "published": [pd.Timestamp.now(tz="UTC")], "source": ["Paper"]})

    monkeypatch.setattr(live.news, "fetch", fetch)
    for _ in range(2):
        assert app.main(["news", "TCS", "--days", "2"]) == 0
    text = capsys.readouterr().out
    assert text.count("Tata wins a [bold] order") == 2 and "Fetched live" in text and "Saved copy, fetched" in text and "IST" in text and len(calls) == 1
    assert not (project / "data" / "news").exists() and (project / "data" / "live" / "news" / "google" / "TCS.parquet").exists()
    monkeypatch.setattr(live.news, "fetch", lambda q: 1 / 0)
    assert app.main(["news", "TCS", "--days", "20"]) == 0  # no connection: say so, do not fail
    assert "Could not be fetched live" in capsys.readouterr().out


def test_nothing_is_cut_off(monkeypatch):
    from rich.console import Console

    for width in (60, 100, 400):
        con = Console(width=width, force_terminal=True, record=True)
        monkeypatch.setattr(app, "out", con)
        _, parts = app.grid(["a", "b", "n"], [("x" * 90, "word " * 30 + "end", 1234567)])
        for x in parts:
            con.print(x)
        text = con.export_text()
        assert text.count("x") == 90 and text.count("word") == 30 and "12,34,567" in text


def test_info_lists_every_command_and_its_examples_work(project, monkeypatch, capsys):
    from hedgedelta import info, shell

    subs = app.parser()._subparsers._group_actions[0].choices
    assert set(info.EXAMPLES) == set(subs) - {"help", "info"}
    for lines in info.EXAMPLES.values():
        for x in lines:
            args = shell.words(x)
            app.parser().parse_args(args)
    ran = []
    monkeypatch.setattr(shell, "execute", ran.append)
    # everything the two screens tell people to type
    it = iter(["info", "info news", "info 5", "help prces", "TCS", "?", "info more", "info 2", "h prices", "4 10", "4 2024-01-01", "5 365", "6 10", "7 2",
               "prices --from 2024-01-01 --adjusted", "news 7", "dividends", "b", "deals --days 7 > deals.csv", "q", "y"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(it))
    assert app.main([]) == 0
    text = capsys.readouterr()
    assert "Dividends and splits" in text.out and "Shortcuts" in text.out and "17  Run SQL" in text.out
    assert "Commands at delta(root)>>" in text.out and "Commands for Tata Consultancy (TCS)" in text.out and "Did you mean" in text.err
    assert ran == [["price", "TCS", "--rows", "10"], ["price", "TCS", "--from", "2024-01-01"], ["deals", "TCS", "--days", "365"], ["filings", "TCS", "--days", "10"],
                   ["news", "TCS", "--days", "2"], ["price", "TCS", "--from", "2024-01-01", "--adjusted"], ["news", "TCS", "--days", "7"], ["actions", "TCS"],
                   ["deals", "--days", "7", "--csv", "deals.csv"]]


def test_search_by_ticker_or_name(project, monkeypatch, capsys):
    from hedgedelta import shell

    rows = [("INFY", "500209", "INE009A01021", "Infosys Limited"), ("TCS", "532540", "INE467B01029", "Tata Consultancy Services Limited"),
            ("TMCV", "544569", "INE155A01022", "Tata Motors Limited"), ("DELTACORP", "532848", "INE124G01033", "Delta Corp Limited"),
            ("LT", "500510", "INE018A01030", "Larsen & Toubro Limited"), ("DRREDDY", "500124", "INE089A01031", "Dr. Reddy's Laboratories Limited")]
    Store(project / "data").write(pd.DataFrame(rows, columns=["nse_symbol", "bse_code", "isin", "name"]).assign(bse_symbol=None, bse_name=None), "universe", "companies")
    opened = {}

    def type_in(*lines):
        it = iter([*lines, "q", "y"])
        monkeypatch.setattr("builtins.input", lambda prompt="": next(it))
        monkeypatch.setattr(shell, "execute", lambda args: opened.update(ran=args))
        assert app.main([]) == 0
        return shell.State.ticker

    for text, ticker in {"infy": "INFY", "infosys": "INFY", "INFOSY": "INFY", "500209": "INFY", "INE009A01021": "INFY", "tata consultancy": "TCS", "dr reddy's": "DRREDDY",
                         "delta corp": "DELTACORP", "larsen & toubro": "LT", "l&t": "LT", "search reddy": "DRREDDY", "news infosys": "INFY"}.items():
        assert type_in(text) == ticker, text
    assert type_in("tata", "2") in ("TCS", "TMCV")  # several: choose
    assert type_in("infosis", "1") == "INFY"  # misspelt: closest offered
    assert type_in("tata", "tcs") == "TCS"
    assert type_in("infy", "tata motors") == "TMCV"  # switch
    assert type_in("2", "reddy") == "DRREDDY"
    assert type_in("infy", "2", "reddy") == "DRREDDY" and type_in("infy", "2 tata motors") == "TMCV" and type_in("2 infosys") == "INFY"
    for stop in ("q", "b", "Q", "\x1b"):  # cancels the question, stays at the company
        opened.clear()
        capsys.readouterr()
        assert type_in("infy", "5", stop) == "INFY" and type_in("infy", "4", "all", stop) == "INFY" and type_in("infy", "2", "tata", stop) == "INFY" and not opened
        assert capsys.readouterr().out.count("Cancelled.") == 3
    monkeypatch.setattr(app.out, "width", 80)
    shell.State.ticker = "INFY"
    assert all(len(x) < 80 for x in shell.short().split("\n")) and "b Back" in shell.short()
    assert type_in("news tata consultancy 2") == "TCS" and opened["ran"] == ["news", "TCS", "--days", "2"]
    assert type_in("delta status") is None and opened["ran"] == ["status"]
    assert type_in("xqzvw") is None and "Unknown command or company" in capsys.readouterr().err


@pytest.fixture
def people(project, monkeypatch):
    """The real login with two test users. Answers to the ID, the password and the prompt come from one list."""
    import getpass

    monkeypatch.setattr(auth, "start", auth.real_start)
    monkeypatch.setattr(auth, "logout", auth.real_logout)
    auth.logout()
    with auth.table(create=True):
        pass
    auth.create("root", "test-root", "root", email="root@hedgedelta.io")
    auth.create("sagnik", "test-sagnik", email="sagnik@hedgedelta.io")
    from hedgedelta import mailcheck

    monkeypatch.setattr(mailcheck, "_mx", lambda domain: "yes")  # no lookups in tests

    def type_in(*lines, argv=()):
        it = iter(lines)
        monkeypatch.setattr("builtins.input", lambda prompt="": next(it))
        monkeypatch.setattr(getpass, "getpass", lambda prompt="": next(it))
        code = app.main(list(argv))
        assert next(it, None) is None  # everything was asked for
        auth.logout()
        return code

    return type_in


def test_login(people, capsys):
    assert people("1", "root", "wrong", "nobody", "test-root", "sagnik", "test-root") == 0  # three tries
    assert "Full download" not in capsys.readouterr().out
    assert people("1", "ROOT", "test-root", "root", "test-root", "whoami", "logout", "login", "sagnik", "test-sagnik", "whoami", "q", "y") == 0
    text = capsys.readouterr().out
    assert "root\n" in text and "sagnik\n" in text and "1  Login" in text and "2  Register" in text
    assert (os.name == "nt" or auth.path().stat().st_mode & 0o777 == 0o600) and b"test-" not in auth.path().read_bytes()
    with auth.table() as con:
        a, b = con.execute("SELECT user_pass, last_login IS NOT NULL FROM users").fetchall()
    assert a[0] != b[0] and a[1] and b[1]
    auth.path().write_text("broken")  # lets nobody in
    assert people() == 1 and people(argv=["search", "tata"]) == 1
    auth.path().unlink()
    assert people() == 1 and people(argv=["search", "tata"]) == 1 and not auth.path().exists()


def test_b_goes_back_everywhere(people, capsys):
    from hedgedelta import shell

    assert people("b", "1", "B", "1", "root", "test-root", "b", "TCS", " B ", "TCS", "back", "TCS", "..", "whoami", "q", "y") == 0
    out = capsys.readouterr().out
    assert "This is the first screen" in out and out.count("You are at the first menu") == 1 and shell.State.ticker is None
    assert out.count("18  Download") == 5 and out.count("26  Results and financials") == 8  # the first menu, and with a company open only what is about it


def test_cancel_login(people, capsys):
    assert people("1", "q", "2", "b", "1", "root", "test-root", "q", "n", "whoami", "q", "y") == 0
    assert capsys.readouterr().out.count("Cancelled.") == 2
    assert people("q", argv=["whoami"]) == 130


def test_register(people, capsys):
    assert people("2", "Ravi.K", "test@gmail.com", "ravi@mailinator.com", "ravi.k@example.com", "ravi", "Ravi.K@Gmail.COM", "pass-1", "pass-1",
                  "1", "ravi.k", "pass-1", "Ravi.K", "pass-1", "whoami", "status", "q", "y") == 0
    text = capsys.readouterr()
    assert "Account created. You can log in now." in text.out and "Ravi.K\n" in text.out and "Run SQL" in text.out  # the same as root
    assert all(s in text.err for s in ("made-up", "throwaway", "kept for examples", "not an email", "Wrong ID or password"))
    assert auth.email_of("Ravi.K") == "Ravi.K@gmail.com" and auth.check("ravi.k", "pass-1") is None  # IDs are case sensitive
    for taken in ("Ravi.K", "ravi.k", "RAVI.K", "root", "Sagnik"):
        assert people("2", taken, "q") == 0 and "already taken" in capsys.readouterr().err
    for bad in ("ab", "a b c", "x" * 33, "../x", "x'; --", ""):
        assert people("2", bad, "q") == 0 and "3 to 32" in capsys.readouterr().err
    assert people("2", "asha", "ravi.k@gmail.com", "asha.r@gmail.com", "abc", "2", "asha", "asha.r@gmail.com", "pass-1", "pass-2", "q") == 0
    assert "Another account has this email" in capsys.readouterr().err
    assert auth.check("asha", "pass-1") is None and auth.check("Ravi.K", "pass-1") == "user"
    with auth.table() as con:  # an account from before emails is asked for one at its next login
        con.execute("UPDATE users SET email = NULL WHERE user_id = 'sagnik'")
    assert people("1", "sagnik", "test-sagnik", "sagnik@gmail.com", "q", "y") == 0 and auth.email_of("sagnik") == "sagnik@gmail.com"


def test_reset_password(people, capsys):
    from hedgedelta import admin

    assert people("3", "sagnik", "wrong", "test-sagnik", "new-one", "new-one", "1", "sagnik", "new-one", "q", "y") == 0  # with the current one
    assert people("3", "sagnik", "", "root", "wrong", "sagnik", "new-one", "root", "test-root", "by-root", "by-root", "q") == 0  # approved; another user cannot approve
    assert auth.check("sagnik", "by-root") == "user" and auth.check("sagnik", "new-one") is None
    assert people("3", "sagnik", "x1", "", "root", "x2", "root", "x3") == 0  # three wrong tries close it
    capsys.readouterr()
    assert people("3", "nobody", "3", "root", "", "3", "sagnik", "by-root", "by-root", "3", "sagnik", "by-root", "abc", "3", "sagnik", "q", "3", "sagnik", "", "b", "q") == 0
    text = capsys.readouterr()
    assert "no user 'nobody'" in text.err and "delta-admin reset-password root" in text.err and "old password" in text.err and "at least 4" in text.err
    assert text.out.count("Cancelled.") == 2 and auth.check("sagnik", "by-root") == "user"
    assert people("3", "root", "test-root", "root-2", "root-2", "q") == 0 and auth.check("root", "root-2") == "root"

    it = iter(["root-3", "root-3", "a-1234", "b-1234"])
    auth.getpass.getpass = lambda prompt="": next(it)  # put back by the fixture
    assert admin.main(["reset-password", "root"]) == 0 and auth.check("root", "root-3") == "root"
    assert admin.main(["reset-password", "root"]) == 1 and admin.main(["reset-password", "nobody"]) == 1 and admin.main([]) == 2
    with auth.table() as con:
        log = con.execute("SELECT user_id, method, approved_by FROM password_resets ORDER BY reset_at").fetchall()
        assert con.execute("SELECT count(pass_changed_at) FROM users").fetchone() == (2,)
    assert log == [("sagnik", "current password", None), ("sagnik", "approved by root", "root"), ("root", "current password", None), ("root", "delta-admin", None)]


def test_root_manages_accounts(people, project, capsys):
    people("2", "ravi", "ravi@gmail.com", "pass-1", "pass-1", "q")
    for argv in (["users"], ["role", "ravi", "root"], ["deluser", "ravi"]):
        assert people("ravi", "pass-1", argv=argv) == 1
    (project / "data" / "_cache").mkdir(exist_ok=True)
    auth.history("ravi").write_text("x")
    capsys.readouterr()
    assert people("1", "root", "test-root", "users", "role ravi root", "role root user", "deluser root", "passwd ravi", "role ravi user", "passwd ravi", "pass-2", "pass-2", "deluser ravi", "n", "q", "y") == 0
    text = capsys.readouterr()
    assert "ravi" in text.out and "never" not in text.out.split("ravi")[1][:40] and "scrypt" not in text.out and "user_pass" not in text.out
    assert "cannot change" in text.err and "cannot be deleted" in text.err and "Nothing deleted" in text.out
    assert auth.check("ravi", "pass-2") == "user" and auth.check("root", "test-root") == "root"
    assert people("root", "test-root", "y", argv=["deluser", "ravi"]) == 0 and auth.check("ravi", "pass-2") is None and not auth.history("ravi").exists()


def test_only_root_can(people, monkeypatch, capsys):
    from hedgedelta import shell

    blocked = [["export", "users"], ["refresh"], ["collect", "prices"], ["download", "stop"], ["update"], ["schedule", "off"], ["users"]]  # accounts, downloads
    for argv in blocked:
        assert people("sagnik", "test-sagnik", argv=argv) == 1
        assert auth.DENIED in capsys.readouterr().err
    assert people("root", "test-root", argv=["sql", "SELECT 41 + 1 AS n"]) == 0
    assert people("sagnik", "test-sagnik", argv=["sql", "SELECT 41 + 1 AS n"]) == 0 and "42" in capsys.readouterr().out  # the same as root
    assert people("sagnik", "test-sagnik", argv=["status"]) == 0 and people("sagnik", "test-sagnik", argv=["search", "tata"]) == 0
    capsys.readouterr()
    assert people("root", "test-root", argv=["assign", "sagnik", "TCS"]) == 0
    ran = []
    monkeypatch.setattr(shell, "execute", ran.append)
    tries = ["18", "refresh", "info download", "download stop", "update", "schedule off", "TCS", "4 10", "b"]
    assert people("1", "sagnik", "test-sagnik", *tries, "q", "y") == 0
    text = capsys.readouterr()
    assert text.err.count(auth.DENIED) == 6
    assert ran == [["price", "TCS", "--rows", "10"]]
    menu = text.out
    assert "Run SQL" in menu and "Status" in menu and "Refresh" not in menu and "HedgeDelta Research" in menu
    assert " 2  Search" in menu and " 7  News" in menu and "13  Tables" in menu and "18  Download" not in menu and "Updates" not in menu


def test_passwd(people, capsys):
    assert people("sagnik", "test-sagnik", "test-sagnik", "new-one", "new-one", argv=["passwd"]) == 0
    assert auth.check("sagnik", "new-one") and not auth.check("sagnik", "test-sagnik")
    assert people("sagnik", "new-one", argv=["passwd", "root"]) == 1 and auth.check("root", "test-root")
    assert people("sagnik", "new-one", "wrong", argv=["passwd"]) == 1
    assert people("root", "test-root", "again-1", "again-1", argv=["passwd", "sagnik"]) == 0 and auth.check("sagnik", "again-1")
    assert people("root", "test-root", "test-root", "one-two", "one-three", argv=["passwd"]) == 1 and auth.check("root", "test-root")


def test_bonds_are_found_and_have_no_results(project, capsys):
    row = {"date": "2026-01-01", "exchange": "NSE", "symbol": "SGBJUL28IV", "bse_code": None, "isin": "IN0020200146", "series": "GB", "open": 1.0, "high": 1.0,
           "low": 1.0, "close": 1.0, "last": 1.0, "prev_close": 1.0, "volume": 1, "turnover": 1.0, "trades": 1}
    Store(project / "data").write(pd.DataFrame([row]), "prices/nse/2026", "20260101")
    for line in (["search", "gold bond"], ["search", "gold", "--type", "sgb"], ["search", "--type", "sgb"], ["price", "SGBJUL28IV"]):
        assert app.main(line) == 0 and "Sovereign Gold Bond Jul 2028" in capsys.readouterr().out
    for cmd in ("company", "results", "filings", "shareholding"):
        assert app.main([cmd, "SGBJUL28IV"]) == 0 and "Not applicable" in capsys.readouterr().out
    assert app.main(["search", "--type", "reit"]) == 1 and app.main(["search"]) == 1


def test_all_years(project, monkeypatch):
    from hedgedelta import live, shell

    a = app.parser().parse_args(["filings", "TCS", "--days", "all"])
    assert a.days == app.ALL and app.period(a.days) == "all years"
    assert app.parser().parse_args(["deals", "--days", "7"]).days == 7
    monkeypatch.setattr(shell.State, "ticker", "TCS")
    assert shell.typed("6 all") == ["filings", "TCS", "--days", "all"] and shell.typed("4 all") == ["price", "TCS"]
    asked = []
    monkeypatch.setitem(live.SOURCES, "filings", [("NSE", "nse", lambda c, s, co, start, today: asked.append(str(start)))])
    monkeypatch.setitem(live.FRESH, "filings", 0)
    assert app.main(["company", "TCS"]) == 0  # builds the database
    asked.clear()
    for d in ("all", "all"):  # the second `all` only asks for what is new
        assert app.main(["filings", "TCS", "--days", d]) == 0
    assert asked[0] < "1990" and asked[1] > "2020"


def test_a_user_sees_every_company_as_root_does(people, capsys):
    def sagnik(*argv):
        code = people("sagnik", "test-sagnik", argv=list(argv))
        x = capsys.readouterr()
        return code, x.out + x.err

    for cmd in ("company", "price", "filings", "results", "shareholding", "actions"):
        code, text = sagnik(cmd, "TCS")
        assert "Add it to your list first" not in text and auth.DENIED not in text, (cmd, text)  # the test data has no prices: only no refusal
    code, text = sagnik("search", "tata")
    assert code == 0 and "TCS" in text
    assert "added to your list" in sagnik("add", "TCS")[1] and "TCS" in sagnik("mylist")[1]  # a list of one's own still works
    assert sagnik("list", "root")[0] == 1 and sagnik("assign", "sagnik", "INFY")[0] == 1  # other people's lists: root's

def test_tables_by_number(project, capsys):
    from hedgedelta import tables

    with auth.table(create=True):
        pass
    assert app.main(["tables"]) == 0
    text = capsys.readouterr().out
    assert all(t in text for t in tables.names())
    assert set(tables.ALL) == {*app.TABLES, *app.EXTRAS}
    assert app.main(["export", "3", "--ticker", "TCS", "--columns", "date,close", "--limit", "1"]) == 0
    assert "SELECT" not in capsys.readouterr().out
    assert app.main(["export", "companies", "--columns", "ticker,company_name"]) == 0
    text = capsys.readouterr().out
    assert "Tata Consultancy" in text and "sector" not in text and "1 row" in text
    assert app.main(["export", "99"]) == 1
    assert app.main(["export", "3", "--columns", "nope"]) == 1


def test_every_kind_of_filing_under_a_company(people, capsys, monkeypatch, project):
    """Root and a user with the company on the list see the same sections; nothing is root only."""
    from hedgedelta import corp, sections
    from hedgedelta.storage import Store

    (project / "logs" / "full_run.log").write_text("ALL STEPS FINISHED")
    monkeypatch.setattr(app, "live_data", lambda *a: {})
    rows = [corp._row(corp.SCHEME, {"company": "TATA CONSULTANCY LTD."}, "http://x/scheme.pdf", None, "05-May-2022", None, "Scheme", "Merger of A into B"),
            corp._row(corp.GOVERNANCE, {"symbol": "TCS", "cmName": "Tata"}, "http://x/null", "http://x/g.xml", "05-May-2025", "31-MAR-2025", "Integrated filing: governance", None, "I1"),
            corp._row(corp.OFFER, {"company": "Never Listed Limited"}, "http://x/drhp.pdf", None, "-", None, "Public issue: Draft")]
    store = Store(project / "data")
    assert corp.save(store, rows) == 3 and corp.save(store, rows) == 0
    people("root", "test-root", argv=["refresh", "--rebuild"])
    people("root", "test-root", argv=["assign", "sagnik", "TCS"])
    seen = {}
    for who in ("root", "sagnik"):
        for kind in sections.ALL:
            capsys.readouterr()
            assert people(who, f"test-{who}", argv=["filings", "TCS", "--type", kind, "--days", "all"]) == 0, kind
            seen[who, kind] = capsys.readouterr().out
    assert all(seen["root", k] == seen["sagnik", k] for k in sections.ALL)
    assert "Merger of A into B" in seen["root", "scheme"] and "http://x/scheme.pdf" in seen["root", "scheme"]
    assert "http://x/g.xml" in seen["root", "governance"] and "null" not in seen["root", "governance"]
    with app.connect() as con:
        assert con.execute("SELECT ticker FROM corporate_filings WHERE company = 'Never Listed Limited'").fetchall() == [(None,)]


def test_security_rules(project, monkeypatch):
    from hedgedelta.app import Stop

    import re

    assert int(re.search(r"^SHORTEST = (\d+)", Path(auth.__file__).read_text(), re.M)[1]) >= 8  # the fixture lowers it for the older tests
    with auth.table(create=True):
        pass
    auth.create("asha", "a-long-pass")
    for _ in range(auth.LOCK_AFTER):
        assert auth.check("asha", "wrong") is None
    with pytest.raises(Stop, match="Too many wrong passwords"):
        auth.check("asha", "a-long-pass")  # even the right one waits
    monkeypatch.setattr(auth.time, "time", lambda now=auth.time.time(): now + auth.LOCK_FOR + 1)
    assert auth.check("asha", "a-long-pass") == "user"
    with auth.table() as con:
        assert not con.execute("SELECT * FROM login_failures WHERE user_id = 'asha'").fetchall()


def test_nothing_to_show_goes_one_step_up(people, monkeypatch, capsys):
    """Nik, 30 Dec 2026: with nothing to show, back to the list it was chosen from, not the first menu."""
    from hedgedelta import portfolio

    assert people("1", "root", "test-root", "36", "3", "b", "q", "y") == 0
    out = capsys.readouterr().out
    assert "You have no portfolio yet. Choose 2" in out and out.count("Create a portfolio") == 2 and "From:" not in out
    real, calls = portfolio.saved, []
    monkeypatch.setattr(portfolio, "saved", lambda: real() if calls.append(1) or len(calls) > 1 else [("gone", 0, "low", None, 0)])
    assert people("1", "root", "test-root", "36", "5", "b", "q", "y") == 0  # one there at the menu, gone by the time it is edited
    text = capsys.readouterr()
    assert text.out.count("Create a portfolio") == 2 and "Cancelled." in text.out
