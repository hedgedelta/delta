"""Options desk: NSE options as a desk of a trading firm would read them, and the odds of a trade before it is made.

  optdesk NIFTY              the dashboard: spot and forward, days left, ATM implied volatility and the move it prices, IV against
                             the volatility the index really had (are options dear or cheap), India VIX against its year, the skew,
                             IV over the next expiries, put-call ratio, max pain, the strikes with the most open interest, and what
                             the open interest did today.
  optdesk chain NIFTY        the chain around the money: bid, ask, IV, delta, gamma, theta, vega, open interest and its change.
  optdesk build NIFTY        a strategy, from a preset (strikes picked by delta) or your own legs: what it costs filled at the real
                             bid and ask, every charge, the most it can make and lose, the breakevens, the chance of profit, what it is
                             worth on average, the net Greeks, a payoff chart, and how many lots fit the risk you choose.
  optdesk ideas NIFTY --view neutral    every strategy that fits a view, built on the live chain, side by side.
  optdesk backtest NIFTY --strategy short-straddle --dte 7    the same trade at every past expiry in the database, after costs.

Prices: Black-76 on the forward that the chain itself gives by put-call parity, so dividends and the futures basis are in it.
The odds use the volatility the options price in; they are what the market expects, not a forecast. Most retail F&O traders lose
money (SEBI found about nine in ten did, 2022 to 2024): the desk shows the cost and the risk of each trade, it does not promise a win.
delta places no orders: practise with dummy money in optdesk paper."""
from __future__ import annotations

import json
import math
import re
import sys
import time
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
from rich.text import Text
from scipy.stats import norm

from . import app

R = 0.065  # a year: about what Indian treasury bills paid in 2025 and 2026
PROXY = {"NIFTY": "NIFTYBEES", "BANKNIFTY": "BANKBEES"}  # an ETF that follows the index, for the volatility it really had
INDICES = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50")
CLOSE = (15, 30)


# --------------------------------------------------------------------------- pricing
def years(expiry: date, now: datetime | None = None) -> float:
    """Time to 15:30 on the expiry day, in years; a few minutes at least."""
    now = now or datetime.now()
    end = datetime(expiry.year, expiry.month, expiry.day, *CLOSE)
    return max((end - now).total_seconds() / (365.0 * 86400), 5 / (365 * 1440))


def price(f: float, k: float, t: float, sigma: float, kind: str) -> float:
    """Black-76: an option on the forward f, discounted at R."""
    df = math.exp(-R * t)
    if sigma <= 0 or t <= 0:
        return df * max(0.0, (f - k) if kind == "CE" else (k - f))
    s = sigma * math.sqrt(t)
    d1 = (math.log(f / k) + 0.5 * s * s) / s
    d2 = d1 - s
    return df * (f * norm.cdf(d1) - k * norm.cdf(d2)) if kind == "CE" else df * (k * norm.cdf(-d2) - f * norm.cdf(-d1))


def greeks(f: float, k: float, t: float, sigma: float, kind: str) -> dict:
    """Delta, gamma (for a 1-point move), theta (₹ a calendar day), vega (for 1 point of volatility)."""
    if sigma <= 0 or t <= 0:
        itm = (f > k) if kind == "CE" else (f < k)
        return {"delta": (1.0 if itm else 0.0) * (1 if kind == "CE" else -1), "gamma": 0.0, "theta": 0.0, "vega": 0.0}
    df, s = math.exp(-R * t), sigma * math.sqrt(t)
    d1 = (math.log(f / k) + 0.5 * s * s) / s
    delta = df * (norm.cdf(d1) if kind == "CE" else norm.cdf(d1) - 1)
    gamma = df * norm.pdf(d1) / (f * s)
    vega = df * f * norm.pdf(d1) * math.sqrt(t) / 100
    theta = (-df * f * norm.pdf(d1) * sigma / (2 * math.sqrt(t)) + R * price(f, k, t, sigma, kind)) / 365
    return {"delta": delta, "gamma": gamma, "theta": theta, "vega": vega}


def implied(p: float, f: float, k: float, t: float, kind: str) -> float | None:
    """The volatility at which Black-76 gives the price p; None where the price says nothing (below intrinsic, or zero)."""
    lo_p = price(f, k, t, 1e-4, kind)
    if not p or p <= lo_p + 1e-6 or p >= (f if kind == "CE" else k):
        return None
    lo, hi = 1e-4, 5.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if price(f, k, t, mid, kind) > p:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


# --------------------------------------------------------------------------- data
def _nse():
    import tempfile

    from nse import NSE

    return NSE(download_folder=tempfile.mkdtemp(prefix="delta_opt_"), timeout=30)


def _cache(key: str):
    p = app.data() / "_cache" / "optdesk"
    p.mkdir(parents=True, exist_ok=True)
    return p / f"{re.sub(r'[^A-Za-z0-9_-]', '_', key)}.json"


def raw_chain(symbol: str, expiry: date | None = None, fresh: int = 60) -> dict:
    """NSE's option chain of one expiry (the nearest if None), kept a minute so that NSE is not asked too often."""
    p = _cache(f"{symbol}_{expiry or 'near'}")
    if p.exists() and time.time() - p.stat().st_mtime < fresh:
        return json.loads(p.read_text(encoding="utf-8"))
    n = _nse()
    try:
        got = n.option_chain(symbol.lower() if symbol in INDICES[:3] else symbol, expiry_date=expiry)
    finally:
        try:
            n.exit()
        except Exception:  # noqa: BLE001
            pass
    p.write_text(json.dumps(got), encoding="utf-8")
    return got


def expiries(symbol: str) -> list[date]:
    rec = raw_chain(symbol).get("records", {})
    today = date.today()
    return [d for d in (datetime.strptime(x, "%d-%b-%Y").date() for x in rec.get("expiryDates", [])) if d > today or (d == today and datetime.now().time() < datetime.min.time().replace(hour=15, minute=30))]


def _live(key: str, hours: float, fetch):
    """What NSE answers to `fetch`, kept `hours` in the cache folder."""
    p = _cache(key)
    if p.exists() and time.time() - p.stat().st_mtime < hours * 3600:
        return json.loads(p.read_text(encoding="utf-8"))
    n = _nse()
    try:
        got = fetch(n)
    finally:
        try:
            n.exit()
        except Exception:  # noqa: BLE001
            pass
    p.write_text(json.dumps(got, default=str), encoding="utf-8")
    return got


def lot_size(symbol: str) -> int:
    try:
        lots = _live("fno_lots", 12, lambda n: n.fno_lots())
        if lots.get(symbol):
            return int(lots[symbol])
    except Exception:  # noqa: BLE001
        pass
    try:
        with app.connect() as con:
            r = con.execute("SELECT lot FROM options WHERE symbol = ? AND lot > 0 ORDER BY date DESC LIMIT 1", [symbol]).fetchall()
        if r:
            return int(r[0][0])
    except Exception:  # noqa: BLE001
        pass
    return {"NIFTY": 65, "BANKNIFTY": 30, "FINNIFTY": 60, "MIDCPNIFTY": 120, "NIFTYNXT50": 25}.get(symbol, 1)


def _day(s) -> date | None:
    """29-12-2026 or 29-Dec-2026."""
    for f in ("%d-%m-%Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(str(s), f).date()
        except ValueError:
            pass
    return None


class Chain:
    """One expiry of one underlying, every strike priced: forward from put-call parity, IV and Greeks from the mid price."""

    def __init__(self, symbol: str, expiry: date | None = None):
        self.symbol = symbol.upper()
        if expiry is None:
            live = expiries(self.symbol)
            if not live:
                raise app.Stop(f"No live expiry of {self.symbol} options.")
            expiry = live[0]
        got = raw_chain(self.symbol, expiry)
        rec = got.get("records", {})
        self.spot = float(rec.get("underlyingValue") or 0)
        self.stamp = rec.get("timestamp", "")
        self.expiry = expiry
        self.t = years(expiry)
        rows = []
        for x in rec.get("data", []):
            for kind in ("CE", "PE"):
                o = x.get(kind)
                if not o or _day(o.get("expiryDate") or x.get("expiryDates")) not in (expiry, None):
                    continue
                bid, ask, ltp = o.get("buyPrice1") or 0, o.get("sellPrice1") or 0, o.get("lastPrice") or 0
                mid = (bid + ask) / 2 if bid and ask else ltp
                rows.append({"strike": float(x["strikePrice"]), "kind": kind, "bid": bid, "ask": ask, "ltp": ltp, "mid": mid, "oi": o.get("openInterest") or 0,
                             "doi": o.get("changeinOpenInterest") or 0, "volume": o.get("totalTradedVolume") or 0, "nse_iv": o.get("impliedVolatility") or None})
        if not rows:
            raise app.Stop(f"NSE sent no {self.symbol} options for {expiry:%d %b %Y}.")
        self.df = pd.DataFrame(rows)
        self.lot = lot_size(self.symbol)
        self.forward = self._forward()
        ivs, gs = [], []
        for r in self.df.itertuples():
            iv = implied(r.mid, self.forward, r.strike, self.t, r.kind) if r.mid else None
            ivs.append(iv)
            gs.append(greeks(self.forward, r.strike, self.t, iv, r.kind) if iv else {"delta": None, "gamma": None, "theta": None, "vega": None})
        self.df["iv"] = ivs
        self.df = pd.concat([self.df, pd.DataFrame(gs)], axis=1)
        self.atm = float(self.df.iloc[(self.df["strike"] - self.forward).abs().argsort()].iloc[0]["strike"])
        a = self.df[(self.df["strike"] == self.atm) & self.df["iv"].notna()]["iv"]
        self.atm_iv = float(a.mean()) if len(a) else float(self.df["iv"].dropna().median())

    def _forward(self) -> float:
        """K + (C - P) e^{rT} at the strikes nearest the spot that have both sides quoted: the forward the options trade on."""
        w = self.df.pivot_table(index="strike", columns="kind", values="mid", aggfunc="first").dropna()
        w = w[(w["CE"] > 0) & (w["PE"] > 0)]
        if w.empty:
            return self.spot * math.exp(R * self.t)
        near = w.iloc[(w.index.to_series() - self.spot).abs().argsort()[:3]]
        return float(np.median([k + (r.CE - r.PE) * math.exp(R * self.t) for k, r in near.iterrows()]))

    def row(self, strike: float, kind: str) -> dict | None:
        r = self.df[(self.df["strike"] == strike) & (self.df["kind"] == kind)]
        return r.iloc[0].to_dict() if len(r) else None

    def strikes(self) -> list[float]:
        return sorted(self.df["strike"].unique())

    def by_delta(self, kind: str, target: float) -> float:
        """The strike whose delta is nearest `target` (0.16 for a call, -0.16 for a put)."""
        d = self.df[(self.df["kind"] == kind) & self.df["delta"].notna() & (self.df["bid"] > 0)]
        return float(d.iloc[(d["delta"] - target).abs().argsort()].iloc[0]["strike"])

    def move(self) -> float:
        """One standard deviation of the forward by expiry, as the options price it."""
        return self.forward * self.atm_iv * math.sqrt(self.t)


INDEX_NAMES = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK", "FINNIFTY": "NIFTY FINANCIAL SERVICES", "MIDCPNIFTY": "NIFTY MIDCAP SELECT", "NIFTYNXT50": "NIFTY NEXT 50"}


def closes(symbol: str, days: int = 400) -> list[tuple[str, float]]:
    """The underlying's daily closes from NSE, live: the index, or the stock's EQ series; kept an hour."""
    start, end = date.today() - timedelta(days=days), date.today()
    if symbol in INDEX_NAMES:
        rows = _live(f"closes_{symbol}", 1, lambda n: n.fetch_historical_index_data(INDEX_NAMES[symbol], start, end))
        rows = rows.get("price", rows) if isinstance(rows, dict) else rows
        got = [(datetime.strptime(r["EOD_TIMESTAMP"], "%d-%b-%Y").date().isoformat(), float(r["EOD_CLOSE_INDEX_VAL"])) for r in rows if r.get("EOD_CLOSE_INDEX_VAL")]
    else:
        rows = _live(f"closes_{symbol}", 1, lambda n: n.fetch_equity_historical_data(symbol, start, end))
        got = [(datetime.strptime(r["mtimestamp"], "%d-%b-%Y").date().isoformat(), float(r["chClosingPrice"])) for r in rows if r.get("chSeries") == "EQ" and r.get("chClosingPrice")]
    return sorted(dict(got).items())


def realised(symbol: str, days: int) -> float | None:
    """Volatility the underlying really had over the last `days` trading days, a year, from NSE's daily closes (the database's if NSE does not answer)."""
    try:
        c = np.array([v for _, v in closes(symbol)][-(days + 1):], dtype=float)
    except Exception:  # noqa: BLE001
        c = np.array([])
    if len(c) < days // 2:
        t = PROXY.get(symbol, symbol)
        try:
            with app.connect() as con:
                r = con.execute("""SELECT adj_close FROM (SELECT date, max(adj_close) AS adj_close FROM daily_prices_adjusted WHERE ticker = ? AND adj_close > 0
                    GROUP BY date ORDER BY date DESC LIMIT ?) ORDER BY date""", [t, days + 1]).fetchall()
        except Exception:  # noqa: BLE001
            return None
        c = np.array([x[0] for x in r], dtype=float)
    if len(c) < days // 2:
        return None
    lr = np.diff(np.log(c))
    lr = lr[np.abs(lr) < 0.4]  # a split or bonus, not a move
    return float(lr.std(ddof=1) * math.sqrt(252))


def market() -> str:
    """NSE's own word on the market: open, or closed since when."""
    try:
        st = _live("status", 1 / 60, lambda n: n.status())
        cm = next((x for x in st if x.get("market") == "Capital Market"), None)
        if cm:
            return f"market {cm.get('marketStatus', '').lower()} ({cm.get('tradeDate', '')})"
    except Exception:  # noqa: BLE001
        pass
    return ""


def vix_year() -> tuple[float, float, float] | None:
    """India VIX now, its rank and its percentile over a year."""
    p = _cache("vix_year")
    if p.exists() and time.time() - p.stat().st_mtime < 3600:
        rows = json.loads(p.read_text(encoding="utf-8"))
    else:
        n = _nse()
        try:
            rows = n.fetch_historical_vix_data(from_date=date.today() - timedelta(days=365), to_date=date.today())
        finally:
            try:
                n.exit()
            except Exception:  # noqa: BLE001
                pass
        p.write_text(json.dumps(rows, default=str), encoding="utf-8")
    vals = [float(x.get("EOD_CLOSE_INDEX_VAL") or x.get("CLOSE") or 0) for x in rows]
    vals = [v for v in vals if v > 0]
    if len(vals) < 20:
        return None
    now, lo, hi = vals[-1] if rows and str(rows[-1].get("EOD_TIMESTAMP", "")) >= str(rows[0].get("EOD_TIMESTAMP", "")) else vals[0], min(vals), max(vals)
    return now, (now - lo) / (hi - lo) * 100 if hi > lo else 50.0, sum(v < now for v in vals) / len(vals) * 100


def max_pain(c: Chain) -> float:
    """The expiry price at which option buyers together would get the least."""
    ks = c.strikes()
    oi = c.df.pivot_table(index="strike", columns="kind", values="oi", aggfunc="sum").fillna(0)
    best, at = None, ks[0]
    for s in ks:
        paid = sum(oi.loc[k].get("CE", 0) * max(0, s - k) + oi.loc[k].get("PE", 0) * max(0, k - s) for k in oi.index)
        if best is None or paid < best:
            best, at = paid, s
    return at


# --------------------------------------------------------------------------- charges (NSE, from 1 Oct 2024; brokerage of a discount broker)
def charges(legs: list[dict], lot: int, lots: int, brokerage: float = 20.0) -> float:
    """What it costs to open the trade and close it once, in ₹: brokerage, STT on sold premium, NSE's charge, SEBI's fee, stamp duty, GST."""
    total = 0.0
    for leg in legs:
        prem = abs(leg["qty"]) * lots * lot * leg["fill"]
        sold = prem if leg["qty"] < 0 else 0
        bought = prem if leg["qty"] > 0 else 0
        turnover = prem * 2  # in and out, roughly at the same premium
        stt = 0.001 * (sold + bought)  # sold now, or sold when closed
        exch = 0.0003503 * turnover
        sebi = 10 / 1e7 * turnover
        stamp = 0.00003 * (bought + sold)
        brk = brokerage * 2
        total += brk + stt + exch + sebi + stamp + 0.18 * (brk + exch + sebi)
    return total


# --------------------------------------------------------------------------- strategies
PRESETS = {  # name: (view, what it is)
    "long-call": ("bullish", "buy a call near the money: a big rise pays, time costs every day"),
    "long-put": ("bearish", "buy a put near the money: a big fall pays, time costs every day"),
    "bull-call-spread": ("bullish", "buy a call near the money, sell one higher: a rise to the upper strike pays, the loss is capped"),
    "bear-put-spread": ("bearish", "buy a put near the money, sell one lower"),
    "bull-put-spread": ("bullish", "sell a put below the money, buy one lower: earns if it stays above, the loss is capped"),
    "bear-call-spread": ("bearish", "sell a call above the money, buy one higher"),
    "long-straddle": ("volatile", "buy the call and the put at the money: a big move either way pays"),
    "long-strangle": ("volatile", "buy a call and a put out of the money: cheaper, needs a bigger move"),
    "short-straddle": ("neutral", "sell the call and the put at the money: earns if it stays still; the loss has no limit"),
    "short-strangle": ("neutral", "sell a call and a put about one standard deviation out; the loss has no limit"),
    "iron-condor": ("neutral", "a short strangle with wings bought further out: the loss is capped"),
    "iron-fly": ("neutral", "sell the straddle, buy wings: more premium than a condor, a narrower range"),
    "call-butterfly": ("neutral", "buy one call below, sell two at the money, buy one above: cheap, pays most if it ends at the middle"),
}


def preset(c: Chain, name: str) -> list[dict]:
    """The legs of a preset on this chain: (qty in lots, kind, strike); + buys, - sells."""
    ks, atm = c.strikes(), c.atm
    i = ks.index(atm)
    step = ks[min(i + 1, len(ks) - 1)] - atm or 50
    up = lambda n: ks[min(i + n, len(ks) - 1)]  # noqa: E731
    dn = lambda n: ks[max(i - n, 0)]  # noqa: E731
    sc, sp = c.by_delta("CE", 0.16), c.by_delta("PE", -0.16)
    wing = max(2, round(c.move() * 0.5 / step))
    legs = {
        "long-call": [(1, "CE", atm)], "long-put": [(1, "PE", atm)],
        "bull-call-spread": [(1, "CE", atm), (-1, "CE", c.by_delta("CE", 0.30))],
        "bear-put-spread": [(1, "PE", atm), (-1, "PE", c.by_delta("PE", -0.30))],
        "bull-put-spread": [(-1, "PE", c.by_delta("PE", -0.30)), (1, "PE", c.by_delta("PE", -0.12))],
        "bear-call-spread": [(-1, "CE", c.by_delta("CE", 0.30)), (1, "CE", c.by_delta("CE", 0.12))],
        "long-straddle": [(1, "CE", atm), (1, "PE", atm)], "long-strangle": [(1, "CE", c.by_delta("CE", 0.25)), (1, "PE", c.by_delta("PE", -0.25))],
        "short-straddle": [(-1, "CE", atm), (-1, "PE", atm)], "short-strangle": [(-1, "CE", sc), (-1, "PE", sp)],
        "iron-condor": [(-1, "CE", sc), (1, "CE", ks[min(ks.index(sc) + wing, len(ks) - 1)]), (-1, "PE", sp), (1, "PE", ks[max(ks.index(sp) - wing, 0)])],
        "iron-fly": [(-1, "CE", atm), (-1, "PE", atm), (1, "CE", up(wing * 2)), (1, "PE", dn(wing * 2))],
        "call-butterfly": [(1, "CE", dn(wing)), (-2, "CE", atm), (1, "CE", up(wing))],
    }[name]
    return [{"qty": q, "kind": k, "strike": s} for q, k, s in legs]


def parse_legs(text: str) -> list[dict]:
    """+1 CE 25300 -2 PE 25000: lots, kind, strike."""
    legs = []
    for q, k, s in re.findall(r"([+-]?\d+)\s*(CE|PE|C|P)\s*(\d+(?:\.\d+)?)", text.upper()):
        legs.append({"qty": int(q), "kind": "CE" if k.startswith("C") else "PE", "strike": float(s)})
    if not legs:
        raise app.Stop("Legs such as: +1 CE 25300 -1 CE 25500 (lots, CE or PE, strike; + buys, - sells).")
    return legs


def evaluate(c: Chain, legs: list[dict], lots: int = 1, vol: float | None = None) -> dict:
    """Everything about a trade: fills at bid and ask, charges, payoff, breakevens, chance of profit, value on average, Greeks."""
    lot = c.lot
    for leg in legs:
        r = c.row(leg["strike"], leg["kind"])
        if not r:
            raise app.Stop(f"No {leg['kind']} at {leg['strike']:g} in the {c.expiry:%d %b} chain.")
        leg["fill"] = (r["ask"] or r["ltp"]) if leg["qty"] > 0 else (r["bid"] or r["ltp"])  # what you would really get
        leg["mid"] = r["mid"]
        leg["iv"] = r["iv"] or c.atm_iv
        leg["row"] = r
    units = lot * lots
    premium = sum(-leg["qty"] * leg["fill"] for leg in legs) * units  # + received, - paid
    slippage = sum(abs(leg["qty"]) * abs(leg["fill"] - leg["mid"]) for leg in legs) * units
    cost = charges(legs, lot, lots)
    sigma = vol or c.atm_iv
    # the price at expiry: lognormal around the forward, with the volatility the options price in (or the one given)
    z = np.linspace(-6, 6, 4001)
    s_t = c.forward * np.exp(-0.5 * sigma ** 2 * c.t + sigma * math.sqrt(c.t) * z)
    w = norm.pdf(z)
    w /= w.sum()

    def at_expiry(s):
        s = np.asarray(s, dtype=float)
        v = sum(leg["qty"] * (np.maximum(s - leg["strike"], 0) if leg["kind"] == "CE" else np.maximum(leg["strike"] - s, 0)) for leg in legs)
        return v * units + premium - cost

    pl = at_expiry(s_t)
    grid = np.linspace(c.forward * math.exp(-4.5 * c.atm_iv * math.sqrt(c.t)), c.forward * math.exp(4.5 * c.atm_iv * math.sqrt(c.t)), 3001)
    g = at_expiry(grid)
    calls = sum(leg["qty"] for leg in legs if leg["kind"] == "CE")
    puts = sum(leg["qty"] for leg in legs if leg["kind"] == "PE")
    at0 = float(at_expiry([0.0])[0])  # the price going to nothing
    top = math.inf if calls > 0 else max(float(g.max()), at0)
    bottom = -math.inf if calls < 0 else min(float(g.min()), at0)
    breakevens = [float(grid[i] + (grid[i + 1] - grid[i]) * (-g[i]) / (g[i + 1] - g[i])) for i in range(len(g) - 1) if g[i] == 0 or g[i] * g[i + 1] < 0]
    net = {k: sum(leg["qty"] * (leg["row"][k] or 0) for leg in legs) * units for k in ("delta", "gamma", "theta", "vega")}
    return {"legs": legs, "lots": lots, "units": units, "premium": premium, "charges": cost, "slippage": slippage, "max_profit": top, "max_loss": bottom,
            "breakevens": breakevens, "pop": float(w[pl > 0].sum()), "ev": float((w * pl).sum()), "net": net, "at_expiry": at_expiry, "sigma": sigma,
            "touch_loss": float(w[pl < 0].sum())}


def chart(c: Chain, e: dict, width: int = 64, height: int = 14) -> list[Text]:
    """The profit and loss at expiry against the price at expiry, with the spot and one standard deviation marked."""
    lo, hi = c.forward - 2.5 * c.move(), c.forward + 2.5 * c.move()
    xs = np.linspace(lo, hi, width)
    ys = e["at_expiry"](xs)
    top, bot = max(ys.max(), 0), min(ys.min(), 0)
    span = (top - bot) or 1
    rows = []
    zero = round((top - 0) / span * (height - 1))
    at = [round((top - y) / span * (height - 1)) for y in ys]
    for r in range(height):
        level = top - r * span / (height - 1)
        line = Text()
        line.append(f"{app.num(round(level)):>12} ┤", "dim")
        for j, (x, y) in enumerate(zip(xs, ys)):
            near = [at[j - 1]] if j else []
            if at[j] == r:
                line.append("●", app.GAIN if y >= 0 else app.LOSS)
            elif near and min(near[0], at[j]) < r < max(near[0], at[j]):  # a steep stretch: join the dots
                line.append("│" if abs(near[0] - at[j]) > 1 else "·", app.GAIN if level >= 0 else app.LOSS)
            elif r == zero:
                line.append("─", "dim")
            elif abs(x - c.spot) < (hi - lo) / width / 2:
                line.append("│", app.LIME)
            else:
                line.append(" ")
        rows.append(line)
    axis = Text(" " * 14)
    marks = {0: lo, width // 4: c.forward - c.move(), width // 2: c.forward, 3 * width // 4: c.forward + c.move(), width - 8: hi}
    s = [" "] * width
    for at, v in marks.items():
        label = app.num(round(v))
        for j, ch in enumerate(label):
            if at + j < width:
                s[at + j] = ch
    axis.append("".join(s), "dim")
    rows.append(axis)
    rows.append(Text(f"{'':14}{'-1σ':>{width // 4 + 3}}{'forward':>{width // 4 + 4}}{'+1σ':>{width // 4 - 4}}   │ spot", "dim"))
    return rows


# --------------------------------------------------------------------------- screens
def _hdr(c: Chain) -> None:
    out = app.out
    days = c.t * 365
    out.print(Text.assemble((f"{c.symbol} options", f"bold {app.LIME}"), (f"   expiry {c.expiry:%d %b %Y} ({days:.1f} days)   spot {c.spot:,.2f}   forward {c.forward:,.2f}   "
                                                                            f"lot {c.lot}   NSE {c.stamp}   {market()}", "dim")))


def dashboard(symbol: str) -> None:
    out = app.out
    with out.status(f"Reading {symbol}'s option chains from NSE ..."):
        c = Chain(symbol)
        ex = expiries(symbol)[:4]
        term = []
        for d in ex:
            try:
                x = c if d == c.expiry else Chain(symbol, d)
                term.append((d, x.atm_iv, x))
            except Exception:  # noqa: BLE001
                pass
        rv20, rv60 = realised(symbol, 20), realised(symbol, 60)
        vix = None
        if symbol in INDICES:
            try:
                vix = vix_year()
            except Exception:  # noqa: BLE001
                vix = None
    _hdr(c)
    oi = c.df.pivot_table(index="strike", columns="kind", values="oi", aggfunc="sum").fillna(0)
    doi = c.df.pivot_table(index="strike", columns="kind", values="doi", aggfunc="sum").fillna(0)
    vol = c.df.pivot_table(index="strike", columns="kind", values="volume", aggfunc="sum").fillna(0)
    pcr = oi.get("PE", pd.Series(dtype=float)).sum() / max(1, oi.get("CE", pd.Series(dtype=float)).sum())
    pcr_v = vol.get("PE", pd.Series(dtype=float)).sum() / max(1, vol.get("CE", pd.Series(dtype=float)).sum())
    pain = max_pain(c)
    cwall = float(oi["CE"].idxmax()) if "CE" in oi else None
    pwall = float(oi["PE"].idxmax()) if "PE" in oi else None
    skew = None
    try:
        p25, c25 = c.row(c.by_delta("PE", -0.25), "PE"), c.row(c.by_delta("CE", 0.25), "CE")
        skew = (p25["iv"] - c25["iv"]) * 100 if p25 and c25 and p25["iv"] and c25["iv"] else None
    except Exception:  # noqa: BLE001
        pass
    m = c.move()
    lines = [("Expected move by expiry", f"±{m:,.0f} points (±{m / c.forward:.2%})", f"one standard deviation: {c.forward - m:,.0f} to {c.forward + m:,.0f}; about 2 in 3 expiries end inside"),
             ("ATM implied volatility", f"{c.atm_iv:.1%}", f"strike {c.atm:g}")]
    if rv20:
        rich = c.atm_iv / rv20
        lines.append(("Volatility it really had", f"{rv20:.1%} (20 days)" + (f", {rv60:.1%} (60)" if rv60 else ""),
                      ("options DEAR: they price more movement than there has been; sellers have the edge on average" if rich > 1.2 else
                       "options CHEAP: they price less movement than there has been; buyers have the better odds" if rich < 0.85 else "options fairly priced against the recent moves")
                      + f" (IV / realised {rich:.2f})"))
    if vix:
        lines.append(("India VIX", f"{vix[0]:.2f}", f"rank {vix[1]:.0f} and percentile {vix[2]:.0f} of its year: " + ("high" if vix[2] > 70 else "low" if vix[2] < 30 else "middling")))
    if skew is not None:
        lines.append(("Skew, 25-delta put less call", f"{skew:+.1f} points", "puts dearer than calls: the market pays for protection against a fall" if skew > 1 else
                      "calls dearer: the market pays for a rise" if skew < -1 else "about even"))
    lines += [("Put-call ratio, open interest", f"{pcr:.2f}", "more puts written than calls: writers expect it to hold up" if pcr > 1.2 else "more calls written: writers expect a ceiling" if pcr < 0.8 else "balanced"),
              ("Put-call ratio, today's volume", f"{pcr_v:.2f}", ""),
              ("Max pain", f"{pain:,.0f}", f"{pain - c.spot:+,.0f} from spot: where option buyers would get the least at expiry"),
              ("Most call OI (a ceiling)", f"{cwall:,.0f}" if cwall else "–", f"{app.num(round(oi['CE'].max()))} contracts" if cwall else ""),
              ("Most put OI (a floor)", f"{pwall:,.0f}" if pwall else "–", f"{app.num(round(oi['PE'].max()))} contracts" if pwall else "")]
    out.print()
    t = Text()
    for k, v, note in lines:
        t.append(f"  {k:<32}", "bold")
        t.append(f"{v:<28} ", app.LIME)
        t.append(f"{note}\n", "dim")
    out.print(t, end="")

    if len(term) > 1:
        out.print()
        out.print(Text.assemble(("IV over the next expiries", f"bold {app.LIME}"), ("   rising with time is usual; a near expiry dearer than the far ones means the market fears something soon", "dim")))
        app.emit(app.grid(["Expiry", "Days", "ATM IV %", "Expected move ±", "Of the forward %"], [(f"{d:%d %b %Y}", round(x.t * 365, 1), round(iv * 100, 2), round(x.move()), round(x.move() / x.forward * 100, 2)) for d, iv, x in term])[1])

    out.print()
    out.print(Text.assemble(("Open interest today", f"bold {app.LIME}"), ("   the strikes where the most contracts were added or cut; writers add where they expect the price not to go", "dim")))
    moves = []
    for k in ("CE", "PE"):
        if k in doi:
            for s, v in doi[k].sort_values().items():
                moves.append((k, s, v))
    moves = sorted(moves, key=lambda x: -abs(x[2]))[:10]
    app.emit(app.grid(["Type", "Strike", "OI change", "OI now", "From spot"], [(k, f"{s:g}", round(v), round(oi.loc[s, k]), round(s - c.spot)) for k, s, v in moves])[1])
    out.print(Text("optdesk chain " + symbol + " · optdesk build " + symbol + " · optdesk ideas " + symbol + " --view neutral · optdesk backtest " + symbol, "dim"))


def chain(symbol: str, expiry: date | None = None, width: int = 12) -> None:
    with app.out.status(f"Reading {symbol}'s option chain from NSE ..."):
        c = Chain(symbol, expiry)
    _hdr(c)
    ks = c.strikes()
    i = ks.index(c.atm)
    rows = []
    for k in ks[max(0, i - width):i + width + 1]:
        ce, pe = c.row(k, "CE") or {}, c.row(k, "PE") or {}
        f = lambda r, key, n=2: round(r[key], n) if r.get(key) is not None and r.get(key) == r.get(key) else None  # noqa: E731
        rows.append((f(ce, "oi", 0), f(ce, "doi", 0), round(ce["iv"] * 100, 1) if ce.get("iv") else None, f(ce, "delta"), f(ce, "theta", 1), f(ce, "bid"), f(ce, "ask"),
                     ("▶ " if k == c.atm else "") + f"{k:g}",
                     f(pe, "bid"), f(pe, "ask"), f(pe, "theta", 1), f(pe, "delta"), round(pe["iv"] * 100, 1) if pe.get("iv") else None, f(pe, "doi", 0), f(pe, "oi", 0)))
    app.out.print(Text("Calls on the left, puts on the right; ▶ the strike nearest the forward. IV from the mid price; theta in ₹ a day for one unit.", "dim"))
    app.emit(app.grid(["OI", "OI chg", "IV", "Δ", "Θ", "Bid", "Ask", "Strike", "Bid ", "Ask ", "Θ ", "Δ ", "IV ", "OI chg ", "OI "], rows)[1])


def show_trade(c: Chain, name: str, e: dict, capital: float | None = None, risk: float = 0.02) -> None:
    out = app.out
    out.print()
    out.print(Text.assemble((name, f"bold {app.LIME}"), (f"   {e['lots']} lot{'s' if e['lots'] > 1 else ''} of {c.lot}; bought at the ask and sold at the bid, as a market order would fill", "dim")))
    app.emit(app.grid(["Leg", "Strike", "Fill ₹", "Mid ₹", "IV %", "Δ", "Θ ₹/day"],
                      [(f"{'Buy' if l['qty'] > 0 else 'Sell'} {abs(l['qty'])} {l['kind']}", f"{l['strike']:g}", round(l["fill"], 2), round(l["mid"], 2), round((l["iv"] or 0) * 100, 1),
                        round(l["row"]["delta"] or 0, 2), round((l["row"]["theta"] or 0), 2)) for l in e["legs"]])[1])
    rs = lambda x: ("unlimited" if x == math.inf else "unlimited (keep a stop)" if x == -math.inf else f"₹{app.num(round(x))}")  # noqa: E731
    lines = [("Premium", f"₹{app.num(round(abs(e['premium'])))} {'received' if e['premium'] > 0 else 'paid'}", ""),
             ("Charges, in and out", f"₹{app.num(round(e['charges']))}", "brokerage ₹20 an order, STT, NSE, SEBI, stamp duty, GST"),
             ("Lost to the bid-ask spread", f"₹{app.num(round(e['slippage']))}", "against the mid price; limit orders can save part of it"),
             ("Most it can make", rs(e["max_profit"]), "at expiry"), ("Most it can lose", rs(e["max_loss"]), "at expiry"),
             ("Breakevens at expiry", ", ".join(f"{b:,.0f}" for b in e["breakevens"]) or "–", ""),
             ("Chance of profit at expiry", f"{e['pop']:.0%}", f"if the price moves as the options price in ({e['sigma']:.1%} a year)"),
             ("Value on average", f"₹{app.num(round(e['ev']))}", "if it moves as priced; below 0 by the costs: an edge needs a view the market lacks"),
             ("Net delta", f"{e['net']['delta']:+,.1f}", f"₹{e['net']['delta']:+,.0f} for a 1-point rise"),
             ("Net theta", f"₹{e['net']['theta']:+,.0f} a day", "time decay: + earns as days pass"),
             ("Net vega", f"₹{e['net']['vega']:+,.0f}", "for 1 point more implied volatility"),
             ("Net gamma", f"{e['net']['gamma']:+,.2f}", "how fast delta changes")]
    t = Text()
    for k, v, note in lines:
        t.append(f"  {k:<28}", "bold")
        t.append(f"{v:<26}", app.GAIN if v.startswith("₹") and "-" not in v and k in ("Value on average",) else app.LIME)
        t.append(f"{note}\n", "dim")
    out.print(t, end="")
    out.print()
    for line in chart(c, e):
        out.print(line, soft_wrap=False)
    if capital:
        per_lot = -e["max_loss"] / e["lots"] if e["max_loss"] != -math.inf else 2.5 * c.move() * c.lot  # no cap: a 2.5 standard deviation move
        n = math.floor(capital * risk / per_lot) if per_lot > 0 else 0
        out.print(Text.assemble(("  Size: ", "bold"), (f"{n} lot{'s' if n != 1 else ''}", app.LIME),
                                (f" risk {risk:.0%} of ₹{app.num(round(capital))} = ₹{app.num(round(capital * risk))}; each lot can lose ₹{app.num(round(per_lot))}"
                                 + (" (taken as a 2.5σ move, the loss has no cap)" if e["max_loss"] == -math.inf else ""), "dim")))
    if e["max_loss"] == -math.inf:
        out.print(Text("  This trade can lose more than any amount you set aside: the broker blocks margin (SPAN and exposure) for it, often ₹1 lakh or more a lot.", "#d8c39a"))


def build(symbol: str, a) -> None:
    from . import shell

    with app.out.status(f"Reading {symbol}'s option chain from NSE ..."):
        c = Chain(symbol, _expiry(symbol, a.expiry))
    _hdr(c)
    if a.legs:
        legs, name = parse_legs(" ".join(a.legs)), "Your trade"
    elif a.strategy:
        legs, name = preset(c, a.strategy), a.strategy.replace("-", " ").capitalize()
    else:
        names = list(PRESETS)
        n = shell.choose(*(f"{k:<18} {v[0]:<9} {v[1][:95]}" for k, v in PRESETS.items()), "Your own legs")
        if n == len(names) + 1:
            legs, name = parse_legs(shell.ask("Legs, such as +1 CE 25300 -1 CE 25500")), "Your trade"
        else:
            legs, name = preset(c, names[n - 1]), names[n - 1].replace("-", " ").capitalize()
    lots = a.lots or 1
    e = evaluate(c, legs, lots)
    show_trade(c, name, e, a.capital, a.risk / 100)
    if sys.stdin.isatty() and shell.ask("Try it on paper with dummy money? (y/N)", "", shell.yes_no, enter="Enter for no").lower() in ("y", "yes"):
        from . import paper

        paper.open_trade(c, name, legs, lots, ask=False)


def ideas(symbol: str, view: str, a) -> None:
    with app.out.status(f"Reading {symbol}'s option chain from NSE ..."):
        c = Chain(symbol, _expiry(symbol, a.expiry))
        rv = realised(symbol, 20)
    _hdr(c)
    fits = [k for k, v in PRESETS.items() if view in (v[0], "all")]
    rows = []
    for k in fits:
        try:
            e = evaluate(c, preset(c, k), 1)
            e2 = evaluate(c, preset(c, k), 1, vol=rv) if rv else None
        except Exception:  # noqa: BLE001
            continue
        rs = lambda x: "no limit" if abs(x) == math.inf else round(x)  # noqa: E731
        rows.append((k, " ".join(f"{'+' if l['qty'] > 0 else ''}{l['qty']}{l['kind'][0]}{l['strike']:g}" for l in e["legs"]), rs(e["max_profit"]), rs(e["max_loss"]),
                     round(e["pop"] * 100), round(e["ev"]), round(e2["ev"]) if e2 else None, round(e["net"]["theta"]), round(e["net"]["vega"])))
    app.out.print()
    app.out.print(Text.assemble(("Every strategy" if view == "all" else f"Strategies for a {view} view", f"bold {app.LIME}"), ("   one lot each, filled at the bid and ask, after charges", "dim")))
    app.emit(app.grid(["Strategy", "Legs", "Max profit ₹", "Max loss ₹", "Chance %", "Avg at IV ₹", "Avg at realised ₹", "Theta ₹/day", "Vega ₹"], rows)[1])
    app.out.print(Text(f"Avg at IV: the average outcome if the price moves as the options price in ({c.atm_iv:.1%}); it is below 0 by the costs. Avg at realised: if it "
                       f"moves as it did over the last 20 days ({rv:.1%})" if rv else "Avg at realised: no price history of the underlying to measure it.", "dim"))
    app.out.print(Text("A high chance of profit with no limit on the loss is the trade that most often ruins accounts: many small wins, then one large loss. "
                       "Look at the max loss before the chance.", "#d8c39a"))


# --------------------------------------------------------------------------- backtest on the daily files
def option_history(symbol: str, months: int) -> pd.DataFrame:
    """Every day's closing price of every option of `symbol` over the last `months`, from NSE live: a month at a time, calls and puts apart.
    A month that is over is kept for good; this month for an hour."""
    inst = "optidx" if symbol in INDEX_NAMES else "optstk"
    today = date.today()
    frames = []
    first = (today.replace(day=1) - timedelta(days=31 * months)).replace(day=1)
    m = first
    while m <= today:
        nxt = (m + timedelta(days=32)).replace(day=1)
        end = min(nxt - timedelta(days=1), today)
        for kind in ("ce", "pe"):
            done = nxt <= today
            rows = _live(f"hist_{symbol}_{m:%Y%m}_{kind}", 24 * 3650 if done else 1,
                         lambda n, m=m, end=end, kind=kind: n.fetch_historical_fno_data(symbol, inst, m, end, option_type=kind))
            if rows:
                frames.append(pd.DataFrame(rows))
        m = nxt
    if not frames:
        return pd.DataFrame()
    h = pd.concat(frames, ignore_index=True)
    df = pd.DataFrame({"date": pd.to_datetime(h["FH_TIMESTAMP"], format="%d-%b-%Y").dt.date, "expiry": pd.to_datetime(h["FH_EXPIRY_DT"], format="%d-%b-%Y").dt.date,
                       "kind": h["FH_OPTION_TYPE"].str.upper(), "strike": h["FH_STRIKE_PRICE"].astype(float), "close": pd.to_numeric(h["FH_CLOSING_PRICE"], errors="coerce"),
                       "settle": pd.to_numeric(h["FH_SETTLE_PRICE"], errors="coerce"), "oi": pd.to_numeric(h["FH_OPEN_INT"], errors="coerce"),
                       "lot": pd.to_numeric(h["FH_MARKET_LOT"], errors="coerce"), "underlying": pd.to_numeric(h["FH_UNDERLYING_VALUE"], errors="coerce")})
    return df[df["close"] > 0].drop_duplicates(["date", "expiry", "kind", "strike"])


def backtest(symbol: str, strategy: str, dte: int, lots: int = 1, months: int = 12) -> None:
    """The strategy opened at the close `dte` days before each expiry of the last `months`, held to expiry, after charges; NSE's own daily prices."""
    out = app.out
    with out.status(f"Reading {months} months of {symbol} option prices from NSE (the first time takes a minute; then they are kept) ..."):
        try:
            df = option_history(symbol, months)
        except Exception as e:  # noqa: BLE001
            app.note(f"NSE's option history did not answer ({type(e).__name__}); using the database's.")
            df = pd.DataFrame()
    if df.empty:
        with app.connect() as con:
            df = con.execute("""SELECT date, expiry, kind, strike, close, settle, oi, lot FROM options WHERE symbol = ? AND close > 0""", [symbol]).df()
    if df.empty:
        raise app.Stop(f"No past {symbol} options from NSE or in the database.")
    lot = lot_size(symbol)
    df["date"], df["expiry"] = pd.to_datetime(df["date"]).dt.date, pd.to_datetime(df["expiry"]).dt.date

    def parity(day: pd.DataFrame, value: str, t_: float) -> float | None:
        """The forward the options of one day and expiry trade on: K + (C - P) e^{rT}, the median near the money."""
        w = day.pivot_table(index="strike", columns="kind", values=value, aggfunc="first").dropna()
        if "CE" not in w or "PE" not in w or w.empty:
            return None
        f = w.index.to_series() + (w["CE"] - w["PE"]) * math.exp(R * t_)
        k0 = (w["CE"] - w["PE"]).abs().idxmin()
        near = f.iloc[(w.index.to_series() - k0).abs().argsort()[:3]]
        return float(near.median())

    results = []
    for exp in sorted(df["expiry"].unique()):
        if exp >= date.today():
            continue
        last = df[(df["expiry"] == exp) & (df["date"] == exp)]
        s_t = float(last["settle"].median()) if not last.empty and last["settle"].notna().any() else None  # NSE's settle of an option is the underlying's settlement price
        days = sorted(df[df["expiry"] == exp]["date"].unique())
        entry = [d for d in days if (exp - d).days >= dte]
        if s_t is None or not entry:
            continue
        d0 = entry[-1]
        day = df[(df["expiry"] == exp) & (df["date"] == d0)]
        t = years(exp, datetime(d0.year, d0.month, d0.day, *CLOSE))
        f0 = parity(day, "close", t)
        if f0 is None:
            continue
        ks = sorted(day["strike"].unique())
        atm = min(ks, key=lambda k: abs(k - f0))
        quotes = {(r.kind, r.strike): r.close for r in day.itertuples()}
        t = years(exp, datetime(d0.year, d0.month, d0.day, *CLOSE))

        def iv_of(k, kind):
            return implied(quotes.get((kind, k)), f0, k, t, kind)

        def by_delta(kind, target):
            best, at = None, None
            for k in ks:
                v = iv_of(k, kind)
                if v:
                    dlt = greeks(f0, k, t, v, kind)["delta"]
                    if best is None or abs(dlt - target) < best:
                        best, at = abs(dlt - target), k
            return at

        try:
            sc, sp = by_delta("CE", 0.16), by_delta("PE", -0.16)
            i = ks.index(atm)
            wing = 2
            legs = {"short-straddle": [(-1, "CE", atm), (-1, "PE", atm)], "long-straddle": [(1, "CE", atm), (1, "PE", atm)],
                    "short-strangle": [(-1, "CE", sc), (-1, "PE", sp)], "long-call": [(1, "CE", atm)], "long-put": [(1, "PE", atm)],
                    "iron-condor": [(-1, "CE", sc), (1, "CE", ks[min(ks.index(sc) + wing, len(ks) - 1)]), (-1, "PE", sp), (1, "PE", ks[max(ks.index(sp) - wing, 0)])],
                    "bull-call-spread": [(1, "CE", atm), (-1, "CE", ks[min(i + 4, len(ks) - 1)])], "bear-put-spread": [(1, "PE", atm), (-1, "PE", ks[max(i - 4, 0)])]}[strategy]
        except (KeyError, ValueError, TypeError):
            raise app.Stop(f"backtest knows: short-straddle, long-straddle, short-strangle, iron-condor, long-call, long-put, bull-call-spread, bear-put-spread") from None
        if any((k, s) not in quotes for _, k, s in legs):
            continue
        legs_d = [{"qty": q, "kind": k, "strike": s, "fill": quotes[(k, s)]} for q, k, s in legs]
        pl = sum(l["qty"] * ((max(s_t - l["strike"], 0) if l["kind"] == "CE" else max(l["strike"] - s_t, 0)) - l["fill"]) for l in legs_d) * lot * lots
        pl -= charges(legs_d, lot, lots)
        results.append((exp, d0, f0, s_t, " ".join(f"{'+' if q > 0 else ''}{q}{k[0]}{s:g}" for q, k, s in legs), round(pl)))
    if not results:
        raise app.Stop(f"No past expiry of {symbol} has the days needed ({dte} days before, and the expiry day). Try a smaller --dte or more --months.")
    pls = np.array([r[5] for r in results], dtype=float)
    eq = np.cumsum(pls)
    dd = float((eq - np.maximum.accumulate(np.concatenate([[0], eq]))[1:]).min())
    out.print(Text.assemble((f"Backtest: {strategy} on {symbol}", f"bold {app.LIME}"), (f"   opened at the close {dte} or more days before each expiry of the last {months} months, at NSE's closing prices, held to expiry; "
                                                                                       f"{lots} lot of {lot}; after charges", "dim")))
    app.emit(app.grid(["Expiry", "Opened", "Forward then", "Settled at", "Legs", "Profit ₹"], [(f"{a:%Y-%m-%d}", f"{b:%Y-%m-%d}", round(c_, 1), round(d, 1), e, p) for a, b, c_, d, e, p in results],
                      paint={"Profit ₹": lambda v: app.LOSS if str(v).startswith("-") else app.GAIN})[1])
    wins = (pls > 0).mean()
    t = Text()
    for k, v in (("Trades", f"{len(pls)}"), ("Won", f"{wins:.0%}"), ("Total", f"₹{app.num(round(pls.sum()))}"), ("Average", f"₹{app.num(round(pls.mean()))}"),
                 ("Best", f"₹{app.num(round(pls.max()))}"), ("Worst", f"₹{app.num(round(pls.min()))}"), ("Worst run down", f"₹{app.num(round(dd))}")):
        t.append(f"  {k:<16}", "bold")
        t.append(f"{v}\n", app.LIME)
    out.print(t, end="")
    out.print(Text(f"Closing prices, not the bid and ask, so real fills would be a little worse. {len(pls)} expiries is " + ("too few to judge a strategy: "
                   "try --months 24." if len(pls) < 30 else "enough to see its shape, not to promise the next one."), "dim"))


def _expiry(symbol: str, text: str | None) -> date | None:
    if not text:
        return None
    if re.fullmatch(r"\d+", text):
        ex = expiries(symbol)
        n = int(text)
        if not 1 <= n <= len(ex):
            raise app.Stop(f"{symbol} has {len(ex)} expiries: 1 to {len(ex)}.")
        return ex[n - 1]
    return datetime.strptime(text, "%Y-%m-%d").date()


def menu() -> list[str] | None:
    """What to open, when optdesk is typed alone."""
    from . import paper, shell

    app.out.print(Text("Options desk", f"bold {app.LIME}"))
    n = shell.choose("Dashboard: expected move, IV, VIX, skew, PCR, max pain, open interest", "Option chain with Greeks",
                     "Build a strategy: costs, odds, payoff", "Ideas for a view", "Backtest on past expiries",
                     "Paper trading: practise with dummy money")
    if n == 6:
        paper.show()
        return None
    shares = shell.portfolio_shares()
    symbol = shell.from_portfolio(shell.ask("Symbol (Enter for NIFTY): NIFTY, BANKNIFTY, FINNIFTY or a stock" + (", or a number above" if shares else ""), "").strip(), shares).upper() or "NIFTY"
    return [("dashboard", "chain", "build", "ideas", "backtest")[n - 1], symbol]


def run(a) -> None:
    words = [w for w in (a.what or [])]
    if words and words[0].lower() == "paper":
        from . import paper

        try:
            return paper.run(words[1:], a)
        except app.Stop:
            raise
        except Exception as e:  # noqa: BLE001
            raise app.Stop(f"NSE's option chain could not be read just now ({type(e).__name__}: {str(e)[:80]}). Try again in a minute.") from e
    if not words and not any((a.strategy, a.legs, a.view)):
        words = menu()
        if not words:
            return None
    sub = words[0].lower() if words and words[0].lower() in ("chain", "build", "ideas", "backtest", "dashboard") else "dashboard"
    rest = words[1:] if words and words[0].lower() == sub else words
    symbol = (rest[0] if rest else "NIFTY").upper()
    symbol = {"BANK": "BANKNIFTY", "NIFTYBANK": "BANKNIFTY", "FIN": "FINNIFTY", "MIDCAP": "MIDCPNIFTY"}.get(symbol, symbol)
    try:
        if sub == "dashboard":
            dashboard(symbol)
        elif sub == "chain":
            chain(symbol, _expiry(symbol, a.expiry))
        elif sub == "build":
            build(symbol, a)
        elif sub == "ideas":
            if not a.view and not words[2:]:
                from . import shell

                a.view = ("bullish", "bearish", "neutral", "volatile", "all")[shell.choose("Bullish", "Bearish", "Neutral: it stays in a range", "Volatile: a big move either way", "All") - 1]
            ideas(symbol, (a.view or "neutral").lower(), a)
        elif sub == "backtest":
            if not a.strategy and sys.stdin.isatty():
                from . import shell

                can = ["short-straddle", "short-strangle", "iron-condor", "long-straddle", "long-call", "long-put", "bull-call-spread", "bear-put-spread"]
                a.strategy = can[shell.choose(*(f"{k:<18} {PRESETS[k][1][:90]}" for k in can)) - 1]
            backtest(symbol, a.strategy or "short-straddle", a.dte, a.lots or 1, a.months)
    except app.Stop:
        raise
    except Exception as e:  # noqa: BLE001
        raise app.Stop(f"NSE's option chain could not be read just now ({type(e).__name__}: {str(e)[:80]}). Try again in a minute.") from e
    app.out.print(Text("For study, not investment advice. delta places no orders. Options can lose more than they look like they can: size every trade for its "
                       "worst case.", "dim"))
