"""The figures of one company, for questions such as "is it undervalued?" and "why is it down?", and for its chart.

They come from delta's own database, and today's price from the exchanges. They describe; whether a share is a good buy is not for this program to say."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from pathlib import Path

from ..text import IST
from . import ram
from .graph import crore, nice

log = logging.getLogger("hedgedelta.research")
LARGE = 2e11  # rupees of market value: the companies that others are compared with


_codes: dict[tuple, dict] = {}  # share: what the exchanges call it


def codes(root: Path, t: str) -> dict | None:
    """Its names at the exchanges, from memory."""
    if (root, t) not in _codes:
        con = ram.market(root, 5)
        try:
            r = con.execute("SELECT ticker, company_name, nse_symbol, bse_code, isin, series FROM companies WHERE ticker = ?", [t]).fetchone()
        finally:
            con.close()
        if r is None:
            return None
        _codes[root, t] = dict(zip(("ticker", "name", "nse", "bse", "isin", "series"), r))
    return _codes[root, t]


def now(root: Path, t: str, wait: float = 7) -> dict | None:
    """The price of this moment from NSE or BSE; None if they do not answer in time. An answer holds for three seconds.

    `open`: the market is open and the price is fresh, so that it is worth asking again soon."""
    from .. import live_quote

    try:
        co = codes(Path(root), t)
        q = live_quote.quick(t, root, co, wait) if co else None
    except Exception as e:  # noqa: BLE001 - the saved price is there as well
        log.info("price of %s: %s", t, e)
        return None
    if q is None:
        return None
    age = datetime.now(IST).replace(tzinfo=None) - q["updated"] if q.get("updated") else None
    return {**q, "open": live_quote.by_clock() != "closed" and age is not None and age < timedelta(minutes=10)}


def read(root: Path, t: str) -> dict:
    con = ram.market(root, 5)
    try:
        def rows(sql, *a):
            c = con.execute(sql, list(a))
            return [dict(zip([d[0] for d in c.description], r)) for r in c.fetchall()]

        last = (rows("SELECT * FROM latest WHERE ticker = ?", t) or [None])[0]
        out = {"last": last, "price": rows("SELECT date, adj_close AS close, ret, turnover FROM returns WHERE ticker = ? ORDER BY date", t),
               "large": (rows("SELECT median(pe) AS pe, count(pe) AS many FROM latest WHERE market_cap > ? AND pe > 0", LARGE) or [{}])[0],
               "quarters": rows("SELECT period_end, revenue, net_profit, total_equity, borrowings_current, borrowings_noncurrent, cash, nature, known_from FROM fundamentals WHERE ticker = ? AND months = 3 QUALIFY row_number() OVER (PARTITION BY period_end ORDER BY nature = 'Consolidated' DESC, known_from DESC) = 1 ORDER BY period_end DESC LIMIT 28", t)}
        if out["price"]:
            end = out["price"][-1]["date"]
            out["market"] = {n: con.execute("SELECT median(x) FROM (SELECT exp(sum(ln(1 + greatest(ret, -0.95)))) - 1 AS x FROM returns WHERE date > ? AND date <= ? AND ticker IN (SELECT ticker FROM latest WHERE market_cap > ?) GROUP BY ticker)", [end - timedelta(days=n), end, LARGE]).fetchone()[0] for n in (7, 31, 92, 365)}
        return out
    finally:
        con.close()


def back(price: list[dict], days: int) -> float | None:
    """The change over so many days up to the last price."""
    if not price:
        return None
    old = [x["close"] for x in price if x["date"] <= price[-1]["date"] - timedelta(days=days)]
    return price[-1]["close"] / old[-1] - 1 if old and old[-1] else None


def past(x: dict) -> list[tuple]:
    """(day, price/earnings) when each set of results became known, with the shares there are today."""
    last, q, price = x["last"], x["quarters"], x["price"]
    if not last or not last["market_cap"] or not last["close"] or not price:
        return []
    shares, out = last["market_cap"] / last["close"], []
    for k in range(len(q) - 3):
        year = q[k:k + 4]
        if any(r["net_profit"] is None for r in year) or (year[0]["period_end"] - year[3]["period_end"]).days > 290:
            continue
        profit, day = sum(r["net_profit"] for r in year), max(year[0]["known_from"].date(), year[0]["period_end"]) if year[0]["known_from"] else year[0]["period_end"] + timedelta(days=45)
        if (day - year[0]["period_end"]).days > 100:  # filed again much later
            day = year[0]["period_end"] + timedelta(days=45)
        at = [p["close"] for p in price if p["date"] <= day]
        if at and profit > 0:
            out.append((day, at[-1] * shares / profit))
    return out


def words(root: Path, t: str, name: str, value: bool) -> list[tuple[str, str]]:
    """The figures as sentences: (group, text)."""
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(1) as pool:  # the price is asked while the database is read
        live = pool.submit(now, root, t)
        try:
            x = read(root, t)
        except Exception as e:  # noqa: BLE001
            log.warning("figures of %s: %s", t, e)
            return []
        live = live.result()
    out, last, price, q = [], x["last"], x["price"], x["quarters"]
    good, bad, dear = [], [], []  # signs that a share is cheap, signs against, and how its P/E compares
    old = live and live.get("updated") and live["updated"].date() < date.today() - timedelta(days=4)
    if old:
        out.append(("Price now", f"{name} last traded on {nice(live['updated'].date())}, at ₹{live['last']:,.2f}. Since then neither exchange shows a trade: look for a suspension or a halt of trading."))
    elif live:
        out.append(("Price now", f"{name} trades at ₹{live['last']:,.2f} now" + (f", {live['change_pct']:+.1f}% against the close before" if live.get("change_pct") is not None else "") + (f"; today between ₹{live['low']:,.2f} and ₹{live['high']:,.2f}" if live.get("low") and live.get("high") else "") + "."))
    if price:
        parts = [f"{b:+.1%} in {w} (the middle of the large companies {m:+.1%})" for n, w in ((7, "a week"), (31, "a month"), (92, "three months"), (365, "a year")) if (b := back(price, n)) is not None and (m := (x.get("market") or {}).get(n)) is not None]
        text = f"Up to {nice(price[-1]['date'])} the share changed " + ", ".join(parts) if parts else ""
        if last and last["high_52w"] and last["close"]:
            text += f". It is {1 - last['close'] / last['high_52w']:.0%} below its highest and {last['close'] / last['low_52w'] - 1:.0%} above its lowest price of 52 weeks (₹{last['low_52w']:,.2f} to ₹{last['high_52w']:,.2f})"
        out.append(("Price over time", text + "."))
    if q:
        a, b = q[0], next((r for r in q if 350 < (q[0]["period_end"] - r["period_end"]).days < 380), None)
        text = f"In the quarter to {nice(a['period_end'])} sales were {crore(a['revenue'])}" if a["revenue"] else f"In the quarter to {nice(a['period_end'])}"
        text += f" and the net {'loss' if a['net_profit'] < 0 else 'profit'} {crore(abs(a['net_profit']))}" if a["net_profit"] is not None else ""
        if b and b["net_profit"] is not None:
            text += f"; a year before, sales {crore(b['revenue'])} and a net {'loss' if b['net_profit'] < 0 else 'profit'} of {crore(abs(b['net_profit']))}" if b["revenue"] else ""
        out.append(("Results", text + "."))
        out.append(("Results", "Net profit by quarter, the newest first: " + ", ".join(f"{nice(r['period_end'])} {'-' if r['net_profit'] < 0 else ''}{crore(abs(r['net_profit']))}" for r in q[:6] if r["net_profit"] is not None) + "."))
        s = next((r for r in q if r["total_equity"]), None)
        if s:
            debt, cash, own = (s["borrowings_current"] or 0) + (s["borrowings_noncurrent"] or 0), s["cash"] or 0, s["total_equity"]
            text = f"On {nice(s['period_end'])} its own capital was {'minus ' if own < 0 else ''}{crore(abs(own))}, borrowings {crore(debt)} and cash {crore(cash)}"
            if own < 0:
                text += "; it owes more than it owns"
            elif last and last["net_profit_12m"]:
                text += f"; the profit of the last 12 months is {last['net_profit_12m'] / own:.1%} of that capital"
            out.append(("Balance sheet", text + "."))
            if value and last and last["market_cap"] and own > 0:
                out.append(("Valuation", f"The market pays {last['market_cap'] / own:.1f} times its own capital (price to book)."))
    if value and last:
        large, old = x["large"], past(x)
        if last["pe"] and last["pe"] > 0:
            text = f"The price is {last['pe']:.1f} times the profit of the last 12 months (P/E)."
            if large.get("pe"):
                text += f" The middle of {large['many']} large companies is {large['pe']:.1f}."
                dear.append(last["pe"] > large["pe"])
                (good if last["pe"] < large["pe"] else bad).append(f"it is {'below' if last['pe'] < large['pe'] else 'above'} the {large['pe']:.1f} of the middle large company")
            if len(old) >= 6:
                v = sorted(p for _, p in old)
                text += f" Its own P/E, each time results came out since {nice(old[-1][0])}, lay between {v[0]:.1f} and {v[-1]:.1f}, in the middle {v[len(v) // 2]:.1f}; at {sum(p > last['pe'] for p in v)} of those {len(v)} times it was dearer than today."
                dear.append(last["pe"] > v[len(v) // 2])
                (good if last["pe"] < v[len(v) // 2] else bad).append(f"its P/E of {last['pe']:.1f} is {'below' if last['pe'] < v[len(v) // 2] else 'above'} its own usual {v[len(v) // 2]:.1f}")
            out.append(("Valuation", text + " A low P/E can mean a cheap share, or profits that are expected to fall."))
        else:
            bad.append("it made a loss in the last 12 months")
            out.append(("Valuation", "It made no profit in the last 12 months, so there is no P/E, and it cannot be called cheap by its profits."))
        s = next((r for r in q if r["total_equity"]), None)
        if s and last["net_profit_12m"] and s["total_equity"] > 0:
            r = last["net_profit_12m"] / s["total_equity"]
            (good if r > 0.15 else bad).append(f"it earns {r:.1%} a year on its own capital, which is {'good' if r > 0.15 else 'little'}")
        elif s and s["total_equity"] < 0:
            bad.append("it owes more than it owns")
        if q and (b := next((r for r in q if 350 < (q[0]["period_end"] - r["period_end"]).days < 380), None)) and q[0]["net_profit"] is not None and b["net_profit"] is not None and b["net_profit"] > 0:
            r = q[0]["net_profit"] / b["net_profit"] - 1
            (good if r > 0.05 else bad).append(f"profit of the last quarter {'grew' if r > 0 else 'fell'} {abs(r):.0%} in a year")
        if last["high_52w"] and last["close"] < 0.8 * last["high_52w"]:
            bad.append(f"the price has fallen {1 - last['close'] / last['high_52w']:.0%} from its high, so the market expects something worse, which the past figures do not show")
        out.insert(0, ("On balance", f"Signs that {name} is cheap: {'; '.join(good) or 'none in these figures'}. Signs against it: {'; '.join(bad) or 'none in these figures'}. By price against past profits it looks {'impossible to call cheap, as there is no profit' if not dear else 'cheap' if not any(dear) else 'dear' if all(dear) else 'neither clearly cheap nor clearly dear'}; that describes the past and is no advice."))
        out.append(("Note", "Delta holds no forecasts of analysts and no cash-flow valuation, so these figures look only at the past."))
    return out


def chart(root: Path, t: str) -> list:
    """[day, price adjusted for splits and bonuses, value traded] for five years."""
    return ram.kept.get(root, ("chart", t), lambda: _chart(root, t))


def _chart(root: Path, t: str) -> list:
    """With open, high and low too where the market file can be read now (the copy in memory has the closes only), adjusted like
    the close: [day, close, value traded, open, high, low, shares traded]."""
    from . import build

    try:
        con = build.market(root, 3)
        try:
            rows = con.execute("""SELECT r.date, r.adj_close, r.turnover, d.open, d.high, d.low, d.close, d.volume FROM returns r
                LEFT JOIN daily_prices d ON d.ticker = r.ticker AND d.date = r.date
                  AND d.exchange = coalesce((SELECT 'NSE' FROM daily_prices WHERE ticker = ? AND exchange = 'NSE' LIMIT 1), d.exchange)
                WHERE r.ticker = ? AND r.adj_close > 0 AND r.date > (SELECT max(date) - INTERVAL 5 YEAR FROM returns) ORDER BY r.date""", [t, t]).fetchall()
        finally:
            con.close()
        out, seen = [], set()
        for d, c, v, o, h, lo, raw, vol in rows:
            if d in seen:
                continue
            seen.add(d)
            k = c / raw if raw else None
            if k and o and h and lo:
                out.append([str(d), round(c, 4), v, round(o * k, 4), round(max(h * k, c), 4), round(min(lo * k, c), 4), vol])
            else:
                out.append([str(d), round(c, 4), v])
        return out
    except Exception:  # noqa: BLE001  the file is being written: the closes from the copy
        con = ram.market(root, 5)
        try:
            return [[str(d), round(c, 4), v] for d, c, v in con.execute("SELECT date, adj_close, turnover FROM returns WHERE ticker = ? AND adj_close > 0 AND date > (SELECT max(date) - INTERVAL 5 YEAR FROM returns) ORDER BY date", [t]).fetchall()]
        finally:
            con.close()


BENCH = ("Nifty 50", "Nifty Bank", "Nifty IT", "Nifty Midcap 100", "Nifty Smallcap 100", "Nifty Next 50")


def bench(root: Path, name: str) -> list:
    """[day, close] of an index for five years, to lay beside a share's price."""
    if name not in BENCH:
        raise ValueError("unknown index")
    return ram.kept.get(root, ("bench", name), lambda: _bench(root, name))


def _bench(root: Path, name: str) -> list:
    from . import build

    con = build.market(root, 5)
    try:
        return [[str(d), round(c, 4)] for d, c in con.execute("SELECT date, max(close) FROM index_prices WHERE index_name = ? AND close > 0 AND date > current_date - INTERVAL 5 YEAR GROUP BY 1 ORDER BY 1", [name]).fetchall()]
    finally:
        con.close()
