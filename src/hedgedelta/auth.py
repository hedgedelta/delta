"""Accounts and login for the `delta` app: who is using it, and what they may do.

The accounts are in their own database, data/users.duckdb, table `users`. It is apart from market.duckdb so that a login never
waits for an update, and building the market database again never touches the accounts.

This guards the app only. The files in `data/` belong to the Mac account, which can open them without delta.
The collector itself (`python -m hedgedelta ...`, run by the download and the automatic updates) never asks for a login."""
from __future__ import annotations

import getpass
import hashlib
import hmac
import os
import re
import secrets
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import duckdb

from . import __version__, system
from .text import ask as ask_line

ROLES = ("root", "user")


class Cancelled(Exception):
    """q, b, Ctrl+C or Ctrl+D while logging in or registering."""


# Root and every user see and use the same delta: every company, SQL, research, transport and listings (Nik, 30 Dec 2026). What stays
# with root is running the computer: the accounts, and the downloads that fill the disk. A user's SQL stays read-only on the market data
# (tiers.safe_sql), so the accounts and the files on this computer cannot be read through it.
ROOT_ONLY = {"refresh", "cache", "collect", "download", "update", "schedule", "users", "deluser", "role",
             "list", "assign", "unassign", "lock", "unlock", "tiers", "tier"}
FOR_FULL: set = set()
DENIED = "Only root can do this."
TRIES = 3
LOCK_AFTER, LOCK_FOR = 5, 15 * 60  # wrong passwords for one ID in a row, then a wait of this many seconds, also across windows and restarts
SHORTEST = 8
COST = (2**14, 8, 1)

user: str | None = None  # who is logged in
role: str | None = None
tier: tuple | None = None  # (tier, last day) of the user, see tiers.py


def full() -> bool:
    """May this user open every company? Everyone who is logged in: root and users are the same."""
    return bool(user)


def look_up_tier() -> None:
    """Root may have changed it since."""
    global tier
    from . import tiers

    tier = tiers.of(user) if user and role != "root" else None


def allowed(cmd: str) -> bool:
    return role == "root" or cmd not in ROOT_ONLY


def prompt() -> str:
    return f"delta({user})>>" if user else "delta>>"


# --------------------------------------------------------------------------- the users table
def path() -> Path:
    from . import app

    return app.data() / "users.duckdb"


def protect(p: Path) -> None:
    """On Windows: only this Windows account (with the system and administrators) may open the accounts. Without this, every account
    of the PC could read the password hashes, or change them, because a second drive lets everyone do so."""
    if not system.WINDOWS or not p.exists():
        return
    mark = p.with_name(p.name + ".protected")
    if mark.exists():
        return
    import getpass as gp
    import subprocess

    me = f"{os.environ.get('USERDOMAIN', '')}\\{gp.getuser()}".lstrip("\\")
    each = "(OI)(CI)F" if p.is_dir() else "F"  # a folder passes it on to all it holds
    r = subprocess.run(["icacls", str(p), "/inheritance:r", "/grant:r", f"{me}:{each}", f"*S-1-5-18:{each}", f"*S-1-5-32-544:{each}"], capture_output=True, text=True)
    if r.returncode == 0:
        mark.write_text("only this Windows account, the system and administrators may open the accounts\n")


@contextmanager
def table(create: bool = False):
    """A short connection to the users database, waiting while another delta window uses it."""
    from .app import Stop

    from . import accounts_pg

    if accounts_pg.on():  # in delta's own PostgreSQL, see delta-admin accounts-to-postgres
        con = accounts_pg.connect()
        try:
            if create:
                con.execute("""CREATE TABLE IF NOT EXISTS users (user_id VARCHAR PRIMARY KEY, user_pass VARCHAR NOT NULL,
                    role VARCHAR NOT NULL CHECK (role IN ('root', 'user')), created_at TIMESTAMP NOT NULL DEFAULT current_localtimestamp(), last_login TIMESTAMP)""")
                extra(con)
            yield con
        finally:
            con.close()
        return
    if not create and not path().exists():  # never start an empty one: nobody could be root
        raise Stop(f"There are no accounts yet ({path()} is missing). Make the first one, root, with: delta-admin setup")
    deadline = time.time() + 10
    old = os.umask(0o077)  # readable by this Mac account only
    try:
        while True:
            try:
                con = duckdb.connect(str(path()))
                break
            except duckdb.IOException as e:
                if not system.in_use(e):
                    raise Stop(f"Cannot read the users database {path()}, so nobody can log in.") from e
                if time.time() > deadline:
                    raise Stop("The users database is in use. Try again in a moment.") from e
                time.sleep(0.1)
        protect(path())
        protect(path().with_name(path().name + ".wal"))
        try:
            if create:
                con.execute("""CREATE TABLE IF NOT EXISTS users (user_id VARCHAR PRIMARY KEY, user_pass VARCHAR NOT NULL,
                    role VARCHAR NOT NULL CHECK (role IN ('root', 'user')), created_at TIMESTAMP NOT NULL DEFAULT current_localtimestamp(), last_login TIMESTAMP)""")
                extra(con)
            yield con
        finally:
            con.close()
    finally:
        os.umask(old)


def extra(con) -> None:
    """Parts added after the first version of the table."""
    con.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS pass_changed_at TIMESTAMP")
    con.execute("CREATE TABLE IF NOT EXISTS password_resets (user_id VARCHAR NOT NULL, reset_at TIMESTAMP NOT NULL DEFAULT current_localtimestamp(), method VARCHAR NOT NULL, approved_by VARCHAR)")
    con.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS list_locked BOOLEAN DEFAULT false")
    con.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR")
    con.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS firebase_uid VARCHAR")  # set: Firebase checks this account's password and email
    con.execute("CREATE TABLE IF NOT EXISTS login_failures (user_id VARCHAR PRIMARY KEY, failures INTEGER NOT NULL, last_at DOUBLE NOT NULL)")
    con.execute("CREATE TABLE IF NOT EXISTS user_companies (user_id VARCHAR NOT NULL, ticker VARCHAR NOT NULL, added_at TIMESTAMP NOT NULL DEFAULT current_localtimestamp(), added_by VARCHAR, PRIMARY KEY (user_id, ticker))")


def store(name: str, stored: str, method: str, by: str | None = None) -> None:
    """Replace a password, and note when and how."""
    with table() as con:
        extra(con)
        need(con, name)
        con.execute("BEGIN")
        con.execute("UPDATE users SET user_pass = ?, pass_changed_at = current_localtimestamp() WHERE user_id = ?", [stored, name])
        con.execute("INSERT INTO password_resets (user_id, method, approved_by) VALUES (?, ?, ?)", [name, method, by])
        con.execute("COMMIT")


def hashed(password: str) -> str:
    """What is stored in user_pass: the settings, a random salt, and the hash. Never the password."""
    salt = secrets.token_bytes(16)
    return "$".join(("scrypt", *map(str, COST), salt.hex(), digest(password, salt, *COST)))


def digest(password: str, salt: bytes, n: int, r: int, p: int) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p).hex()


NOBODY = "$".join(("scrypt", *map(str, COST), "00" * 16, "00" * 64))  # no password has this hash


def same(password: str, stored: str) -> bool:
    _, n, r, p, salt, want = stored.split("$")
    return hmac.compare_digest(digest(password, bytes.fromhex(salt), int(n), int(r), int(p)), want)


def check(name: str, password: str) -> str | None:
    """The role, if the password is right. After LOCK_AFTER wrong ones in a row for an ID, that ID waits LOCK_FOR seconds, whatever is typed."""
    from .app import Stop

    with table() as con:
        extra(con)
        row = con.execute("SELECT user_pass, role FROM users WHERE user_id = ?", [name]).fetchone()
        bad = con.execute("SELECT failures, last_at FROM login_failures WHERE user_id = ?", [name]).fetchone()
    if bad and bad[0] >= LOCK_AFTER and (wait := bad[1] + LOCK_FOR - time.time()) > 0:
        raise Stop(f"Too many wrong passwords for this ID. Try again in {int(wait // 60) + 1} minutes.")
    ok = same(password, row[0] if row else NOBODY)  # an unknown ID takes as long as a wrong password
    with table() as con:
        if row and ok:
            con.execute("DELETE FROM login_failures WHERE user_id = ?", [name])
        else:
            n = (bad[0] if bad and bad[1] + LOCK_FOR > time.time() else 0) + 1
            con.execute("DELETE FROM login_failures WHERE user_id = ?", [name])
            con.execute("INSERT INTO login_failures VALUES (?, ?, ?)", [name, n, time.time()])
    return row[1] if row and ok else None


def need(con, name: str) -> tuple:
    from .app import Stop

    row = con.execute("SELECT user_id, role FROM users WHERE user_id = ?", [name]).fetchone()  # IDs are case sensitive
    if not row:
        raise Stop(f"There is no user '{name}'." + (" Type users for the list." if role == "root" else ""))
    return row


def create(name: str, password: str, as_role: str = "user", email: str | None = None) -> None:
    from .app import Stop

    stored = hashed(password)
    with table() as con:
        extra(con)
        if close_to(con, name):
            raise Stop(f"The ID '{name}' is already taken. Choose another one.")
        try:
            con.execute("INSERT INTO users (user_id, user_pass, role, email) VALUES (?, ?, ?, ?)", [name, stored, as_role, email])
        except duckdb.ConstraintException:
            raise Stop(f"The ID '{name}' is already taken. Choose another one.") from None


def close_to(con, name: str) -> str | None:
    """An ID that differs from this one only in capitals: Nik next to nik would fool people, so it counts as taken."""
    row = con.execute("SELECT user_id FROM users WHERE lower(user_id) = lower(?)", [name]).fetchone()
    return row[0] if row else None


def email_of(name: str | None = None) -> str | None:
    """The email address of an account, by default the one logged in."""
    name = name or user
    if not name:
        return None
    with table() as con:
        extra(con)
        row = con.execute("SELECT email FROM users WHERE user_id = ?", [name]).fetchone()
    return row[0] if row and row[0] else None


def ask_email(text: str = "Email: ", name: str | None = None) -> str:
    """An email address that passes mailcheck and is no other account's, asked until it is right."""
    from . import mailcheck
    from .app import err, out

    while True:
        typed = question(text)
        try:
            address = mailcheck.shape(typed)
            with table() as con:
                extra(con)
                other = con.execute("SELECT user_id FROM users WHERE lower(email) = lower(?) AND user_id IS DISTINCT FROM ?", [address, name]).fetchone()
            if other:
                raise mailcheck.Bad("Another account has this email. Use your own.")
            out.print("Checking the address...", style="dim")
            address, note = mailcheck.check(address)
        except mailcheck.Bad as e:
            err.print(str(e), style="red", markup=False, highlight=False)
            continue
        if note:
            out.print(note, style="#d8c39a", markup=False, highlight=False)
        return address


def set_email(name: str, address: str) -> None:
    with table() as con:
        extra(con)
        con.execute("UPDATE users SET email = ? WHERE user_id = ?", [address, name])


def change_email(name: str = "") -> None:
    """Show or change your email; root can change anyone's."""
    from .app import Stop, err, out

    name = name or user
    if name != user and role != "root":
        raise Stop(DENIED)
    with table() as con:
        name, _ = need(con, name)
    now = email_of(name)
    out.print(f"Email of {name}: {now or 'none yet'}", highlight=False, markup=False)
    try:
        address = ask_email("New email (q to keep it): ", name)
    except (EOFError, KeyboardInterrupt, Cancelled):
        err.print("Nothing changed.")
        return
    set_email(name, address)
    out.print(f"Email of {name} is now {address}.", highlight=False, markup=False)


# --------------------------------------------------------------------------- register and log in
def question(text: str) -> str:
    print(text, end="", file=sys.stderr, flush=True)  # not part of the output in: delta deals | grep
    s = input().strip()
    if s.lower() in ("q", "b") or s.startswith("\x1b"):
        raise Cancelled
    return s


def starred(text: str) -> str:
    """Like getpass, but a star for each letter typed, so that you see how many went in."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return getpass.getpass(text)
    sys.stdout.write(text)
    sys.stdout.flush()
    got: list[str] = []

    def key(c: str) -> bool:
        """False once Enter is pressed."""
        if c in ("\r", "\n"):
            return False
        if c == "\x03":
            raise KeyboardInterrupt
        if c in ("\x08", "\x7f"):
            if got:
                got.pop()
                sys.stdout.write("\b \b")
        elif c == "\x15":  # Ctrl+U: start again
            sys.stdout.write("\b \b" * len(got))
            got.clear()
        elif c.isprintable():
            got.append(c)
            sys.stdout.write("*")
        sys.stdout.flush()
        return True

    try:
        if sys.platform == "win32":
            import msvcrt

            while True:
                c = msvcrt.getwch()
                if c in ("\x00", "\xe0"):  # arrows and other keys come in two parts: neither is a letter
                    msvcrt.getwch()
                    continue
                if not key(c):
                    break
        else:
            import termios
            import tty

            fd = sys.stdin.fileno()
            old = termios.tcgetattr(fd)
            try:
                tty.setraw(fd)
                while key(sys.stdin.read(1)):
                    pass
            finally:
                termios.tcsetattr(fd, termios.TCSADRAIN, old)
    finally:
        sys.stdout.write("\r\n")
        sys.stdout.flush()
    return "".join(got)


def secret(text: str) -> str:
    """A password, a star for each letter. q and b cancel; they are too short to be a password."""
    s = starred(text)
    if s.lower() in ("q", "b"):
        raise Cancelled
    return s


def new_password(text: str, old: str | None = None) -> str:
    from .app import Stop

    new = secret(text)
    if new == old:
        raise Stop("That is the old password. Nothing changed.")
    if len(new) < SHORTEST:
        raise Stop(f"Use at least {SHORTEST} characters for the password.")
    if secret("Confirm password: ") != new:
        raise Stop("The two passwords differ.")
    return new


def register() -> None:
    """Create an account with the role `user`."""
    from .app import Stop, out

    out.print("ID and password are case sensitive: Nik and nik are not the same.", style="dim")
    name = question("ID: ")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", name):
        raise Stop("An ID has 3 to 32 letters, digits, or _ . -")
    with table() as con:
        extra(con)
        taken = close_to(con, name)
    if taken:
        raise Stop(f"The ID '{name}' is already taken" + (f" (as {taken})" if taken != name else "") + ". Choose another one.")
    email = ask_email("Email: ")
    password = new_password("Password: ")
    from . import firebase_auth as fb

    if not fb.on():
        create(name, password, email=email)
        out.print("Account created. You can log in now.", style="green")
        return
    try:
        got = fb.sign_up(email, password)
    except fb.FirebaseError as e:
        raise Stop(str(e)) from None
    create(name, password, email=email)
    with table() as con:
        con.execute("UPDATE users SET firebase_uid = ? WHERE user_id = ?", [got["localId"], name])
    out.print(f"Account created. Firebase sent a link to {email}: open it to verify the email, then log in. Look in spam too.", style="green")


def reset() -> bool:
    """A new password at the first screen: with the current one, or approved by root. False after three wrong tries."""
    from .app import Stop, err, out

    name = question("ID: ")
    with table() as con:
        name, its_role = need(con, name)
        uid, mail = con.execute("SELECT firebase_uid, email FROM users WHERE user_id = ?", [name]).fetchone()
    if uid:
        from . import firebase_auth as fb

        try:
            fb.reset(mail)
        except fb.FirebaseError as e:
            raise Stop(str(e)) from None
        out.print(f"Firebase sent a link to reset the password to {starred_mail(mail)}. Choose the new one there, then log in with it.", style="green")
        return True
    left, by, current = TRIES, None, None
    while True:
        if by is None:
            current = secret("Current password (press Enter if you forgot it): ")
            if current and check(name, current):
                break
            if not current:
                if its_role == "root":
                    raise Stop(f"{name} is a root account. To reset it, run this in the Terminal or Command Prompt, not here: delta-admin reset-password {name}")
                out.print("Root must approve this.")
                by = ""
                continue
        else:
            by = question("Root ID: ")
            if check(by, secret("Root password: ")) == "root":
                break
        left -= 1
        err.print(("Wrong password." if by is None else "Wrong root ID or password.") + (f" {left} {'try' if left == 1 else 'tries'} left." if left else ""), style="red")
        if not left:
            return False
    stored = hashed(new_password(f"New password for {name}: ", current or None))
    store(name, stored, "approved by root" if by else "current password", by)
    out.print("Password changed. You can log in now.", style="green")
    return True


def start() -> bool:
    """The first screen: log in, register or reset a password. False to quit."""
    from . import app, columns
    from .app import Stop, err, out

    out.print(f"\ndelta {__version__}: Indian market data, NSE and BSE", style=f"bold {app.LIME}", highlight=False)
    with table():
        pass  # say so now if the accounts cannot be read
    while True:
        out.print()
        for x in columns.menu([("", [("1", "Login"), ("2", "Register"), ("3", "Reset password"), ("q", "Quit")])], 1 if out.width < 60 else 4):
            out.print(x)
        out.print()
        try:
            s = ask_line("delta>> ").strip().lower()
            if s in ("q", "quit", "exit"):
                return False
            if s in ("1", "login"):
                return login()
            if s in ("2", "register"):
                try:
                    register()
                except (EOFError, KeyboardInterrupt):
                    print()
                    raise Cancelled from None
            elif s in ("3", "reset", "reset password"):
                try:
                    if not reset():
                        return False
                except (EOFError, KeyboardInterrupt):
                    print()
                    raise Cancelled from None
            elif s in ("b", "back", ".."):
                out.print("This is the first screen. Type q to quit.", style="#d8c39a")
            elif s:
                err.print("Type 1 to log in, 2 to register, 3 to reset a password, or q to quit.", style="red")
        except Stop as e:
            err.print(str(e), style="red", markup=False, highlight=False)
        except Cancelled:
            out.print("Cancelled.", style="dim")
        except EOFError:
            print()
            return False
        except KeyboardInterrupt:
            print("\n(q to quit)")


def login() -> bool:
    """Ask for ID and password. False after three wrong tries."""
    global user, role
    from .app import err

    logout()
    with table():
        pass  # say so now if the accounts cannot be read
    for left in range(TRIES - 1, -1, -1):
        try:
            from . import firebase_auth

            name = question("ID or email: " if firebase_auth.on() else "ID: ")
            password = secret("Password: ")
        except (EOFError, KeyboardInterrupt):
            print(file=sys.stderr)
            raise Cancelled from None
        # The password is checked here, on this computer (Nik, 31 Dec 2026). Firebase is asked only after the third wrong one:
        # it may know a password changed through its reset link, and it can send that link.
        got = check(user_of(name), password)
        if not got and not left:
            got = firebase_check(name, password) or None
            if not got and firebase_account(name):
                offer_reset(name)
                return False
        if got:
            name = user_of(name)
            user, role = name, got
            from .app import out

            if out.is_terminal:  # the login leaves nothing on the screen
                out.clear()
            with table() as con:
                con.execute("UPDATE users SET last_login = current_localtimestamp() WHERE user_id = ?", [name])
            look_up_tier()
            if not email_of(name):
                out.print("Your account has no email yet. delta needs a real one, and Transport uses it.")
                try:
                    set_email(name, ask_email("Email (q to skip for now): ", name))
                except (EOFError, KeyboardInterrupt, Cancelled):
                    out.print("Skipped. You will be asked again at the next login, or type email.", style="dim")
            return True
        err.print("Wrong ID or password." + (f" {left} {'try' if left == 1 else 'tries'} left." if left else ""), style="red")
    return False


def user_of(name: str) -> str:
    """The ID of an ID or an email."""
    if "@" not in name:
        return name
    with table() as con:
        row = con.execute("SELECT user_id FROM users WHERE lower(email) = lower(?)", [name]).fetchone()
    return row[0] if row else name


def firebase_account(name: str) -> tuple | None:
    """(firebase uid, email) of an account Firebase checks; None for the others, and when Firebase is off."""
    from . import firebase_auth as fb

    if not fb.on():
        return None
    with table() as con:
        extra(con)
        row = con.execute("SELECT firebase_uid, email FROM users WHERE user_id = ? AND firebase_uid IS NOT NULL", [user_of(name)]).fetchone()
    return row


def firebase_check(name: str, password: str) -> str | None:
    """Asked only after three wrong passwords here: the role if Firebase takes the password (one changed through its reset link)
    and the email is verified; "" when it is not verified yet; None otherwise. Local accounts (root, those from before) are not asked."""
    from . import firebase_auth as fb
    from .app import Stop, err, out

    acc = firebase_account(name)
    if not acc:
        return None
    uid, mail = acc
    try:
        got = fb.sign_in(mail, password)
    except fb.FirebaseError as e:
        if "Wrong email or password" in str(e):
            return None
        raise Stop(str(e)) from None
    if got.get("localId") != uid:
        return None
    if not got["emailVerified"]:
        err.print(f"The email {starred_mail(mail)} is not verified yet. Open the link Firebase sent, then log in again.", style="red")
        try:
            if question("Send the link again? (y/n): ").lower().startswith("y"):
                fb.resend(got["idToken"])
                out.print("Sent. Look in spam too.", style="green")
        except fb.FirebaseError as e:
            err.print(str(e), style="red")
        return ""
    name = user_of(name)
    with table() as con:
        row = con.execute("SELECT user_pass, role FROM users WHERE user_id = ?", [name]).fetchone()
    if not same(password, row[0]):  # changed through Firebase's reset link: the local hash follows
        store(name, hashed(password), "firebase reset link")
    try:
        fb.save_me(name, mail, got["idToken"])
    except fb.FirebaseError as e:
        err.print(f"Logged in, but the account's row in SQL Connect was not written: {e}", style="#d8c39a")
    return row[1]


def offer_reset(name: str) -> None:
    """After three wrong passwords: the reset link of Firebase, to the account's email, if wanted."""
    from . import firebase_auth as fb
    from .app import err, out

    uid, mail = firebase_account(name)
    err.print("Three wrong passwords.", style="red")
    try:
        if question(f"Send a link to reset the password to {starred_mail(mail)}? (y/n): ").lower().startswith("y"):
            fb.reset(mail)
            out.print("Sent. Choose the new password there, then log in with it. Look in spam too.", style="green")
    except fb.FirebaseError as e:
        err.print(str(e), style="red")
    except Cancelled:
        pass


def starred_mail(mail: str) -> str:
    """ra***@gmail.com: enough to know which address, not enough to read it off a screen."""
    local, _, domain = (mail or "").partition("@")
    return (local[:2] + "***@" + domain) if domain else "your email"


def logout() -> None:
    global user, role, tier
    user = role = tier = None


# --------------------------------------------------------------------------- managing accounts
def change_password(name: str) -> None:
    """Your own password (asks for the current one), or anyone's as root."""
    from .app import Stop, err, out

    name = name or user
    if name != user and role != "root":
        raise Stop(DENIED)
    with table() as con:
        _, its_role = need(con, name)
    if name != user and its_role == "root":
        raise Stop(f"{name} is a root account, so only {name} can change this password.")
    try:
        current = secret("Current password: ") if name == user else None
        if name == user and not check(user, current):
            raise Stop("Wrong password. Nothing changed.")
        stored = hashed(new_password(f"New password for {name}: ", current))
    except (EOFError, KeyboardInterrupt, Cancelled):
        err.print("\nNothing changed.")
        return
    store(name, stored, "passwd" if name == user else "passwd by root", None if name == user else user)
    if name == user:
        from . import tabs

        tabs.keep()  # the other windows stay logged in
    out.print(f"Password of {name} changed.", highlight=False)


def show_users() -> None:
    from . import app, tiers

    with table() as con:
        extra(con)
        tiers.tables(con)
        rows = con.execute("""SELECT user_id, role, created_at, last_login, (SELECT count(*) FROM user_companies c WHERE c.user_id = u.user_id), list_locked, tier_id, valid_until, email
            FROM users u LEFT JOIN user_tiers USING (user_id) ORDER BY role, user_id""").fetchall()
    app.show(["user_id", "email", "role", "tier", "until", "companies", "created", "last login"],
             [(u, m or "none", r, "all" if r == "root" else str(t or "none"), (f"{until}" + ("" if tiers.valid((t, until)) else " ended")) if until and r != "root" else "",
               "all" if r == "root" or tiers.valid((t, until)) == tiers.FULL else f"{n}{', locked' if shut else ''}", f"{c:%Y-%m-%d}", f"{x:%Y-%m-%d %H:%M}" if x else "never")
              for u, r, c, x, n, shut, t, until, m in rows])


def set_role(name: str, new: str) -> None:
    from .app import Stop, out

    with table() as con:
        name, _ = need(con, name)
        if name in ("root", user):
            raise Stop("The role of root cannot change." if name == "root" else "You cannot change your own role.")
        con.execute("UPDATE users SET role = ? WHERE user_id = ?", [new, name])
    out.print(f"{name} now has the role {new}. It counts from their next login.", highlight=False)


def delete_user(name: str) -> None:
    from . import app, tiers

    with table() as con:
        name, _ = need(con, name)
    if name in ("root", user):
        raise app.Stop("The user root cannot be deleted." if name == "root" else "You cannot delete yourself.")
    try:
        sure = question(f"Delete the account {name}? This cannot be undone. y/n: ").lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt, Cancelled):
        sure = False
    if not sure:
        app.out.print("Nothing deleted.")
        return
    with table() as con:
        extra(con)
        con.execute("DELETE FROM user_companies WHERE user_id = ?", [name])  # or the next person with this ID would get the list
        tiers.forget(con, name)
        con.execute("DELETE FROM users WHERE user_id = ?", [name])
    history(name).unlink(missing_ok=True)  # or the next person with this ID would see it
    app.out.print(f"Account {name} deleted.", highlight=False)


def history(name: str) -> Path:
    """Where the prompt keeps this user's earlier commands."""
    from . import app

    return app.data() / "_cache" / ("shell_history" + ("" if name == "root" else f"_{name}"))
