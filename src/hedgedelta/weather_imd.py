"""The India Meteorological Department's own record for a place in India: IMD Pune's daily gridded rain (0.25°, from its rain gauges) and
day-high and night-low temperatures (1°, from its weather stations). Public files, one a year, fetched once and kept in data/weather/imd:
a past year does not change. Pai et al. (2014), MAUSAM 65(1), for the rain; Srivastava et al. (2009) for the temperatures."""
from __future__ import annotations

from datetime import date

from . import app

FILES = {  # kind: (form, field, degrees apart, first lat, first lon, rows, columns)
    "rain": ("rainfall.php", "rain", 0.25, 6.5, 66.5, 129, 135),
    "tmax": ("maxtemp.php", "maxtemp", 1.0, 7.5, 67.5, 31, 31),
    "tmin": ("mintemp.php", "mintemp", 1.0, 7.5, 67.5, 31, 31),
}
BASE = "https://imdpune.gov.in/cmpg/Griddata/"
RAINY = 2.5  # IMD's rainy day: 2.5 mm or more
MONSOON = (6, 7, 8, 9)


def covers(p: dict) -> bool:
    return p.get("code") == "in" or (p.get("iso") or "").upper().startswith("IN") or (6.5 <= p["lat"] <= 38.5 and 66.5 <= p["lon"] <= 100.0 and p.get("code") in ("", None))


def _file(kind: str, year: int):
    """One year's file, or None when IMD has not put it out yet."""
    import requests

    from .weather import AGENT, folder

    form, field, step, lat0, lon0, rows, cols = FILES[kind]
    d = folder() / "imd"
    d.mkdir(exist_ok=True)
    f = d / f"{kind}_{year}.grd"
    days = 366 if year % 4 == 0 and (year % 100 or year % 400 == 0) else 365
    size = days * rows * cols * 4
    if f.exists() and f.stat().st_size == size:
        return f
    try:
        r = requests.post(BASE + form, data={field: str(year)}, headers=AGENT, timeout=300)
        r.raise_for_status()
    except requests.RequestException as e:
        raise app.Stop(f"IMD Pune did not answer: {e}") from None
    if len(r.content) != size:  # a page saying the year is not there
        return None
    part = f.with_suffix(".part")
    part.write_bytes(r.content)
    part.replace(f)
    return f


def _series(kind: str, year: int, lat: float, lon: float):
    """The year's daily values at the nearest grid point that has data (the coast's nearest point can be sea)."""
    import numpy as np

    f = _file(kind, year)
    if f is None:
        return None
    _, _, step, lat0, lon0, rows, cols = FILES[kind]
    grid = np.memmap(f, dtype="<f4", mode="r").reshape(-1, rows, cols)
    i0, j0 = round((lat - lat0) / step), round((lon - lon0) / step)
    best = None
    for di in (0, -1, 1, -2, 2):
        for dj in (0, -1, 1, -2, 2):
            i, j = i0 + di, j0 + dj
            if 0 <= i < rows and 0 <= j < cols:
                x = np.array(grid[:, i, j])
                ok = (x > -900) & (x < 90) if kind != "rain" else x > -900
                if ok.sum() > 300 and (best is None or di * di + dj * dj < best[0]):
                    best = (di * di + dj * dj, x, ok, lat0 + i * step, lon0 + j * step)
    if best is None:
        return None
    _, x, ok, glat, glon = best
    return x, ok, glat, glon


def record(p: dict, years: int = 5) -> dict | None:
    """The last full years IMD has put out, newest first: rain, rainy days, wettest day, monsoon rain, day highs and night lows."""
    if not covers(p):
        return None
    out, at = [], {}
    y = date.today().year - 1
    while len(out) < years and y >= date.today().year - years - 3:
        rain = _series("rain", y, p["lat"], p["lon"])
        if rain is None:
            y -= 1
            if not out and y < date.today().year - 4:
                break
            continue
        tmax, tmin = _series("tmax", y, p["lat"], p["lon"]), _series("tmin", y, p["lat"], p["lon"])
        r, rok, at["rain"], at["rain_lon"] = rain
        first = date(y, 1, 1).toordinal()
        when = lambda i: date.fromordinal(first + int(i))  # noqa: E731
        days = [when(i) for i in range(len(r))]
        row = {"year": y, "rain": float(r[rok].sum()), "rainy": int((r[rok] >= RAINY).sum()), "wet": float(r[rok].max()), "wet_on": when(int(r.argmax())),
               "monsoon": float(sum(v for v, ok, d in zip(r, rok, days) if ok and d.month in MONSOON))}
        for k, s in (("tmax", tmax), ("tmin", tmin)):
            if s is not None:
                v, ok, at[k], at[k + "_lon"] = s
                row[k] = float(v[ok].mean())
                row[k + "_x"] = float(v[ok].max() if k == "tmax" else v[ok].min())
                row[k + "_on"] = when(int(v.argmax() if k == "tmax" else (v + (~ok) * 999).argmin()))
        out.append(row)
        y -= 1
    if not out:
        return None
    return {"years": out, "rain_at": (at["rain"], at["rain_lon"]), "temp_at": (at.get("tmax"), at.get("tmax_lon"))}
