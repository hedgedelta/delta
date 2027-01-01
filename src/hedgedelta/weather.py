"""Weather (Options, 3): any town, state or country. The past 5 years as measured, the next 12 months and 5 years as the climate
models see them, with the spread between models, and what NASA's satellites saw nearby: storms, floods, fires, volcanoes.

Sources, all free:
- the place: OpenStreetMap (Nominatim), at most one request a second, which a person typing never reaches;
- the past: NASA POWER, daily values from satellites and the MERRA-2 analysis, public;
- the years ahead: seven CMIP6 climate models through Open-Meteo, free for non-commercial use only;
- the events: NASA EONET, public.

No one can say the weather of a day a year or two ahead. Climate models give the likely range of a month or a year; that range,
and how far the method was off over the past two years, stand on the screen next to every figure."""
from __future__ import annotations

import json
import math
import re
import statistics
import time
from collections import defaultdict
from datetime import date, datetime, timedelta

from rich.text import Text

from . import app

AGENT = {"User-Agent": "delta-weather/1.0"}
MODELS = ["CMCC_CM2_VHR4", "FGOALS_f3_H", "HiRAM_SIT_HR", "MRI_AGCM3_2_S", "EC_Earth3P_HR", "MPI_ESM1_2_XR", "NICAM16_8S"]
POWER = ["T2M", "T2M_MAX", "T2M_MIN", "PRECTOTCORR", "RH2M", "WS10M", "PRECSNOLAND", "SNODP"]
YEARS = 5
NEAR = 3.0  # degrees around the place for the satellite events, about 330 km
RAINY = 1.0  # mm in a day
HOT = 35.0  # °C
PAUSE = 12  # seconds between two climate models asked of the free service (see models)
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def folder():
    f = app.data() / "weather"
    f.mkdir(parents=True, exist_ok=True)
    return f


def _get(url: str, params: dict, what: str, timeout: int = 90):
    import requests

    for attempt in range(3):
        try:
            r = requests.get(url, params=params, headers=AGENT, timeout=timeout)
            if r.status_code == 429:  # too many asked of the free service in this minute, or this hour
                if "hour" in r.text.lower():
                    raise app.Stop(f"{what}: the free service's limit for this hour is used up. Try again within the hour.")
                if attempt < 2:
                    busy = "are" if what.endswith("models") else "is"
                    app.err.print(Text(f"  {what} {busy} busy (the free service allows a set amount each minute); trying again in {20 * (attempt + 1)} seconds.", "dim"))
                    time.sleep(20 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            if attempt == 2:
                raise app.Stop(f"{what} did not answer: {e}") from None
            time.sleep(2 * (attempt + 1))
    raise app.Stop(f"{what} is busy. Try again in a minute.")


def _kept(name: str, days: float, fetch):
    """The answer saved under data/weather, fetched again when older than this many days."""
    file = folder() / f"{re.sub(r'[^0-9A-Za-z_.-]', '_', name)}.json"
    if file.exists() and time.time() - file.stat().st_mtime < days * 86400:
        try:
            return json.loads(file.read_text(encoding="utf-8"))
        except ValueError:
            pass
    got = fetch()
    part = file.with_suffix(".part")
    part.write_text(json.dumps(got), encoding="utf-8")
    part.replace(file)
    return got


# --------------------------------------------------------------------------- the place
COORDS = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*[, ]\s*(-?\d{1,3}(?:\.\d+)?)\s*$")
ISO = re.compile(r"^([A-Za-z]{2})(?:-([A-Za-z0-9]{1,3}))?$")  # IN, or IN-ML: ISO 3166-1 and 3166-2


def _osm(params: dict) -> list[dict]:
    key = "_".join(f"{k}={v}" for k, v in sorted(params.items())).lower()
    return _kept(f"place_{re.sub(r'\W+', '_', key)[:80]}", 90, lambda: _get("https://nominatim.openstreetmap.org/search",
                                                                            {**params, "format": "jsonv2", "addressdetails": 1, "limit": 5, "accept-language": "en"}, "OpenStreetMap"))


def _place(p: dict) -> dict:
    a = p.get("address", {})
    town = a.get("city") or a.get("town") or a.get("village") or a.get("municipality") or a.get("county") or a.get("state_district") or ""
    state, country = a.get("state") or a.get("region") or "", a.get("country") or ""
    kind = "country" if p.get("addresstype") == "country" else "state" if p.get("addresstype") in ("state", "region", "province") else "place"
    name = p.get("name") or town or state or country
    code = a.get("country_code", "")
    return {"name": name, "state": "" if kind != "place" else state, "country": "" if kind == "country" else country, "kind": kind, "code": code,
            "iso": a.get("ISO3166-2-lvl4") or code.upper(), "lat": float(p["lat"]), "lon": float(p["lon"])}


def places(text: str) -> list[dict]:
    """Up to 5 places for 'Pune', 'Maharashtra', 'India', 'Pune, India', 'shillong, IN-ML', 'IN', or '25.57, 91.88'.
    A small place that is not on the map gives way to the next larger one in the search, and the place says so in its 'note'."""
    if m := COORDS.match(text):
        lat, lon = float(m[1]), float(m[2])
        if abs(lat) <= 90 and abs(lon) <= 180:
            try:
                got = _kept(f"where_{lat:.3f}_{lon:.3f}", 90, lambda: _get("https://nominatim.openstreetmap.org/reverse",
                                                                          {"lat": lat, "lon": lon, "format": "jsonv2", "zoom": 14, "addressdetails": 1, "accept-language": "en"}, "OpenStreetMap"))
                p = _place(got) if got.get("lat") else None
            except app.Stop:
                p = None
            p = p or {"name": f"{lat:.3f}, {lon:.3f}", "state": "", "country": "", "kind": "place", "code": "", "iso": ""}
            return [{**p, "kind": "place", "lat": lat, "lon": lon, "note": "At the point you gave."}]
    parts = [x.strip() for x in text.split(",") if x.strip()]
    codes = [ISO.match(x) for x in parts]
    words = [x for x, c in zip(parts, codes) if not c]
    cc = next((c[1].lower() for c in codes if c), "")
    sub = next((f"{c[1]}-{c[2]}".upper() for c in codes if c and c[2]), "")
    if not words:  # only codes: the country, or its state
        found = _osm({"country": cc, **({"state": sub.split("-")[1]} if sub else {})}) if cc else []
        return [_place(x) for x in found[:1]]
    def search(q):
        found = [_place(x) for x in _osm({"q": q, **({"countrycodes": cc} if cc else {})})]
        return ([x for x in found if x["iso"].upper() == sub] or found) if sub else found

    missing = []
    while words:
        if found := search(", ".join(words)):
            break
        if len(words) > 1:  # 'mawdiangdiang, shillong': on the map, but its address names another part of town
            rest = search(", ".join(words[1:]))
            if found := [x for x in search(words[0]) if rest and _km(rest[0], (x["lon"], x["lat"])) <= 100]:
                break
            if rest and (found := finer(words[0], rest[0], cc)):  # villages and spellings the main map does not have
                break
        elif re.fullmatch(r"\d{6}", words[0]) and (found := [_place(x) for x in _osm({"postalcode": words[0], "countrycodes": cc or "in"})]):
            for x in found:  # an Indian PIN code
                x["note"] = f"The area of PIN code {words[0]}."
            break
        missing.append(words.pop(0))  # 'umswali, shillong, meghalaya': Umswali is not on the map; Shillong is
    seen, unique = set(), []
    for p in found:
        k = (p["name"], p["state"], p["country"])
        if k not in seen:
            seen.add(k)
            if missing:
                p["note"] = f"'{', '.join(missing)}' is not on OpenStreetMap, GeoNames or Photon, so this is the next place in your search. For the exact spot, type its coordinates: weather 25.57, 91.88"
            unique.append(p)
    return unique


def finer(name: str, near: dict, cc: str = "") -> list[dict]:
    """A village or locality the main map does not have, near the larger place named after it: GeoNames' list for the country (every
    village it knows, with other spellings), then Photon (OpenStreetMap with spelling-tolerant search). The same name within 60 km of
    that place, or a near spelling within 25 km: further out a near spelling is more often another village."""
    import difflib

    code = (cc or near.get("code") or "").upper()
    out = []
    if code:
        for g in geonames(code):
            km = _km(near, (g[2], g[1]))
            if km <= 60:
                names = [g[0], *g[3]]
                score = max(difflib.SequenceMatcher(None, name.lower(), n.lower()).ratio() for n in names)
                if score == 1 or (score >= 0.85 and km <= 25):
                    out.append((score, g))
    if out:
        score, g = max(out, key=lambda x: x[0])
        return [{**near, "name": g[0], "kind": "place", "lat": g[1], "lon": g[2],
                 "note": f"From GeoNames' list of places" + ("" if score == 1 else f", the nearest spelling to '{name}'") + "."}]
    try:
        got = _kept(f"photon_{re.sub(r'\W+', '_', name.lower())}_{near['lat']:.2f}_{near['lon']:.2f}", 90,
                    lambda: _get("https://photon.komoot.io/api/", {"q": name, "lat": near["lat"], "lon": near["lon"], "limit": 5, "lang": "en"}, "Photon"))
    except app.Stop:
        return []
    for f in got.get("features", []):
        lon, lat = f["geometry"]["coordinates"][:2]
        n = f["properties"].get("name", "")
        km, score = _km(near, (lon, lat)), difflib.SequenceMatcher(None, name.lower(), n.lower()).ratio()
        if (score == 1 and km <= 60) or (score >= 0.85 and km <= 25):
            return [{**near, "name": n, "kind": "place", "lat": lat, "lon": lon, "note": f"From Photon (OpenStreetMap), the nearest spelling to '{name}'."}]
    return []


def geonames(code: str) -> list[tuple]:
    """(name, lat, lon, other names) of every populated place and locality GeoNames lists for the country: about 15 MB for India,
    fetched once a quarter and kept in data/weather. Free under CC BY 4.0."""
    import io
    import pickle
    import zipfile

    f = folder() / f"geonames_{code}.pickle"
    if f.exists() and time.time() - f.stat().st_mtime < 90 * 86400:
        return pickle.loads(f.read_bytes())
    import requests

    try:
        r = requests.get(f"https://download.geonames.org/export/dump/{code}.zip", headers=AGENT, timeout=300)
        r.raise_for_status()
    except requests.RequestException:
        return pickle.loads(f.read_bytes()) if f.exists() else []
    out = []
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        for line in io.TextIOWrapper(z.open(f"{code}.txt"), encoding="utf-8"):
            c = line.rstrip("\n").split("\t")
            if len(c) > 7 and c[6] in ("P", "L", "S", "T"):  # towns and villages, areas, buildings, hills
                out.append((c[1], float(c[4]), float(c[5]), tuple(n for n in c[3].split(",") if n and n.isascii())[:8]))
    part = f.with_suffix(".part")
    part.write_bytes(pickle.dumps(out))
    part.replace(f)
    return out


def label(p: dict) -> str:
    return ", ".join(dict.fromkeys(x for x in (p["name"], p["state"], p["country"]) if x))


# --------------------------------------------------------------------------- the past: NASA POWER
def past(p: dict, first: date, last: date) -> dict[date, dict]:
    where = f"{p['lat']:.2f}_{p['lon']:.2f}"

    def fetch():
        got = _get("https://power.larc.nasa.gov/api/temporal/daily/point",
                   {"parameters": ",".join(POWER), "community": "AG", "latitude": f"{p['lat']:.4f}", "longitude": f"{p['lon']:.4f}",
                    "start": f"{first:%Y%m%d}", "end": f"{last:%Y%m%d}", "format": "JSON"}, "NASA POWER", timeout=180)
        return {"values": got["properties"]["parameter"], "height": got["geometry"]["coordinates"][2] if len(got["geometry"]["coordinates"]) > 2 else None}

    got = _kept(f"past2_{where}_{first:%Y%m%d}_{last:%Y%m%d}", 1, fetch)
    days: dict[date, dict] = {}
    for k, series in got["values"].items():
        for d, v in series.items():
            if v is not None and v > -900:
                days.setdefault(datetime.strptime(d, "%Y%m%d").date(), {})[k] = v
    return {"days": days, "height": got.get("height")}


# --------------------------------------------------------------------------- the past, as fine as it comes: ERA5-Land
FINE = {"temperature_2m_mean": "T2M", "temperature_2m_max": "T2M_MAX", "temperature_2m_min": "T2M_MIN", "precipitation_sum": "PRECTOTCORR",
        "snowfall_sum": "PRECSNOLAND", "relative_humidity_2m_mean": "RH2M", "wind_speed_10m_mean": "WS10M"}


def height(p: dict) -> float | None:
    """The ground's height at the spot, from Copernicus' 90 m map through Open-Meteo."""
    try:
        got = _kept(f"height_{p['lat']:.4f}_{p['lon']:.4f}", 365, lambda: _get("https://api.open-meteo.com/v1/elevation",
                                                                               {"latitude": f"{p['lat']:.4f}", "longitude": f"{p['lon']:.4f}"}, "The height map"))
        return float(got["elevation"][0])
    except (app.Stop, KeyError, IndexError, TypeError, ValueError):
        return None


def finest(p: dict, first: date, last: date) -> dict | None:
    """ERA5-Land (ECMWF, about 9 km) through Open-Meteo's archive: temperatures set to the spot's height, rain, snow, humidity, wind.
    None when it does not answer; NASA's 50 km record then stands alone."""
    def fetch():
        got = _get("https://archive-api.open-meteo.com/v1/archive",
                   {"latitude": f"{p['lat']:.4f}", "longitude": f"{p['lon']:.4f}", "start_date": first.isoformat(), "end_date": last.isoformat(),
                    "daily": ",".join(FINE), "models": "era5_land", "timezone": "auto"}, "The 9 km record (ERA5-Land)", timeout=180)
        return {"daily": got.get("daily", {}), "height": got.get("elevation")}

    try:
        got = _kept(f"fine_{p['lat']:.3f}_{p['lon']:.3f}_{first:%Y%m%d}_{last:%Y%m%d}", 1, fetch)
    except app.Stop as e:
        app.err.print(Text(f"  {e}", "dim"))
        return None
    daily = got["daily"]
    days: dict[date, dict] = {}
    for i, d in enumerate(daily.get("time", [])):
        v = {}
        for k, name in FINE.items():
            x = (daily.get(k) or [None] * (i + 1))[i]
            if x is not None:
                v[name] = x / 3.6 if k == "wind_speed_10m_mean" else x  # km/h to m/s; fresh snow in cm is about mm of water
        if v:
            days[date.fromisoformat(d)] = v
    if len(days) < 300:
        return None
    return {"days": days, "grid": "ERA5-Land (ECMWF, about 9 km)", "height": got.get("height")}


# --------------------------------------------------------------------------- the models
def models(p: dict, first: date, last: date) -> dict[str, dict[date, dict]]:
    """{model: {day: {mean, max, rain}}}. One request a model: the free service counts by the amount asked for, and all seven at once is too
    much for one minute."""
    where = f"{p['lat']:.2f}_{p['lon']:.2f}"
    out: dict[str, dict[date, dict]] = {}
    last_ask = [0.0]
    for i, m in enumerate(MODELS):
        def fetch(m=m, i=i):
            # ten years of days of one model is about a sixth of what the free service allows in a minute: asked one after another
            # without a pause, the fifth or sixth was refused and the screen waited a minute. A pause of 12 seconds keeps under it.
            wait = PAUSE - (time.time() - last_ask[0])
            if last_ask[0] and wait > 0:
                app.err.print(Text(f"  Climate model {i + 1} of {len(MODELS)} in {wait:.0f} seconds (kept for a month after this).", "dim"))
                time.sleep(wait)
            last_ask[0] = time.time()
            return _get("https://climate-api.open-meteo.com/v1/climate",
                        {"latitude": f"{p['lat']:.4f}", "longitude": f"{p['lon']:.4f}", "start_date": first.isoformat(), "end_date": last.isoformat(),
                         "models": m, "daily": "temperature_2m_mean,temperature_2m_max,precipitation_sum,snowfall_sum"}, "The climate models", timeout=180)
        try:
            try:
                got = _kept(f"model2_{m}_{where}_{first:%Y}_{last:%Y}", 30, fetch)
            except app.Stop:
                old = folder() / f"model_{m}_{where}_{first:%Y}_{last:%Y}.json"  # saved before snow was asked for: no snow, the rest holds
                if not old.exists():
                    raise
                got = json.loads(old.read_text(encoding="utf-8"))
        except app.Stop as e:
            if out:  # fewer models: the range is narrower, and the screen says how many
                app.err.print(Text(f"  {e} Showing {len(out)} of {len(MODELS)} models.", "dim"))
                break
            raise
        daily = got.get("daily", {})
        cols = {k: daily.get(v) or daily.get(f"{v}_{m}") for k, v in (("mean", "temperature_2m_mean"), ("max", "temperature_2m_max"), ("rain", "precipitation_sum"), ("snow", "snowfall_sum"))}
        if cols["mean"]:
            out[m] = {date.fromisoformat(d): {k: (c[i] if c and i < len(c) else None) for k, c in cols.items()} for i, d in enumerate(daily.get("time", []))}
    return out


# --------------------------------------------------------------------------- the events: NASA EONET
def events(p: dict, first: date) -> list[dict]:
    box = ",".join(f"{v:.2f}" for v in (p["lon"] - NEAR, min(p["lat"] + NEAR, 89.9), p["lon"] + NEAR, max(p["lat"] - NEAR, -89.9)))
    got = _kept(f"events_{p['lat']:.1f}_{p['lon']:.1f}_{first:%Y%m}", 1, lambda: _get("https://eonet.gsfc.nasa.gov/api/v3/events",
                                                                                     {"bbox": box, "status": "all", "start": first.isoformat(), "limit": 500}, "NASA EONET"))
    out = []
    for e in got.get("events", []):
        geo = [g for g in e.get("geometry", []) if g.get("type") == "Point"]
        if not geo:
            continue
        near = min(geo, key=lambda g: _km(p, g["coordinates"]))
        out.append({"when": datetime.fromisoformat(geo[-1]["date"].replace("Z", "+00:00")).date(), "title": e.get("title", ""),
                    "kind": ", ".join(c.get("title", "") for c in e.get("categories", [])), "km": _km(p, near["coordinates"]),
                    "size": f"{near['magnitudeValue']:,.0f} {near.get('magnitudeUnit') or ''}".strip() if near.get("magnitudeValue") else ""})
    return sorted((e for e in out if e["when"] >= first), key=lambda e: e["when"], reverse=True)


def _km(p: dict, lonlat) -> float:
    lon, lat = lonlat[0], lonlat[1]
    a = math.sin(math.radians(lat - p["lat"]) / 2) ** 2 + math.cos(math.radians(p["lat"])) * math.cos(math.radians(lat)) * math.sin(math.radians(lon - p["lon"]) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(min(1.0, a)))


# --------------------------------------------------------------------------- working it out
def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def monthly_models(runs: dict[str, dict[date, dict]]) -> dict[str, dict[tuple[int, int], dict]]:
    """{model: {(year, month): {mean, max, min, rain (the month's total), hot (days)}}}"""
    out = {}
    for m, days in runs.items():
        by = defaultdict(list)
        for d, v in days.items():
            by[(d.year, d.month)].append(v)
        out[m] = {k: {"mean": _mean(x["mean"] for x in vs), "max": _mean(x["max"] for x in vs), "min": _mean(x.get("min") for x in vs),
                      "rain": sum(x["rain"] or 0 for x in vs), "snow": sum(x.get("snow") or 0 for x in vs), "hot": sum(1 for x in vs if (x["max"] or -99) >= HOT)} for k, vs in by.items()}
    return out


def monthly_past(days: dict[date, dict]) -> dict[tuple[int, int], dict]:
    by = defaultdict(list)
    for d, v in days.items():
        by[(d.year, d.month)].append(v)
    return {k: {"mean": _mean(x.get("T2M") for x in vs), "max": _mean(x.get("T2M_MAX") for x in vs), "min": _mean(x.get("T2M_MIN") for x in vs),
                "rain": sum(x.get("PRECTOTCORR") or 0 for x in vs), "snow": sum(x.get("PRECSNOLAND") or 0 for x in vs), "cover": sum(1 for x in vs if (x.get("SNODP") or 0) >= 1),
                "hot": sum(1 for x in vs if (x.get("T2M_MAX") or -99) >= HOT), "n": len(vs)} for k, vs in by.items()}


def bias(seen: dict, runs: dict, years: list[int]) -> dict[str, dict[int, dict]]:
    """For each model and calendar month, how far it was from NASA over these years: temperature as a difference, rain as a ratio."""
    out = {}
    for m, months in runs.items():
        out[m] = {}
        for mo in range(1, 13):
            pairs = [(seen[(y, mo)], months[(y, mo)]) for y in years if (y, mo) in seen and (y, mo) in months and seen[(y, mo)]["n"] >= 25]
            if not pairs:
                continue
            fix = {k: _mean(a[k] - b[k] for a, b in pairs if a[k] is not None and b[k] is not None) or 0.0 for k in ("mean", "max")}
            obs, mod = sum(a["rain"] for a, _ in pairs), sum(b["rain"] for _, b in pairs)
            fix["rain"] = min(max(obs / mod, 0.2), 5.0) if mod > 1 else 1.0
            fix["hot"] = _mean(a["hot"] - b["hot"] for a, b in pairs) or 0.0
            out[m][mo] = fix
    return out


def corrected(runs: dict, fixes: dict, keys) -> dict[tuple[int, int], dict[str, list[float]]]:
    """{(year, month): {what: [one value per model, corrected]}}"""
    out: dict = defaultdict(lambda: defaultdict(list))
    for m, months in runs.items():
        for k in keys:
            y, mo = k
            v, f = months.get(k), fixes.get(m, {}).get(mo)
            if v is None or f is None:
                continue
            for what in ("mean", "max"):
                if v[what] is not None:
                    out[k][what].append(v[what] + f[what])
            out[k]["rain"].append(v["rain"] * f["rain"])
            out[k]["snow"].append(v.get("snow") or 0.0)  # as the model has it, in cm: NASA's snow is in mm of water, so no correction
            out[k]["hot"].append(max(0.0, v["hot"] + f["hot"]))
    return out


def f1(x, sign: bool = False) -> str:
    """One decimal, as text, so that the table does not add a second one."""
    if x is None:
        return "–"
    if abs(x) < 0.05:
        return "0.0"
    return f"{x:+.1f}" if sign else f"{x:.1f}"


def spread(xs: list[float]) -> tuple[float, float, float] | None:
    return (statistics.median(xs), min(xs), max(xs)) if xs else None


# --------------------------------------------------------------------------- the screen
def show(a) -> None:
    text = " ".join(a.place).strip()
    if not text:
        raise app.Stop("Say which place: weather pune, weather maharashtra, weather india, or weather pune, india")
    with app.loading():
        found = places(text)
    if not found:
        raise app.Stop(f"No place called '{text}' was found. Try the town with its state or country: weather pune, maharashtra")
    p = found[0]
    today = date.today()
    first, last = date(today.year - YEARS, today.month, 1), today - timedelta(days=4)  # NASA is a few days behind
    with app.loading():
        seen_days = past(p, first, last)
        fine = finest(p, first, last)
        if fine:
            for d, v in fine["days"].items():
                seen_days["days"].setdefault(d, {}).update(v)
            seen_days["fine"] = fine["grid"]
            seen_days["height"] = fine.get("height") or seen_days.get("height")
        try:
            from . import weather_local

            local = weather_local.record(p, first, last)
        except app.Stop as e:
            local = None
            app.err.print(Text(f"  {e}", "dim"))
        spot = height(p)
        if local:  # the station's own readings first, month by month: a month it reported on 4 days in 5 or more is the station's
            from collections import Counter

            sh = local["station"].get("height")
            lapse = (sh - spot) * 0.0065 if sh is not None and spot is not None else 0.0  # air cools about 0.65 °C every 100 m up
            local["lapse"] = lapse
            if abs(lapse) >= 0.3:
                for v in local["days"].values():
                    for k in ("T2M", "T2M_MAX", "T2M_MIN"):
                        if k in v:
                            v[k] += lapse

            have = Counter((d.year, d.month, k) for d, v in local["days"].items() for k in v)
            span = Counter((d.year, d.month) for d in seen_days["days"])
            months = set()
            for d, v in local["days"].items():
                keep = {k: x for k, x in v.items() if have[(d.year, d.month, k)] >= 0.8 * span.get((d.year, d.month), 31)}
                if keep:
                    seen_days["days"].setdefault(d, {}).update(keep)
                    months.add((d.year, d.month))
            seen_days["local"] = {**local, "months": months}
        if spot is not None:
            seen_days["height"] = spot
        try:
            runs = models(p, date(today.year - YEARS + 1, 1, 1), date(today.year + YEARS, 12, 31))
        except app.Stop as e:  # the rest of the screen still holds
            runs = {}
            app.err.print(Text(f"  {e}", "dim"))
        near = events(p, first)
        risk = risks(p)
        try:
            from . import weather_imd

            risk["imd"] = weather_imd.record(p)
        except app.Stop as e:
            risk["imd"] = None
            risk["why"].append(str(e))
    learned, why = None, None
    from . import weather_ml

    if not getattr(a, "learn", False):
        why = "add --learn, or choose 4 in Options, for the machine learning and deep learning forecast."
    elif not (why := weather_ml.ready()):
        app.err.print(Text("  Training the machine learning and deep learning models on this place's record since 1981; the first time takes about a minute.", "dim"))
        with app.loading():
            try:
                learned = weather_ml.forecast(p)
            except app.Stop as e:
                why = str(e)
    app.emit(screen(p, found[1:], seen_days, runs, near, today, first, last, learned, why, risk))


def risks(p: dict) -> dict:
    """El Niño, cyclones and tornadoes; what does not answer is left out, and the screen says why."""
    from . import weather_ml, weather_risk as wr

    out, why = {}, []
    for key, fn in (("oni", wr.oni), ("outlook", wr.outlook), ("history", lambda: weather_ml.history(p)), ("cyclones", lambda: wr.cyclones(p)), ("tornadoes", lambda: wr.tornadoes(p))):
        try:
            out[key] = fn()
        except app.Stop as e:
            out[key] = None
            why.append(str(e))
    if out.get("oni") and out.get("history"):
        out["effect"] = wr.effect(out["history"], out["oni"])
    out["why"] = why
    return out


def _learned(r, why):
    """The machine learning (trees) and deep learning (LSTM) forecasts, and how they did on the two years they did not see."""
    L = app.LIME
    yield Text("")
    yield Text("Learned from the record (machine learning and deep learning)", f"bold {L}")
    if not r:
        yield Text(f"Not shown: {why}" if why else "Not shown.", "dim")
        return
    yield Text(f"Trained on {r['months']} months since {r['since']} at this place. ML: gradient-boosted trees. DL: an LSTM network reading the last 36 months. "
               "Each gives the 10th, 50th and 90th percentile: the middle figure, and a range that 8 times out of 10 should hold the real one.", "dim")
    rows = []
    for x in r["ahead"][:12]:
        t, w = x["temp"], x["rain"]
        rows.append((f"{MONTHS[x['month'] - 1]} {x['year']}", f1(t["ml"][1]), f"{t['ml'][0]:.1f} to {t['ml'][2]:.1f}", f1(t["dl"][1]), f"{t['dl'][0]:.1f} to {t['dl'][2]:.1f}",
                     round(max(w["ml"][1], 0)), round(max(w["dl"][1], 0)), f"{max(w['dl'][0], 0):,.0f} to {w['dl'][2]:,.0f}", f1(t["usual"]), round(w["usual"])))
    yield from app.grid(["Month", "ML °C", "ML range", "DL °C", "DL range", "ML rain mm", "DL rain mm", "DL rain range", "Usual °C", "Usual mm"], rows)[1]
    years: dict = {}
    for x in r["ahead"]:
        years.setdefault(x["year"], []).append(x)
    rows = []
    for y, xs in years.items():
        if len(xs) < 12:
            continue
        rows.append((str(y), f1(sum(x["temp"]["ml"][1] for x in xs) / 12), f1(sum(x["temp"]["dl"][1] for x in xs) / 12), f1(sum(x["temp"]["usual"] for x in xs) / 12),
                     round(sum(max(x["rain"]["ml"][1], 0) for x in xs)), round(sum(max(x["rain"]["dl"][1], 0) for x in xs)), round(sum(x["rain"]["usual"] for x in xs))))
    if rows:
        yield Text("")
        yield from app.grid(["Year", "ML °C", "DL °C", "Usual °C", "ML rain mm", "DL rain mm", "Usual rain mm"], rows)[1]
    c = r["check"]
    a, b = r["test"]
    yield Text("")
    yield Text(f"Tried on {a} and {b}, which the models had not seen ({c['temp']['n']} months), against simply expecting the usual month of the 15 years before:")
    for what, unit, name in (("temp", "°C", "temperature"), ("rain", "mm", "rain")):
        x = c[what]
        best = min(("ML", x["ml"]["error"]), ("DL", x["dl"]["error"]), ("the usual month", x["usual"]["error"]), key=lambda v: v[1])[0]
        fmt = (lambda v: f"{v:.2f} {unit}") if what == "temp" else (lambda v: f"{v:.0f} {unit}")  # noqa: E731
        yield Text(f"  {name}: off by ML {fmt(x['ml']['error'])}, DL {fmt(x['dl']['error'])}, the usual month {fmt(x['usual']['error'])} on average. "
                   f"Inside the range: ML {x['ml']['inside']}, DL {x['dl']['inside']} of {x['n']}. Best: {best}.")
    yield Text("A month's weather a year or more ahead is mostly chance around the usual: no model, learned or physical, gets it right every time. Where the learned "
               "models do not beat the usual month, trust the usual month and the range.", "dim")


def _now_enso(risk) -> tuple[str, float | None, str]:
    """(state, ONI, season) of the newest season NOAA has measured."""
    from .weather_risk import SEASONS, state

    index = risk.get("oni") or {}
    if not index:
        return "–", None, ""
    y, m = max(index)
    return state(index[(y, m)]), index[(y, m)], f"{SEASONS[m - 1]} {y}"


def _enso(risk, today):
    """El Niño and La Niña: where things stand, NOAA's outlook, and what each did to this place before."""
    L = app.LIME
    yield Text("")
    yield Text("El Niño and La Niña", f"bold {L}")
    now, v, season = _now_enso(risk)
    if v is None:
        yield Text("NOAA's El Niño index did not answer.", "dim")
        return
    yield Text.assemble(("Now: ", "bold"), f"{now} (NOAA's index {v:+.2f} for {season}; El Niño from +0.5, La Niña from -0.5).")
    if risk.get("outlook"):
        yield Text.assemble(("NOAA's outlook: ", "bold"), risk["outlook"])
    eff = risk.get("effect") or {}
    if eff:
        yield Text("What they did here since 1981, against neutral years, with the warming over the years taken out:", "dim")
        rows = []
        for mo in range(1, 13):
            e = eff.get(mo, {})
            cell = lambda k: (f1(e[k]["temp"], True), "–" if e[k]["rain"] is None else f"{e[k]['rain'] * 100:+.0f}%", e[k]["n"]) if k in e else ("–", "–", 0)  # noqa: E731
            rows.append((MONTHS[mo - 1], *cell("El Niño"), *cell("La Niña")))
        yield from app.grid(["Month", "El Niño °C", "El Niño rain", "El Niño years", "La Niña °C", "La Niña rain", "La Niña years"], rows)[1]
        yield Text("Few years stand behind each figure, so take a difference under about 0.3 °C or 15% as no difference.", "dim")


CARD = 20  # letters in a card, at the least: 6 across from 125 letters of window


def cards(ahead, c, norm, risk, n_models):
    """The next 24 months as cards, 6 across and 4 down where the window is wide enough: each with the likely temperature, rain and snow,
    the range of the models, the usual month, what El Niño or La Niña does here while it lasts, and how often cyclones and tornadoes came."""
    from rich import box
    from rich.panel import Panel
    from rich.table import Table

    from . import weather_risk as wr

    L = app.LIME
    yield Text("")
    yield Text(f"The next 24 months, as {n_models} climate models see them, corrected against the record above for this place", f"bold {L}")
    yield Text("Likely: the middle of the models; in brackets the lowest and highest. Usual: the same month over the past years.", "dim")
    now, _, _ = _now_enso(risk)
    eff = risk.get("effect") or {}
    years = date.today().year - wr.SINCE
    storms = wr.by_month([{"when": s["when"]} for s in risk.get("cyclones") or []], years) if risk.get("cyclones") is not None else {}
    twisters = wr.by_month(risk["tornadoes"], years) if risk.get("tornadoes") else {}
    snowy = any(v["snow"] or v["cover"] for v in norm.values())
    wide = max(CARD, min(32, (app.out.width - 5) // 6))  # 6 across: as wide as the window allows
    bodies = []
    for i, k in enumerate(ahead):
        t, r, s = spread(c[k]["mean"]), spread(c[k]["rain"]), spread(c[k]["snow"])
        u = norm[k[1]]
        body = Text()
        if t:
            body.append(f"{t[0]:.1f} °C", "bold")
            body.append(f" ({t[1]:.0f}–{t[2]:.0f})\n", "dim")
            body.append(f"usual {u['mean']:.1f}, {f1(t[0] - u['mean'], True)}\n", "dim")
        if r:
            body.append(f"Rain {r[0]:,.0f} mm", "bold")
            body.append(f" ({r[1]:,.0f}–{r[2]:,.0f})\n", "dim")
            body.append(f"usual {u['rain']:,.0f} mm\n", "dim")
        if snowy or (s and s[2] > 0.5):
            body.append(f"Snow {s[0]:.0f} cm ({s[1]:.0f}–{s[2]:.0f})\n" if s else "Snow –\n")
        e = eff.get(k[1], {}).get(now) if now in ("El Niño", "La Niña") and i < 4 else None
        if e:
            body.append(f"{now}: {f1(e['temp'], True)} °C" + ("" if e["rain"] is None else f", rain {e['rain'] * 100:+.0f}%") + "\n", app.SELL if now == "La Niña" else app.BUY)
        if storms.get(k[1]):
            body.append(f"Cyclones {storms[k[1]]:.2f}/yr\n", "#d8c39a")
        if twisters.get(k[1]):
            body.append(f"Tornadoes {twisters[k[1]]:.1f}/yr\n", "#d8c39a")
        body.rstrip()
        bodies.append((k, body))
    tall = max(len(b.wrap(app.out, wide - 4)) for _, b in bodies) + 2  # every card as tall as the tallest: a tidy grid
    panels = [Panel(b, title=f"{MONTHS[k[1] - 1]} {k[0]}", title_align="left", box=box.ROUNDED, border_style=L, width=wide, height=tall, padding=(0, 1)) for k, b in bodies]
    across = max(1, min(6, (app.out.width + 1) // (wide + 1)))
    for i in range(0, len(panels), across):
        row = Table.grid(padding=(0, 1))
        for _ in range(across):
            row.add_column(width=wide)
        row.add_row(*panels[i:i + across])
        yield row
    if now in ("El Niño", "La Niña"):
        yield Text(f"The {now} line stands on the first 4 months only, while NOAA expects it to last; it is what {now} did here before, not a forecast of its own.", "dim")


def _storms(risk):
    """Tropical cyclones within 300 km since 1981, and tornadoes within 100 km in the USA."""
    from . import weather_risk as wr

    L = app.LIME
    yield Text("")
    yield Text(f"Tropical cyclones within {wr.STORM_KM} km since {wr.SINCE} (IBTrACS, NOAA)", f"bold {L}")
    st = risk.get("cyclones")
    if st is None:
        yield Text("The storm tracks did not answer.", "dim")
    elif not st:
        yield Text("None came this near.", "dim")
    else:
        years = date.today().year - wr.SINCE
        per = defaultdict(int)
        for s in st:
            per[int(s["when"][:4])] += 1
        yield Text(f"{len(st)} storms in {years} years, about {len(st) / years:.1f} a year. The last 5 years: "
                   + ", ".join(f"{y}: {per.get(y, 0)}" for y in range(date.today().year - 4, date.today().year + 1)) + ".")
        months = wr.by_month(st, years)
        yield Text("Most often in " + ", ".join(f"{MONTHS[m - 1]} ({v * years:.0f})" for m, v in sorted(months.items(), key=lambda x: -x[1])[:4] if v) + ".", "dim")
        yield from app.grid(["Nearest on", "Name", "Closest km", "Strongest wind kt", "Strength then"],
                            [(datetime.strptime(s["when"], "%Y-%m-%d").strftime("%d %b %Y"), s["name"], round(s["km"]), "–" if s["wind"] is None else round(s["wind"]), wr.strength(s["wind"]))
                             for s in st[:12]])[1]
    yield Text("")
    tw = risk.get("tornadoes")
    if tw is None:
        yield Text("Tornadoes: there is a public list for the USA only (NOAA); none for this country.", "dim")
    else:
        yield Text(f"Tornadoes within {wr.TORNADO_KM} km since {wr.SINCE} (NOAA Storm Prediction Center)", f"bold {L}")
        if not tw:
            yield Text("None.", "dim")
        else:
            years = date.today().year - 1 - wr.SINCE
            strong = sum(1 for x in tw if x["ef"] >= 3)
            yield Text(f"{len(tw)} tornadoes, about {len(tw) / years:.1f} a year; {strong} of EF3 or stronger. Hurt {sum(x['hurt'] for x in tw):,}, killed {sum(x['dead'] for x in tw):,}.")
            yield from app.grid(["Date", "Strength", "Distance km", "Track miles", "Hurt", "Killed"],
                                [(datetime.strptime(x["when"], "%Y-%m-%d").strftime("%d %b %Y"), "not rated" if x["ef"] < 0 else f"EF{x['ef']}", round(x["km"]), f1(x["miles"]), x["hurt"], x["dead"]) for x in tw[:12]])[1]
    for w in risk.get("why", []):
        yield Text(w, "dim")


def _imd(r, seen):
    """The India Meteorological Department's own record of the same years, next to NASA's."""
    if not r:
        return
    L = app.LIME
    yield Text("")
    yield Text("The same years as the India Meteorological Department measured them (IMD Pune, from its rain gauges and weather stations)", f"bold {L}")
    rows = []
    for x in r["years"]:
        nasa = sum(v["rain"] for (y, m), v in seen.items() if y == x["year"])
        rows.append((str(x["year"]), round(x["rain"]), round(nasa) if nasa else "–", x["rainy"], f"{x['wet']:.0f} on {x['wet_on']:%d %b}", round(x["monsoon"]),
                     f1(x.get("tmax")), f1(x.get("tmin")), f"{x['tmax_x']:.1f} on {x['tmax_on']:%d %b}" if "tmax_x" in x else "–",
                     f"{x['tmin_x']:.1f} on {x['tmin_on']:%d %b}" if "tmin_x" in x else "–"))
    yield from app.grid(["Year", "IMD rain mm", "Rain above mm", "Rainy days", "Wettest day mm", "Monsoon Jun–Sep mm", "Day high °C", "Night low °C", "Hottest °C", "Coldest °C"], rows)[1]
    (la, lo), (ta, to) = r["rain_at"], r["temp_at"]
    yield Text(f"IMD's rain is on a 25 km grid (nearest point {la:.2f}°N, {lo:.2f}°E) and its temperatures on a 110 km grid"
               + (f" ({ta:.1f}°N, {to:.1f}°E)" if ta else "") + ", so in hills the temperatures stand for the wider area. A rainy day is 2.5 mm or more, as IMD counts it. "
               "IMD puts out a year's files some months after it ends.", "dim")


def screen(p, others, seen_days, runs, near, today, first, last, learned=None, why=None, risk=None):
    risk = risk or {}
    num = app.num
    L = app.LIME
    days = seen_days["days"]
    seen = monthly_past(days)
    mruns = monthly_models(runs)
    full = [y for y in range(first.year, today.year) if all((y, m) in seen and seen[(y, m)]["n"] >= 25 for m in range(1, 13))]

    yield Text("")
    yield Text.assemble((f"Weather: {label(p)}", f"bold {L}"), (f"   {p['iso']}" if p.get("iso") else "", "#d8c39a"), (f"   {abs(p['lat']):.2f}°{'N' if p['lat'] >= 0 else 'S'}, {abs(p['lon']):.2f}°{'E' if p['lon'] >= 0 else 'W'}"
                                                              + (f", {seen_days['height']:.0f} m high" if seen_days.get("height") else ""), "dim"))
    if p.get("note"):
        yield Text(p["note"], "#d8c39a")
    if p["kind"] != "place":
        yield Text(f"A {p['kind']} is large: these are the figures at its centre point. For a town, type its name.", "#d8c39a")
    if others:
        yield Text("Also found: " + "; ".join(label(o) for o in others[:4]) + ". Type the state or country after the name to choose another.", "dim")

    # the past, year by year
    yield Text("")
    yield Text(f"The past {YEARS} years, as measured, {first:%d %b %Y} to {last:%d %b %Y}", f"bold {L}")
    grid = (f"{seen_days['fine']}, set to the height of this spot" if seen_days.get("fine") else "NASA POWER's 50 km grid")
    if loc := seen_days.get("local"):
        s, c = loc["station"], loc["cover"]
        yield Text.assemble(("From the weather station ", "dim"), (f"{s['name']}", "bold"),
                            (f" (WMO {s['wmo']}), {s['km']:.0f} km away" + (f", {s['height']:.0f} m high" if s.get("height") is not None else "")
                             + f": readings on {c['T2M_MAX'] * 100:.0f}% of days for the day high, {c['T2M_MIN'] * 100:.0f}% for the night low, "
                             f"{c['PRECTOTCORR'] * 100:.0f}% for rain (Meteostat and NOAA GHCN-Daily). Months it did not report, and humidity, from {grid}: "
                             "the Source column says which.", "dim"))
        if s.get("height") is not None and seen_days.get("height") is not None and abs(s["height"] - seen_days["height"]) >= 50:
            yield Text(f"The station is {abs(s['height'] - seen_days['height']):.0f} m {'higher' if s['height'] > seen_days['height'] else 'lower'} than this spot, "
                       f"so its temperatures are set {abs(loc.get('lapse', 0)):.1f} °C {'warmer' if loc.get('lapse', 0) > 0 else 'cooler'} here: air cools about 0.65 °C "
                       "every 100 m up. Its rain is as measured.", "#d8c39a")
        if loc["others"]:
            yield Text("Other stations near: " + "; ".join(f"{o['name']} {o['km']:.0f} km" for o in loc["others"]) + ".", "dim")
    else:
        yield Text(f"No weather station with recent readings within 50 km, so from {grid}.", "dim")
    loc_months = (seen_days.get("local") or {}).get("months", set())

    def source(y):
        n = sum(1 for m in range(1, 13) if (y, m) in loc_months)
        have = len({d.month for d in days if d.year == y})
        return "station" if n and n >= have else f"station {n} of {have} months" if n else "grid"

    rows = []
    for y in sorted({d.year for d in days}, reverse=True):
        ds = {d: v for d, v in days.items() if d.year == y}
        hot = max(ds, key=lambda d: ds[d].get("T2M_MAX", -99))
        cold = min(ds, key=lambda d: ds[d].get("T2M_MIN", 99))
        wet = max(ds, key=lambda d: ds[d].get("PRECTOTCORR", 0))
        rows.append((str(y) + ("" if y in full else " (part)"), f1(_mean(v.get("T2M") for v in ds.values())),
                     f"{ds[hot]['T2M_MAX']:.1f} on {hot:%d %b}", f"{ds[cold]['T2M_MIN']:.1f} on {cold:%d %b}",
                     round(sum(v.get("PRECTOTCORR", 0) for v in ds.values())), sum(1 for v in ds.values() if v.get("PRECTOTCORR", 0) >= RAINY),
                     f"{ds[wet]['PRECTOTCORR']:.0f} on {wet:%d %b}", sum(1 for v in ds.values() if v.get("T2M_MAX", -99) >= HOT),
                     round(_mean(v.get("RH2M") for v in ds.values())), f1(_mean(v.get("WS10M") for v in ds.values())),
                     round(sum(v.get("PRECSNOLAND", 0) for v in ds.values())), sum(1 for v in ds.values() if v.get("SNODP", 0) >= 1), source(y)))
    snowy = any(r[-3] or r[-2] for r in rows)
    cols = ["Year", "Average °C", "Hottest °C", "Coldest °C", "Rain mm", "Rainy days", "Wettest day mm", f"Days {HOT:.0f}°C+", "Humidity %", "Wind m/s", "Snow mm water", "Snow-cover days", "Source"]
    yield from app.grid(cols if snowy else cols[:-3] + cols[-1:], rows if snowy else [(*r[:-3], r[-1]) for r in rows])[1]
    if not snowy:
        yield Text("No snow fell here in these years.", "dim")
    else:
        yield Text("Snow as the water it melts to (10 mm is about 10 cm of fresh snow); snow-cover days have 1 cm or more on the ground. NASA's grid is about 50 km wide, "
                   "so near hills these stand for the area, not only the town.", "dim")

    yield from _imd(risk.get("imd"), seen)

    # the past, month by month
    yield Text("")
    yield Text(f"Each month, on average over the full years {full[0]} to {full[-1]}" if full else "Each month, on average", f"bold {L}")
    norm = {}
    for mo in range(1, 13):
        xs = [seen[(y, mo)] for y in full] or [v for (y, m), v in seen.items() if m == mo]
        norm[mo] = {k: _mean(x[k] for x in xs) for k in ("mean", "max", "min", "rain", "hot", "snow", "cover")}
    snowy = any(v["snow"] or v["cover"] for v in norm.values())
    yield from app.grid(["Month", "Average °C", "Day high °C", "Night low °C", "Rain mm", f"Days {HOT:.0f}°C+", *(["Snow mm water", "Snow-cover days"] if snowy else [])],
                        [(MONTHS[mo - 1], f1(v["mean"]), f1(v["max"]), f1(v["min"]), round(v["rain"]), round(v["hot"]), *((round(v["snow"]), round(v["cover"])) if snowy else ()))
                         for mo, v in norm.items()])[1]
    yield from _enso(risk, today)

    if not mruns:
        yield Text("")
        yield Text("The climate models did not answer, so the months and years ahead are missing. Try again later; once fetched they are kept for a month.", "red")
    else:
        # how far off the method was: bias from the first years, tested on the last two
        test = full[-2:]
        train = [y for y in full if y not in test]
        check = corrected(mruns, bias(seen, mruns, train or full), [(y, m) for y in test for m in range(1, 13)]) if train else {}
        t_err = [abs(statistics.median(check[k]["mean"]) - seen[k]["mean"]) for k in check if check[k]["mean"]]
        r_err = [abs(statistics.median(check[k]["rain"]) - seen[k]["rain"]) for k in check if check[k]["rain"]]
        inside = [min(check[k]["mean"]) - 0.5 <= seen[k]["mean"] <= max(check[k]["mean"]) + 0.5 for k in check if check[k]["mean"]]
        fixes = bias(seen, mruns, full)

        # the next 24 months, as cards
        start = date(today.year, today.month, 1)
        ahead = [((start.year + (start.month - 1 + i) // 12), (start.month - 1 + i) % 12 + 1) for i in range(24)]
        yield from cards(ahead, corrected(mruns, fixes, ahead), norm, risk, len(mruns))

        # the next 5 years
        yield Text("")
        yield Text(f"The next {YEARS} years", f"bold {L}")
        rows = []
        u_t = _mean(norm[m]["mean"] for m in range(1, 13))
        u_r = sum(norm[m]["rain"] for m in range(1, 13))
        u_h = sum(norm[m]["hot"] for m in range(1, 13))
        for y in range(today.year + (1 if today.month > 6 else 0), today.year + YEARS + 1):
            c = corrected(mruns, fixes, [(y, m) for m in range(1, 13)])
            per = defaultdict(lambda: defaultdict(list))  # one yearly figure per model
            for m in mruns:
                months = [mruns[m].get((y, mo)) for mo in range(1, 13)]
                f = [fixes.get(m, {}).get(mo) for mo in range(1, 13)]
                if all(months) and all(f):
                    per["mean"][m] = _mean(v["mean"] + x["mean"] for v, x in zip(months, f))
                    per["rain"][m] = sum(v["rain"] * x["rain"] for v, x in zip(months, f))
                    per["hot"][m] = sum(max(0.0, v["hot"] + x["hot"]) for v, x in zip(months, f))
            t, r, h = (spread(list(per[k].values())) for k in ("mean", "rain", "hot"))
            if not t:
                continue
            wetter = sum(1 for v in per["rain"].values() if v > u_r)
            rows.append((str(y), f1(t[0]), f"{t[1]:.1f} to {t[2]:.1f}", f1(t[0] - u_t, True), round(r[0]), f"{r[1]:,.0f} to {r[2]:,.0f}",
                         f"{wetter} of {len(per['rain'])}", round(h[0]), f"{h[1]:.0f} to {h[2]:.0f}"))
        yield from app.grid(["Year", "Likely °C", "Range °C", "Against usual °C", "Likely rain mm", "Range mm", "Models wetter", f"Days {HOT:.0f}°C+", "Range days"], rows)[1]
        yield Text(f"Usual, over the past full years: {u_t:.1f} °C, {u_r:,.0f} mm of rain, {u_h:.0f} days of {HOT:.0f} °C or more a year.", "dim")

        # how sure
        yield Text("")
        yield Text("How sure", f"bold {L}")
        if t_err:
            yield Text(f"Tried on {test[0]} and {test[-1]}, with the models set against NASA on the years before: a month's average temperature was off by "
                       f"{_mean(t_err):.1f} °C on average, at most {max(t_err):.1f} °C; a month's rain by {_mean(r_err):.0f} mm on average. "
                       f"The measured month fell inside the models' range (±0.5 °C) {sum(inside)} times out of {len(inside)}.")
        yield Text("Climate models show the likely average and spread of a month or a year, not the weather of a given day: no one can say that more than about "
                   "two weeks ahead. Rain is far less certain than temperature, and a single storm or a late monsoon can move a month's rain far outside the "
                   "range. Read the range, not only the likely figure.", "dim")

    yield from _learned(learned, why)
    yield from _storms(risk)

    # the satellite events
    yield Text("")
    yield Text(f"What NASA's satellites saw within about {NEAR * 111:.0f} km since {first:%b %Y} (NASA EONET)", f"bold {L}")
    if not near:
        yield Text("Nothing was recorded nearby.", "dim")
    else:
        counts = defaultdict(lambda: defaultdict(int))
        for e in near:
            counts[e["kind"]][e["when"].year] += 1
        years = sorted({e["when"].year for e in near}, reverse=True)
        yield from app.grid(["Kind", *map(str, years), "All"], [(k, *(v.get(y, 0) for y in years), sum(v.values())) for k, v in sorted(counts.items(), key=lambda x: -sum(x[1].values()))])[1]
        yield Text("")
        yield from app.grid(["Date", "Event", "Kind", "Distance km", "Size"], [(e["when"].strftime("%d %b %Y"), e["title"], e["kind"], round(e["km"]), e["size"] or "–") for e in near[:25]])[1]
        if len(near) > 25:
            yield Text(f"and {num(len(near) - 25)} more. EONET lists only events with a satellite record: large fires, storms, floods, volcanoes, dust and ice.", "dim")
    yield Text("")
    yield Text("Sources: NASA POWER (past), seven CMIP6 climate models through Open-Meteo, free for non-commercial use (ahead), NASA EONET (events), "
               "weather stations (Meteostat, NOAA GHCN-Daily), ERA5-Land, India Meteorological Department (IMD Pune gridded data), NOAA's El Niño index and outlook, IBTrACS (cyclones), NOAA's Storm Prediction Center (tornadoes), OpenStreetMap (places). Saved in data/weather; the past is fetched again after a day, the models after a month.", "dim")
