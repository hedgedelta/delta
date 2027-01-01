"""Markets: every major index, breadth and movers."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import *  # noqa: F403  the shared readers: _con, _index_rows, _movers, _news ...
from ..data import _con, _dates, _has, _index_rows, _moved, _movers, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, area, bars, heat, money, panel, pct, spark, table  # noqa: F401


@add("markets", "Markets", "every major index with valuation, breadth, gainers, losers and the busiest shares")
def markets(text, w, h):
    with _con() as con:
        names = MAJOR + [s for s in SECTORS if s not in MAJOR]
        rows = _index_rows(con, names)
        val = {r[0]: r[1:] for r in con.execute("""SELECT index_name, arg_max(pe, date), arg_max(pb, date), arg_max(div_yield, date) FROM index_prices
                                                   WHERE index_name IN (SELECT unnest(?)) AND date >= current_date - 30 GROUP BY 1""", [names]).fetchall()}
        day = con.execute("SELECT max(date) FROM daily_prices WHERE exchange = 'NSE'").fetchone()[0]
        up, down, active, adv, dec, n = _movers(con, day, 12)
        highs = con.execute("""SELECT count(*) FILTER (close >= hi), count(*) FILTER (close <= lo) FROM (
                               SELECT ticker, arg_max(close, date) AS close, max(high) AS hi, min(low) AS lo FROM daily_prices
                               WHERE exchange = 'NSE' AND series = 'EQ' AND date > current_date - 365 GROUP BY ticker HAVING max(date) = ?)""", [day]).fetchone()
    t = table(["Index", "Last", "1d", "1m", "1y", "P/E", "P/B", "Yield %", "60 days"],
              [[_short(nm) if nm not in ("Nifty 50", "India VIX") else nm, money(c), pct(a), pct(b), pct(y),
                money((val.get(nm) or (None,))[0]), money((val.get(nm) or (None, None))[1]), money((val.get(nm) or (None, None, None))[2]), spark(s[-max(6, w * 3 // 4 - 100):])]
               for nm, _, c, a, b, y, s in rows])
    breadth = Group(Text.assemble(("Up      ", DIM), (f"{adv:>5}", "bold #4fd18b")), Text.assemble(("Down    ", DIM), (f"{dec:>5}", "bold #ff6b68")),
                    Text.assemble(("Flat    ", DIM), (f"{n - adv - dec:>5}", CHALK)), Text(""),
                    Text.assemble(("52-week highs ", DIM), (f"{highs[0]:>5}", "bold #4fd18b")), Text.assemble(("52-week lows  ", DIM), (f"{highs[1]:>5}", "bold #ff6b68")),
                    Text(""), bars([("Up", adv), ("Down", -dec)], w // 4 - 4))
    mv = lambda rows: table(["Share", "Close", "Change"], [[t, money(c), pct(ch)] for t, c, ch, _ in rows])  # noqa: E731
    out = [(6, [(3, panel("Indices", t, "4 prices, index")), (1, panel("Breadth", breadth, f"{day:%d %b}"))]),
           (4, [(1, panel("Gainers", mv(up))), (1, panel("Losers", mv(down))),
                (1, panel("Most traded", table(["Share", "Close", "₹ cr"], [[t, money(c), money(v / 1e7, 0)] for t, c, _, v in active])))])]
    return out, f"markets  ·  {adv} up, {dec} down", f"{day:%d %b %Y}"
