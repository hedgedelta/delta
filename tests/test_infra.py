"""Number 28, Infrastructure: the ten things it has to do, in a PostgreSQL of its own that is made for these tests and removed after them."""
from __future__ import annotations

import argparse
import socket
from datetime import date

import openpyxl
import pytest

pytest.importorskip("psycopg")
from hedgedelta import app, auth  # noqa: E402
from hedgedelta.infra import ask, known, names, screen, server, sources  # noqa: E402
from hedgedelta.infra.store import Saver, refresh  # noqa: E402

LT, TP, AF, SI = "Larsen & Toubro Limited", "Tata Projects Limited", "Afcons Infrastructure Limited", "Siemens Limited"


def fill(con) -> None:
    """A metro with four companies, a highway, a tunnel that is done and one project without a contractor."""
    s = Saver(con, "test")
    s.seed()

    def src(key, pid=None, text="It says so."):
        return s.source(name="Test paper", url=f"https://example.org/{key}", title=key, published=date(2026, 1, 5), kind="Government report", excerpt=text, confidence="High", status="Official source", key=key, project=pid)[0]

    def make(code, name, **facts):
        return s.project(dict(official_project_name=name, currency="INR", **facts), [("Test", code)], date(2026, 1, 31), lambda p: src(f"project {code}", p))

    def award(pid, company, role, key, value, when, lead=True):
        cid = s.company(company)
        k, _ = s.contract(key, pid, cid, src(key, pid, f"{company} is named as {role}"), None, when, contract_name=f"Package {key}", package_number=key, contract_value=value, contract_currency="INR", award_date=when, contract_status="Awarded")
        s.relate(pid, cid, role, src(key, pid), "High", "Official source", k, package_name=key, contract_value=value, contract_currency="INR", contract_award_date=when)
        return k

    metro = make("M1", "Nagpur Metro Phase 2", sector="Railways", subsector="Metro rail", state="Maharashtra", project_status="Under construction", original_project_cost=67e9, expected_completion_date=date(2030, 1, 1), actual_start_date=date(2025, 1, 1))
    road = make("R1", "Guwahati Ring Road", sector="Roads", subsector="Roads and highways", state="Assam", project_status="Under construction", original_project_cost=57e9, expected_completion_date=date(2025, 6, 1))
    done = make("T1", "Zojila Approach Tunnel", sector="Roads", subsector="Tunnels and bridges", state="Ladakh", project_status="Completed", original_project_cost=2e9)
    make("N1", "Bhagalpur Water Supply Scheme", sector="Water", subsector="Water supply and sewerage", state="Bihar", project_status="Under construction", original_project_cost=3e9)
    award(metro, LT, "Civil contractor", "N2C-01", 8.5e9, date(2026, 2, 1))
    award(metro, TP, "Civil contractor", "N2C-02", 6.5e9, date(2026, 3, 1))
    award(metro, SI, "Technology provider", "N2S-01", 4e9, date(2026, 4, 1))
    jv, parts = s.venture("Afcons - Hindustan Construction Company JV")
    k = award(metro, "Afcons - Hindustan Construction Company JV", "Civil contractor", "N2C-03", 5e9, date(2026, 5, 1))
    for m in parts:
        s.relate(metro, m, "Joint venture partner", src("N2C-03", metro), "High", "Official source", k)
    award(road, LT, "EPC contractor", "GRR-1", 20e9, date(2025, 8, 1))
    award(road, "L&T Geostructure LLP", "Subcontractor", "GRR-1a", 1e9, date(2025, 9, 1))
    award(done, "M/s. L & T Ltd.", "EPC contractor", "ZT", 1.5e9, date(2020, 1, 1))
    con.commit()


@pytest.fixture(scope="module")
def infra(tmp_path_factory):
    root = tmp_path_factory.mktemp("infra").resolve()
    m = pytest.MonkeyPatch()
    with socket.socket() as x:
        x.bind(("127.0.0.1", 0))
        port = x.getsockname()[1]
    m.setattr(app, "PROJECT", root)
    m.setattr(server, "PORT", port)
    m.setattr(server, "_ready", set())
    m.setattr(auth, "user", "root")
    m.setattr(auth, "role", "root")
    try:
        server.programs()
    except app.Stop:
        m.undo()
        pytest.skip("no PostgreSQL on this computer")
    try:
        with server.connect() as con:
            fill(con)
            refresh(con)
        yield root
    finally:
        server.stop()
        m.undo()


@pytest.fixture
def con(infra):
    """Changes of one test are taken back."""
    c = server.connect()
    yield c
    c.rollback()
    c.close()


def one(con, text):
    return ask.companies(con, text, 1)[0]["company_id"]


def there(con, company, **more):
    return {p["project"] for p in ask.projects(con, ask.Want(companies=[one(con, company)], **more), 100)[1]}


def test_1_a_company_is_found_by_any_name_with_all_its_projects(con):
    for text in ("L&T", "Larsen & Toubro", "larsen and toubro ltd", "M/s L & T Limited", "Larsen Toubro"):
        assert ask.companies(con, text, 1)[0]["name"] == LT, text
    assert there(con, "L&T") == {"Nagpur Metro Phase 2", "Guwahati Ring Road", "Zojila Approach Tunnel"}
    assert ask.companies(con, "larsn tubro")[0]["name"] == LT  # misspelt
    assert LT in [x["name"] for x in ask.suggest(con, "lar")]  # while typing
    assert ask.companies(con, "Siemens", 1)[0]["name"] == SI and ask.companies(con, "qqqqq zzzz") == []


def test_2_a_project_shows_every_company(con):
    pid = ask.projects(con, ask.Want(text="nagpur metro"))[1][0]["project_id"]
    p = ask.project(con, pid)
    roles = {c["company"]: c["roles"] for c in p["companies"]}
    assert roles[LT] == roles[TP] == "Civil contractor" and roles[SI] == "Technology provider" and roles[AF] == "Joint venture partner" and "Hindustan Construction Company Limited" in roles and len(roles) == 6
    assert p["n_contracts"] == 4  # every package is kept
    assert {x["company"] for x in ask.partners(con, [one(con, "L&T")])} >= {TP, SI, AF}


def test_3_a_subsidiary_is_not_its_parent(con):
    parent, child = one(con, "L&T"), one(con, "L&T Geostructure")
    assert parent != child and ask.company(con, child)["parent"] == LT
    assert there(con, "L&T Geostructure") == {"Guwahati Ring Road"}
    d = ask.profile(con, parent)
    assert not d["group"] and "L&T Geostructure Private Limited" in {c["name"] for c in d["children"]}
    assert d["value"]["INR"] == 8.5e9 + 20e9 + 1.5e9 and ask.profile(con, parent, group=True)["value"]["INR"] == 31e9
    joint = con.execute("SELECT company_type FROM companies WHERE official_company_name LIKE 'Afcons - %'").fetchone()
    assert joint == ("Joint venture",)


def test_4_the_contracts_of_one_year(con):
    n, got = ask.contracts(con, companies=[one(con, "L&T")], year=2026)
    assert n == 1 and got[0]["package"] == "N2C-01" and got[0]["project"] == "Nagpur Metro Phase 2"
    q = ask.understand(con, "Show contracts awarded to L&T during 2026")
    assert q.kind == "contracts" and q.want.year == 2026


def test_5_under_construction(con):
    assert there(con, "L&T", phase="Ongoing") == {"Nagpur Metro Phase 2", "Guwahati Ring Road"} and there(con, "L&T", phase="Completed") == {"Zojila Approach Tunnel"}
    assert there(con, "L&T", delayed=True) == {"Guwahati Ring Road"}
    c = ask.profile(con, one(con, "L&T"))["counts"]
    assert (c["projects"], c["ongoing"], c["completed"], c["delayed"]) == (3, 2, 1, 1)


def test_6_company_state_and_sector_together(con):
    assert there(con, "L&T", state="Assam", sector="Roads") == {"Guwahati Ring Road"} and there(con, "L&T", state="Assam", sector="Water") == set()
    assert there(con, "L&T", northeast=True) == {"Guwahati Ring Road"}


@pytest.mark.parametrize("text, found", [
    ("Show every infrastructure project awarded to L&T", {"Nagpur Metro Phase 2", "Guwahati Ring Road", "Zojila Approach Tunnel"}), ("Show projects currently being executed by Tata Projects", {"Nagpur Metro Phase 2"}),
    ("Show Adani data-centre projects", set()), ("Show metro projects where Siemens is a technology provider", {"Nagpur Metro Phase 2"}), ("Show highway projects where L&T is the EPC contractor", {"Guwahati Ring Road", "Zojila Approach Tunnel"}),
    ("Show projects of L&T in Northeast India", {"Guwahati Ring Road"}), ("Show completed projects of L&T", {"Zojila Approach Tunnel"}), ("Show projects where the contractor is not yet identified", {"Bhagalpur Water Supply Scheme"})])
def test_questions(con, text, found):
    q = ask.understand(con, text)
    assert q.kind == "projects" and {p["project"] for p in ask.projects(con, q.want, 100)[1]} == found


def test_questions_about_two_companies(con):
    assert [n for _, n in ask.understand(con, "Compare L&T and Tata Projects portfolios").others] == [LT, TP]
    assert ask.understand(con, "Show companies participating in the same infrastructure project").kind == "together"
    assert ask.together(con)[0]["project"] == "Nagpur Metro Phase 2"


def test_7_another_contractor_and_the_old_one_stays_in_the_history(con):
    s = Saver(con, "test")
    k, pid = con.execute("SELECT contract_id, project_id FROM contracts WHERE package_number = 'N2C-02'").fetchone()
    old, new = s.company(TP), s.company(AF)
    s.replace_contractor(k, new, date(2026, 9, 1), None, "Contract was terminated")
    assert con.execute("SELECT winning_company_id FROM contracts WHERE contract_id = %s", [k]).fetchone() == (new,)
    assert dict(con.execute("SELECT company_id, relationship_status FROM project_company_relationships WHERE contract_id = %s", [k]).fetchall()) == {old: "Replaced", new: "Active"}
    h = ask.history(con, pid)[1][0]
    assert (h["field"], h["before"], h["after"], h["reason"]) == ("contractor", TP, AF, "Contract was terminated")
    assert "Nagpur Metro Phase 2" in there(con, TP)
    import psycopg

    for sql in ("DELETE FROM project_history", "UPDATE project_history SET new_value = 'x'", "DELETE FROM company_history"):
        with pytest.raises(psycopg.Error), con.transaction():
            con.execute(sql)


def test_a_new_figure_keeps_the_old_one(con):
    s = Saver(con, "test")
    say = lambda cost, when: s.project(dict(official_project_name="Nagpur Metro Phase 2", original_project_cost=cost, currency="INR"), [("Test", "M1")], when)  # noqa: E731
    pid = say(70e9, date(2026, 3, 31))
    say(60e9, date(2025, 1, 31))  # an older report does not undo it
    assert con.execute("SELECT original_project_cost FROM infrastructure_projects WHERE project_id = %s", [pid]).fetchone()[0] == 70e9
    got = [(h["before"], h["after"]) for h in ask.history(con, pid)[1]]
    assert len(got) == 1 and float(got[0][0]) == 67e9


def test_8_the_same_source_twice_changes_nothing(con):
    tables = ("infrastructure_projects", "companies", "company_aliases", "contracts", "project_company_relationships", "project_sources", "project_history", "company_history", "company_links")
    count = lambda: [con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in tables]  # noqa: E731
    before = count()
    fill(con)
    assert count() == before


ORDER = dict(company="NCC Limited", nse=None, when=date(2026, 8, 3), title="Award of order", url="https://example.org/a.pdf", name="BSE filing",
             text="The Company has received a Letter of Acceptance from Madhya Pradesh Jal Nigam Limited for construction of Multi Village Rural Water Supply Scheme in Sagar district, Madhya Pradesh worth Rs. 1,250.50 crore to be completed within 24 months")


def test_an_order_filing_becomes_a_contract_once(con):
    s = Saver(con, "Exchanges")
    pid = sources.save_order(s, key="bse|1", **ORDER)
    assert sources.save_order(s, key="bse|1", **ORDER) == pid == sources.save_order(s, key="nse|9", **{**ORDER, "name": "NSE filing", "when": date(2026, 8, 4)})
    n, got = ask.contracts(con, project=pid)
    assert n == 1 and float(got[0]["value"]) == 1250.5e7 and got[0]["authority"] == "Madhya Pradesh Jal Nigam Limited" and got[0]["due"] == date(2028, 8, 3) and got[0]["verified"] == "Read by program"
    p = ask.project(con, pid)
    assert p["state"] == "Madhya Pradesh" and p["sector"] == "Water" and p["n_sources"] == 2 and {"NCC Limited", "Madhya Pradesh Jal Nigam Limited"} == {c["company"] for c in p["companies"]}


def test_the_lowest_bidder_has_not_won_yet(con):
    s = Saver(con, "Exchanges")
    what = " for construction of four lane elevated corridor in Solapur City in the State of Maharashtra"
    pid = sources.save_order(s, key="bse|2", **{**ORDER, "text": "The Company is declared as L-1 bidder" + what + " worth Rs. 688.2 crore"})
    cid = [one(con, "NCC")]
    assert ask.contracts(con, project=pid)[1][0]["status"] == "Lowest bidder" and ask.project(con, pid)["project_status"] == "Tender"
    assert sources.save_order(s, key="bse|3", **{**ORDER, "when": date(2026, 9, 5), "text": "The Company has received the Letter of Award" + what + " worth Rs. 688.2 crore"}) == pid
    assert [(c["status"], c["award_date"]) for c in ask.contracts(con, companies=cid)[1]] == [("Awarded", date(2026, 9, 5))]


TABLE = """Annexure A  S. No. Particulars Details
1. Name of the entity awarding the order(s)/contract(s) M/s. Jaipur Vidyut Vitran Nigam Limited, Jaipur
2. Significant terms and conditions of order(s)/contract(s) awarded in brief As per annexure
3. Whether order(s) / contract(s) have been awarded by domestic/ international entity Domestic
4. Nature of order(s) / contract(s) Construction of 132 kV substation at Bikaner, Rajasthan on turnkey basis
5. Whether domestic or international Domestic
6. Time period by which the order(s)/contract(s) is to be executed 18 months
7. Broad consideration or size of the order(s)/contract(s) Rs. 51,40,66,349
8. Whether the promoter/ promoter group / group companies have any interest in the entity No"""


def test_the_table_in_a_filing():
    r = sources.read_order("KEC International Limited", "Award_of_Order_Receipt_of_Order", "", TABLE)
    assert (r["giver"], r["value"], r["subsector"], r["abroad"]) == ("Jaipur Vidyut Vitran Nigam Limited", 514066349, "Power transmission", False)
    assert r["what"].startswith("Construction of 132 kV substation at Bikaner") and r["time"] == "18 months"
    assert sources.read_order("KEC International Limited", "Order", "", TABLE.replace("international Domestic", "international International"))["abroad"]


def test_reading_text():
    assert names.key("M/s. Larsen & Toubro Ltd.") == names.key("LARSEN AND TOUBRO LIMITED") != names.key("L&T Geostructure LLP")
    assert names.members("Afcons - Gammon JV") == (True, ["Afcons", "Gammon"]) and names.members("Dilip Buildcon Limited") == (False, [])
    assert names.money("orders of Rs. 2,872 Crores; our order book stands at Rs. 40,000 crore") == 2872e7 and names.place("Khavda in Gujarat") == ("Gujarat", "Khavda") and names.place("from Delhi to Punjab") == (None, None)
    assert len({n for n, *_ in known.KNOWN}) == len(known.KNOWN)


def test_9_everything_into_excel(infra, capsys, tmp_path):
    out = tmp_path / "lt.xlsx"
    screen.main(argparse.Namespace(words=["L&T"], csv=str(out), force=False))
    book = openpyxl.load_workbook(out)
    assert book.sheetnames[:4] == ["Summary", "Projects", "Contracts", "Sources"]
    projects = list(book["Projects"].iter_rows(values_only=True))
    assert len(projects) == 4 and {r[0] for r in projects[1:]} == {"Nagpur Metro Phase 2", "Guwahati Ring Road", "Zojila Approach Tunnel"}
    row = dict(zip(projects[0], next(r for r in projects if r[0] == "Guwahati Ring Road")))
    assert row["Project value, ₹ crore"] == 5700 and row["Contract value, ₹ crore"] == 2000 and row["Company role"] == "EPC contractor" and row["State"] == "Assam" and row["Source verification"] == "Official source"
    assert len(list(book["Contracts"])) == 4 and all(str(r[-1]).startswith("https://example.org/") for r in list(book["Sources"].iter_rows(values_only=True))[1:])


def test_10_every_role_has_its_source(con, capsys, monkeypatch):
    assert con.execute("SELECT count(*) FROM project_company_relationships r LEFT JOIN project_sources x ON x.source_id = r.evidence_source_id WHERE x.source_url IS NULL").fetchone() == (0,)
    n, got = ask.evidence(con, company=[one(con, "L&T")])
    assert n == 3 and all(e["url"].startswith("https://") and e["excerpt"] for e in got)
    screen.State.stack = []
    screen.typed("Larsen & Toubro")
    screen.typed("sources")
    screen.typed("1")
    assert "The link: https://example.org/" in capsys.readouterr().out


def test_walking_through_the_screens(infra, capsys):
    screen.State.stack = []
    for line, said in (("0", "Search Company / Contractor"), ("L&T", "Disclosed contract value"), ("contracts 2026", "N2C-01"), ("b", "By state"), ("1", "Companies in this project"), ("history", "Nothing has changed"), ("b", "Technology provider"), ("b", "Larsen"), ("partners", TP), ("0", "Lists"), ("3", "Guwahati"),
                       ("compare L&T and Tata Projects", "Projects with both"), ("status", "Contractor not known"), ("metro projects in Maharashtra", "Nagpur"), ("info", "company page")):
        assert screen.typed(line) is True
        assert said in capsys.readouterr().out, line
    with pytest.raises(app.Stop):
        screen.typed("no such thing at all")
    assert screen.typed("q") is False


def test_only_root_collects_and_questions_change_nothing(infra, monkeypatch):
    import psycopg

    monkeypatch.setattr(auth, "role", "user")
    with pytest.raises(app.Stop):
        screen.typed("update")
    with server.reading() as c, pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        c.execute("DELETE FROM tenders")


def test_the_views(con):
    for v in ("company_all_projects", "company_ongoing_projects", "company_completed_projects", "company_upcoming_projects", "company_contract_awards", "company_sector_exposure", "company_geographic_exposure", "project_all_companies", "project_all_contracts", "unidentified_project_contractors"):
        con.execute(f"SELECT * FROM {v} LIMIT 1")
    assert con.execute("SELECT count(DISTINCT project_id) FROM company_ongoing_projects WHERE company_id = %s", [one(con, "L&T")]).fetchone() == (2,)


def test_number_28_is_in_the_menu(monkeypatch):
    from hedgedelta import shell

    monkeypatch.setattr(auth, "role", "root")
    shell.State.ticker = None
    assert shell.typed("28 larsen toubro") == ["infra", "larsen toubro"] and shell.typed("infra dr reddy's") == ["infra", "dr reddy's"] and shell.typed("28") == ["infra"] and shell.typed("28 L&T > lt.xlsx")[-2:] == ["--csv", "lt.xlsx"]


def test_companies_appear_while_typing(infra, monkeypatch):
    import threading
    import time

    from prompt_toolkit.application import create_app_session
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    monkeypatch.setattr(screen, "typing", lambda: True)
    monkeypatch.setattr(screen, "_session", None)
    with create_pipe_input() as keys, create_app_session(input=keys, output=DummyOutput()):
        def person():
            time.sleep(0.5)
            keys.send_text("toubr")
            time.sleep(2)
            keys.send_text("\t\r")  # the first of the list, and Enter

        t = threading.Thread(target=person)
        t.start()
        assert screen.ask_company("Search Company / Contractor: ") == LT
        t.join()


def test_a_tab_of_its_own(infra, monkeypatch, capsys):
    from hedgedelta import shell, tabs

    asked = []
    monkeypatch.setattr(tabs, "new", lambda line, company, papers: asked.append(line))
    screen.State.stack = []
    screen.typed("L&T")
    screen.new_tab("1")
    screen.new_tab("")
    screen.new_tab("larsen")
    assert asked[0].startswith("infra @project:") and asked[1].startswith("infra @company:") and asked[2] == "infra larsen"
    screen.State.stack = []
    screen.first(shell.typed(asked[1])[1])
    assert LT in capsys.readouterr().out


def test_a_slow_exchange_is_asked_again(monkeypatch):
    from hedgedelta.infra import sources

    monkeypatch.setattr(sources.time, "sleep", lambda s: None)
    calls = []

    def ask(**how):
        calls.append(how)
        if len(calls) < 3:
            raise TimeoutError("Request timed out")
        return "answer"

    assert sources.patient(ask, page_no=1) == "answer" and len(calls) == 3


def test_the_word_reply_is_not_part_of_a_name():
    from hedgedelta.infra import names

    assert names.giver(names.order_table("a) Name of the entity awarding the order(s)/contract(s); Reply: NTPC Limited b) Significant terms and conditions of order(s)/contract(s) awarded in brief; Reply: As per the letter c) Whether order(s)/contract(s) have been awarded by domestic/international entity; Reply: Domestic d) Nature of order(s)/contract(s); Reply: EPC package e) Time period by which the order(s)/contract(s) is to be executed; Reply: 48 months f) Broad consideration or size of the order(s)/contract(s); Reply: Rs. 13,500 crore").get("giver")) == "NTPC Limited"


def test_amounts_and_names_that_filings_write_badly():
    from hedgedelta.infra import names

    assert names.money("equivalent to INR 386,87 Crores") == 386.87e7 and names.money("Rs. 1,143 crores") == 1143e7
    assert names.money("Since then the Company has added new orders of: Rs. 35,937.44 Crores") is None
    assert names.giver("Letter of Intent (LOI) GAIL (India) Limited") == "GAIL (India) Limited" and names.giver("Food Corporation of India (") == "Food Corporation of India"
    assert names.short("Letter of Award received on 27.03.2024 for Supply of equipment") == "Supply of equipment"


def test_nothing_found_says_what_comes_close():
    from hedgedelta.infra import ask

    near = ask.wider(ask.Want(companies=["x"], who="Siemens Limited", role="Technology provider", subsector="Metro rail"))
    assert [t for t, _ in near] == ["technology provider", "Metro rail"] and near[0][1].role is None and near[0][1].subsector == "Metro rail"


def test_floor_area_people_and_tariffs_are_not_money():
    from hedgedelta.infra import names

    for x in ("a total built up area of 2.68 lakh Sq.ft. The", "covering a population of 48 Lakhs. The", "Cost payable is Rs. 76,53,226 per Mw per Annum", "Transmission Charges: Rs. 1546.91 Millions Per Year"):
        assert names.money(x) is None, x
    assert names.money("approx. 91 lakh. h) whether") == 91e5 and names.money("Rs. 48.73 Lakhs") == 48.73e5 and names.money("an amount 50.80 Lakh from") == 50.8e5


def test_a_list_says_who_got_the_work(con):
    from hedgedelta.infra import screen

    n, got = ask.projects(con, ask.Want(), 100)
    for p in got:
        owners = {r[0] for r in con.execute("SELECT c.official_company_name FROM project_company_relationships r JOIN companies c USING (company_id) WHERE r.project_id = %s GROUP BY 1 HAVING bool_and(r.company_role IN ('Project owner','Project developer','Financing institution'))", [p["project_id"]])}
        assert not owners & set(p["winners"] or [])
        assert screen.winners(p) and (p["winners"] or screen.winners(p) == "not named")
    assert any(p["winners"] for p in got) and "Awarded to" in screen.project_columns(False)
