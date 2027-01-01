"""Deterministic valuation: DCF, WACC and terminal value, worked out in Python from delta's tables.

Nothing here is guessed by a language model. A model may write the read-only SQL that finds the figures, and explain the
answer; every number is computed below, and every answer carries the tables, the rows' dates, the assumptions and the
formulas it used, so it can be checked by hand.

Point in time: from_db() uses only filings filed on or before `as_of`, and the last close on or before it.
Free cash flow: the filings delta reads carry operating and investing cash flow but not capital spending on its own, so
free cash flow is taken as operating cash flow less depreciation (depreciation standing in for the spending that keeps the
business as it is). This is an assumption, printed with the answer.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


FORMULAS = {
    "cost of equity": "Ke = risk-free + beta x equity risk premium",
    "wacc": "WACC = E/(D+E) x Ke + D/(D+E) x Kd x (1 - tax)",
    "projection": "FCF_t = FCF_0 x (1 + g)^t, t = 1..years",
    "terminal value": "TV = FCF_n x (1 + g_terminal) / (WACC - g_terminal)",
    "enterprise value": "EV = sum of FCF_t / (1 + WACC)^t + TV / (1 + WACC)^n",
    "equity value": "Equity = EV - debt + cash",
    "per share": "Value a share = Equity / shares",
}


def cost_of_equity(risk_free: float, beta: float, premium: float) -> float:
    return risk_free + beta * premium


def wacc(equity: float, debt: float, ke: float, kd: float, tax: float) -> float:
    if equity < 0 or debt < 0 or equity + debt <= 0:
        raise ValueError("equity and debt must be zero or more, and not both zero")
    v = equity + debt
    return equity / v * ke + debt / v * kd * (1 - tax)


def project(fcf0: float, growth: float, years: int) -> list[float]:
    return [fcf0 * (1 + growth) ** t for t in range(1, years + 1)]


def terminal_value(last_fcf: float, rate: float, g: float) -> float:
    if rate <= g:
        raise ValueError(f"the discount rate ({rate:.2%}) must be above terminal growth ({g:.2%})")
    return last_fcf * (1 + g) / (rate - g)


def discount(flows: list[float], rate: float) -> list[float]:
    return [f / (1 + rate) ** t for t, f in enumerate(flows, 1)]


@dataclass
class Answer:
    ticker: str
    as_of: date
    fcf0: float
    wacc: float
    flows: list[float]
    present: list[float]
    terminal: float
    terminal_present: float
    enterprise: float
    equity: float
    per_share: float | None
    price: float | None
    assumptions: dict
    sources: list[str] = field(default_factory=list)

    @property
    def upside(self) -> float | None:
        return None if not self.per_share or not self.price else self.per_share / self.price - 1


def dcf(fcf0: float, rate: float, growth: float, years: int, terminal_growth: float, debt: float = 0.0, cash: float = 0.0,
        shares: float | None = None) -> dict:
    """The whole DCF from its inputs; every step is returned."""
    flows = project(fcf0, growth, years)
    present = discount(flows, rate)
    tv = terminal_value(flows[-1], rate, terminal_growth)
    tv_p = tv / (1 + rate) ** years
    ev = sum(present) + tv_p
    eq = ev - debt + cash
    return {"flows": flows, "present": present, "terminal": tv, "terminal_present": tv_p, "enterprise": ev, "equity": eq,
            "per_share": eq / shares if shares else None}


DEFAULTS = {"risk_free": 0.068, "beta": 1.0, "premium": 0.06, "cost_of_debt": 0.09, "tax": 0.25, "growth": 0.08, "years": 5,
            "terminal_growth": 0.05}
WHY = {"risk_free": "about the 10-year G-Sec yield; 44 shows today's", "beta": "market average; change with --beta",
       "premium": "equity risk premium for India, a common assumption", "cost_of_debt": "pre-tax, an assumption",
       "tax": "India's corporate rate with surcharge, about 25%", "growth": "growth of free cash flow a year, an assumption",
       "years": "years projected", "terminal_growth": "a year after that, forever; must stay below WACC"}


def from_db(con, ticker: str, as_of: date | None = None, **over) -> Answer:
    """DCF of one company from financial_statements, companies and daily_prices, as delta knew them on `as_of`."""
    as_of = as_of or date.today()
    a = {**DEFAULTS, **{k: v for k, v in over.items() if v is not None}}
    row = con.execute("""SELECT period_end, filed_at, source_file, operating_cash_flow, depreciation, coalesce(borrowings_current, 0) + coalesce(borrowings_noncurrent, 0),
                                cash, paid_up_equity, nature FROM financial_statements
                         WHERE ticker = ? AND months = 12 AND operating_cash_flow IS NOT NULL AND filed_at <= ?
                         ORDER BY period_end DESC, nature = 'Consolidated' DESC LIMIT 1""", [ticker, as_of]).fetchone()
    if not row:
        raise LookupError(f"No yearly cash flow for {ticker} filed by {as_of}.")
    period, filed, src, ocf, dep, debt, cash, paid, nature = row
    fcf0 = ocf - (dep or 0)
    if fcf0 <= 0:
        raise ValueError(f"Free cash flow for {ticker} in the year to {period} is not positive ({fcf0 / 1e7:,.0f} crore); a DCF would mean nothing.")
    face = con.execute("SELECT face_value FROM companies WHERE ticker = ?", [ticker]).fetchone()
    shares = paid / face[0] if paid and face and face[0] else None
    px = con.execute("SELECT close, date FROM daily_prices WHERE ticker = ? AND date <= ? AND close > 0 ORDER BY date DESC LIMIT 1", [ticker, as_of]).fetchone()
    price = px[0] if px else None
    market = price * shares if price and shares else None
    ke = cost_of_equity(a["risk_free"], a["beta"], a["premium"])
    if a.get("wacc"):
        rate = a["wacc"]
    elif market:
        rate = wacc(market, debt or 0.0, ke, a["cost_of_debt"], a["tax"])
    else:
        rate = ke  # no market value to weigh debt against: equity's cost alone
    d = dcf(fcf0, rate, a["growth"], int(a["years"]), a["terminal_growth"], debt or 0.0, cash or 0.0, shares)
    sources = [f"financial_statements: {ticker}, {nature}, 12 months to {period}, filed {filed:%d %b %Y} ({src})",
               f"companies: face value {face[0] if face else '?'}",
               f"daily_prices: close {price} on {px[1]}" if px else "daily_prices: no close by then"]
    return Answer(ticker, as_of, fcf0, rate, d["flows"], d["present"], d["terminal"], d["terminal_present"], d["enterprise"], d["equity"],
                  d["per_share"], price, {**a, "cost of equity": ke, "debt": debt, "cash": cash, "shares": shares}, sources)


def show(a) -> None:
    """`value TCS`: the DCF on screen, with its sources, assumptions and formulas."""
    from rich.text import Text

    from . import app
    from .ats import table
    from .text import num

    app.need_db()
    words = a.ticker if isinstance(a.ticker, list) else [a.ticker]
    on = date.fromisoformat(a.on) if getattr(a, "on", None) else None
    over = {k: getattr(a, k, None) for k in ("growth", "terminal_growth", "beta", "wacc", "years")}
    over = {k: (v / 100 if v is not None and k not in ("beta", "years") else v) for k, v in over.items()}
    with app.connect() as con:
        ticker = app.resolve(con, " ".join(words))[0]
        try:
            r = from_db(con, ticker, on, **over)
        except (LookupError, ValueError) as e:
            app.out.print(Text(str(e), "#d8c39a"))
            return
    cr = 1e7
    app.out.print()
    app.out.print(Text.assemble((f"Value  {r.ticker}", f"bold {app.LIME}"), (f"   discounted cash flow, as known on {r.as_of:%d %b %Y}. Computed, not estimated by AI. Not advice.", "dim")))
    table(["Year", "Free cash flow ₹ cr", "Discounted ₹ cr"], [(t, round(f / cr), round(p / cr)) for t, (f, p) in enumerate(zip(r.flows, r.present), 1)]
          + [("Terminal", round(r.terminal / cr), round(r.terminal_present / cr))])
    line = [("Free cash flow, last year", f"₹{num(r.fcf0 / cr)} cr"), ("WACC", f"{r.wacc:.2%}"), ("Enterprise value", f"₹{num(r.enterprise / cr)} cr"),
            ("Debt, cash", f"₹{num((r.assumptions['debt'] or 0) / cr)} cr, ₹{num((r.assumptions['cash'] or 0) / cr)} cr"),
            ("Equity value", f"₹{num(r.equity / cr)} cr")]
    if r.per_share:
        line += [("Value a share", f"₹{r.per_share:,.2f}"), ("Last close", f"₹{r.price:,.2f}" if r.price else "–")]
        if r.upside is not None:
            line.append(("Difference", f"{r.upside:+.1%}"))
    for k, v in line:
        app.out.print(Text.assemble((f"  {k:<28}", "dim"), (v, "bold")))
    app.out.print(Text("Assumptions", "bold"))
    for k in DEFAULTS:
        v = r.assumptions[k]
        app.out.print(Text.assemble((f"  {k.replace('_', ' '):<28}", "dim"), (f"{v:.2%}" if isinstance(v, float) and k not in ("beta",) else str(v)), (f"   {WHY[k]}", "dim")))
    app.out.print(Text("  Free cash flow is operating cash flow less depreciation: filings here carry no capital spending line.", "dim"))
    app.out.print(Text("Sources", "bold"))
    for s in r.sources:
        app.out.print(Text("  " + s, "dim"))
    app.out.print(Text("Formulas", "bold"))
    for k, f in FORMULAS.items():
        app.out.print(Text(f"  {f}", "dim"))
    app.out.print(Text("  Change them: value TCS --growth 10 --terminal-growth 4 --beta 0.8 --wacc 11 --on 2024-06-30", "dim"))
