"""Paper trading: an options account with dummy money, to practise on live NSE prices. No order ever leaves delta.

Each user has one account, kept in the accounts database: it starts with ₹10,00,000 of dummy money (or what reset gives).
A trade opens at the price a market order would get now (buy at the ask, sell at the bid), with every charge a real trade pays,
and with margin set aside: the most it can lose, or for a trade whose loss has no limit, about what a broker would block.
It closes the same way, at live prices; one held to expiry settles at the price NSE settled the contracts at.

  optdesk paper                         the account: cash, margin in use, every open trade at today's prices, and the result so far
  optdesk paper open NIFTY --strategy iron-condor --lots 2      or --legs +1 CE 25300 -1 CE 25500
  optdesk paper close 3                 close trade 3 now
  optdesk paper history                 every closed trade
  optdesk paper reset --capital 500000  start again, after asking"""
from __future__ import annotations

import math
from datetime import date, datetime

from rich.text import Text

from . import app, auth
from . import optdesk as od

START = 10_00_000.0
MARGIN = 0.12  # of the underlying's value, for each lot sold that nothing bought covers: about NSE's SPAN and exposure margin on an index


def _tables(con) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS paper_accounts (user_id VARCHAR PRIMARY KEY, cash DOUBLE NOT NULL, start DOUBLE NOT NULL,
        created_at TIMESTAMP NOT NULL DEFAULT current_localtimestamp())""")
    con.execute("""CREATE TABLE IF NOT EXISTS paper_trades (user_id VARCHAR NOT NULL, id INTEGER NOT NULL, symbol VARCHAR NOT NULL, expiry DATE NOT NULL,
        name VARCHAR NOT NULL, lots INTEGER NOT NULL, lot INTEGER NOT NULL, opened_at TIMESTAMP NOT NULL, premium DOUBLE NOT NULL, charges DOUBLE NOT NULL,
        margin DOUBLE NOT NULL, closed_at TIMESTAMP, exit_value DOUBLE, how VARCHAR, PRIMARY KEY (user_id, id))""")
    con.execute("""CREATE TABLE IF NOT EXISTS paper_legs (user_id VARCHAR NOT NULL, trade_id INTEGER NOT NULL, leg INTEGER NOT NULL, qty INTEGER NOT NULL,
        kind VARCHAR NOT NULL, strike DOUBLE NOT NULL, fill DOUBLE NOT NULL, exit_fill DOUBLE, PRIMARY KEY (user_id, trade_id, leg))""")


def account() -> dict:
    with auth.table() as con:
        _tables(con)
        r = con.execute("SELECT cash, start, created_at FROM paper_accounts WHERE user_id = ?", [auth.user]).fetchall()
        if not r:
            con.execute("INSERT INTO paper_accounts (user_id, cash, start) VALUES (?, ?, ?)", [auth.user, START, START])
            r = [(START, START, datetime.now())]
    return {"cash": r[0][0], "start": r[0][1], "since": r[0][2]}


def trades(open_only: bool | None = None) -> list[dict]:
    with auth.table() as con:
        _tables(con)
        where = "" if open_only is None else (" AND closed_at IS NULL" if open_only else " AND closed_at IS NOT NULL")
        ts = con.execute(f"""SELECT id, symbol, expiry, name, lots, lot, opened_at, premium, charges, margin, closed_at, exit_value, how FROM paper_trades
            WHERE user_id = ?{where} ORDER BY id""", [auth.user]).fetchall()
        legs = con.execute("SELECT trade_id, qty, kind, strike, fill, exit_fill FROM paper_legs WHERE user_id = ? ORDER BY trade_id, leg", [auth.user]).fetchall()
    out = []
    for i, s, e, n, lots, lot, at, prem, ch, m, closed, exit_v, how in ts:
        out.append({"id": i, "symbol": s, "expiry": e if isinstance(e, date) else date.fromisoformat(str(e)[:10]), "name": n, "lots": lots, "lot": lot, "opened_at": at,
                    "premium": prem, "charges": ch, "margin": m, "closed_at": closed, "exit_value": exit_v, "how": how,
                    "legs": [{"qty": q, "kind": k, "strike": st, "fill": f, "exit_fill": x} for t, q, k, st, f, x in legs if t == i]})
    return out


def margin_for(c: od.Chain, e: dict) -> float:
    """What to set aside: the most it can lose; with no limit, about what a broker blocks for the lots sold uncovered."""
    if e["max_loss"] > -math.inf:
        return max(0.0, -e["max_loss"])
    naked = max(-sum(l["qty"] for l in e["legs"] if l["kind"] == k) for k in ("CE", "PE"))
    return max(naked, 1) * MARGIN * c.forward * c.lot * e["lots"]


def open_trade(c: od.Chain, name: str, legs: list[dict], lots: int, ask: bool = True) -> int | None:
    """Show the trade, then place it on paper if the account can carry it. Returns its number."""
    from . import shell

    e = od.evaluate(c, legs, lots)
    od.show_trade(c, name, e)
    acct = account()
    held = sum(t["margin"] for t in trades(True))
    need = margin_for(c, e)
    half = e["charges"] / 2
    free = acct["cash"] - held
    app.out.print(Text.assemble(("  Paper account: ", "bold"), (f"₹{app.num(round(free))} free", app.LIME),
                                (f" of ₹{app.num(round(acct['cash']))}; this trade sets aside ₹{app.num(round(need))} as margin", "dim")))
    if need > free + max(0, e["premium"]):
        raise app.Stop(f"Not enough dummy money: it needs ₹{app.num(round(need))} of margin, ₹{app.num(round(free))} is free. Close a trade, use fewer lots, or reset.")
    if ask and shell.ask("Place it on paper with dummy money? (y/N)", "", shell.yes_no, enter="Enter for no").lower() not in ("y", "yes"):
        app.out.print(Text("Not placed.", "dim"))
        return None
    with auth.table() as con:
        _tables(con)
        con.execute("BEGIN")
        n = con.execute("SELECT coalesce(max(id), 0) + 1 FROM paper_trades WHERE user_id = ?", [auth.user]).fetchall()[0][0]
        con.execute("""INSERT INTO paper_trades (user_id, id, symbol, expiry, name, lots, lot, opened_at, premium, charges, margin) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    [auth.user, n, c.symbol, c.expiry, name, lots, c.lot, datetime.now().replace(microsecond=0), e["premium"], half, need])
        for j, l in enumerate(e["legs"]):
            con.execute("INSERT INTO paper_legs (user_id, trade_id, leg, qty, kind, strike, fill) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        [auth.user, n, j, l["qty"], l["kind"], l["strike"], l["fill"]])
        con.execute("UPDATE paper_accounts SET cash = cash + ? WHERE user_id = ?", [e["premium"] - half, auth.user])
        con.execute("COMMIT")
    app.out.print(Text(f"Paper trade {n} placed: {name}, {lots} lot{'s' if lots > 1 else ''} of {c.symbol} {c.expiry:%d %b}. Dummy money only: no order left delta.", "green"))
    return n


def _expired(t: dict) -> bool:
    now = datetime.now()
    return t["expiry"] < now.date() or (t["expiry"] == now.date() and now.time() >= datetime.min.time().replace(hour=15, minute=30))


def settlement(symbol: str, expiry: date) -> float | None:
    """The price NSE settled the contracts at: from the database's daily files, else the underlying now if it is the expiry day."""
    try:
        with app.connect() as con:
            r = con.execute("SELECT median(settle) FROM options WHERE symbol = ? AND expiry = ? AND date = ?", [symbol, expiry, expiry]).fetchall()
        if r and r[0][0]:
            return float(r[0][0])
    except Exception:  # noqa: BLE001
        pass
    if expiry == date.today():
        try:
            return float(od.raw_chain(symbol).get("records", {}).get("underlyingValue") or 0) or None
        except Exception:  # noqa: BLE001
            return None
    return None


def value_now(t: dict, chains: dict) -> tuple[float | None, list[float | None], str]:
    """What closing it now would bring in (+) or cost (-), at the bid for what is held and the ask for what is owed; or at settlement."""
    units = t["lots"] * t["lot"]
    if _expired(t):
        s = settlement(t["symbol"], t["expiry"])
        if s is None:
            return None, [None] * len(t["legs"]), "expired; settlement not known yet"
        px = [max(s - l["strike"], 0) if l["kind"] == "CE" else max(l["strike"] - s, 0) for l in t["legs"]]
        return sum(l["qty"] * p for l, p in zip(t["legs"], px)) * units, px, f"settled at {s:,.2f}"
    key = (t["symbol"], t["expiry"])
    if key not in chains:
        chains[key] = od.Chain(t["symbol"], t["expiry"])
    c = chains[key]
    px = []
    for l in t["legs"]:
        r = c.row(l["strike"], l["kind"]) or {}
        px.append((r.get("bid") or r.get("ltp") or 0) if l["qty"] > 0 else (r.get("ask") or r.get("ltp") or 0))
    return sum(l["qty"] * p for l, p in zip(t["legs"], px)) * units, px, f"live, NSE {c.stamp}"


def close_trade(n: int, how: str = "closed") -> None:
    ts = [t for t in trades(True) if t["id"] == n]
    if not ts:
        raise app.Stop(f"No open paper trade {n}. optdesk paper lists them.")
    t = ts[0]
    with app.out.status("Reading live prices from NSE ..."):
        v, px, said = value_now(t, {})
    if v is None:
        raise app.Stop(f"Trade {n} has {said}. Try again after the day's files are in (refresh).")
    legs = [dict(l, fill=p) for l, p in zip(t["legs"], px)]
    ch = 0.0 if _expired(t) else od.charges(legs, t["lot"], t["lots"]) / 2
    with auth.table() as con:
        _tables(con)
        con.execute("BEGIN")
        con.execute("UPDATE paper_trades SET closed_at = ?, exit_value = ?, charges = charges + ?, how = ? WHERE user_id = ? AND id = ?",
                    [datetime.now().replace(microsecond=0), v, ch, "settled at expiry" if _expired(t) else how, auth.user, n])
        for j, p in enumerate(px):
            con.execute("UPDATE paper_legs SET exit_fill = ? WHERE user_id = ? AND trade_id = ? AND leg = ?", [p, auth.user, n, j])
        con.execute("UPDATE paper_accounts SET cash = cash + ? WHERE user_id = ?", [v - ch, auth.user])
        con.execute("COMMIT")
    pl = t["premium"] + v - t["charges"] - ch
    app.out.print(Text.assemble((f"Paper trade {n} closed ({said}): ", "bold"), (f"₹{app.num(round(pl))}", app.GAIN if pl >= 0 else app.LOSS), (" after charges.", "")))


def show() -> None:
    out = app.out
    # trades past expiry settle by themselves
    for t in trades(True):
        if _expired(t) and settlement(t["symbol"], t["expiry"]) is not None:
            close_trade(t["id"], "settled at expiry")
    acct = account()
    live = trades(True)
    chains: dict = {}
    rows, unreal = [], 0.0
    with out.status("Pricing the open trades at live NSE prices ..."):
        for t in live:
            try:
                v, px, said = value_now(t, chains)
            except Exception as e:  # noqa: BLE001
                v, said = None, f"no price now ({type(e).__name__})"
            pl = None if v is None else t["premium"] + v - t["charges"] - od.charges([dict(l, fill=p) for l, p in zip(t["legs"], px)], t["lot"], t["lots"]) / 2
            unreal += pl or 0
            rows.append((t["id"], t["symbol"], f"{t['expiry']:%d %b}", t["name"], t["lots"],
                         " ".join(f"{'+' if l['qty'] > 0 else ''}{l['qty']}{l['kind'][0]}{l['strike']:g}" for l in t["legs"]),
                         round(t["premium"]), round(t["margin"]), None if pl is None else round(pl), said))
    done = trades(False)
    realised = sum(t["premium"] + t["exit_value"] - t["charges"] for t in done)
    held = sum(t["margin"] for t in live)
    worth = acct["cash"] + sum(r[8] or 0 for r in rows) - sum(t["premium"] - t["charges"] for t in live)
    out.print(Text.assemble(("Paper trading", f"bold {app.LIME}"), ("   dummy money on live NSE prices; nothing here is a real order", "dim")))
    t = Text()
    for k, v, note in (("Started with", f"₹{app.num(round(acct['start']))}", f"on {acct['since']:%d %b %Y}" if hasattr(acct["since"], "strftime") else ""),
                       ("Worth now", f"₹{app.num(round(worth))}", f"{(worth / acct['start'] - 1):+.2%}"),
                       ("Cash", f"₹{app.num(round(acct['cash']))}", "premiums received are in it, premiums paid are out of it"),
                       ("Margin in use", f"₹{app.num(round(held))}", f"free to trade: ₹{app.num(round(acct['cash'] - held))}"),
                       ("Open trades, if closed now", f"₹{app.num(round(unreal))}", f"{len(live)} trade{'s' if len(live) != 1 else ''}, after charges"),
                       ("Closed trades", f"₹{app.num(round(realised))}", f"{len(done)} trade{'s' if len(done) != 1 else ''}, won {sum(1 for x in done if x['premium'] + x['exit_value'] - x['charges'] > 0)}")):
        t.append(f"  {k:<28}", "bold")
        t.append(f"{v:<18}", app.LIME)
        t.append(f"{note}\n", "dim")
    out.print(t, end="")
    if rows:
        out.print()
        app.emit(app.grid(["#", "Symbol", "Expiry", "Strategy", "Lots", "Legs", "Premium ₹", "Margin ₹", "P/L now ₹", "Priced"], rows,
                          paint={"P/L now ₹": lambda v: app.LOSS if str(v).startswith("-") else app.GAIN})[1])
    out.print(Text("optdesk paper open NIFTY --strategy iron-condor · optdesk paper close N · optdesk paper history · optdesk paper reset", "dim"))


def history() -> None:
    done = trades(False)
    if not done:
        raise app.Stop("No closed paper trades yet.")
    rows = [(t["id"], t["symbol"], f"{t['expiry']:%d %b %Y}", t["name"], t["lots"], f"{t['opened_at']:%d %b %H:%M}", f"{t['closed_at']:%d %b %H:%M}", t["how"],
             round(t["premium"]), round(t["exit_value"]), round(t["charges"]), round(t["premium"] + t["exit_value"] - t["charges"])) for t in done]
    app.emit(app.grid(["#", "Symbol", "Expiry", "Strategy", "Lots", "Opened", "Closed", "How", "Premium ₹", "Exit ₹", "Charges ₹", "Profit ₹"], rows,
                      paint={"Profit ₹": lambda v: app.LOSS if str(v).startswith("-") else app.GAIN})[1])
    pls = [r[-1] for r in rows]
    app.out.print(Text(f"{len(pls)} trades, {sum(p > 0 for p in pls)} won, total ₹{app.num(sum(pls))}, charges ₹{app.num(sum(r[10] for r in rows))}.", "dim"))


def reset(cash: float | None) -> None:
    from . import shell

    cash = cash or START
    if shell.ask(f"Wipe every paper trade and start again with ₹{app.num(round(cash))} of dummy money? (y/N)", "", shell.yes_no, enter="Enter for no").lower() not in ("y", "yes"):
        app.out.print(Text("Nothing changed.", "dim"))
        return
    with auth.table() as con:
        _tables(con)
        con.execute("BEGIN")
        for tb in ("paper_legs", "paper_trades", "paper_accounts"):
            con.execute(f"DELETE FROM {tb} WHERE user_id = ?", [auth.user])
        con.execute("INSERT INTO paper_accounts (user_id, cash, start) VALUES (?, ?, ?)", [auth.user, cash, cash])
        con.execute("COMMIT")
    app.out.print(Text(f"Paper account started again with ₹{app.num(round(cash))}.", "green"))


def run(words: list[str], a) -> None:
    sub = words[0].lower() if words else ""
    if sub == "open":
        symbol = (words[1] if len(words) > 1 else "NIFTY").upper()
        with app.out.status(f"Reading {symbol}'s option chain from NSE ..."):
            c = od.Chain(symbol, od._expiry(symbol, a.expiry))
        od._hdr(c)
        if a.legs:
            legs, name = od.parse_legs(" ".join(a.legs)), "Own legs"
        else:
            s = a.strategy or pick_strategy()
            legs, name = od.preset(c, s), s
        open_trade(c, name, legs, a.lots or 1)
    elif sub == "close":
        if len(words) < 2 or not words[1].isdigit():
            raise app.Stop("Which trade? optdesk paper close 3 (the numbers are in optdesk paper).")
        close_trade(int(words[1]))
    elif sub == "history":
        history()
    elif sub == "reset":
        reset(a.capital)
    else:
        show()


def pick_strategy() -> str:
    from . import shell

    names = list(od.PRESETS)
    return names[shell.choose(*(f"{k:<18} {v[0]:<9} {v[1][:95]}" for k, v in od.PRESETS.items())) - 1]
