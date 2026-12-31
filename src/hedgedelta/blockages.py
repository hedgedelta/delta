"""Blockage routes: where trade is held up now, at sea and on India's roads and borders.

  Sea      the 28 chokepoints IMF PortWatch watches (Hormuz, Bab el-Mandeb, Suez, Malacca, Panama, the Bosporus ...): ships through
           each day, from the ships' own AIS signals, the last week against the same weeks a year before and the three months
           before. Fewer than a fifth of the usual: closed in effect; fewer than seven in ten: slowed. With the latest news of the
           ones that matter most to India. PortWatch updates once a week, a few days behind.
  Roads    national highways and roads shut or jammed in India: news of the last three days, with the highway, the state, why
           (snow, landslide, flood, protest, repairs, accident) and whether it is shut or open again.
  Borders  the land crossings for trade with Pakistan, Nepal, Bangladesh, Bhutan, Myanmar and China: the latest news of each, and
           whether it says shut, queues or open.
Kept in data/blockages; tables for SQL: chokepoints, road_blockages, border_crossings. News is what the papers report, not an
official list: India publishes no feed of closed roads."""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from rich.text import Text

from . import app

log = logging.getLogger("hedgedelta.blockages")
MIRROR = "https://datahub.io/core/shipping-chokepoints/_r/-/data/daily.csv"  # the same PortWatch figures, copied each week by Datahub
PORTWATCH = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/Daily_Chokepoints_Data/FeatureServer/0/query"
UA = {"User-Agent": "Mozilla/5.0"}
FOR_INDIA = ["Strait of Hormuz", "Bab el-Mandeb Strait", "Suez Canal", "Malacca Strait", "Cape of Good Hope", "Panama Canal"]  # first, and with news
CROSSINGS = [  # (crossing, with, what to search)
    ("Attari-Wagah", "Pakistan", '"Attari" border'), ("Petrapole-Benapole", "Bangladesh", 'Petrapole OR Benapole'),
    ("Agartala-Akhaura", "Bangladesh", 'Akhaura OR "Agartala ICP"'), ("Dawki-Tamabil", "Bangladesh", 'Dawki border'),
    ("Sutarkandi-Sheola", "Bangladesh", 'Sutarkandi'), ("Hili", "Bangladesh", 'Hili border'), ("Changrabandha-Burimari", "Bangladesh", 'Changrabandha OR Burimari'),
    ("Raxaul-Birgunj", "Nepal", 'Raxaul OR Birgunj border'), ("Jogbani-Biratnagar", "Nepal", 'Jogbani'), ("Sonauli-Bhairahawa", "Nepal", 'Sonauli border'),
    ("Rupaidiha-Nepalgunj", "Nepal", 'Rupaidiha'), ("Jaigaon-Phuentsholing", "Bhutan", 'Jaigaon OR Phuentsholing'), ("Moreh-Tamu", "Myanmar", 'Moreh border'),
    ("Zokhawthar-Rikhawdar", "Myanmar", 'Zokhawthar'), ("Nathu La", "China", '"Nathu La" trade'), ("Shipki La", "China", '"Shipki La"'),
]
CAUSES = [("snow", r"snow\w*|avalanche|blizzard|frost|icy|black ice"), ("landslide", r"landslides?|landslip|mudslide|boulders?|shooting stones|rockfall"),
          ("flood", r"floods?|flooding|heavy rain|waterlogg\w*|cloudburst|washed away"), ("fog", r"fog"),
          ("protest", r"protests?|blockade|agitation|bandh|strike|stir|farmers|chakka jam"), ("unrest", r"clash\w*|violence|curfew|unrest|attack|firing|tension"),
          ("repairs", r"repairs?|construction|maintenance|widening|diversions?"), ("accident", r"accident|crash|collision|overturn\w*|tanker fire"),
          ("politics", r"election|vip|rally|hasina|agents halt")]
STATES = ["Jammu and Kashmir", "J&K", "Ladakh", "Himachal", "Uttarakhand", "Punjab", "Haryana", "Delhi", "Rajasthan", "Uttar Pradesh", "UP", "Bihar", "Sikkim",
          "West Bengal", "Bengal", "Assam", "Arunachal", "Nagaland", "Manipur", "Mizoram", "Tripura", "Meghalaya", "Odisha", "Jharkhand", "Chhattisgarh",
          "Madhya Pradesh", "MP", "Gujarat", "Maharashtra", "Goa", "Karnataka", "Kerala", "Tamil Nadu", "Andhra", "Telangana", "Kashmir", "Darjeeling", "Mumbai"]
SHUT = r"\b(?:shut|closed|closure|blocked|block|suspend|suspended|halt|halted|stranded|stuck|cut off|snapped|jam|jammed|queue|queues|standstill|disrupt|disrupted|blockade)\b"
OPEN = r"\b(?:reopens?|reopened|re-opened|restored?|restores|resumes?|resumed|cleared|open for|opened|back to normal|returning to normal|normalcy|continues?|continuing)\b"


def home() -> Path:
    p = app.data() / "blockages"
    p.mkdir(parents=True, exist_ok=True)
    return p


# --------------------------------------------------------------------------- the sea: PortWatch
def fetch_chokepoints(days: int = 430, patience: int = 600) -> pd.DataFrame:
    """Ships through each chokepoint each day, from PortWatch. Its API is shared by everyone and often says "too many requests"
    for a while: it is asked again every 20 seconds, up to `patience` seconds."""
    import requests

    since = (date.today() - timedelta(days=days)).isoformat()
    rows, off, start = [], 0, time.time()
    while True:
        try:
            j = requests.get(PORTWATCH, params={"where": f"date >= DATE '{since}'", "outFields": "*", "orderByFields": "ObjectId", "resultOffset": off,
                                                "resultRecordCount": 5000, "f": "json"}, headers=UA, timeout=60).json()
        except Exception as e:  # noqa: BLE001
            j = {"error": {"message": str(e)}}
        if "error" in j:
            if time.time() - start > patience:
                raise RuntimeError(f"PortWatch did not answer: {j['error'].get('message', '')[:80]}")
            time.sleep(20)
            continue
        got = [f["attributes"] for f in j.get("features", [])]
        rows += got
        off += len(got)
        if len(got) < 5000:
            break
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"], unit="ms").dt.date
    return df[["date", "portid", "portname", "n_total", "n_tanker", "n_container", "n_dry_bulk", "n_general_cargo", "n_roro", "capacity"]]


def fetch_mirror() -> pd.DataFrame:
    """The same figures from Datahub's weekly copy of PortWatch, for when PortWatch's own API is too busy."""
    import io

    import requests

    r = requests.get(MIRROR, headers=UA, timeout=120)
    r.raise_for_status()
    df = pd.read_csv(io.BytesIO(r.content))
    df = df[pd.to_datetime(df["date"]) >= pd.Timestamp(date.today() - timedelta(days=430))]
    return pd.DataFrame({"date": pd.to_datetime(df["date"]).dt.date, "portid": "chokepoint" + df["chokepoint_id"].astype(str), "portname": df["chokepoint"],
                         "n_total": df["total_ships"], "n_tanker": df["tanker_ships"], "n_container": df["container_ships"], "n_dry_bulk": df["dry_bulk_ships"],
                         "n_general_cargo": df["general_cargo_ships"], "n_roro": df["roro_ships"], "capacity": df["total_tonnes"]})


def record_chokepoints(patience: int = 600) -> int:
    """Add what PortWatch has that is not kept yet; from Datahub's copy when PortWatch does not answer. Returns the new days."""
    p = home() / "chokepoints.parquet"
    old = pd.read_parquet(p) if p.exists() else pd.DataFrame()
    try:
        new = fetch_chokepoints(430 if old.empty else 60, patience)
    except Exception as e:  # noqa: BLE001
        log.info("PortWatch: %s; reading Datahub's copy", e)
        new = fetch_mirror()
    if new.empty:
        return 0
    both = pd.concat([old, new], ignore_index=True)
    both["portid"] = both["portname"]  # the two sources number them differently; the names are the same
    both = both.drop_duplicates(["date", "portid"], keep="last").sort_values(["portid", "date"])
    both.to_parquet(p, index=False)
    return len(both) - len(old)


def chokepoints() -> tuple[pd.DataFrame | None, str]:
    """Each chokepoint: the last week against a year before and the three months before. (table, as of)."""
    p = home() / "chokepoints.parquet"
    if not p.exists():
        return None, ""
    df = pd.read_parquet(p)
    df["date"] = pd.to_datetime(df["date"])
    last = df["date"].max()
    out = []
    for (pid, name), g in df.groupby(["portid", "portname"]):
        g = g.set_index("date")["n_total"]
        week = g[g.index > last - pd.Timedelta(days=7)].mean()
        months = g[(g.index <= last - pd.Timedelta(days=7)) & (g.index > last - pd.Timedelta(days=97))].mean()
        year = g[(g.index > last - pd.Timedelta(days=372)) & (g.index <= last - pd.Timedelta(days=358))].mean()
        usual = year if year == year and year else months
        share = week / usual if usual else None
        tank = df[(df["portid"] == pid) & (df["date"] > last - pd.Timedelta(days=7))]["n_tanker"].mean()
        status = ("closed in effect" if share < 0.2 else "slowed" if share < 0.7 else "busier" if share > 1.3 else "open") if share is not None else "–"
        out.append({"chokepoint": name, "ships_a_day": round(week, 1), "tankers_a_day": round(tank, 1), "a_year_before": round(year, 1) if year == year else None,
                    "last_3_months": round(months, 1) if months == months else None, "vs_usual_pct": round(share * 100) if share is not None else None, "status": status})
    t = pd.DataFrame(out)
    t["first"] = t["chokepoint"].isin(FOR_INDIA)
    t = t.sort_values(["first", "ships_a_day"], ascending=[False, False]).drop(columns="first")
    return t, f"{last:%d %b %Y}"


# --------------------------------------------------------------------------- news: roads and borders
def _news(query: str) -> pd.DataFrame:
    from . import news

    for wait in (0, 8, 20):
        time.sleep(wait)
        try:
            return news.fetch(query)
        except Exception as e:  # noqa: BLE001 - Google answers "too many requests" now and then
            log.info("news %s: %s", query, e)
    return pd.DataFrame()


def _cause(text: str) -> str:
    return next((c for c, pat in CAUSES if re.search(rf"\b(?:{pat})\b", text, re.I)), "")


def _state(text: str) -> str:
    for s in STATES:
        if re.search(rf"\b{re.escape(s)}\b", text, re.I):
            return {"J&K": "Jammu and Kashmir", "Kashmir": "Jammu and Kashmir", "UP": "Uttar Pradesh", "MP": "Madhya Pradesh", "Bengal": "West Bengal",
                    "Himachal": "Himachal Pradesh", "Andhra": "Andhra Pradesh", "Arunachal": "Arunachal Pradesh", "Darjeeling": "West Bengal", "Mumbai": "Maharashtra"}.get(s, s)
    return ""


def _what(title: str) -> str:
    shut, again = re.search(SHUT, title, re.I), re.search(OPEN, title, re.I)
    if again and not re.search(r"\b(remains?|still|stays?|continues? to be|yet to)\b[^.]{0,25}\b(shut|closed|blocked|suspended)", title, re.I):
        return "partly open" if re.search(r"partial|partly|one-way|light vehicles|likely", title, re.I) else "open again"
    if shut:
        return "queues" if re.search(r"jam|queue|stuck|stranded", shut[0], re.I) else "shut"
    return "news"


def roads() -> pd.DataFrame:
    """Roads shut or jammed in India, from the news of the last three days, the newest first."""
    rows = []
    for q in ['("national highway" OR NH) India (closed OR blocked OR shut OR "traffic suspended" OR jam) when:3d',
              '(landslide OR snowfall OR avalanche OR flood) (highway OR roads) (closed OR shut OR blocked) India when:3d',
              '(protest OR blockade OR "chakka jam" OR bandh) (highway OR NH) India when:3d',
              '(highway OR NH) (reopened OR restored OR "traffic resumes") India when:3d']:
        df = _news(q)
        if not df.empty:
            rows.append(df)
        time.sleep(2)
    if not rows:
        return pd.DataFrame()
    df = pd.concat(rows, ignore_index=True).drop_duplicates("title")
    df = df[~df["title"].str.contains(r"\bNew Hampshire\b|, NH -|\bNH\b.*\b(?:WMUR|NewsBreak)\b", regex=True, na=False)]  # NH is also New Hampshire
    df = df[~df["title"].str.contains(r"\b(?:Dhaka|Bangladesh|Pakistan|Gilgit|Karakoram|Nepal|Sri Lanka|Lahore|Karachi)\b", regex=True, na=False)
            | df["title"].str.contains(r"\bIndia", regex=True, na=False)]  # India's roads only
    df = df[df["title"].str.contains(SHUT + "|" + OPEN, case=False, regex=True, na=False)
            & df["title"].str.contains(r"\b(?:roads?|highways?|NHs?|NH-?\d+|pass|tunnel|traffic|vehicles|route|bridge|expressway|ghat)\b", case=False, regex=True, na=False)]
    out = pd.DataFrame({
        "when": df["published"].dt.tz_convert("Asia/Kolkata").dt.strftime("%d %b %H:%M"), "_t": df["published"],
        "road": df["title"].str.extract(r"\b(NH[- ]?\d+[A-Z]?|National Highway[- ]\d+[A-Z]?|[A-Z][a-z]+(?:-[A-Z][a-z]+)+ (?:National )?(?:[Hh]ighway|[Rr]oad)|"
                                       r"[A-Z][a-z]+ (?:[Pp]ass|[Tt]unnel|[Ee]xpressway|[Gg]hat)|[A-Z][a-z]+-[A-Z][a-z]+ NH)\b", expand=False).fillna("").str.replace(r"National Highway[- ]", "NH-", regex=True).str.replace(r"NH ?(\d)", r"NH-\1", regex=True),
        "state": df["title"].map(_state), "status": df["title"].map(_what), "cause": df["title"].map(_cause),
        "headline": df["title"].str.replace(r" - [^-]+$", "", regex=True), "source": df["source"], "link": df["link"]})
    return out.sort_values("_t", ascending=False).drop(columns="_t").reset_index(drop=True)


def borders() -> pd.DataFrame:
    """Each land crossing for trade: the latest news of it in the last two weeks, and what it says."""
    rows = []
    for name, other, q in CROSSINGS:
        df = _news(f"({q}) (trade OR trucks OR cargo OR border OR crossing) when:14d")
        time.sleep(1.5)
        if df.empty:
            rows.append({"crossing": name, "with": other, "status": "no news in 2 weeks", "when": "", "cause": "", "headline": "", "source": "", "link": ""})
            continue
        words = [w.strip('"').split()[0] for w in re.split(r"\s+OR\s+", q.replace(" border", "").replace(" trade", ""))]
        df = df[df["title"].str.contains("|".join(map(re.escape, words)), case=False, na=False)].sort_values("published", ascending=False)
        if df.empty:
            rows.append({"crossing": name, "with": other, "status": "no news in 2 weeks", "when": "", "cause": "", "headline": "", "source": "", "link": ""})
            continue
        top = next((r for r in df.itertuples() if _what(r.title) != "news"), next(df.itertuples()))
        rows.append({"crossing": name, "with": other, "status": _what(top.title) if _what(top.title) != "news" else "open, no trouble reported",
                     "when": top.published.tz_convert("Asia/Kolkata").strftime("%d %b"), "cause": _cause(top.title),
                     "headline": re.sub(r" - [^-]+$", "", top.title), "source": top.source, "link": top.link})
    return pd.DataFrame(rows)


def sea_news() -> dict[str, str]:
    """The latest headline of each chokepoint that matters most to India."""
    got = {}
    for name, q, must in (("Strait of Hormuz", '"Strait of Hormuz" (ships OR tankers OR shipping)', r"Hormuz"),
                          ("Bab el-Mandeb Strait", '("Red Sea" OR "Bab el-Mandeb" OR Houthi) (ships OR shipping)', r"Red Sea|Mandeb|Houthi"),
                          ("Suez Canal", '"Suez Canal" (ships OR transits OR shipping)', r"Suez"), ("Malacca Strait", '"Malacca Strait" OR "Strait of Malacca" shipping', r"Malacca"),
                          ("Cape of Good Hope", '"Cape of Good Hope" ships rerouted', r"Cape of Good Hope|Cape route"),
                          ("Panama Canal", '"Panama Canal" (ships OR transits OR drought OR shipping)', r"Panama Canal")):
        df = _news(q + " when:7d")
        time.sleep(1.5)
        if not df.empty:
            df = df[df["title"].str.contains(must, case=False, regex=True, na=False)]
        if not df.empty:
            r = df.sort_values("published", ascending=False).iloc[0]
            got[name] = f"{r['published'].tz_convert('Asia/Kolkata'):%d %b}: {re.sub(r' - [^-]+$', '', r['title'])} ({r['source']})"
    return got


# --------------------------------------------------------------------------- kept, and fresh enough
def _kept(name: str, hours: float, make) -> tuple[object, datetime]:
    """What `make` gave, kept in data/blockages for `hours`."""
    p = home() / f"{name}.json"
    if p.exists():
        k = json.loads(p.read_text(encoding="utf-8"))
        at = datetime.fromisoformat(k["at"])
        if datetime.now() - at < timedelta(hours=hours):
            return (pd.DataFrame(k["rows"]) if isinstance(k["rows"], list) else k["rows"]), at
    got = make()
    rows = got.to_dict("records") if isinstance(got, pd.DataFrame) else got
    p.write_text(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "rows": rows}, ensure_ascii=False, default=str), encoding="utf-8")
    return got, datetime.now()


def record(patience: int = 600) -> None:
    """For the scheduled jobs: the sea, the roads and the borders, kept fresh."""
    p = home() / "chokepoints.parquet"
    try:
        if not p.exists() or time.time() - p.stat().st_mtime > 12 * 3600:  # PortWatch changes once a week
            record_chokepoints(patience)
    except Exception as e:  # noqa: BLE001
        log.info("chokepoints: %s", e)
    for name, hours, make in (("roads", 1, roads), ("borders", 3, borders), ("sea_news", 3, sea_news)):
        try:
            _kept(name, hours, make)
        except Exception as e:  # noqa: BLE001
            log.info("%s: %s", name, e)


def register(con) -> None:
    """chokepoints, road_blockages and border_crossings as tables for SQL, from what is kept."""
    t, _ = chokepoints()
    if t is not None:
        con.register("chokepoints", t)
    for name, table in (("roads", "road_blockages"), ("borders", "border_crossings")):
        p = home() / f"{name}.json"
        if p.exists():
            con.register(table, pd.DataFrame(json.loads(p.read_text(encoding="utf-8"))["rows"]))


# --------------------------------------------------------------------------- the screen
def show(a) -> None:
    out = app.out
    which = {w.lower() for w in (a.which or [])} or {"sea", "roads", "borders"}
    out.print(Text("Blockage routes", f"bold {app.LIME}"))
    out.print(Text("Where trade is held up: the sea chokepoints by the ships going through, and India's highways and border crossings from the news.",
                   "dim"))
    status_colour = {"closed in effect": app.LOSS, "slowed": "bold #e0a040", "busier": app.GAIN, "open": "", "shut": app.LOSS, "queues": "bold #e0a040",
                     "open again": app.GAIN, "partly open": "bold #e0a040", "open, no trouble reported": "", "no news in 2 weeks": "dim"}
    paint = {"Status": lambda v: status_colour.get(v, "")}

    if "sea" in which:
        out.print()
        try:
            if not (home() / "chokepoints.parquet").exists() or (time.time() - (home() / "chokepoints.parquet").stat().st_mtime) > 12 * 3600:
                with out.status("Asking IMF PortWatch for the ships through each chokepoint ..."):
                    record_chokepoints(patience=20)
        except Exception as e:  # noqa: BLE001
            out.print(Text(f"PortWatch: {e}. What was kept before is shown.", "#d8c39a"))
        t, asof = chokepoints()
        out.print(Text.assemble(("Sea chokepoints", f"bold {app.LIME}"), (f"   ships a day through each, the week to {asof}; usual: the same weeks a year before. "
                                                                          "From the ships' own AIS signals, by IMF PortWatch, which publishes a week or two behind.", "dim")))
        if t is None:
            out.print(Text("  Nothing kept yet: PortWatch was too busy to answer. Try again in a few minutes; the scheduled jobs keep asking.", "#d8c39a"))
        else:
            rows = [(r.chokepoint, r.ships_a_day, r.tankers_a_day, r.a_year_before, r.last_3_months, f"{r.vs_usual_pct}%" if r.vs_usual_pct == r.vs_usual_pct and r.vs_usual_pct is not None else "–", r.status)
                    for r in t.itertuples()]
            app.emit(app.grid(["Chokepoint", "Ships a day", "Tankers", "A year before", "3 months before", "Of usual", "Status"], rows, paint=paint)[1])
            out.print(Text("Closed in effect: under a fifth of the usual ships. Slowed: under seven in ten. Ships may go round instead: the Cape of Good Hope "
                           "fills when the Red Sea empties.", "dim"))
        try:
            with out.status("The latest news of the chokepoints that matter most to India ..."):
                said, _ = _kept("sea_news", 3, sea_news)
            for k, v in (said or {}).items():
                out.print(Text.assemble(("  • ", app.LIME), (f"{k}: ", "bold"), v))
        except Exception as e:  # noqa: BLE001
            out.print(Text(f"  News: {e}", "dim"))

    if "roads" in which:
        out.print()
        with out.status("Reading the news of roads shut in India ..."):
            r, at = _kept("roads", 1, roads)
        out.print(Text.assemble(("India: roads shut or jammed", f"bold {app.LIME}"), (f"   the last three days of news, the newest first; read {at:%d %b %H:%M}. "
                                                                                      "India publishes no feed of closed roads, so this is what the papers report.", "dim")))
        if r is None or len(r) == 0:
            out.print(Text("  No road closures in the news of the last three days.", "dim"))
        else:
            rows = [(x["when"], x["road"] or "–", x["state"] or "–", x["status"], x["cause"] or "–", x["headline"][:90], x["source"] or "") for x in r.to_dict("records")[:40]]
            app.emit(app.grid(["When", "Road", "State", "Status", "Why", "Headline", "Source"], rows, paint=paint)[1])

    if "borders" in which:
        out.print()
        with out.status(f"Reading the news of {len(CROSSINGS)} border crossings ..."):
            b, at = _kept("borders", 3, borders)
        out.print(Text.assemble(("India: border crossings for trade", f"bold {app.LIME}"), (f"   the latest news of each in two weeks; read {at:%d %b %H:%M}", "dim")))
        rows = [(x["crossing"], x["with"], x["status"], x["when"] or "–", x["cause"] or "–", (x["headline"] or "")[:90]) for x in b.to_dict("records")]
        app.emit(app.grid(["Crossing", "With", "Status", "When", "Why", "Latest news"], rows, paint=paint)[1])
    out.print(Text("blockages sea · blockages roads · blockages borders: one part only. SQL: select * from chokepoints, road_blockages, border_crossings.", "dim"))


def tab(text: str = "") -> bool:
    """In a tab of its own, as the other screens of Options."""
    from . import shell

    shell.open_tab(f"blockages {text}".strip(), said="Blockage routes opens in a tab of its own.")
    return True
