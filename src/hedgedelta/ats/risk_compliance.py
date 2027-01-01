"""Risk and compliance, numbers 50 to 55, and the kill switch (55 and the key K).

50 and 54 read the config: they show what is set and what is missing, and 39 to 41 refuse orders until both are complete.
The kill switch asks for HALT typed in full, then calls the OMS's halt hook; with no OMS session it says so and does nothing.
"""
from __future__ import annotations

import importlib
import os
import sys

from rich.text import Text

from . import KEYS, back, config, get, identity_set, limits_set, mode, oms_state, screen, session, table, _out


def limits(wait: bool = True) -> None:
    """50."""
    app = _out()
    conf = config()
    missing = limits_set(conf)
    screen(50, "Pre-trade limits & caps", [("Config key", k) for k in KEYS if k.startswith("limits.")],
           "configured" if not missing else f"not configured: {len(missing)} of 4 missing", ["39 to 41 refuse orders until all four are set."], wait=False)
    if wait:
        back()


def otr(wait: bool = True) -> None:
    """51."""
    screen(51, "OTR & rate monitor", [("Service", "the OMS's order and trade log"), ("Config key", "oms.url"), ("Config key", "limits.max_orders_per_second")],
           f"{oms_state()}; no orders to count", ["The order-to-trade ratio and orders a second come from the OMS log; none is made up here."], wait=wait)


def greeks(wait: bool = True) -> None:
    """52."""
    screen(52, "Greeks, VaR & exposure", [("Service", "positions from the OMS (56)"), ("Here", "optdesk chain NIFTY: Greeks of every option, from live NSE prices"),
                                         ("Here", "36 Portfolio: your dummy-money portfolios, their profit and loss and what-if")],
           f"{oms_state()}; no live positions", ["VaR and exposure of a trading book need its positions."], wait=wait)


def surveillance(wait: bool = True) -> None:
    """53."""
    screen(53, "ASM / GSM / F&O ban check", [("Source", "NSE's F&O ban list (fo_secban.csv), each day"), ("Source", "NSE and BSE ASM and GSM lists"),
                                            ("Table", "surveillance lists (not downloaded yet)")],
           "not downloaded", ["The check needs these lists in the database; delta does not download them yet."], wait=wait)


def identity(wait: bool = True) -> None:
    """54."""
    conf = config()
    missing = identity_set(conf)
    env = get("auth.token_env", conf)
    screen(54, "Algo-ID / Static IP / Auth", [("Config key", "algo.id"), ("Config key", "algo.static_ip"), ("Config key", "auth.token_env")],
           "configured" if not missing else "not configured: " + ", ".join(missing),
           [f"The token is read from the environment variable {env}: " + ("present" if os.environ.get(str(env)) else "not set") if env else "No token variable named.",
            "The token itself is never kept in the config, never shown."], wait=wait)


def halt() -> str:
    """Call the OMS's halt hook, module:function, and return what it says."""
    hook = get("oms.halt_hook")
    if not hook or ":" not in str(hook):
        return "No halt hook configured (oms.halt_hook). Nothing was halted."
    mod, _, fn = str(hook).partition(":")
    return str(getattr(importlib.import_module(mod), fn)() or "Halt sent.")


def kill(answer: str | None = None) -> str:
    """55 and K: the same. HALT typed in full, then the hook; with no OMS session, it says so."""
    app = _out()
    app.out.print()
    app.out.print(Text.assemble(("55  Kill switch", f"bold {app.LIME}"), (f"   mode {mode()}, OMS {oms_state()}", "dim")))
    from . import coming

    coming(55)
    if answer is None:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            said = "The kill switch needs HALT typed at its question."
            app.out.print(Text(said, "#d8c39a"))
            return said
        from .. import shell

        try:
            answer = shell.ask("Type HALT to confirm (anything else cancels)", "", enter="cancel")
        except shell.Back:
            answer = ""
    if answer.strip() != "HALT":
        said = "Not halted: HALT was not typed."
    elif not session():
        said = "No active OMS session connected. Nothing to cancel or halt."
    else:
        said = halt()
    app.out.print(Text(said, "#d8c39a"))
    return said
