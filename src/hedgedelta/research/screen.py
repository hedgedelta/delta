"""Number 31 in the terminal: opens the research page in the browser."""
from __future__ import annotations

import json

from .. import app, auth, system
from . import server


def main(a) -> None:
    """`delta research ...`"""
    root, name = app.data(), " ".join(a.words).strip()
    if a.stop:
        if not server.running(root):
            app.out.print("The research page is not running.")
            return
        system.stop(json.loads(server.note(root).read_text())["pid"])
        server.note(root).unlink(missing_ok=True)
        app.out.print("The research page has ended.")
        return
    if not (root / "market.duckdb").exists():
        raise app.Stop("There is no market database yet. Start the download first (number 18).")
    try:
        address = server.open_page(root, name, show=not a.address, user=auth.user)
    except RuntimeError as e:
        raise app.Stop(str(e)) from None
    app.out.print(f"HedgeDelta Research is open in your browser{f', at {name}' if name else ''}. Find any name at the top, or ask a question at the bottom." if not a.address else address, highlight=False, markup=False, soft_wrap=True)
    if not server.build.path(root).exists():
        app.out.print("The graph is made for the first time now. That takes about 10 minutes; the page shows how far it is.")
