"""Readings of the weather stations near a place: the local record, not a satellite or a model.

- Meteostat (bulk daily files): stations of the national weather services shared through the World Meteorological Organization, for India
  the IMD's own stations. Free under CC BY-NC 4.0: fine for own, non-commercial use.
- NOAA's Global Historical Climatology Network (GHCN-Daily): the same and more stations, checked by NOAA; public domain. It fills the days
  Meteostat lacks.
The IMD sells its full station data through its data portal; these two carry what it shares with the world."""
from __future__ import annotations

import csv
import gzip
import io
import json
import time
from datetime import date

from . import app

NEAR_KM = 50  # further than this a station is another place's weather
HIGHER = 400  # metres: a station far above or below the spot reads other temperatures


def _bytes(url: str, name: str, days: float, what: str) -> bytes:
    import requests

    from .weather import AGENT, folder

    f = folder() / "stations" / name
    f.parent.mkdir(exist_ok=True)
    if f.exists() and time.time() - f.stat().st_mtime < days * 86400:
        return f.read_bytes()
    try:
        r = requests.get(url, headers=AGENT, timeout=300)
        if r.status_code == 404:
            return b""
        r.raise_for_status()
    except requests.RequestException as e:
        if f.exists():
            return f.read_bytes()
        raise app.Stop(f"{what} did not answer: {e}") from None
    part = f.with_suffix(".part")
    part.write_bytes(r.content)
    part.replace(f)
    return r.content


def _ghcn_ids() -> dict[str, str]:
    """WMO number: GHCN station, for the stations that have one."""
    text = _bytes("https://www.ncei.noaa.gov/pub/data/ghcn/daily/ghcnd-stations.txt", "ghcnd-stations.txt", 90, "NOAA's station list").decode("latin-1")
    return {line[80:85].strip(): line[:11] for line in text.splitlines() if line[80:85].strip()}


def stations(p: dict) -> list[dict]:
    """The stations within 50 km that have daily readings in the last few years, nearest first."""
    from .weather import _km

    raw = _bytes("https://bulk.meteostat.net/v2/stations/lite.json.gz", "meteostat-stations.json.gz", 30, "Meteostat's station list")
    out = []
    recent = str(date.today().year - 3)
    for s in json.loads(gzip.decompress(raw)):
        loc, daily = s.get("location") or {}, (s.get("inventory") or {}).get("daily") or {}
        if loc.get("latitude") is None or abs(loc["latitude"] - p["lat"]) > 0.6 or not daily.get("end") or daily["end"] < recent:
            continue
        km = _km(p, (loc["longitude"], loc["latitude"]))
        if km <= NEAR_KM:
            out.append({"id": s["id"], "wmo": (s.get("identifiers") or {}).get("wmo") or s["id"], "name": (s.get("name") or {}).get("en") or s["id"],
                        "lat": loc["latitude"], "lon": loc["longitude"], "height": loc.get("elevation"), "km": km, "since": daily.get("start"), "until": daily["end"]})
    return sorted(out, key=lambda s: s["km"])


def _meteostat(sid: str) -> dict[date, dict]:
    """date,tavg,tmin,tmax,prcp,snow,wdir,wspd,wpgt,pres,tsun"""
    raw = _bytes(f"https://bulk.meteostat.net/v2/daily/{sid}.csv.gz", f"meteostat-{sid}.csv.gz", 1, "Meteostat")
    out = {}
    if raw:
        for r in csv.reader(io.StringIO(gzip.decompress(raw).decode("utf-8"))):
            if len(r) < 8:
                continue
            v = {k: float(r[i]) for k, i in (("T2M", 1), ("T2M_MIN", 2), ("T2M_MAX", 3), ("PRECTOTCORR", 4), ("SNODP", 5), ("WS10M", 7)) if r[i]}
            if "WS10M" in v:
                v["WS10M"] /= 3.6  # km/h
            if "SNODP" in v:
                v["SNODP"] /= 10  # mm of snow on the ground, to cm
            out[date.fromisoformat(r[0])] = v
    return out


def _ghcn(gid: str) -> dict[date, dict]:
    """ID,YYYYMMDD,ELEMENT,VALUE,MFLAG,QFLAG,SFLAG,TIME; temperatures and rain in tenths. A value that failed NOAA's checks is left out."""
    raw = _bytes(f"https://www.ncei.noaa.gov/pub/data/ghcn/daily/by_station/{gid}.csv.gz", f"ghcn-{gid}.csv.gz", 1, "NOAA GHCN-Daily")
    names = {"TAVG": "T2M", "TMAX": "T2M_MAX", "TMIN": "T2M_MIN", "PRCP": "PRECTOTCORR", "SNOW": "PRECSNOLAND", "SNWD": "SNODP"}
    out: dict[date, dict] = {}
    if raw:
        for r in csv.reader(io.StringIO(gzip.decompress(raw).decode("latin-1"))):
            if len(r) < 6 or r[2] not in names or r[5].strip():
                continue
            v = float(r[3])
            v = v / 10 if r[2] in ("TAVG", "TMAX", "TMIN", "PRCP", "SNWD") else v  # SNOW is in mm; SNWD in mm, to cm
            out.setdefault(date(int(r[1][:4]), int(r[1][4:6]), int(r[1][6:8])), {})[names[r[2]]] = v
    return out


def record(p: dict, first: date, last: date) -> dict | None:
    """The nearest good station's daily readings over these days, with Meteostat and GHCN merged, and how complete they are."""
    near = stations(p)
    if not near:
        return None
    try:
        ghcn = _ghcn_ids()
    except app.Stop:
        ghcn = {}
    for s in near[:4]:
        days = {d: v for d, v in _meteostat(s["id"]).items() if first <= d <= last}
        g = ghcn.get(str(s["wmo"]))
        if g:
            for d, v in _ghcn(g).items():
                if first <= d <= last:
                    days.setdefault(d, {})
                    for k, x in v.items():
                        days[d].setdefault(k, x)
        if "T2M" not in {k for v in days.values() for k in v}:
            for v in days.values():
                if "T2M_MAX" in v and "T2M_MIN" in v:
                    v["T2M"] = (v["T2M_MAX"] + v["T2M_MIN"]) / 2
        span = (last - first).days + 1
        cover = {k: sum(1 for v in days.values() if k in v) / span for k in ("T2M_MAX", "T2M_MIN", "PRECTOTCORR")}
        if max(cover.values()) >= 0.5:
            return {"station": {**s, "ghcn": g}, "days": days, "cover": cover, "others": [x for x in near if x is not s][:3]}
    return None
