"""Investments: who owns a company, how much, and which way each is moving.

From the shareholding patterns the company files with the exchange every quarter (XBRL, on NSE):
  Who holds it      promoters, mutual funds, insurers, banks, foreign institutions (FPI), pension funds, AIFs, HNIs
                    (individuals with more than ₹2 lakh of shares at face value), retail, NRIs, companies ... with shares,
                    % and the change on the quarter before, and on a year before.
  Named holders     every holder with 1% or more, by name: shares, %, the change each quarter, roughly what was paid for
                    shares added (the average price of the quarter they were bought in), and the direction over the last
                    quarters: adding, trimming, steady, new, gone.
  Lately            what moved since the last pattern: block and bulk deals, insider and takeover disclosures, and the
                    mutual fund schemes delta reads monthly (see institutions).
No one can know who will buy or sell next: "direction" is what each did over the quarters, not a forecast. The first list is
ordered by size; "Who matters most" puts first the holders large enough to move the price and moving most."""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

import pandas as pd

log = logging.getLogger("hedgedelta.investments")
QUARTERS = 8

# kind of holder: the totals in the pattern that make it up
KINDS = [("Promoters", ["ShareholdingOfPromoterAndPromoterGroup"]),
         ("Mutual funds", ["MutualFundsOrUTI"]),
         ("Insurers", ["InsuranceCompanies"]),
         ("Banks", ["Banks"]),
         ("FPIs (foreign)", ["InstitutionsForeignPortfolioInvestorCategoryOne", "InstitutionsForeignPortfolioInvestorCategoryTwo", "ForeignPortfolioInvestor"]),
         ("Pension, PF", ["ProvidentFundsOrPensionFunds"]),
         ("AIFs", ["AlternativeInvestmentFunds"]),
         ("NBFCs, other finance", ["NBFCsRegisteredWithRBI", "OtherFinancialInstitutions"]),
         ("Sovereign funds", ["SovereignWealthFundsDomestic", "SovereignWealthFundsForeign"]),
         ("Government", ["CentralGovernmentOrPresidentOfIndia", "StateGovernmentsOrGovernors", "ShareholdingByCompaniesOrBodiesCorporateWhereCentralOrStateGovernmentIsPromoter"]),
         ("HNIs (over ₹2 lakh)", ["ResidentIndividualShareholdersHoldingNominalShareCapitalInExcessOfRsTwoLakh"]),
         ("Retail (to ₹2 lakh)", ["ResidentIndividualShareholdersHoldingNominalShareCapitalUpToRsTwoLakh"]),
         ("NRIs", ["NonResidentIndians"]),
         ("Companies", ["BodiesCorporate"]),
         ("Directors, relatives", ["DirectorsAndDirectorsRelatives"]),
         ("Foreign cos, FDI", ["ForeignCompanies", "ForeignDirectInvestment"])]
NAMED = {"MutualFundsOrUTI": "Mutual fund", "InsuranceCompanies": "Insurance", "Banks": "Bank", "OtherForeignShareholders": "Foreign",
         "DetailsOfSharesHeldByOtherInstitutionsForeign": "Foreign institution", "OthersIndianShareholders": "Promoter group",
         "OtherNonInstitutions": "Other", "AlternativeInvestmentFunds": "AIF", "ProvidentFundsOrPensionFunds": "Pension fund",
         "ForeignPortfolioInvestorCategoryOne": "FPI", "ForeignPortfolioInvestorCategoryTwo": "FPI", "BodiesCorporate": "Company",
         "ResidentIndividualShareholdersHoldingNominalShareCapitalInExcessOfRsTwoLakh": "HNI", "NonResidentIndians": "NRI",
         "IndividualsOrHinduUndividedFamily": "Promoter (person)", "ForeignCompanies": "Foreign company",
         "InstitutionsForeignPortfolioInvestorOne": "FPI", "InstitutionsForeignPortfolioInvestorTwo": "FPI", "InstitutionsForeign": "Foreign institution"}


PROMOTER_GROUPS = {"IndividualsOrHUF", "IndividualsOrHinduUndividedFamily", "OthersIndianShareholders", "CentralGovernmentOrStateGovernments",
                   "CentralGovernmentOrStateGovernment", "FinancialInstitutionsOrBanks", "NonResidentIndividualsOrForeignIndividuals",
                   "OtherForeignShareholders", "ForeignGovernment", "ForeignInstitutions", "ForeignPortfolioInvestor"}
MOST_PROMOTERS = 15


def promoters(p: dict) -> dict[str, tuple[str, float, float]]:
    """The promoters named in one pattern: plain name: (name, shares, %). Each one is named, whatever the size."""
    got: dict[str, list] = {}
    for g, who, shares, pct, _ in p["named"]:
        if g in PROMOTER_GROUPS and shares:
            x = got.setdefault(_plain(who), [who, 0.0, 0.0])
            x[1] += shares
            x[2] += (pct or 0) * 100
    return {k: tuple(v) for k, v in got.items()}


def promoter_block(qs: list) -> tuple[list[str], list[tuple]] | None:
    """The promoters, each (name, %, change on the quarter), set two or three across as the screen allows."""
    if not qs:
        return None
    from . import app

    now = promoters(qs[0][1])
    prev = promoters(qs[1][1]) if len(qs) > 1 else {}
    if not now:
        return None
    cells = []
    for k, (who, shares, pct) in sorted(now.items(), key=lambda x: -x[1][1]):
        b = prev.get(k)
        move = "new" if prev and not b else "–" if not b else "same" if b[1] == shares else ("+" if shares > b[1] else "") + f"{pct - b[2]:.2f}"
        cells.append((who[:34], round(pct, 2) if pct >= 0.005 else "<0.01", move))
    across = max(1, min(3, (app.out.width - 4) // 56, len(cells)))
    cols = []
    for i in range(across):
        pad = " " * i  # the same heading again, told apart for SQL
        cols += [pad + "Promoter", pad + "%", pad + "Qtr"]
    return cols, cells


def side_by_side(cells: list[tuple], across: int) -> list[tuple]:
    """Cells down the first column, then the next, as a newspaper reads."""
    down = -(-len(cells) // across)
    blank = ("", "", "")
    return [tuple(v for c in range(across) for v in (cells[c * down + r] if c * down + r < len(cells) else blank)) for r in range(down)]


def kind_of(group: str) -> str:
    g = re.sub(r"^DetailsOfSharesHeldBy", "", group)
    return NAMED.get(group) or NAMED.get(g) or re.sub(r"(?<!^)(?=[A-Z])", " ", g).lower()


def cache() -> Path:
    from . import app

    p = app.data() / "shareholding" / "xbrl"
    p.mkdir(parents=True, exist_ok=True)
    return p


def read_xbrl(raw: bytes) -> dict:
    """One shareholding pattern: {"kinds": {total: (shares, pct, holders)}, "named": [(group, name, shares, pct, note)], "total": shares}."""
    root = ET.fromstring(raw)
    facts: dict[str, dict[str, str]] = {}
    for el in root:
        ctx = el.get("contextRef")
        if ctx and el.text and el.text.strip():
            facts.setdefault(ctx, {})[el.tag.rsplit("}", 1)[-1]] = el.text.strip()
    num = lambda f, k: float(f[k]) if f.get(k) not in (None, "") and re.fullmatch(r"-?[\d.]+(e-?\d+)?", f[k]) else None  # noqa: E731
    kinds = {c[:-len("_ContextI")]: (num(f, "NumberOfShares"), num(f, "ShareholdingAsAPercentageOfTotalNumberOfShares"), num(f, "NumberOfShareholders"))
             for c, f in facts.items() if c.endswith("_ContextI")}
    named = []
    for c, f in facts.items():
        if "NameOfTheShareholder" not in f or not c.startswith("D_"):
            continue
        group = re.sub(r"_Context\d+$", "", c[2:])
        numbers = facts.get(c[2:], {})
        shares, pct = num(numbers, "NumberOfShares"), num(numbers, "ShareholdingAsAPercentageOfTotalNumberOfShares")
        if not shares:
            continue
        note = next((v for k, v in f.items() if k.startswith("CategoryOf")), "")
        named.append((group, " ".join(f["NameOfTheShareholder"].split()), shares, pct, note))
    total = (kinds.get("ShareholdingPattern") or (None,))[0]
    return {"kinds": kinds, "named": named, "total": total}


def pattern(url: str) -> dict | None:
    """A pattern, read once and kept."""
    import requests

    key = cache() / (re.sub(r"\W+", "_", url.rsplit("/", 1)[-1])[:120] + ".json")
    if key.exists():
        return json.loads(key.read_text(encoding="utf-8"))
    try:
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
        r.raise_for_status()
        got = read_xbrl(r.content)
    except Exception as e:  # noqa: BLE001 - that quarter is left out
        log.info("shareholding %s: %s", url, e)
        return None
    key.write_text(json.dumps(got), encoding="utf-8")
    return got


def quarters(symbol: str, most: int = QUARTERS) -> list[tuple[date, dict]]:
    """The last patterns of the company, newest first: (quarter end, pattern)."""
    from . import app

    have = [p for p in (app.data() / "shareholding" / "nse" / f"{symbol}.parquet", app.data() / "live" / "shareholding" / "nse" / f"{symbol}.parquet") if p.exists()]
    if not have:  # the download, or what was fetched live for one company
        return []
    df = pd.concat([pd.read_parquet(p) for p in have], ignore_index=True)
    df = df[df["xbrl"].fillna("").str.startswith("http")]
    df = df.assign(end=pd.to_datetime(df["date"], format="%d-%b-%Y", errors="coerce"),
                   sent=pd.to_datetime(df["submissionDate"], format="%d-%b-%Y", errors="coerce")).dropna(subset=["end"])
    df = df.sort_values(["end", "sent"]).drop_duplicates("end", keep="last").sort_values("end", ascending=False).head(most)  # a revised one wins
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(pattern, df["xbrl"]))
    return [(e.date(), g) for e, g in zip(df["end"], got) if g]


def _kind(p: dict, parts: list[str]) -> tuple[float, float, float] | None:
    have = [p["kinds"][k] for k in parts if k in p["kinds"] and p["kinds"][k][0] is not None]
    if not have:
        return None
    return sum(x[0] or 0 for x in have), sum(x[1] or 0 for x in have) * 100, sum(x[2] or 0 for x in have)


def _plain(name: str) -> str:
    s = re.sub(r"[^A-Z0-9 ]", " ", name.upper())
    s = re.sub(r"\b(LTD|LIMITED|THE|A ?C|AC|PVT|PRIVATE|CO|COMPANY|OF|INDIA)\b", " ", s)
    return " ".join(s.split())


def _avg_price(ticker: str, start: date, end: date) -> float | None:
    from . import app

    try:
        got = app.query(app.db_path(), "SELECT avg(close) FROM daily_prices WHERE ticker = ? AND date BETWEEN ? AND ? AND exchange = 'NSE'", [ticker, start, end])[1]
        return float(got[0][0]) if got and got[0][0] else None
    except Exception:  # noqa: BLE001
        return None


def direction(series: list[float | None]) -> str:
    """Newest first: what the holder did over these quarters."""
    have = [x for x in series if x is not None]
    if series and series[0] is None:
        return "under 1% now"  # the patterns name holders of 1% or more only
    if len(have) == 1 and len(series) > 1:
        return "new"
    steps = [a - b for a, b in zip(have, have[1:])]  # newest change first
    if not steps:
        return "–"
    ups, downs = sum(s > 0 for s in steps[:4]), sum(s < 0 for s in steps[:4])
    if steps[0] > 0 and ups >= 2:
        return "adding"
    if steps[0] < 0 and downs >= 2:
        return "trimming"
    if steps[0] > 0:
        return "added"
    if steps[0] < 0:
        return "sold some"
    return "steady"


def pair_renamed(seen: dict[str, dict]) -> None:
    """A company may write a holder another way from one quarter to the next ("Axis Mutual Fund Trustee Limited A/C Axis ...",
    then "AXIS MUTUAL FUND TRUSTEE LTD. A/C AXIS ..."). One that shows up now and one of the same kind that went, with nearly the
    same name and a holding of about the same size, are taken as one holder. Another scheme of the same fund house is not."""
    from difflib import SequenceMatcher

    for k in range(len(next(iter(seen.values()), {"shares": []})["shares"]) - 1):
        came = [h for h in seen.values() if h["shares"][k] is not None and h["shares"][k + 1] is None and all(x is None for x in h["shares"][k + 1:])]
        went = [h for h in seen.values() if h["shares"][k] is None and h["shares"][k + 1] is not None]
        for h in sorted(came, key=lambda h: -h["shares"][k]):
            mine = _plain(h["name"])
            near = [(SequenceMatcher(None, mine, _plain(g["name"])).ratio(), g) for g in went if g["group"] == h["group"] and 0.5 <= h["shares"][k] / g["shares"][k + 1] <= 2]
            best = max((x for x in near if x[0] >= 0.8), key=lambda x: x[0], default=(0, None))[1]  # the same name, written another way; not another scheme
            if best is None:
                continue
            went.remove(best)
            for j in range(k + 1, len(h["shares"])):
                h["shares"][j], h["pct"][j] = best["shares"][j], best["pct"][j]
            h["was"] = best["name"]
            best["shares"] = [None] * len(best["shares"])  # taken up


def show(a) -> None:
    from rich.text import Text

    from . import app

    out = app.out
    with app.connect() as con:
        ticker, name = app.resolve(con, a.ticker)
        row = con.execute("SELECT nse_symbol, isin FROM companies WHERE ticker = ?", [ticker]).fetchone()
    symbol, isin = (row or (ticker, None))
    with app.loading():
        qs = quarters(symbol or ticker)
        if not qs:
            app.live_data(["holdings"], ticker, date.today() - timedelta(days=3650))
            qs = quarters(symbol or ticker)
    if not qs:
        raise app.Stop(f"No shareholding pattern of {name} could be found on NSE.")
    (end, now), prev = qs[0], (qs[1][1] if len(qs) > 1 else None)
    year = next((p for e, p in qs if (end - e).days >= 350), None)
    out.print(Text(f"Investments in {name}", f"bold {app.LIME}"))
    out.print(Text(f"Who owns it, from the shareholding patterns the company filed with the exchange, the latest as on {end:%d %b %Y}; "
                   f"{len(qs)} quarters read. Shares and % of all shares; change: on the quarter before, and on a year before.", "dim"), soft_wrap=False)

    # who holds it
    rows = []
    for label, parts in KINDS:
        x = _kind(now, parts)
        if not x or not x[0]:
            continue
        b, y = _kind(prev, parts) if prev else None, _kind(year, parts) if year else None
        rows.append((label, round(x[0]), round(x[1], 2), round(x[2]) if x[2] else None, round(x[1] - b[1], 2) if b else None, round(x[1] - y[1], 2) if y else None,
                     direction([_kind(p, parts)[1] if _kind(p, parts) else None for _, p in qs[:5]])))
    rows.sort(key=lambda r: -r[2])
    out.print()
    out.print(Text.assemble(("Who holds it", f"bold {app.LIME}"), ("   the kinds of holder, the largest first", "dim")))
    paint = {"Change on quarter, pts": lambda v: app.LOSS if str(v).startswith("-") else app.GAIN, "Change on year, pts": lambda v: app.LOSS if str(v).startswith("-") else app.GAIN,
             "Direction": lambda v: app.GAIN if v in ("adding", "added", "new") else app.LOSS if v in ("trimming", "sold some", "under 1% now") else ""}
    paint["Quarter, pts"], paint["Year, pts"] = paint.pop("Change on quarter, pts"), paint.pop("Change on year, pts")
    app.emit(app.grid(["Holder", "Shares", "%", "Holders", "Quarter, pts", "Year, pts", "Direction"], rows, paint=paint)[1])
    out.print(Text("Quarter, Year: the change in % on the quarter before and on a year before.", "dim"))
    if block := promoter_block(qs):
        cols, cells = block
        out.print()
        out.print(Text.assemble(("Promoters one by one", f"bold {app.LIME}"), (f"   {len(cells)} with shares, the largest first; Qtr: change in % on the quarter before, same: no shares bought or sold", "dim")))
        app.emit(app.grid(cols, side_by_side(cells, len(cols) // 3), paint={c: (lambda v: app.LOSS if str(v).startswith("-") else app.GAIN if str(v).startswith(("+", "new")) else "") for c in cols if c.strip() == "Qtr"})[1])

    # named holders over the quarters; a pattern filed without the names (some are) is left out here
    qn = [(e, p) for e, p in qs if p["named"]]
    seen: dict[str, dict] = {}
    for k, (e, p) in enumerate(qn):
        for group, who, shares, pct, note in p["named"]:
            h = seen.setdefault(_plain(who), {"name": who, "group": kind_of(group), "promoter": group in PROMOTER_GROUPS, "note": note, "shares": [None] * len(qn), "pct": [None] * len(qn)})
            h["shares"][k] = (h["shares"][k] or 0) + shares
            h["pct"][k] = (h["pct"][k] or 0) + (pct or 0) * 100
    pair_renamed(seen)
    starts = [e - timedelta(days=89) for e, _ in qn]
    named = []
    for h in seen.values():
        s = h["shares"]
        if s[0] is None and (len(s) < 2 or s[1] is None):
            continue  # gone long ago, or taken up by its other name
        bought = [(s[k] - (s[k + 1] or 0), k) for k in range(len(s) - 1) if s[k] is not None and s[k] > (s[k + 1] or 0)]
        paid = [(n, _avg_price(ticker, starts[k], qn[k][0])) for n, k in bought[:4]]
        paid = [(n, p) for n, p in paid if p]
        cost = sum(n * p for n, p in paid) / sum(n for n, _ in paid) if paid else None
        change = (s[0] or 0) - (s[1] or 0) if len(s) > 1 else None
        named.append({**h, "now": s[0] or 0, "pct_now": h["pct"][0] or 0, "change": change, "cost": cost, "direction": direction(s[:5])})
    named.sort(key=lambda h: -h["now"])
    if named:
        out.print()
        out.print(Text.assemble(("Named holders, 1% or more", f"bold {app.LIME}"), ("   the largest first, apart from promoters", "dim")), soft_wrap=False)
        short = {"Foreign institution": "Foreign inst.", "Foreign company": "Foreign co.", "Pension fund": "Pension"}
        rows = [(h["name"][:32] + (" *" if h.get("was") else ""), short.get(h["group"], h["group"])[:13], round(h["now"]), round(h["pct_now"], 2),
                 round(h["change"]) if h["change"] is not None else None, round(h["cost"]) if h["cost"] else None, h["direction"])
                for h in named if h.get("promoter") is not True]
        app.emit(app.grid(["Holder", "Kind", "Shares", "%", "Qtr change", "Paid ~₹", "Direction"], rows,
                          paint={"Qtr change": lambda v: app.LOSS if str(v).startswith("-") else app.GAIN, **paint})[1])
        out.print(Text("Promoters are in their own list above. Qtr change: shares on the quarter before. Paid ~₹: the average price of the quarters "
                       "they added shares in, an estimate; no one publishes what holders paid.", "dim"))
        if renamed := [h for h in named if h.get("was")]:
            out.print(Text("* written another way in an earlier pattern: " + "; ".join(f"{h['name'][:40]} was {h['was'][:40]}" for h in renamed[:6]), "dim"), soft_wrap=False)

        # who matters most: big enough to move the price, and moving
        def weight(h):
            moved = abs(h["pct_now"] - (h["pct"][1] or 0)) if len(h["pct"]) > 1 else 0
            return h["pct_now"] * (0.3 if h["group"] in ("Promoter group", "Promoter (person)") else 1) + 4 * moved
        top = sorted((h for h in named if h["direction"] not in ("steady", "–")), key=weight, reverse=True)[:8]
        if top:
            out.print()
            out.print(Text.assemble(("Who matters most now", f"bold {app.LIME}"), ("   large holders that moved, the biggest move on the size first. What each did, not what each will do.", "dim")), soft_wrap=False)
            for h in top:
                was = h["pct"][1] if len(h["pct"]) > 1 else None
                out.print(Text.assemble(("  • ", "dim"), (h["name"][:60], "bold"), f"  {h['group']}: ", (h["direction"], app.GAIN if h["direction"] in ("adding", "added", "new") else app.LOSS),
                                        f", {was or 0:.2f}% → {h['pct_now']:.2f}%" + (f", bought at about ₹{h['cost']:,.0f}" if h["cost"] else "")))

    # lately: since the last pattern
    since = end
    out.print()
    out.print(Text.assemble(("Since the last pattern", f"bold {app.LIME}"), (f"   what was disclosed after {since:%d %b %Y}", "dim")))
    shown = False
    try:
        deals = app.query(app.db_path(), "SELECT deal_date, deal_type, side, client_name, quantity, price, quantity * price / 1e7 FROM deals WHERE ticker = ? AND deal_date > ? "
                          "ORDER BY quantity * price DESC LIMIT 15", [ticker, since])[1]
        if deals:
            shown = True
            out.print(Text("Block and bulk deals", "bold"))
            app.emit(app.grid(["Date", "Deal", "Side", "Who", "Shares", "Price ₹", "₹ crore"], [tuple(r) for r in deals],
                              paint={"Side": lambda v: app.BUY if v == "BUY" else app.SELL})[1])
        moves = app.query(app.db_path(), "SELECT event_date, holder, event, shares, pct_before, pct_after FROM holding_changes WHERE ticker = ? AND event_date > ? ORDER BY event_date DESC LIMIT 15", [ticker, since])[1]
        moves += app.query(app.db_path(), "SELECT CAST(coalesce(traded_to, disclosed_at) AS DATE), person, coalesce(category, '') || ' ' || coalesce(side, ''), quantity, pct_before, pct_after "
                           "FROM insider_trades WHERE ticker = ? AND coalesce(traded_to, disclosed_at) > ? ORDER BY 1 DESC LIMIT 15", [ticker, since])[1]
        if moves:
            shown = True
            out.print(Text("Insider and takeover disclosures", "bold"))
            app.emit(app.grid(["Date", "Who", "What", "Shares", "% before", "% after"], sorted((tuple(r) for r in moves), key=lambda r: str(r[0]), reverse=True)[:20])[1])
    except Exception as e:  # noqa: BLE001 - the rest still shows
        log.info("lately: %s", e)
    try:
        from . import institutions

        files = sorted((institutions.home() / "mf").glob("*.parquet"))
        if files and isin:
            held = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
            moved = institutions.diff(held)
            moved = moved[moved["isin"] == isin] if not moved.empty else moved
            if not moved.empty:
                shown = True
                out.print(Text(f"Mutual fund schemes in {pd.Timestamp(max(moved['month'])):%B %Y} (PPFAS, DSP, Tata)", "bold"))
                app.emit(app.grid(["House", "Scheme", "What", "Shares before", "Shares after", "₹ crore"],
                                  [(r.house, r.scheme[:40], r.what, round(r.before), round(r.after), r.crore) for r in moved.sort_values("crore").itertuples()],
                                  paint={"₹ crore": lambda v: app.LOSS if str(v).startswith("-") else app.GAIN})[1])
    except Exception as e:  # noqa: BLE001
        log.info("mutual funds: %s", e)
    if not shown:
        out.print(Text("  Nothing disclosed since.", "dim"))
