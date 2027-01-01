"""`delta-admin reset-password root`: a new password for someone who forgot it, also for root.

`delta-admin setup`: on a new computer, creates the database of the users with the first account, root.

Resetting asks for no old password. Whoever can run it already has this Mac account, and with it all of the data."""
from __future__ import annotations

import sys

from . import auth
from .app import Stop, err, out


def setup() -> None:
    if auth.path().exists():
        raise Stop("There are accounts already. For a forgotten password: delta-admin reset-password root")
    out.print("The first account has the ID root and may do everything.")
    stored = auth.hashed(auth.new_password("Choose a password for root: "))
    auth.path().parent.mkdir(parents=True, exist_ok=True)
    with auth.table(create=True) as con:
        con.execute("INSERT INTO users (user_id, user_pass, role) VALUES ('root', ?, 'root')", [stored])
    out.print("Account root created.")


def to_postgres() -> int:
    """Move the accounts from data/users.duckdb into delta's own PostgreSQL. The DuckDB file stays, renamed, as the copy from before."""
    import json

    from . import accounts_pg

    if accounts_pg.on():
        out.print("The accounts are in PostgreSQL already.")
        return 0
    if not auth.path().exists():
        err.print("There is no users.duckdb to move.", style="red")
        return 1
    counts = accounts_pg.copy_from(auth.path())
    con = accounts_pg.connect()
    try:
        moved = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in counts}
    finally:
        con.close()
    if moved != counts:
        err.print(f"The copy differs, so nothing was switched: {counts} against {moved}", style="red")
        return 1
    accounts_pg.setting().write_text(json.dumps({"backend": "postgres", "db": accounts_pg.DB}), encoding="utf-8")
    old = auth.path().with_name("users.duckdb.before-postgres")
    auth.path().replace(old)
    out.print(f"The accounts are now in PostgreSQL, database {accounts_pg.DB}: " + ", ".join(f"{t} {n}" for t, n in counts.items()) + f".\nThe old file stays as {old}.")
    return 0


def firebase(argv: list[str]) -> int:
    """delta-admin firebase API_KEY PROJECT_ID [LOCATION SERVICE CONNECTOR]: logins through Firebase; firebase off: back to delta's own."""
    import json

    from . import firebase_auth as fb

    if argv == ["off"]:
        if fb.path().exists():
            fb.path().replace(fb.path().with_name("firebase.json.off"))
        out.print("Firebase is off: delta checks every password itself again. Accounts made through Firebase keep their password.")
        return 0
    if len(argv) not in (2, 5):
        print("usage: delta-admin firebase API_KEY PROJECT_ID [LOCATION SERVICE CONNECTOR]\n       delta-admin firebase off\n\n"
              "API_KEY and PROJECT_ID: Firebase console, Project settings, General. For SQL Connect, for example: us-central1 delta accounts")
        return 2
    conf = {"api_key": argv[0], "project_id": argv[1]}
    if len(argv) == 5:
        conf["sql_connect"] = {"location": argv[2], "service": argv[3], "connector": argv[4]}
    fb.path().parent.mkdir(parents=True, exist_ok=True)
    fb.path().write_text(json.dumps(conf, indent=2), encoding="utf-8")
    out.print(f"Firebase is on for project {argv[1]}" + (f", SQL Connect {argv[3]}/{argv[4]} in {argv[2]}" if len(argv) == 5 else "") +
              ". New accounts register through it and must verify their email. root and the accounts from before still log in as they did.")
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["firebase"]:
        return firebase(argv[1:])
    if argv == ["native"]:  # builds delta's Rust core: the Kalman trend and the Lab's trading engine, many times faster
        from . import native
        return 0 if native.build(print) else 1
    if argv == ["setup"]:
        try:
            setup()
        except Stop as e:
            err.print(str(e), style="red", markup=False, highlight=False)
            return 1
        except (EOFError, KeyboardInterrupt, auth.Cancelled):
            err.print("\nNothing created.")
            return 130
        return 0
    if argv == ["accounts-to-postgres"]:
        return to_postgres()
    if len(argv) != 2 or argv[0] != "reset-password":
        print("usage: delta-admin reset-password ID\n       delta-admin setup\n       delta-admin accounts-to-postgres\n       delta-admin firebase API_KEY PROJECT_ID [LOCATION SERVICE CONNECTOR]\n\nSets a new password for a delta account, for example: delta-admin reset-password root")
        return 0 if argv in (["-h"], ["--help"]) else 2
    try:
        with auth.table() as con:
            name, _ = auth.need(con, argv[1])
        auth.store(name, auth.hashed(auth.new_password(f"New password for {name}: ")), "delta-admin")
    except Stop as e:
        err.print(str(e), style="red", markup=False, highlight=False)
        return 1
    except (EOFError, KeyboardInterrupt, auth.Cancelled):
        err.print("\nNothing changed.")
        return 130
    out.print(f"Password of {name} changed.", highlight=False)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
