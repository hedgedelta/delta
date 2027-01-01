"""Strategy and backtest, numbers 45 to 49.

45 needs a strategy runner service. 46 and 48 point to what delta already does on dummy money (the Lab, the HFT replay, the paper
options account). 47 works: the charges of a trade from the versioned rates in rates/, never from numbers written in the code.
49 lists the factors delta's predictor really uses.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from rich.text import Text

from . import back, mode, screen, table, _out

RATES = Path(__file__).with_name("rates")


def rates(on: date | None = None) -> dict:
    """The newest rates file that has taken effect by `on`."""
    on = on or date.today()
    files = sorted(p for p in RATES.glob("*.json") if p.stem <= on.isoformat())
    if not files:
        raise FileNotFoundError(f"No rates file in {RATES} for {on}")
    return json.loads(files[-1].read_text(encoding="utf-8"))


def charges(segment: str, buy_value: float, sell_value: float, brokerage: float = 0.0, r: dict | None = None) -> dict:
    """Every charge of a round trip in rupees, from the rates file."""
    r = r or rates()
    s = r["segments"][segment]
    turnover = buy_value + sell_value
    stt = buy_value * s["stt_buy_pct"] / 100 + sell_value * s["stt_sell_pct"] / 100
    exchange = turnover * s["exchange_pct"] / 100
    sebi = turnover * r["sebi_per_crore"] / 1e7
    stamp = buy_value * s["stamp_buy_pct"] / 100
    gst = (brokerage + exchange + sebi) * r["gst_pct"] / 100
    total = stt + exchange + sebi + stamp + gst + brokerage
    margin = buy_value * s["margin_pct"] / 100 if s.get("margin_pct") is not None else None
    return {"STT": stt, "Exchange": exchange, "SEBI fee": sebi, "Stamp duty": stamp, "GST": gst, "Brokerage": brokerage, "Total": total, "Margin": margin}


def runner(wait: bool = True) -> None:
    """45."""
    screen(45, "Strategy runner", [("Service", "a strategy runner process, outside delta, that sends to the OMS"), ("Config key", "oms.url"), ("Config key", "mode")],
           f"not connected; mode {mode()}", ["Strategies are written and tested in the Lab (31) and replayed in 38; running them live needs the runner."], wait=wait)


def backtest(wait: bool = True) -> None:
    """46."""
    screen(46, "Backtest & replay", [("Here", "31 HedgeDelta Research, the Lab: the whole predictor, trained and backtested on delta's data"),
                                    ("Here", "38 Microstructure / Depth: replays a recorded order book, look by look"), ("Table", "returns, daily_prices_adjusted, hft.duckdb")],
           "ready in 31 and 38", ["A backtest engine for a strategy runner (45) is not connected."], wait=wait)


def costs(text: str = "", wait: bool = True) -> None:
    """47. 47 delivery 100000 101000 20: segment, buy value, sell value, brokerage."""
    app = _out()
    r = rates()
    words = text.split()
    app.out.print()
    app.out.print(Text.assemble(("47  Cost / STT / Margin sim", f"bold {app.LIME}"), (f"   rates of {r['version']}, from {RATES / (r['version'] + '.json')}", "dim")))
    segs = r["segments"]
    if len(words) >= 3 and words[0] in segs:
        seg, buy, sell = words[0], float(words[1]), float(words[2])
        brok = float(words[3]) if len(words) > 3 else 0.0
    else:
        from .. import shell
        import sys

        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            app.out.print(Text("47 delivery 100000 101000 20: segment (" + ", ".join(segs) + "), buy value, sell value, brokerage in ₹.", "dim"))
            return
        try:
            seg = shell.ask("Segment: " + ", ".join(segs), "delivery")
            if seg not in segs:
                raise app.Stop("Segment: one of " + ", ".join(segs) + ".")
            buy = float(shell.ask("Buy value ₹ (for options, the premium paid)", "100000"))
            sell = float(shell.ask("Sell value ₹", str(buy)))
            brok = float(shell.ask("Brokerage for both sides ₹", "0"))
        except shell.Back:
            return
        except ValueError:
            raise app.Stop("Type amounts as numbers, such as 100000.") from None
    c = charges(seg, buy, sell, brok, r)
    s = segs[seg]
    table(["Charge", "₹", "Rate"], [("STT", round(c["STT"], 2), f"buy {s['stt_buy_pct']}%, sell {s['stt_sell_pct']}%"),
                                    ("Exchange", round(c["Exchange"], 2), f"{s['exchange_pct']}% of turnover"), ("SEBI fee", round(c["SEBI fee"], 2), f"₹{r['sebi_per_crore']:g} a crore"),
                                    ("Stamp duty", round(c["Stamp duty"], 2), f"{s['stamp_buy_pct']}% of the buy"), ("GST", round(c["GST"], 2), f"{r['gst_pct']:g}% of brokerage, exchange, SEBI"),
                                    ("Brokerage", round(brok, 2), "yours"), ("Total", round(c["Total"], 2), f"{c['Total'] / (buy + sell) * 100:.4f}% of turnover" if buy + sell else ""),
                                    ("Profit after charges", round(sell - buy - c["Total"], 2), ""),
                                    ("Margin", round(c["Margin"], 2) if c["Margin"] is not None else "–", f"{s['margin_pct']}% of the buy" if s.get("margin_pct") is not None else "SPAN file needed")])
    app.out.print(Text(r["margin_note"], "dim"))
    if wait:
        back()


def paper(wait: bool = True) -> None:
    """48."""
    screen(48, "Paper trade / Mock session", [("Here", "optdesk paper: an options account with dummy money on live NSE prices"),
                                             ("Here", "38 Microstructure / Depth: strategies on the live order book with dummy money"), ("Here", "36 Portfolio: portfolios with dummy money")],
           "ready, dummy money only", ["A mock session against the OMS (45, 39) needs the OMS service."], wait=wait)


def factors(wait: bool = True) -> None:
    """49. The inputs of delta's predictor, and the ideas from the papers it tests."""
    from ..research import folio, machine

    app = _out()
    app.out.print()
    app.out.print(Text.assemble(("49  Factor & signal library", f"bold {app.LIME}"), ("   what delta's predictor reads; open 31 and the Lab to change them", "dim")))
    table(["Factor", "Column", "What it is"], [(a, b, c) for a, b, c in machine.INPUTS])
    app.out.print(Text("Ideas from the papers, tested on Indian shares in 31: " + ", ".join(x[1] for x in folio.IDEAS) + ".", "dim"))
    if wait:
        back()
