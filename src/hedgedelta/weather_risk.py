"""El Niño and La Niña, tropical cyclones and tornadoes for the Weather screen.

- El Niño: NOAA's Oceanic Niño Index (ONI) since 1950 and the outlook of NOAA's Climate Prediction Center, both public. What El Niño
  and La Niña did to this place is worked out from NASA's monthly record of it since 1981.
- Cyclones: IBTrACS (NOAA NCEI), every tropical storm track since 1981 that came within 300 km. Public.
- Tornadoes: NOAA's Storm Prediction Center, the USA from 1950 to the last full year. No such public list exists for other countries."""
from __future__ import annotations

import csv
import re
import time
from collections import defaultdict
from datetime import date, datetime

from . import app

STORM_KM, TORNADO_KM = 300, 100
SINCE = 1981
SEASONS = ["DJF", "JFM", "FMA", "MAM", "AMJ", "MJJ", "JJA", "JAS", "ASO", "SON", "OND", "NDJ"]  # three months; the middle one counts
IBTRACS = "https://www.ncei.noaa.gov/data/international-best-track-archive-for-climate-stewardship-ibtracs/v04r01/access/csv/ibtracs.{}.list.v04r01.csv"
SPC = "https://www.spc.noaa.gov/wcm/data/1950-{}_actual_tornadoes.csv"


def _text(url: str, what: str) -> str:
    import requests

    from .weather import AGENT

    try:
        r = requests.get(url, headers=AGENT, timeout=120)
        r.raise_for_status()
        return r.text
    except requests.RequestException as e:
        raise app.Stop(f"{what} did not answer: {e}") from None


def _file(name: str, url: str, days: float, what: str):
    """A large public file, kept in data/weather and fetched again after so many days."""
    import requests

    from .weather import AGENT, folder

    f = folder() / name
    if f.exists() and time.time() - f.stat().st_mtime < days * 86400:
        return f
    part = f.with_suffix(".part")
    try:
        with requests.get(url, headers=AGENT, timeout=300, stream=True) as r:
            r.raise_for_status()
            with open(part, "wb") as out:
                for chunk in r.iter_content(1 << 20):
                    out.write(chunk)
        part.replace(f)
    except requests.RequestException as e:
        if f.exists():
            return f  # the older copy
        raise app.Stop(f"{what} did not answer: {e}") from None
    return f


# --------------------------------------------------------------------------- El Niño
def oni() -> dict[tuple[int, int], float]:
    """{(year, middle month of the season): ONI}. Above +0.5 is El Niño, below -0.5 La Niña."""
    from .weather import _kept

    text = _kept("noaa_oni", 7, lambda: _text("https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt", "NOAA's El Niño index"))
    out = {}
    for line in text.splitlines():
        p = line.split()
        if len(p) == 4 and p[0] in SEASONS:
            m = SEASONS.index(p[0]) + 1
            out[(int(p[1]), m)] = float(p[3])
    return out


def outlook() -> str:
    """NOAA's own one-line outlook, as it stands."""
    from .weather import _kept

    try:
        page = _kept("noaa_enso_outlook", 1, lambda: _text("https://www.cpc.ncep.noaa.gov/products/analysis_monitoring/enso_advisory/ensodisc.shtml", "NOAA's El Niño outlook"))
    except app.Stop:
        return ""
    import html

    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    m = re.search(r"Synopsis:\s*(.+?\.)(?:\s{2,}|$)", text, re.S)
    return " ".join(m[1].split()) if m else ""


def state(v: float | None) -> str:
    return "–" if v is None else "El Niño" if v >= 0.5 else "La Niña" if v <= -0.5 else "neutral"


def effect(rows, index: dict) -> dict[int, dict]:
    """For each calendar month, how much warmer and wetter it was here in El Niño and in La Niña months than in the others, from 1981 on.
    The warming over the years is taken out first, so that recent El Niños do not look warm only because the years are warmer."""
    import numpy as np

    out = {}
    for mo in range(1, 13):
        xs = [(y, t, r) for y, m, t, r in rows if m == mo and (y, mo) in index]
        if len(xs) < 15:
            continue
        years = np.array([x[0] for x in xs], dtype=float)
        temp, rain = np.array([x[1] for x in xs]), np.array([x[2] for x in xs])
        trend = np.polyval(np.polyfit(years, temp, 1), years)
        anom = temp - trend
        kind = np.array([state(index[(int(y), mo)]) for y in years])
        res = {}
        for k in ("El Niño", "La Niña"):
            sel, rest = kind == k, kind == "neutral"
            if sel.sum() >= 3 and rest.sum() >= 3:
                usual_rain = rain[rest].mean()
                res[k] = {"temp": float(anom[sel].mean() - anom[rest].mean()), "rain": float(rain[sel].mean() / usual_rain - 1) if usual_rain >= 10 else None, "n": int(sel.sum())}  # a dry month: a few mm more reads as hundreds of per cent
        out[mo] = res
    return out


# --------------------------------------------------------------------------- cyclones
def basins(lat: float, lon: float) -> list[str]:
    """IBTrACS basins whose storms can come within 300 km of this point."""
    lon = (lon + 180) % 360 - 180
    out = []
    if lat > -5:
        if 25 <= lon <= 105:
            out.append("NI")
        if lon >= 95 or lon <= -175:
            out.append("WP")
        if -180 <= lon <= -75:
            out.append("EP")
        if -110 <= lon <= 15:
            out.append("NA")
    if lat < 5:
        if 10 <= lon <= 140:
            out.append("SI")
        if lon >= 130 or lon <= -110:
            out.append("SP")
        if -60 <= lon <= 0:
            out.append("SA")
    return out


def cyclones(p: dict) -> list[dict]:
    """Every tropical storm since 1981 that came within 300 km: its name, when it was nearest, how near, and its strongest wind then."""
    from .weather import _kept, _km

    def fetch():
        found: dict[str, dict] = {}
        for b in basins(p["lat"], p["lon"]):
            f = _file(f"ibtracs_{b}.csv", IBTRACS.format(b), 30, "IBTrACS, the storm tracks")
            with open(f, newline="", encoding="utf-8", errors="replace") as fh:
                rows = csv.reader(fh)
                head = next(rows)
                next(rows)  # the units
                at = {k: head.index(k) for k in ("SID", "SEASON", "NAME", "ISO_TIME", "NATURE", "LAT", "LON", "WMO_WIND", "USA_WIND")}
                for r in rows:
                    try:
                        if int(r[at["SEASON"]]) < SINCE:
                            continue
                        lat, lon = float(r[at["LAT"]]), float(r[at["LON"]])
                    except ValueError:
                        continue
                    if abs(lat - p["lat"]) > 3.5:
                        continue
                    km = _km(p, (lon, lat))
                    if km > STORM_KM:
                        continue
                    wind = max((float(v) for v in (r[at["WMO_WIND"]], r[at["USA_WIND"]]) if v.strip()), default=None)
                    s = found.setdefault(r[at["SID"]], {"name": r[at["NAME"]].title(), "km": km, "when": r[at["ISO_TIME"]][:10], "wind": wind, "nature": r[at["NATURE"]]})
                    if km < s["km"]:
                        s["km"], s["when"] = km, r[at["ISO_TIME"]][:10]
                    if wind is not None and (s["wind"] is None or wind > s["wind"]):
                        s["wind"] = wind
        return sorted(found.values(), key=lambda s: s["when"], reverse=True)

    return _kept(f"cyclones_{p['lat']:.2f}_{p['lon']:.2f}", 30, fetch)


def strength(kt: float | None) -> str:
    """The Saffir-Simpson scale by the strongest wind seen near the place."""
    if kt is None:
        return "–"
    for top, name in ((34, "depression"), (64, "tropical storm"), (83, "cyclone, category 1"), (96, "category 2"), (113, "category 3"), (137, "category 4")):
        if kt < top:
            return name
    return "category 5"


# --------------------------------------------------------------------------- tornadoes
def tornadoes(p: dict) -> list[dict] | None:
    """Tornadoes within 100 km since 1981, for a place in the USA; None elsewhere, where there is no public list."""
    from .weather import _kept, _km

    if p.get("code") != "us":
        return None

    def fetch():
        year = date.today().year - 1
        for y in (year, year - 1, year - 2):
            try:
                f = _file("spc_tornadoes.csv", SPC.format(y), 60, "NOAA's tornado list")
                break
            except app.Stop:
                continue
        else:
            raise app.Stop("NOAA's tornado list did not answer.")
        out = []
        with open(f, newline="", encoding="utf-8", errors="replace") as fh:
            for r in csv.DictReader(fh):
                try:
                    if int(r["yr"]) < SINCE:
                        continue
                    lat, lon = float(r["slat"]), float(r["slon"])
                except (ValueError, KeyError):
                    continue
                if abs(lat - p["lat"]) > 1.2:
                    continue
                km = _km(p, (lon, lat))
                if km <= TORNADO_KM:
                    out.append({"when": r["date"], "ef": int(r["mag"]) if r["mag"].lstrip("-").isdigit() else -9, "km": km,
                                "hurt": int(r["inj"] or 0), "dead": int(r["fat"] or 0), "miles": float(r["len"] or 0)})
        return sorted(out, key=lambda t: t["when"], reverse=True)

    return _kept(f"tornadoes_{p['lat']:.2f}_{p['lon']:.2f}", 60, fetch)


def by_month(items: list[dict], years: int) -> dict[int, float]:
    """How many a year fell in each calendar month, on average."""
    count = defaultdict(int)
    for x in items:
        count[datetime.strptime(x["when"][:10], "%Y-%m-%d").month] += 1
    return {m: count[m] / years for m in range(1, 13)}
