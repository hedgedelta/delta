"""What kind of security something is, read from its ISIN, its NSE series or BSE group, and its symbol.

instrument_type: Equity, Partly paid, Rights, Preference, Warrant, Depositary receipt, ETF, Mutual fund, REIT, InvIT,
SGB (sovereign gold bond), G-Sec, State loan, T-Bill, Bond/NCD."""
from __future__ import annotations

import re
from datetime import date

CLASSES = {
    "Equity": "Equity", "Partly paid": "Equity", "Rights": "Equity", "Preference": "Equity", "Warrant": "Equity", "Depositary receipt": "Equity",
    "ETF": "Fund", "Mutual fund": "Fund", "REIT": "Trust", "InvIT": "Trust",
    "SGB": "Debt", "G-Sec": "Debt", "State loan": "Debt", "T-Bill": "Debt", "Bond/NCD": "Debt",
}
SUFFIX = {"Bond/NCD": "bond", "Preference": "preference share", "Warrant": "warrant", "Rights": "rights entitlement", "Partly paid": "partly paid share"}
SINGULAR = {"Equity": "a share", "Partly paid": "a partly paid share", "Rights": "a rights entitlement", "Preference": "a preference share", "Warrant": "a warrant",
            "Depositary receipt": "a depositary receipt", "ETF": "an ETF", "Mutual fund": "a mutual fund", "REIT": "a REIT", "InvIT": "an InvIT", "SGB": "a sovereign gold bond",
            "G-Sec": "a government bond", "State loan": "a state government bond", "T-Bill": "a treasury bill", "Bond/NCD": "a company bond"}
# What people may type after --type
TYPES = {"equity": "Equity", "share": "Equity", "stock": "Equity", "partly-paid": "Partly paid", "rights": "Rights", "preference": "Preference", "warrant": "Warrant",
         "dr": "Depositary receipt", "etf": "ETF", "mf": "Mutual fund", "reit": "REIT", "invit": "InvIT", "sgb": "SGB", "gsec": "G-Sec", "sdl": "State loan",
         "tbill": "T-Bill", "bond": "Bond/NCD", "ncd": "Bond/NCD"}
REPORTS = {"Equity", "REIT", "InvIT"}  # the rest has no results, shareholding or filings of its own

STATES = {"AP": "Andhra Pradesh", "AR": "Arunachal Pradesh", "AS": "Assam", "BR": "Bihar", "CG": "Chhattisgarh", "DL": "Delhi", "GA": "Goa", "GJ": "Gujarat",
          "HP": "Himachal Pradesh", "HR": "Haryana", "JH": "Jharkhand", "JK": "Jammu and Kashmir", "KA": "Karnataka", "KL": "Kerala", "MH": "Maharashtra",
          "ML": "Meghalaya", "MN": "Manipur", "MP": "Madhya Pradesh", "MZ": "Mizoram", "NL": "Nagaland", "OR": "Odisha", "OD": "Odisha", "PN": "Punjab",
          "PB": "Punjab", "PY": "Puducherry", "RJ": "Rajasthan", "SK": "Sikkim", "TN": "Tamil Nadu", "TR": "Tripura", "TS": "Telangana", "UK": "Uttarakhand",
          "UP": "Uttar Pradesh", "WB": "West Bengal"}
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
FUND_NAME = re.compile(r"ETF|BEES|GOLD|SILVER|NIFTY|SENSEX|SNXT|LIQUID|MOM|LOWVOL|ALPHA|QUAL|VALUE|BANK|^M\d+$|ADD$|IETF$")


def kind(isin: str | None, series: str | None, symbol: str | None, code: str | None) -> str:
    isin, series, symbol, code = isin or "", series or "", (symbol or "").upper(), code or ""
    part = isin[7:9]
    if not isin:  # BSE files of 2015-16: the code range tells
        if code.startswith(("700", "710", "717")):
            return "Preference"
        if code.startswith("750"):
            return "Rights"
        if code.startswith("890"):
            return "Partly paid"
        if code.startswith(("80", "81")):
            return _government(series, symbol)
        if code.startswith(("715", "9")):
            return "Warrant" if series == "W" else "Bond/NCD"
        return "Depositary receipt" if code == "580001" else "Equity"
    if isin.startswith("INF"):
        if series == "EQ" or series == "E" or (series not in ("MF", "SF", "F") and FUND_NAME.search(symbol)):
            return "ETF"
        return "Mutual fund"
    if isin.startswith("IN9"):  # shares with other rights
        if code.startswith("710"):
            return "Preference"
        return "Partly paid" if re.search(r"PP\d*$", symbol) or series in ("E1", "E2", "E3", "X1", "X2") else "Equity"
    if isin.startswith("INE"):
        return {"01": "Equity", "03": "Preference", "04": "Preference", "13": "Warrant", "20": "Rights", "21": "Depositary receipt",
                "23": "InvIT", "25": "REIT"}.get(part, "Bond/NCD")
    if isin.startswith("IN00") or isin.startswith("INY"):
        return _government(series, symbol)
    return "State loan" if re.match(r"IN\d\d", isin) else "Equity"


def _government(series: str, symbol: str) -> str:
    if series == "GB" or re.match(r"S?GB[A-Z]", symbol):
        return "SGB"
    if series == "TB" or re.match(r"\d{2,3}(D\d{6}|TB)", symbol):
        return "T-Bill"
    if re.match(r"\d+(" + "|".join(STATES) + r")(SDL|SGS|\d)", symbol) or "SDL" in symbol:
        return "State loan"
    return "G-Sec"


def coupon(symbol: str) -> float | None:
    """735IRFC31 -> 7.35, 1075IHF33A -> 10.75, 9IIFL31 -> 9.0."""
    m = re.match(r"(\d{1,5})[A-Z]", symbol)
    if not m:
        return None
    d = m[1]
    whole = 2 if d[0] == "1" and len(d) > 1 else 1
    return float(d[:whole] + "." + (d[whole:] or "0"))


def terms(type_: str, symbol: str | None, first_seen: date | None) -> dict:
    """coupon_pct, issued and maturity as far as the symbol tells. Dates are as exact as known: 2028, 2028-07 or 2028-07-14."""
    s, out = (symbol or "").upper().replace(" ", ""), {"coupon_pct": None, "issued": None, "maturity": None, "name": None}
    if type_ == "SGB" and (m := re.match(r"S?GB([A-Z]{1,3}?)(\d{2})([IVX]*|\d{1,2}|[A-Z])$", s)):
        near = [i for i, x in enumerate(MONTHS, 1) if x.startswith(m[1]) or (len(m[1]) == 2 and x[0] == m[1][0] and m[1][1] in x[1:])]
        year = 2000 + int(m[2])
        if len(near) > 1 and first_seen:  # J28: January, June or July; the one just before it first traded
            near = [i for i in near if (year - 8, i) <= (first_seen.year, first_seen.month)][-1:]
        if len(near) == 1:
            out |= {"issued": f"{year - 8}-{near[0]:02d}", "maturity": f"{year}-{near[0]:02d}"}  # gold bonds run for 8 years
            out["name"] = f"Sovereign Gold Bond {MONTHS[near[0] - 1].title()} {year}" + (f" Series {m[3]}" if m[3] else "")
        else:
            out["name"] = f"Sovereign Gold Bond {symbol}"
    elif type_ == "T-Bill":
        if m := re.match(r"(\d{2,3})D(\d\d)(\d\d)(\d\d)$", s) or re.match(r"(\d{2,3})TB(\d\d)(\d\d)(\d\d)$", s):
            out["maturity"] = f"20{m[4]}-{m[3]}-{m[2]}"
            out["name"] = f"Treasury Bill {m[1]} days, {out['maturity']}"
    elif type_ == "G-Sec" and (m := re.match(r"[CG]S(\d\d)([A-Z]{3})(?:20)?(\d\d)[CP]?$", s)) and m[2] in MONTHS:
        out["maturity"] = f"20{m[3]}-{MONTHS.index(m[2]) + 1:02d}-{m[1]}"
        out["name"] = f"Government of India zero coupon (STRIPS) {out['maturity']} ({symbol})"
    elif type_ == "G-Sec" and (m := re.match(r"[CG]S(\d\d)(\d\d)(\d\d)[CP]$", s)):
        out["maturity"] = f"20{m[3]}-{m[2]}-{m[1]}"
        out["name"] = f"Government of India zero coupon (STRIPS) {out['maturity']} ({symbol})"
    elif type_ in ("G-Sec", "State loan", "Bond/NCD"):
        out["coupon_pct"] = coupon(s)
        if out["coupon_pct"] is not None and (m := re.search(r"[A-Z](20\d\d|\d\d)[A-Z]?$", s)):
            out["maturity"] = m[1] if len(m[1]) == 4 else f"20{m[1]}"
            tail = f"{out['coupon_pct']:.2f}% {out['maturity']}"
            if type_ == "G-Sec":
                out["name"] = f"Government of India {tail} ({symbol})"
            elif type_ == "State loan" and (m := re.match(r"\d+([A-Z]{2})", s)) and m[1] in STATES:
                out["name"] = f"{STATES[m[1]]} {tail} state loan ({symbol})"
    return out
