"""The weather screen, on made-up data: no network."""
import math

import pytest
from datetime import date, timedelta

from rich.console import Console

from hedgedelta import app, weather



@pytest.fixture(autouse=True)
def _no_pause(monkeypatch):
    monkeypatch.setattr(weather, "PAUSE", 0)


def made_up(first, last, warm=0.0, wet=1.0):
    days, d = {}, first
    while d <= last:
        season = math.sin((d.timetuple().tm_yday - 100) / 365 * 2 * math.pi)
        days[d] = {"T2M": 25 + 8 * season + warm, "T2M_MAX": 31 + 8 * season + warm, "T2M_MIN": 19 + 8 * season + warm,
                   "PRECTOTCORR": (12 if 5 < d.month < 10 else 0.2) * wet, "RH2M": 60, "WS10M": 3}
        d += timedelta(days=1)
    return days


def test_screen_shows_past_ahead_range_and_events():
    today = date(2026, 12, 24)
    first, last = date(2021, 12, 1), date(2026, 12, 20)
    seen = made_up(first, last)
    model_days = made_up(date(2021, 1, 1), date(2031, 12, 31), warm=-1.0, wet=0.8)  # a model a degree too cold and too dry
    runs = {m: {d: {"mean": v["T2M"] + i * 0.1, "max": v["T2M_MAX"], "min": v["T2M_MIN"], "rain": v["PRECTOTCORR"]} for d, v in model_days.items()} for i, m in enumerate(weather.MODELS[:3])}
    place = {"name": "Pune", "state": "Maharashtra", "country": "India", "kind": "place", "lat": 18.52, "lon": 73.85}
    near = [{"when": date(2025, 8, 15), "title": "Flood in India 1", "kind": "Floods", "km": 118.0, "size": ""}]
    app.out = Console(width=160, force_terminal=False, highlight=False, record=True)
    for x in weather.screen(place, [], {"days": seen, "height": 600}, runs, near, today, first, last):
        app.out.print(x)
    text = app.out.export_text()
    assert "Weather: Pune, Maharashtra, India" in text
    assert "The past 5 years" in text and "2025" in text
    assert "The next 24 months, as 3 climate models see them" in text and "Jan 2027" in text
    assert "The next 5 years" in text and "2031" in text
    assert "How sure" in text and "off by 0." in text  # the bias is taken out, so the check is close
    assert "Flood in India 1" in text and "Floods" in text
    assert "NASA POWER" in text


def test_label_and_figures():
    assert weather.label({"name": "India", "state": "", "country": ""}) == "India"
    assert weather.label({"name": "Pune", "state": "Maharashtra", "country": "India"}) == "Pune, Maharashtra, India"
    assert weather.f1(0.01, True) == "0.0" and weather.f1(1.26, True) == "+1.3" and weather.f1(None) == "–"


def test_options_3_opens_weather_in_a_tab(monkeypatch):
    from hedgedelta import shell, system
    said = iter(["3", "pune"])
    monkeypatch.setattr(shell, "ask", lambda *a, **k: next(said))
    opened = []
    monkeypatch.setattr(shell, "open_tab", lambda line="", said="", title=None: opened.append(line))
    monkeypatch.setattr(system, "WINDOWS", True)
    assert shell.m_options() is None and opened == ["weather pune"]


def test_learned_models_train_test_and_forecast(monkeypatch):
    import random

    import pytest

    pytest.importorskip("torch")  # an extra: pip install "hedgedelta[weather]"

    from hedgedelta import weather_ml
    monkeypatch.setattr(weather_ml, "SECONDS", (1, 1))
    random.seed(3)
    rows = []
    for y in range(1990, 2027):
        for m in range(1, 13):
            if (y, m) > (2026, 11):
                break
            season = math.sin((m - 4) / 12 * 2 * math.pi)
            rows.append((y, m, 25 + 8 * season + 0.02 * (y - 1990) + random.gauss(0, 0.6), max(0.0, (150 if 5 < m < 10 else 3) * random.uniform(0.4, 1.6))))
    r = weather_ml.run(rows)
    assert r["test"] == [2024, 2025] and r["check"]["temp"]["n"] == 24
    assert len(r["ahead"]) == weather_ml.AHEAD and r["ahead"][0]["year"] == 2026 and r["ahead"][0]["month"] == 12
    for x in r["ahead"]:
        for k in ("ml", "dl"):
            lo, mid, hi = x["temp"][k]
            assert lo <= mid <= hi and 5 < mid < 45
    assert r["check"]["temp"]["dl"]["error"] < 3  # it learned the seasons at least
    app.out = Console(width=160, force_terminal=False, highlight=False, record=True)
    for line in weather._learned(r, None):
        app.out.print(line)
    text = app.out.export_text()
    assert "Learned from the record" in text and "Tried on 2024 and 2025" in text and "2031" in text


def test_options_4_opens_the_learned_forecast(monkeypatch):
    from hedgedelta import shell, system
    said = iter(["4", "jaipur"])
    monkeypatch.setattr(shell, "ask", lambda *a, **k: next(said))
    opened = []
    monkeypatch.setattr(shell, "open_tab", lambda line="", said="", title=None: opened.append(line))
    monkeypatch.setattr(system, "WINDOWS", True)
    assert shell.m_options() is None and opened == ["weather jaipur --learn"]
    assert app.parser().parse_args(["weather", "jaipur", "--learn"]).learn


def test_cards_el_nino_and_storms():
    from hedgedelta import weather, weather_risk as wr
    norm = {m: {"mean": 25.0, "rain": 100.0, "snow": 0.0, "cover": 0, "max": 30.0, "min": 20.0, "hot": 1.0} for m in range(1, 13)}
    ahead = [(2027 + (i // 12), i % 12 + 1) for i in range(24)]
    c = {k: {"mean": [25.0, 26.0], "rain": [90.0, 120.0], "snow": [0.0, 0.0]} for k in ahead}
    risk = {"oni": {(2026, 10): 2.7}, "effect": {1: {"El Niño": {"temp": 0.4, "rain": -0.2, "n": 9}}},
            "cyclones": [{"when": "2020-06-03", "name": "Nisarga", "km": 66.0, "wind": 85.0}], "tornadoes": None, "why": []}
    app.out = Console(width=160, force_terminal=False)
    with app.out.capture() as cap:
        for x in weather.cards(ahead, c, norm, risk, 2):
            app.out.print(x)
    out = cap.get()
    assert "Jan 2027" in out and "Dec 2028" in out and "El Niño: +0.4" in out and "Cyclones" in out
    assert out.count("┌─ ") == 24 and max(line.count("┌─ ") for line in out.splitlines()) == 6  # 6 across, 4 down
    assert wr.state(0.7) == "El Niño" and wr.state(-0.6) == "La Niña" and wr.strength(85) == "category 2"
    assert "NI" in wr.basins(18.5, 73.9) and wr.basins(51.5, -0.1) == ["NA"]
    with app.out.capture() as cap:
        for x in weather._storms(risk):
            app.out.print(x)
    assert "Nisarga" in cap.get() and "category 2" in cap.get() and "USA only" in cap.get()


def test_place_search_codes_coordinates_and_the_next_larger_place(monkeypatch):
    asked = []

    def osm(params):
        asked.append(params)
        if params.get("q", "").startswith("umswali"):
            return []
        return [{"lat": "25.58", "lon": "91.88", "name": "Shillong", "addresstype": "city",
                 "address": {"state": "Meghalaya", "country": "India", "country_code": "in", "ISO3166-2-lvl4": "IN-ML"}}]

    monkeypatch.setattr(weather, "_osm", osm)
    p = weather.places("umswali, shillong, meghalaya")[0]
    assert p["name"] == "Shillong" and p["iso"] == "IN-ML" and "'umswali' is not on OpenStreetMap" in p["note"]
    assert asked[0]["q"] == "umswali, shillong, meghalaya" and asked[-1]["q"] == "shillong, meghalaya"
    asked.clear()
    weather.places("shillong, IN-ML")
    assert asked == [{"q": "shillong", "countrycodes": "in"}]
    asked.clear()
    weather.places("IN-ML")
    assert asked == [{"country": "in", "state": "ML"}]
    monkeypatch.setattr(weather, "_kept", lambda *a: {})
    p = weather.places("25.57, 91.88")[0]
    assert (p["lat"], p["lon"]) == (25.57, 91.88)


def test_finer_finds_a_village_near_the_larger_place(monkeypatch):
    near = {"name": "Shillong", "state": "Meghalaya", "country": "India", "kind": "place", "code": "in", "iso": "IN-ML", "lat": 25.57, "lon": 91.88}
    monkeypatch.setattr(weather, "geonames", lambda code: [("Umsohphie", 25.647, 91.814, ()), ("Umswai", 25.94, 92.239, ())])
    got = weather.finer("umsohphie", near, "in")
    assert got[0]["name"] == "Umsohphie" and got[0]["lat"] == 25.647
    monkeypatch.setattr(weather, "_kept", lambda *a: {"features": []})
    assert weather.finer("umswali", near, "in") == []  # Umswai is a near spelling, but 50 km away: another village


def test_finest_turns_the_9_km_record_into_nasas_names(monkeypatch):
    days = [f"2024-01-{d:02d}" for d in range(1, 32)] * 12
    daily = {"time": [str(date(2024, 1, 1) + timedelta(days=i)) for i in range(366)], **{k: [10.0] * 366 for k in weather.FINE}}
    monkeypatch.setattr(weather, "_kept", lambda *a: {"daily": daily, "height": 1500.0})
    p = {"lat": 25.57, "lon": 91.88}
    got = weather.finest(p, date(2024, 1, 1), date(2024, 12, 31))
    v = got["days"][date(2024, 3, 1)]
    assert got["height"] == 1500.0 and v["T2M"] == 10.0 and round(v["WS10M"], 2) == 2.78 and v["PRECSNOLAND"] == 10.0


def test_station_readings_from_meteostat_and_ghcn(monkeypatch):
    import gzip
    import json as js

    from hedgedelta import weather_local as wl
    files = {
        "meteostat-stations.json.gz": gzip.compress(js.dumps([{"id": "42516", "identifiers": {"wmo": "42516"}, "name": {"en": "Shillong"},
                                                                "location": {"latitude": 25.567, "longitude": 91.883, "elevation": 1598},
                                                                "inventory": {"daily": {"start": "1902-06-12", "end": "2026-03-11"}}}]).encode()),
        "ghcnd-stations.txt": ("IN014020300  25.5670   91.8830 1598.0    SHILLONG" + " " * 31 + "42516\n").encode(),
        "meteostat-42516.csv.gz": gzip.compress(b"2024-01-01,10.0,5.0,15.0,,,,7.2,,,\n2024-01-02,11.0,6.0,16.0,2.5,,,3.6,,,\n"),
        "ghcn-IN014020300.csv.gz": gzip.compress(b"IN014020300,20240101,PRCP,40,,,I,\nIN014020300,20240102,PRCP,99,,X,I,\n"),
    }
    monkeypatch.setattr(wl, "_bytes", lambda url, name, days, what: files.get(name, b""))
    r = wl.record({"lat": 25.57, "lon": 91.88}, date(2024, 1, 1), date(2024, 1, 2))
    d1, d2 = r["days"][date(2024, 1, 1)], r["days"][date(2024, 1, 2)]
    assert r["station"]["name"] == "Shillong" and r["station"]["ghcn"] == "IN014020300"
    assert d1["T2M_MAX"] == 15.0 and d1["WS10M"] == 2.0 and d1["PRECTOTCORR"] == 4.0  # Meteostat had no rain that day; GHCN's 4.0 mm fills it
    assert d2["PRECTOTCORR"] == 2.5  # GHCN's value failed its check, Meteostat's stands
