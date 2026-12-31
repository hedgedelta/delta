"""Tiers 199, 299 and 599: who has which, and what it opens."""
from datetime import timedelta

import pytest
from test_app import people, project  # noqa: F401

from hedgedelta import app, auth, tiers


@pytest.fixture
def ravi(people):  # noqa: F811
    auth.create("ravi", "pass-1", email="ravi@hedgedelta.io")
    return lambda *argv: people("ravi", "pass-1", argv=list(argv))


@pytest.fixture
def root(people):  # noqa: F811
    return lambda *argv: people("root", "test-root", argv=list(argv))


def test_root_gives_and_takes_tiers(root, ravi, people, capsys):  # noqa: F811
    assert root("tiers") == 0
    text = capsys.readouterr().out
    assert all(x in text for x in ("199", "299", "599", "Not decided yet", "Every company"))
    end = tiers.today() + timedelta(days=30)
    assert root("tier", "ravi", "299", "--until", str(end), "--ref", "UPI-1", "--note", "first") == 0
    assert "until" in capsys.readouterr().out and tiers.of("ravi") == (299, end)
    assert root("tier", "ravi", "599") == 0 and tiers.of("ravi") == (599, None)
    capsys.readouterr()
    assert root("users") == 0 and "599" in capsys.readouterr().out
    assert root("tier", "ravi") == 0
    text = capsys.readouterr().out
    assert "UPI-1" in text and "first" in text and "tier 599" in text
    for bad in (["tier", "ravi", "399"], ["tier", "ravi", "299", "--until", "2020-01-01"], ["tier", "root", "599"], ["tier", "nobody", "599"], ["tier", "ravi", "none", "--until", str(end)]):
        assert root(*bad) == 1
    assert tiers.of("ravi") == (599, None)
    assert root("tier", "ravi", "none") == 0 and tiers.of("ravi") is None and root("tier", "ravi", "none") == 1
    for argv in (["tier", "ravi", "599"], ["tiers"], ["tier", "ravi"]):
        assert ravi(*argv) == 1
    assert auth.DENIED in capsys.readouterr().err and tiers.of("ravi") is None
    assert root("tier", "ravi", "599") == 0 and people("root", "test-root", "y", argv=["deluser", "ravi"]) == 0  # the next ravi starts without a tier
    auth.create("ravi", "pass-1", email="ravi@hedgedelta.io")
    assert tiers.of("ravi") is None
    with auth.table() as con:
        assert con.execute("SELECT old_tier, new_tier, changed_by FROM tier_changes ORDER BY changed_at").fetchall() == [
            (None, 299, "root"), (299, 599, "root"), (599, None, "root"), (None, 599, "root"), (599, None, "root")]
        con.execute("UPDATE users SET role = 'user' WHERE user_id = 'ravi'")
        auth.extra(con)  # changing the table users still works


def test_what_a_tier_opens(root, ravi, capsys):
    q = "SELECT 41 + 1 AS n"
    for tier in (None, "199", "299", "599"):  # every user is the same as root now: a tier changes nothing
        if tier:
            assert root("tier", "ravi", tier) == 0
        capsys.readouterr()
        assert ravi("company", "TCS") == 0 and ravi("sql", q) == 0 and "42" in capsys.readouterr().out and ravi("tables") == 0
    for argv in (["users"], ["export", "users"], ["update"], ["refresh"], ["download", "stop"], ["role", "ravi", "root"], ["db", "--check"], ["assign", "ravi", "TCS"]):
        assert ravi(*argv) == 1 and auth.DENIED in capsys.readouterr().err  # the accounts and the downloads: root's


def test_sql_of_a_user_reaches_the_market_data_only(root, ravi, project, capsys):  # noqa: F811
    assert root("tier", "ravi", "599") == 0
    users, mine = project / "data" / "users.duckdb", project / "data" / "exports" / "ravi"
    (project / "x.csv").write_text("secret\n1\n")
    for q in (f"ATTACH '{users}' AS u", f"SELECT * FROM read_blob('{users}')", f"SELECT * FROM '{project}/x.csv'", f"COPY (SELECT 1) TO '{project}/y.csv'", "SELECT 1; SELECT 2",
              "SET enable_external_access = true", "SELECT 1) TO '/tmp/zz.csv'; --", f"SELECT * FROM glob('{project}/*')"):
        assert ravi("sql", q) == 1, q
        assert ravi("sql", q, "--csv", "z.csv", "--force") == 1, q
    assert ravi("export", "companies", "--where", f"ticker IN (SELECT secret::VARCHAR FROM '{project}/x.csv')") == 1
    assert "scrypt" not in capsys.readouterr().out and not (project / "y.csv").exists() and not list(mine.glob("*"))
    assert ravi("sql", "WITH a AS (SELECT * FROM companies) SELECT ticker FROM a", "--csv", "ok.csv") == 0 and "TCS" in (mine / "ok.csv").read_text()
    assert ravi("export", "companies", "c.parquet", "--where", "ticker = 'TCS'") == 0 and (mine / "c.parquet").exists()
    assert ravi("sql", "SELECT count(*) AS n FROM options") == 0  # these are in files


def test_the_menu_is_the_same_for_everyone(root, people, ravi, capsys):  # noqa: F811
    assert people("1", "ravi", "pass-1", "q", "y") == 0
    text = capsys.readouterr().out
    assert "ravi · no tier" in text and "17  Run SQL" in text and "18  Download" not in text and "HedgeDelta Research" in text


