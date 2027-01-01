"""Login and registration through Firebase Authentication, and each account's row in Firebase SQL Connect.

Off until data/firebase.json exists (`delta-admin firebase` writes it). Then (Nik, 31 Dec 2026: the data is kept here, Firebase
is asked only to reset or to remember):
- Register: the account is saved here, as always, and also made in Firebase with the same email and password, so that a reset
  link can reach it later; Firebase sends a link to verify the email.
- Login: checked here only. After the third wrong password, Firebase is asked once: a password changed through its reset link
  is taken (and saved here), else it offers to send the reset link.
- Reset password: Firebase sends the reset link to the account's email.
- SQL Connect: after each login, the mutation UpsertMe of the connector (firebase/dataconnect in delta's folder) writes the
  account's row, signed in as that user, so that the connector's @auth rules hold. A failure there is said, not hidden,
  and does not stop the login.

data/firebase.json:  {"api_key": "...", "project_id": "...", "sql_connect": {"location": "us-central1", "service": "delta", "connector": "accounts"}}
The api_key is the Web API key of the Firebase project: it names the project, it is no secret (Firebase's own words), and the
security is in the rules and in the email check. No password and no token is ever written to a file or a log.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

AUTH = "https://identitytoolkit.googleapis.com/v1/accounts:{}?key={}"
SQL = "https://firebasedataconnect.googleapis.com/v1/projects/{p}/locations/{l}/services/{s}/connectors/{c}:{op}"
AGENT = "HedgeDelta/1.0"
MESSAGES = {  # Firebase's error codes, in words
    "EMAIL_EXISTS": "An account with this email exists already. Log in, or reset its password.",
    "EMAIL_NOT_FOUND": "Wrong email or password.", "INVALID_PASSWORD": "Wrong email or password.", "INVALID_LOGIN_CREDENTIALS": "Wrong email or password.",
    "USER_DISABLED": "This account was switched off in Firebase.", "TOO_MANY_ATTEMPTS_TRY_LATER": "Too many tries. Wait a few minutes, then try again.",
    "WEAK_PASSWORD": "Firebase finds the password too weak: at least 6 letters, better 12 or more.", "INVALID_EMAIL": "That email is not valid.",
    "OPERATION_NOT_ALLOWED": "Email and password sign-in is off in the Firebase project: switch it on under Authentication, Sign-in method.",
    "API_KEY_INVALID": "The api_key in data/firebase.json is not the project's Web API key.",
}


class FirebaseError(Exception):
    pass


def path() -> Path:
    from . import app

    return app.data() / "firebase.json"


def config() -> dict:
    try:
        conf = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return conf if conf.get("api_key") and conf.get("project_id") else {}


def on() -> bool:
    return bool(config())


def _post(url: str, body: dict, headers: dict | None = None, timeout: float = 20) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", "User-Agent": AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", {}).get("message", "")
        except ValueError:
            msg = ""
        code = msg.split(" ")[0].split(":")[0]
        raise FirebaseError(MESSAGES.get(code, f"Firebase said: {msg or e.code}")) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise FirebaseError(f"Firebase cannot be reached ({getattr(e, 'reason', e)}). Check the internet, then try again.") from None


def _auth(op: str, body: dict) -> dict:
    return _post(AUTH.format(op, config()["api_key"]), body)


def sign_up(email: str, password: str) -> dict:
    """The new account; Firebase sends the link to verify its email."""
    got = _auth("signUp", {"email": email, "password": password, "returnSecureToken": True})
    _auth("sendOobCode", {"requestType": "VERIFY_EMAIL", "idToken": got["idToken"]})
    return got


def sign_in(email: str, password: str) -> dict:
    """The signed-in account, with emailVerified looked up."""
    got = _auth("signInWithPassword", {"email": email, "password": password, "returnSecureToken": True})
    users = _auth("lookup", {"idToken": got["idToken"]}).get("users") or [{}]
    got["emailVerified"] = bool(users[0].get("emailVerified"))
    return got


def resend(id_token: str) -> None:
    _auth("sendOobCode", {"requestType": "VERIFY_EMAIL", "idToken": id_token})


def reset(email: str) -> None:
    _auth("sendOobCode", {"requestType": "PASSWORD_RESET", "email": email})


def sql_connect(op: str, name: str, variables: dict, id_token: str) -> dict:
    """Run one operation of the SQL Connect connector, signed in as the user."""
    conf = config()
    sc = conf.get("sql_connect") or {}
    if not all(sc.get(k) for k in ("location", "service", "connector")):
        raise FirebaseError("SQL Connect is not set up: sql_connect in data/firebase.json needs location, service and connector.")
    url = SQL.format(p=conf["project_id"], l=sc["location"], s=sc["service"], c=sc["connector"], op=op)
    got = _post(url, {"operationName": name, "variables": variables}, {"X-Firebase-Auth-Token": id_token, "x-goog-api-key": conf["api_key"]})
    if got.get("errors"):
        raise FirebaseError("SQL Connect said: " + "; ".join(e.get("message", "") for e in got["errors"]))
    return got.get("data") or {}


def save_me(user_id: str, email: str, id_token: str) -> None:
    """The account's row in SQL Connect: UpsertMe of connector `accounts`. No role: a user could write any role there,
    so the role stays in delta's own table, the only one that decides."""
    sql_connect("executeMutation", "UpsertMe", {"userId": user_id, "email": email}, id_token)
