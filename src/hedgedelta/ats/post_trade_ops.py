"""Post-trade and operations, numbers 56 to 61. Each needs the OMS or a fund administrator's books; none shows made-up numbers.
61 also shows what delta itself can say about its own health: the database and the work running in the background."""
from __future__ import annotations

from rich.text import Text

from . import back, oms_state, screen, _out


def positions(wait: bool = True) -> None:
    """56."""
    screen(56, "Positions & live PnL", [("Service", "positions and fills from the OMS"), ("Config key", "oms.url"), ("Config key", "feed.url"),
                                       ("Here", "36 Portfolio: profit and loss of your dummy-money portfolios")], f"{oms_state()}; no live positions", wait=wait)


def recon(wait: bool = True) -> None:
    """57."""
    screen(57, "EOD reconciliation", [("Source", "the broker's contract notes and trade file, each evening"), ("Source", "the OMS's fills"),
                                     ("Table", "broker trades against OMS fills (none in delta)")], "not configured", ["Nothing to match: neither side is connected."], wait=wait)


def nav(wait: bool = True) -> None:
    """58."""
    screen(58, "NAV, fees & tax lots", [("Source", "the fund's books: holdings, cash, fees, from the administrator or the OMS"), ("Table", "tax lots by purchase (none in delta)")],
           "not configured", ["No NAV is computed without the fund's own books."], wait=wait)


def tca(wait: bool = True) -> None:
    """59."""
    screen(59, "TCA & slippage report", [("Source", "fills with their times, from the OMS"), ("Here", "4 Prices: the day's VWAP, avg price ₹, to compare against"),
                                        ("Here", "47 Cost / STT / Margin sim: the charges of a trade")], f"{oms_state()}; no fills to measure", wait=wait)


def audit(wait: bool = True) -> None:
    """60."""
    from .. import app

    screen(60, "Audit log & alerts", [("Source", "the OMS's order audit trail"), ("Here", f"delta's own logs: {app.data() / 'logs'}")],
           f"{oms_state()}; no order trail", ["delta records its downloads and logins; orders would be recorded by the OMS."], wait=wait)


def health(wait: bool = True) -> None:
    """61. Latency of a trading stack is the engine's; here, delta's own state, which is real."""
    from .. import app, background

    screen(61, "Latency & health telemetry", [("Service", "the OMS and feed's latency counters"), ("Config key", "oms.url"), ("Config key", "feed.url")],
           f"OMS {oms_state()}", wait=False)
    db = app.data() / "market.duckdb"
    app.out.print(Text.assemble(("  delta  ", "dim"), (f"database {db.stat().st_size / 2**30:.1f} GB" if db.exists() else "no database yet", "bold")))
    for line in background.now() or ["nothing running in the background"]:
        app.out.print(Text("  " + line, "dim"))
    from .. import services
    from ..connectors import listing

    for x in services.lines():
        app.out.print(x)
    app.out.print(Text("Connectors", "bold"))
    for name, title, ready in listing():
        app.out.print(Text.assemble((f"  {name:<11}", "dim"), (title, ""), (f"   {ready}", "dim")))
    cf = app.data() / "connectors.duckdb"
    if cf.exists():
        from ..connectors import connect
        with connect(cf) as con:
            n, last = con.execute("SELECT count(*), max(ingested_at) FROM series").fetchone()
        app.out.print(Text(f"  connectors.duckdb: {n:,} values, last fetched {last:%d %b %Y %H:%M}" if last else "  connectors.duckdb: empty", "dim"))
    if wait:
        back()
