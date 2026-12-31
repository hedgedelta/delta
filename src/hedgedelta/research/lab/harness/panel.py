"""For a whole model in C, C++ or Rust: the tables made into one file of days and shares before it runs, and its scores tested after.

    python panel.py make  MODEL WORK DATA    -> WORK/panel.bin
    python panel.py score MODEL WORK DATA    <- WORK/scores.bin, WORK/said.txt

panel.bin, little-endian:
    int32 days, shares, asks, panels, ahead
    int32 date[days]                     as 20261230
    char  ticker[shares][16]
    int32 ask[asks]                      the day (index) of each decision
    uint8 pick[asks][shares]             1: among the most traded shares that evening
    then for each panel: char name[32], float64 value[days][shares]   (NaN: none)

The panels are the ones every model gets (close, turnover, institutions, insiders, shorts, pledges, delivery) and any the model asks for
with a line in its code such as:
    // panel pe: SELECT date, ticker, pe FROM my_query ...
(one row for each share and day it knows: date, ticker, value). scores.bin: float64 score[asks][shares], NaN where it has none.
"""
import json
import re
import struct
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hd  # noqa: E402

YEARS, TOP, AHEAD = 11, 250, 21
INSTITUTION = re.compile(r"MUTUAL FUND|\bMF\b|INSURANCE|ASSURANCE|ASSET MANAG|\bAMC\b|\bETF\b|\bFUNDS?\b|PENSION|PROVIDENT|SOVEREIGN|"
                         r"\bLIC\b|LIFE INSURANCE|ISHARES|VANGUARD|GOLDMAN|MORGAN STANLEY|CITIGROUP|SOCIETE GENERALE|BNP PARIBAS|NOMURA|"
                         r"HSBC|J\.?P\.? ?MORGAN|BARCLAYS|\bUBS\b|ABU DHABI|GOVERNMENT OF SINGAPORE|NORGES|BANK\b|TRUSTEE|FOREIGN PORTFOLIO|\bFPI\b|CAPITAL GROUP|FIDELITY|BLACKROCK")
ASKED = re.compile(r"^\s*(?://|#)\s*panel\s+([A-Za-z_][A-Za-z0-9_]{0,30})\s*:\s*(.+?)\s*$", re.M)


def settings(code: str) -> dict:
    """Numbers the model may set in a line such as // years: 8, // top: 200, // ahead: 21."""
    out = {"years": YEARS, "top": TOP, "ahead": AHEAD}
    for k in out:
        m = re.search(rf"^\s*(?://|#)\s*{k}\s*:\s*(\d+)\s*$", code, re.M | re.I)
        if m:
            out[k] = max(1, min(int(m.group(1)), {"years": 20, "top": 1000, "ahead": 250}[k]))
    return out


def make(code: str, work: Path) -> None:
    s = settings(code)
    start = date.today() - timedelta(days=round(365.25 * s["years"]))
    hd.say("Reading prices")
    px = hd.sql("""SELECT r.date, r.ticker, r.adj_close, r.turnover FROM returns r JOIN companies c USING (ticker)
                   WHERE r.date >= ? AND r.adj_close > 0 AND c.security_type = 'Equity' AND coalesce(c.instrument_type, 'Equity') = 'Equity'""", [start])
    px["date"] = pd.to_datetime(px["date"])
    close = px.pivot_table(index="date", columns="ticker", values="adj_close").sort_index()
    many = close.notna().sum(axis=1)
    close = close[many > many.median() / 5]
    turn = px.pivot_table(index="date", columns="ticker", values="turnover").reindex(index=close.index, columns=close.columns)
    names, days = close.columns.to_numpy(), close.index.to_numpy("datetime64[D]")
    col = {t: i for i, t in enumerate(names)}
    shape = close.shape

    def place(df, when, value, add=True):
        out = np.zeros(shape) if add else np.full(shape, np.nan)
        if df.empty:
            return out
        k = np.searchsorted(days, pd.to_datetime(df[when]).to_numpy("datetime64[D]"))  # the first trading day it was known
        s_ = df["ticker"].map(col)
        ok = s_.notna().to_numpy() & (k < len(days))
        if add:
            np.add.at(out, (k[ok], s_[ok].astype(int).to_numpy()), df[value].to_numpy("float64")[ok])
        else:
            out[k[ok], s_[ok].astype(int).to_numpy()] = df[value].to_numpy("float64")[ok]
        return out

    hd.say("Placing the money: deals, insiders, short selling, delivery, pledges")
    deals = hd.sql("SELECT ticker, deal_date, client_name, CASE WHEN side = 'BUY' THEN 1 ELSE -1 END * quantity * price AS v FROM deals WHERE deal_date >= ?", [start])
    deals = deals[deals["client_name"].fillna("").str.upper().str.contains(INSTITUTION)]
    ins = hd.sql("""SELECT ticker, coalesce(disclosed_at, traded_to) AS d, CASE WHEN side = 'Buy' THEN 1 ELSE -1 END * coalesce(value, 0) AS v
                    FROM insider_trades WHERE side IN ('Buy', 'Sell') AND coalesce(mode, '') NOT IN ('ESOP', 'Off Market', 'Gift', 'Inter-se-Transfer')
                    AND coalesce(category, '') IN ('Promoter', 'Promoters', 'Promoter Group', 'Director', 'Designated Person', 'Key Managerial Personnel')
                    AND coalesce(disclosed_at, traded_to) >= ?""", [start])
    short = hd.sql("SELECT ticker, date, quantity FROM short_selling WHERE date >= ?", [start])
    deliv = hd.sql("SELECT ticker, date, delivered_pct FROM bse_delivery WHERE date >= ? AND delivered_pct BETWEEN 0 AND 100", [start])
    pled = hd.sql("""SELECT ticker, coalesce(reported_at, event_date) AS d, CASE WHEN lower(event) LIKE '%release%' THEN -1 ELSE 1 END * coalesce(pct, 0) AS v
                     FROM pledge_changes WHERE lower(event) SIMILAR TO '.*(creation|release|invocation).*' AND coalesce(reported_at, event_date) >= ?""", [start])
    c = close.ffill().to_numpy()
    panels = {"close": c, "turnover": turn.to_numpy(), "institutions": place(deals, "deal_date", "v"), "insiders": place(ins, "d", "v"),
              "shorts": place(short, "date", "quantity") * np.nan_to_num(c), "pledges": place(pled, "d", "v"), "delivery": place(deliv, "date", "delivered_pct", add=False)}
    for name, q in ASKED.findall(code):  # the model's own
        hd.say(f"Panel {name}")
        df = hd.sql(q)
        if len(df.columns) < 3:
            raise ValueError(f"panel {name}: the query must give date, ticker and a value")
        df = df.iloc[:, :3]
        df.columns = ["date", "ticker", "v"]
        df = df[df["v"].notna()]
        panels[name] = place(df, "date", "v", add=False)
    size = pd.DataFrame(panels["turnover"]).rolling(63, min_periods=20).mean().to_numpy()
    asks = list(range(260, len(days), s["ahead"]))
    pick = np.zeros((len(asks), len(names)), np.uint8)
    for i, t in enumerate(asks):
        sz = np.where(np.isfinite(size[t]) & np.isfinite(c[t]), size[t], -np.inf)
        top = np.argsort(-sz)[:s["top"]]
        pick[i, top] = np.isfinite(sz[top])
    hd.say(f"Writing {len(days):,} days of {len(names):,} shares, {len(panels)} panels")
    with open(work / "panel.bin", "wb") as f:
        f.write(struct.pack("<5i", len(days), len(names), len(asks), len(panels), s["ahead"]))
        f.write(np.array([int(str(d).replace("-", "")) for d in days], "<i4").tobytes())
        for t in names:
            f.write(str(t).encode()[:15].ljust(16, b"\0"))
        f.write(np.array(asks, "<i4").tobytes())
        f.write(pick.tobytes())
        for k, v in panels.items():
            f.write(k.encode()[:31].ljust(32, b"\0"))
            f.write(np.ascontiguousarray(v, "<f8").tobytes())
    (work / "panel.json").write_text(json.dumps({"names": [str(x) for x in names], "asks": [str(days[t]) for t in asks]}))


def score(work: Path) -> None:
    meta = json.loads((work / "panel.json").read_text())
    names, when = np.array(meta["names"]), np.array(meta["asks"], "datetime64[D]")
    p = np.fromfile(work / "scores.bin", "<f8")
    if p.size != len(when) * len(names):
        raise ValueError(f"The model wrote {p.size:,} scores, not {len(when) * len(names):,} (one for each decision and share)")
    p = p.reshape(len(when), len(names))
    i, s = np.nonzero(np.isfinite(p))
    if not len(i):
        raise ValueError("The model wrote no score")
    said = (work / "said.txt").read_text(encoding="utf-8", errors="replace") if (work / "said.txt").exists() else ""
    inputs = {m.group(1): float(m.group(2)) for m in re.finditer(r"^input\s+(\S+)\s+([-0-9.eE+]+)\s*$", said, re.M)}
    picks = [m.group(1) for m in re.finditer(r"^pick\s+(\S+)\s*$", said, re.M)]
    total = sum(max(v, 0) for v in inputs.values())
    places = next((int(m.group(1)) for m in [re.search(r"^places\s+(\d+)", said, re.M)] if m), 20)
    res = hd.backtest(pd.DataFrame({"date": when[i], "ticker": names[s], "score": p[i, s]}), places=places)
    note = next((m.group(1) for m in [re.search(r"^note\s+(.+)$", said, re.M)] if m), "")
    hd.show(res, inputs={k: max(v, 0) / total for k, v in inputs.items()} if total > 0 else None, picks=picks or None, notes=note)


if __name__ == "__main__":
    what, model, work, root = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
    hd.ROOT = root
    (make if what == "make" else lambda code, w: score(w))(model.read_text(encoding="utf-8"), work)
