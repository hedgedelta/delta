"""The accounts in delta's own PostgreSQL: the same queries as with DuckDB, moved over without losing a row."""
import socket

import pytest

from hedgedelta import accounts_pg, admin, app, auth, tiers
from hedgedelta.infra import server


@pytest.fixture(scope="module")
def pg(tmp_path_factory):
    root = tmp_path_factory.mktemp("acc").resolve()
    m = pytest.MonkeyPatch()
    with socket.socket() as x:
        x.bind(("127.0.0.1", 0))
        port = x.getsockname()[1]
    m.setattr(app, "PROJECT", root)
    m.setattr(server, "PORT", port)
    m.setattr(auth, "protect", lambda p: None)
    m.setattr(auth, "SHORTEST", 4)
    try:
        server.programs()
    except app.Stop:
        m.undo()
        pytest.skip("no PostgreSQL on this computer")
    (root / "data").mkdir()
    try:
        yield root
    finally:
        server.stop()
        m.undo()


def test_accounts_move_to_postgres_and_work_the_same(pg, monkeypatch):
    monkeypatch.setattr(auth, "user", "root")
    monkeypatch.setattr(auth, "role", "root")
    with auth.table(create=True) as con:  # first in DuckDB, as on every computer so far
        con.execute("INSERT INTO users (user_id, user_pass, role) VALUES ('root', ?, 'root')", [auth.hashed("root-pass")])
    auth.create("asha", "asha-pass")
    tiers.give("asha", "599", None, "ref-1", "paid")
    assert admin.main(["accounts-to-postgres"]) == 0 and accounts_pg.on() and not auth.path().exists()
    assert auth.check("asha", "asha-pass") == "user" and auth.check("root", "root-pass") == "root" and auth.check("asha", "wrong") is None
    with auth.table() as con:
        assert con.execute("SELECT tier_id FROM user_tiers WHERE user_id = ?", ["asha"]).fetchone() == (599,)
        assert con.execute("SELECT failures FROM login_failures WHERE user_id = ?", ["asha"]).fetchone() == (1,)
    auth.create("ravi", "ravi-pass")
    with pytest.raises(app.Stop, match="already taken"):
        auth.create("ravi", "other-pass")
    auth.store("ravi", auth.hashed("new-pass"), "test")
    assert auth.check("ravi", "new-pass") == "user"
    tiers.give("asha", "none")
    with auth.table() as con:
        assert not con.execute("SELECT 1 FROM user_tiers WHERE user_id = 'asha'").fetchall()
        assert con.execute("SELECT count(*) FROM tier_changes").fetchone()[0] == 2
    assert admin.main(["accounts-to-postgres"]) == 0  # once only
