"""Equity Research: one company on one screen."""
from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .. import add, period
from ..data import *  # noqa: F403  the shared readers: _con, _index_rows, _movers, _news ...
from ..data import _con, _dates, _has, _index_rows, _moved, _movers, _news, _news_panel, _short  # noqa: F401
from ..widgets import CHALK, COPPER, DIM, area, bars, heat, money, panel, pct, spark, table  # noqa: F401


@add("research", "Equity Research", "one company: price, key figures, results, holders, filings, deals and news;  ws research TCS")
def research(text, w, h):
    from ... import app
    if not text.strip():
        raise app.Stop("Which company? For example: ws research TCS")
    with _con() as con:
        t, name = app.resolve(con, text.strip())
        n = max(period()[1], 250)
        px = con.execute("SELECT date, close, high, low, volume FROM daily_prices WHERE ticker = ? AND exchange = 'NSE' AND close > 0 ORDER BY date DESC LIMIT ?", [t, n]).fetchall()[::-1]
        if not px:
            px = con.execute("SELECT date, close, high, low, volume FROM daily_prices WHERE ticker = ? AND close > 0 ORDER BY date DESC LIMIT ?", [t, n]).fetchall()[::-1]
        shown = px[-period()[1]:]
        co = con.execute("SELECT sector, industry, face_value, isin, listing_date FROM companies WHERE ticker = ?", [t]).fetchone() or (None,) * 5
        eq = con.execute("""SELECT total_equity FROM financial_statements WHERE ticker = ? AND total_equity > 0
                            ORDER BY period_end DESC, nature = 'Consolidated' DESC LIMIT 1""", [t]).fetchone()
        q = con.execute("""SELECT period_end, revenue, net_profit FROM financial_statements WHERE ticker = ? AND months = 3
                           QUALIFY row_number() OVER (PARTITION BY period_end ORDER BY nature = 'Consolidated' DESC) = 1 ORDER BY period_end DESC LIMIT 8""", [t]).fetchall()[::-1]
        ttm = [x for x in q[-4:] if x[2] is not None]
        sh = con.execute("SELECT period_date, promoter_pct, public_pct FROM shareholding WHERE ticker = ? ORDER BY period_date DESC LIMIT 6", [t]).fetchall()
        fl = con.execute("SELECT filed_at, coalesce(title, category) FROM corporate_filings WHERE ticker = ? ORDER BY filed_at DESC LIMIT 10", [t]).fetchall()
        dl = con.execute("SELECT deal_date, client_name, side, quantity * price / 1e7 FROM deals WHERE ticker = ? ORDER BY deal_date DESC LIMIT 6", [t]).fetchall()
        paid = con.execute("SELECT paid_up_equity FROM financial_statements WHERE ticker = ? AND paid_up_equity > 0 ORDER BY period_end DESC LIMIT 1", [t]).fetchone()
    last = px[-1][1] if px else None
    shares = paid[0] / co[2] if paid and co[2] else None
    hi, lo = (max(p[2] or p[1] for p in px[-250:]), min(p[3] or p[1] for p in px[-250:])) if px else (None, None)
    left = w * 3 // 5
    chart = panel(f"{t} · {period()[0]}", area([p[1] for p in shown], left - 4, max(6, (h - 2) * 5 // 14 - 4), _dates(shown)), _moved(shown), lit=True)
    from ...text import num
    cap = last * shares if last and shares else None
    profit = sum(x[2] for x in ttm) if len(ttm) == 4 else None
    rev = sum(x[1] or 0 for x in ttm) if len(ttm) == 4 else None
    stats = [("Sector", co[0] or "–"), ("Industry", (co[1] or "–")[:28]), ("ISIN", co[3] or "–"), ("Last close", f"₹{last:,.2f}" if last else "–"),
             ("52-week range", f"₹{lo:,.0f} – ₹{hi:,.0f}" if hi else "–"), ("Market cap", f"₹{num(cap / 1e7, 0)} cr" if cap else "–"),
             ("P/E, last 4 quarters", f"{cap / profit:.1f}" if cap and profit and profit > 0 else "–"), ("P/B", f"{cap / eq[0]:.1f}" if cap and eq else "–"),
             ("Return on equity", f"{profit / eq[0] * 100:.1f}%" if profit and eq else "–"), ("Net margin", f"{profit / rev * 100:.1f}%" if profit and rev else "–")]
    kf = panel("Key figures", Group(*[Text.assemble((f"{k:<22}", DIM), (v, f"bold {CHALK}")) for k, v in stats]), "3 profile; figures worked out from filings")
    res = panel("Quarterly results, ₹ cr", Group(Text("Revenue", COPPER), bars([(f"{d:%b %y}", (r or 0) / 1e7) for d, r, _ in q[-6:]], w - left - 6),
                                                Text("Net profit", COPPER), bars([(f"{d:%b %y}", (p or 0) / 1e7) for d, _, p in q[-6:]], w - left - 6)), "8 results, 26 financials")
    hold = panel("Shareholding", table(["Quarter", "Promoters %", "Public %"], [[f"{d:%b %Y}", money(p), money(u)] for d, p, u in sh]), "9")
    fil = panel("Filings", Group(*[Text.assemble((f"{d:%d %b} ", DIM), ((s or "")[: max(10, w // 2 - 14)], CHALK)) for d, s in fl]) if fl else Text("none kept", DIM), "6 filings")
    dls = panel("Deals", table(["Date", "Who", "Side", "₹ cr"], [[f"{d:%d %b %y}", (c or "")[:22], Text(s or "", "#4fd18b" if (s or "").upper().startswith("B") else "#ff6b68"), money(v, 1)] for d, c, s, v in dl], right={3}), "5")
    rows = [(5, [(3, chart), (2, kf)]), (5, [(2, res), (1, hold), (2, dls)]), (4, [(1, fil), (1, _news_panel(_news(8, t), w // 2, "News about it", "7"))])]
    return rows, f"{t}  ·  {name}", f"{px[-1][0]:%d %b %Y}" if px else ""
