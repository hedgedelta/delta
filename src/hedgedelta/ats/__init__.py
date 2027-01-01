"""The trading side of delta's menu, numbers 39 to 61 and the key K: execution, strategies, risk and operations.

Honest shells, not a trading system. This process never holds a broker session, a FIX link or a loop of orders: those belong
in a separate engine (an OMS/EMS service, and any C++ or Rust execution engine next to the exchange) that delta would talk to.
Until one is configured, each screen says what it needs and that it is not connected; it never shows made-up prices, fills,
profit or risk checks. The mode is RESEARCH unless the config says PAPER or LIVE, and orders are refused in RESEARCH.

The config is a JSON file, config/trading.json in delta's project folder (`delta paths` shows it), or the file named by
HEDGEDELTA_TRADING_CONFIG. No secret is ever kept in it: auth.token_env names the environment variable that holds the token.

  {
    "mode": "RESEARCH",                       RESEARCH, PAPER or LIVE; HEDGEDELTA_MODE overrides it
    "oms": {"url": "", "halt_hook": ""},      the OMS service; halt_hook: "module:function" that cancels all and halts
    "feed": {"url": ""},                      the market data feed
    "broker": {"fix_config": ""},             the FIX session file of the broker
    "limits": {"max_order_value": 0, "max_position_value": 0, "max_orders_per_second": 0, "max_daily_loss": 0},
    "algo": {"id": "", "static_ip": ""},      the exchange's Algo-ID and the registered static IP
    "auth": {"token_env": ""}                 the name of the environment variable with the API token
  }
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from rich.text import Text

MODES = ("RESEARCH", "PAPER", "LIVE")
# Screens coming in a future version (Nik, 1 Jan 2027): red in the menu, "Coming soon" at the top of the screen.
COMING = frozenset((39, 40, 41, 42, 45, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61))
RED = "#d9534f"


def coming(no: int) -> None:
    if no in COMING:
        _out().out.print(Text("  Coming soon", f"bold {RED}"))
KEYS = {  # every key the screens read, and what it is for
    "mode": "RESEARCH, PAPER or LIVE (HEDGEDELTA_MODE overrides it)",
    "oms.url": "address of the OMS/EMS service", "oms.halt_hook": "module:function that cancels every order and halts",
    "feed.url": "address of the market data feed", "broker.fix_config": "path of the broker's FIX session file",
    "limits.max_order_value": "largest order, ₹", "limits.max_position_value": "largest position, ₹",
    "limits.max_orders_per_second": "orders a second at most", "limits.max_daily_loss": "loss in a day that stops trading, ₹",
    "algo.id": "the exchange's Algo-ID", "algo.static_ip": "the static IP registered with the broker",
    "auth.token_env": "name of the environment variable that holds the API token",
}


def path() -> Path:
    if os.environ.get("HEDGEDELTA_TRADING_CONFIG"):
        return Path(os.environ["HEDGEDELTA_TRADING_CONFIG"]).expanduser()
    from .. import system

    return system.project_folder() / "config" / "trading.json"


def config() -> dict:
    """The trading config; {} where there is none or it cannot be read."""
    try:
        return json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def get(key: str, conf: dict | None = None):
    x = config() if conf is None else conf
    for part in key.split("."):
        x = x.get(part) if isinstance(x, dict) else None
    return x if x not in ("", 0, None) else None


def mode(conf: dict | None = None) -> str:
    m = str(os.environ.get("HEDGEDELTA_MODE") or get("mode", conf) or "RESEARCH").upper()
    return m if m in MODES else "RESEARCH"


def oms_state(conf: dict | None = None) -> str:
    # delta has no OMS client of its own: with an address set, it still is not connected until such a service answers
    return "not configured" if not get("oms.url", conf) else "disconnected"


def feed_state(conf: dict | None = None) -> str:
    return "not configured" if not get("feed.url", conf) else "offline"


def session() -> bool:
    """Is an OMS session connected? Never, in this process: there is no client here. A hook for one, later."""
    return False


def indicator() -> str:
    conf = config()
    return f"MODE: {mode(conf)}  |  OMS: {'disconnected' if oms_state(conf) == 'not configured' else oms_state(conf)}  |  FEED: {'offline' if feed_state(conf) == 'not configured' else feed_state(conf)}"


def limits_set(conf: dict | None = None) -> list[str]:
    """The limits not yet set; [] when all are."""
    return [k for k in KEYS if k.startswith("limits.") and not get(k, conf)]


def identity_set(conf: dict | None = None) -> list[str]:
    """Algo-ID, static IP and the token: what is missing."""
    missing = [k for k in ("algo.id", "algo.static_ip", "auth.token_env") if not get(k, conf)]
    env = get("auth.token_env", conf)
    if env and not os.environ.get(str(env)):
        missing.append(f"the environment variable {env}")
    return missing


def may_send(conf: dict | None = None) -> tuple[bool, str]:
    """Whether an order may be sent at all, and why not."""
    conf = config() if conf is None else conf
    m = mode(conf)
    if m == "RESEARCH":
        return False, "Refused: MODE is RESEARCH. Orders are possible only in PAPER or LIVE mode (mode in config/trading.json)."
    if limits_set(conf):
        return False, "Refused: pre-trade limits are not set (50): " + ", ".join(limits_set(conf)) + "."
    if identity_set(conf):
        return False, "Refused: Algo-ID, static IP or auth is missing (54): " + ", ".join(identity_set(conf)) + "."
    if not session():
        return False, "Refused: no active OMS session connected. Nothing was sent."
    return True, ""


# ---------------------------------------------------------------------------- the screens
def _out():
    from .. import app

    return app


def screen(no: int, name: str, needs: list[tuple[str, str]], state: str, notes: list[str] = (), wait: bool = True) -> None:
    """The honest status screen of a command without a backend: what it is, what it needs, how it stands."""
    app = _out()
    conf = config()
    app.out.print()
    app.out.print(Text.assemble((f"{no}  {name}", f"bold {app.LIME}"), (f"   {indicator()}", "dim")))
    coming(no)
    rows = [(k, w, ("set" if get(w, conf) else "not configured") if k == "Config key" else "") for k, w in needs]
    width = max(len(k) for k, _, _ in rows) if rows else 0
    keyw = max((len(w) for k, w, _ in rows if k == "Config key"), default=0)
    for k, w, s in rows:
        if k == "Config key":  # key, state, then what it is: in columns
            app.out.print(Text.assemble((f"  {k:<{width}}  ", "dim"), (f"{w:<{keyw}}", "bold"), (f"  {s:<16}", "#d8c39a"), (KEYS.get(w, ""), "dim")))
        else:
            app.out.print(Text.assemble((f"  {k:<{width}}  ", "dim"), (w, "bold")))
    app.out.print(Text.assemble((f"  {'State':<{width}}  ", "dim"), (state, "#d8c39a")))
    for n in notes:
        app.out.print(Text("  " + n, "dim"))
    app.out.print(Text(f"  Config: {path()}", "dim"))
    if wait:
        back()


def back() -> None:
    """Enter or / goes back to the menu; nothing else is asked."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return
    from .. import shell

    try:
        shell.ask("Enter or / to go back", "", enter="back")
    except shell.Back:
        pass


def table(cols: list[str], rows: list[tuple]) -> None:
    app = _out()
    app.emit(app.grid(cols, rows)[1])
