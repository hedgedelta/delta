"""Firebase logins, with Firebase itself replaced by a stand-in: register sends the email link, login waits for it."""
import json

import pytest

from hedgedelta import accounts_pg, auth
from hedgedelta import firebase_auth as fb


class Fake:
    """Firebase's answers, as its REST API gives them."""

    def __init__(self):
        self.users, self.calls, self.rows = {}, [], {}

    def __call__(self, url, body, headers=None, timeout=20):
        op = url.split("accounts:")[-1].split("?")[0] if "identitytoolkit" in url else url.rsplit(":", 1)[-1]
        self.calls.append((op, body))
        if op == "signUp":
            if any(u["email"] == body["email"] for u in self.users.values()):
                raise fb.FirebaseError(fb.MESSAGES["EMAIL_EXISTS"])
            uid = f"uid{len(self.users) + 1}"
            self.users[uid] = {"email": body["email"], "password": body["password"], "verified": False}
            return {"localId": uid, "idToken": "tok-" + uid}
        if op == "signInWithPassword":
            for uid, u in self.users.items():
                if u["email"] == body["email"] and u["password"] == body["password"]:
                    return {"localId": uid, "idToken": "tok-" + uid}
            raise fb.FirebaseError(fb.MESSAGES["INVALID_LOGIN_CREDENTIALS"])
        if op == "lookup":
            return {"users": [{"emailVerified": self.users[body["idToken"][4:]]["verified"]}]}
        if op == "sendOobCode":
            return {}
        if op == "executeMutation":
            assert headers["X-Firebase-Auth-Token"].startswith("tok-") and body["operationName"] == "UpsertMe"
            self.rows[headers["X-Firebase-Auth-Token"][4:]] = body["variables"]
            return {"data": {"account_upsert": {}}}
        raise AssertionError(op)


@pytest.fixture
def firebase(tmp_path, monkeypatch):
    monkeypatch.setattr(accounts_pg, "on", lambda: False)  # never the real accounts
    monkeypatch.setattr(auth, "path", lambda: tmp_path / "users.duckdb")
    monkeypatch.setattr(auth, "protect", lambda p: None)
    monkeypatch.setattr(fb, "path", lambda: tmp_path / "firebase.json")
    (tmp_path / "firebase.json").write_text(json.dumps({"api_key": "k", "project_id": "p", "sql_connect": {"location": "asia-south1", "service": "delta", "connector": "accounts"}}))
    with auth.table(create=True) as con:
        con.execute("INSERT INTO users (user_id, user_pass, role) VALUES ('root', ?, 'root')", [auth.hashed("root-pass-1")])
    fake = Fake()
    monkeypatch.setattr(fb, "_post", fake)
    monkeypatch.setattr(auth, "ask_email", lambda *a, **k: "ravi@example.org")
    monkeypatch.setattr(auth, "new_password", lambda *a, **k: "long-pass-123")
    return fake


def answers(monkeypatch, *said):
    it = iter(said)
    monkeypatch.setattr(auth, "question", lambda text: next(it))
    monkeypatch.setattr(auth, "secret", lambda text: next(it))


def test_registration_needs_the_email_link_before_login(firebase, monkeypatch):
    answers(monkeypatch, "ravi")
    auth.register()
    assert [c[0] for c in firebase.calls] == ["signUp", "sendOobCode"] and firebase.calls[1][1]["requestType"] == "VERIFY_EMAIL"
    with auth.table() as con:
        assert con.execute("SELECT firebase_uid, email, role FROM users WHERE user_id = 'ravi'").fetchone() == ("uid1", "ravi@example.org", "user")
    answers(monkeypatch, "ravi", "long-pass-123", "n")
    assert auth.firebase_check("ravi", "long-pass-123") == ""  # not verified: refused
    firebase.users["uid1"]["verified"] = True
    assert auth.firebase_check("ravi@example.org", "long-pass-123") == "user"  # by email too
    assert firebase.rows["uid1"] == {"userId": "ravi", "email": "ravi@example.org"}  # the row in SQL Connect
    assert auth.firebase_check("ravi", "wrong-pass") is None


def test_a_reset_through_firebase_updates_the_local_hash_and_root_stays_local(firebase, monkeypatch):
    answers(monkeypatch, "ravi")
    auth.register()
    firebase.users["uid1"].update(verified=True, password="new-pass-456")
    assert auth.firebase_check("ravi", "new-pass-456") == "user"
    assert auth.check("ravi", "new-pass-456") == "user"  # the screens that ask again work offline
    assert auth.firebase_check("root", "root-pass-1") is None and auth.check("root", "root-pass-1") == "root"


def test_off_without_the_config(firebase, monkeypatch, tmp_path):
    (tmp_path / "firebase.json").unlink()
    answers(monkeypatch, "asha")
    auth.register()
    assert firebase.calls == [] and auth.check("asha", "long-pass-123") == "user"


def test_taken_email_is_said(firebase, monkeypatch):
    answers(monkeypatch, "ravi")
    auth.register()
    answers(monkeypatch, "ravi2")
    with pytest.raises(Exception, match="exists already"):
        auth.register()


def test_login_is_local_and_firebase_only_after_three_wrong(firebase, monkeypatch):
    answers(monkeypatch, "ravi")
    auth.register()
    firebase.users["uid1"]["verified"] = True
    firebase.calls.clear()
    answers(monkeypatch, "ravi", "long-pass-123")
    assert auth.login() and auth.user == "ravi" and firebase.calls == []  # right password: Firebase is not asked
    firebase.users["uid1"]["password"] = "reset-pass-789"  # changed through the link
    answers(monkeypatch, "ravi", "reset-pass-789", "ravi", "reset-pass-789", "ravi", "reset-pass-789")
    assert auth.login() and auth.user == "ravi"
    assert [c[0] for c in firebase.calls][:1] == ["signInWithPassword"] and auth.check("ravi", "reset-pass-789") == "user"
    firebase.calls.clear()
    answers(monkeypatch, "ravi", "bad-1", "ravi", "bad-2", "ravi", "bad-3", "y")
    assert not auth.login()
    assert [c[0] for c in firebase.calls] == ["signInWithPassword", "sendOobCode"] and firebase.calls[-1][1]["requestType"] == "PASSWORD_RESET"
