"""Execution (OMS / EMS), numbers 39 to 42, and the reference data the desk reads, 43 and 44.

39 to 41 enter orders: they are refused unless the mode is PAPER or LIVE, the limits of 50 are set, the Algo-ID, static IP
and auth of 54 are set, and an OMS session is connected. delta itself holds no session, so nothing is ever sent from here.
43 and 44 read delta's own database: they show what is really there.
"""
from __future__ import annotations

from datetime import date

from rich.text import Text

from . import config, get, may_send, mode, oms_state, screen, table, back, _out

NEEDS_OMS = [("Service", "an OMS/EMS service, outside delta"), ("Config key", "oms.url"), ("Config key", "mode")]


def order_ticket(wait: bool = True) -> str:
    """39. The ticket refuses every order it cannot send; it says why."""
    ok, why = may_send()
    screen(39, "Order ticket / Blotter", [*NEEDS_OMS, ("Config key", "limits.max_order_value"), ("Config key", "algo.id"), ("Config key", "auth.token_env"),
                                          ("Table", "orders and fills of the OMS (none in delta)")],
           f"{oms_state()}; mode {mode()}", ["Order entry: " + (why or "possible"), "The blotter lists the OMS's orders of today; there is none to show."], wait=wait)
    return why


def active_orders(wait: bool = True) -> str:
    """40. Open orders and fills come from the OMS; none are made up here."""
    ok, why = may_send()
    screen(40, "Active orders / Fills", [*NEEDS_OMS, ("Table", "open orders and fills, from the OMS")], f"{oms_state()}; no orders or fills to show",
           ["Modify or cancel: " + (why or "possible")], wait=wait)
    return why


def exec_algos(wait: bool = True) -> str:
    """41. TWAP and VWAP run in the execution engine, not in this window."""
    ok, why = may_send()
    screen(41, "Exec algos (TWAP/VWAP)", [*NEEDS_OMS, ("Service", "the execution engine that slices the orders"), ("Config key", "limits.max_orders_per_second")],
           f"{oms_state()}", ["Starting an algo: " + (why or "possible"),
                              "To study the slicing on dummy money: 38 replays the order book with a VWAP rule among its strategies."], wait=wait)
    return why


def broker(wait: bool = True) -> None:
    """42. Broker and FIX sessions: what is configured, never a session of its own."""
    screen(42, "Broker / FIX connections", [("Service", "the broker's FIX gateway or API, reached by the OMS"), ("Config key", "broker.fix_config"),
                                            ("Config key", "oms.url"), ("Config key", "auth.token_env")],
           "not connected" if get("broker.fix_config") else "not configured", ["delta opens no FIX session itself; the OMS holds it."], wait=wait)


def security_master(text: str = "", wait: bool = True) -> None:
    """43. The security master from delta's own tables: every instrument by type, and point in time: what was known on a day."""
    app = _out()
    app.need_db()
    words = text.split()
    with app.connect() as con:
        rows = con.execute("""SELECT coalesce(security_type, '–'), coalesce(instrument_type, '–'), count(*), count(isin), count(*) FILTER (coalesce(currently_listed, true))
                              FROM companies GROUP BY 1, 2 ORDER BY 3 DESC""").fetchall()
        app.out.print()
        app.out.print(Text.assemble(("43  Security master & PIT", f"bold {app.LIME}"), ("   every instrument delta knows, from NSE and BSE", "dim")))
        table(["Kind", "Instrument", "Instruments", "With ISIN", "Listed now"], rows)
        if words:
            t, name = app.resolve(con, words[0])
            day = words[1] if len(words) > 1 else str(date.today())
            r = con.execute("SELECT ticker, company_name, isin, nse_symbol, bse_code, face_value, listing_date, instrument_type, series FROM companies WHERE ticker = ?", [t]).fetchone()
            app.out.print()
            app.out.print(Text.assemble((f"{name} ({t})", "bold"), (f"   as it was known on {day}", "dim")))
            table(["Ticker", "Name", "ISIN", "NSE", "BSE", "Face ₹", "Listed", "Instrument", "Series"], [r])
            known = con.execute("""SELECT period_end, months, nature, CAST(filed_at AS DATE), round(revenue / 1e7, 2), round(net_profit / 1e7, 2) FROM financial_statements
                                   WHERE ticker = ? AND coalesce(CAST(filed_at AS DATE), period_end + 45) <= CAST(? AS DATE) ORDER BY period_end DESC, months LIMIT 8""", [t, day]).fetchall()
            table(["Period to", "Months", "Basis", "Filed", "Revenue ₹ cr", "Profit ₹ cr"], known)
            app.out.print(Text("Only results filed by that day: what a backtest on that day could have known.", "dim"))
        else:
            app.out.print(Text("43 TCS 2024-06-30: one instrument, and the results that were public on that day (point in time).", "dim"))
    if wait:
        back()


def curves(text: str = "", wait: bool = True) -> None:
    """44. Government bond yields by maturity, India VIX and securities lending, from delta's tables; then a country's
    yearly figures from the World Bank connector (India unless a country is typed: 44 us)."""
    from .. import market_sectors as ms

    app = _out()
    app.need_db()
    today = date.today()
    with app.connect() as con:
        app.out.print()
        app.out.print(Text("44  Yield curve / VIX / SLBM", f"bold {app.LIME}"))
        gs = con.execute("""SELECT c.ticker, c.company_name, c.coupon_pct, c.maturity, arg_max(p.close, p.date), max(p.date) FROM companies c JOIN daily_prices p USING (ticker)
                            WHERE c.instrument_type = 'G-Sec' AND p.date >= current_date - 7 AND p.close > 0 GROUP BY ALL""").fetchall()
        curve = []
        for t, n, cp, m, close, d in gs:
            when = ms.matures(m)
            y = ms.ytm(close, cp, when, today)
            if when and y is not None and when > today:
                curve.append(((when - today).days / 365.25, t, n, cp, when, close, y))
        buckets = {}
        for yrs, *rest in sorted(curve):
            b = next(x for x in (1, 2, 3, 5, 7, 10, 15, 20, 30, 50) if yrs <= x)
            buckets.setdefault(b, []).append(rest[-1])
        app.out.print(Text.assemble(("Government securities", "bold"), (f"   yield to maturity from closes of the last week; {len(curve)} bonds", "dim")))
        table(["Up to years", "Bonds", "Median yield %"], [(b, len(v), round(sorted(v)[len(v) // 2], 2)) for b, v in sorted(buckets.items())])
        vix = con.execute("SELECT date, close FROM index_prices WHERE index_name ILIKE '%VIX%' ORDER BY date DESC LIMIT 5").fetchall()
        app.out.print(Text("India VIX", "bold"))
        table(["Date", "Close"], vix) if vix else app.out.print(Text("  no India VIX in the database yet", "dim"))
        sl = con.execute("SELECT max(date) FROM securities_lending").fetchone()[0]
        app.out.print(Text.assemble(("Securities lending (SLBM)", "bold"), (f"   {sl or 'none yet'}", "dim")))
        if sl:
            cols = [r[0] for r in con.execute("DESCRIBE securities_lending").fetchall()]
            got = con.execute(f"SELECT * FROM securities_lending WHERE date = ? LIMIT 15", [sl]).fetchall()
            table(cols, got)
    from ..connectors import screen as macro

    macro.show(text or "india")
    if wait:
        back()
