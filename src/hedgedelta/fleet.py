"""Live ships (News and events): tankers and cargo ships heard on the world's sea lanes and at India's ports, now.

Nik, 1 Jan 2027: "can you make all the transport information like this in a tab under News and Events where I can see
everything like this?" (a picture of a live fleet table: vessel and MMSI, type, corridor and destination, speed and heading,
position, source, with buttons for the kind of ship and the lane).

Positions come from Open Waters (ais.openwaters.io), a volunteer AIS database, free for non-commercial use (ODbL); it passes on
AISHub contributors, Finland's digitraffic and Norway's BarentsWatch. The same source the satellite view (32) uses.
What it cannot know:
- Ships are heard only near a receiver. Hormuz, the Red Sea, Panama and Shanghai often have none: an empty lane is not an empty sea.
- AIS gives a tanker or cargo class, not the cargo. Gas carriers are found by name only (LNG, LPG, GAS in it).
- Where a ship goes and when it is due are typed by its crew, and are sometimes out of date.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from rich.text import Text

from . import app

API = "https://ais.openwaters.io/v1"
AGENT = "HedgeDelta/1.0"

# name: (south, north, west, east), the water of the lane or port
LANES = {
    "Hormuz": (25.6, 26.9, 55.6, 57.2),
    "Fujairah": (24.8, 25.8, 56.2, 57.0),
    "Bab el-Mandeb": (12.0, 13.8, 42.6, 44.0),
    "Suez / Red Sea": (27.5, 31.5, 32.0, 34.0),
    "Bosporus": (40.9, 41.3, 28.9, 29.2),
    "Gibraltar": (35.8, 36.3, -5.8, -5.1),
    "Dover Strait": (50.6, 51.3, 0.8, 2.0),
    "Rotterdam": (51.8, 52.1, 3.9, 4.5),
    "Baltic": (59.0, 60.6, 22.0, 27.5),
    "Cape of Good Hope": (-35.5, -33.5, 17.5, 19.5),
    "Malacca": (1.5, 6.0, 95.0, 103.5),
    "Singapore": (1.1, 1.45, 103.6, 104.2),
    "Shanghai": (30.5, 31.6, 121.3, 122.6),
    "Panama": (8.7, 9.5, -80.0, -79.4),
    "Houston": (29.2, 29.9, -95.3, -94.5),
    "Mumbai and JNPT": (18.7, 19.2, 72.6, 73.1),
    "Gujarat: Kandla, Mundra, Sikka": (22.2, 23.2, 68.8, 70.3),
    "Chennai and Ennore": (12.9, 13.4, 80.2, 80.5),
    "Kolkata and Haldia": (21.6, 22.6, 87.8, 88.4),
    "Visakhapatnam": (17.5, 17.8, 83.2, 83.5),
    "Kochi": (9.8, 10.1, 76.1, 76.35),
}
SAID = {"hormuz": "Hormuz", "fujairah": "Fujairah", "red sea": "Suez / Red Sea", "suez": "Suez / Red Sea", "bab": "Bab el-Mandeb", "mandeb": "Bab el-Mandeb",
        "bosporus": "Bosporus", "gibraltar": "Gibraltar", "dover": "Dover Strait", "channel": "Dover Strait", "rotterdam": "Rotterdam", "baltic": "Baltic",
        "cape": "Cape of Good Hope", "malacca": "Malacca", "singapore": "Singapore", "shanghai": "Shanghai", "panama": "Panama", "houston": "Houston",
        "mumbai": "Mumbai and JNPT", "jnpt": "Mumbai and JNPT", "gujarat": "Gujarat: Kandla, Mundra, Sikka", "kandla": "Gujarat: Kandla, Mundra, Sikka",
        "mundra": "Gujarat: Kandla, Mundra, Sikka", "sikka": "Gujarat: Kandla, Mundra, Sikka", "chennai": "Chennai and Ennore", "kolkata": "Kolkata and Haldia",
        "haldia": "Kolkata and Haldia", "vizag": "Visakhapatnam", "visakhapatnam": "Visakhapatnam", "kochi": "Kochi", "cochin": "Kochi"}
INDIA = ("Mumbai and JNPT", "Gujarat: Kandla, Mundra, Sikka", "Chennai and Ennore", "Kolkata and Haldia", "Visakhapatnam", "Kochi")
KINDS = {"tankers": "Tanker", "tanker": "Tanker", "gas": "Gas carrier", "lng": "Gas carrier", "lpg": "Gas carrier", "cargo": "Cargo", "container": "Cargo", "bulk": "Cargo"}
STATUS = {0: "under way", 1: "at anchor", 2: "not under command", 3: "restricted", 5: "moored", 6: "aground", 8: "sailing"}
SOURCE = [("digitraffic", "Finland digitraffic"), ("barentswatch", "BarentsWatch"), ("kystverket", "BarentsWatch"), ("aishub", "AISHub"), ("udp:", "volunteer receiver"), ("station:", "volunteer receiver")]


def _get(url: str, wait: float = 30):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=wait) as r:
        return json.load(r)


def kind(p: dict) -> str:
    t, name = int(p.get("type") or 0), str(p.get("name") or "").upper()
    if re.search(r"\b(LNG|LPG|GAS)\b", name):
        return "Gas carrier"
    return "Tanker" if 80 <= t <= 89 else "Cargo" if 70 <= t <= 79 else "Other"


def source(p: dict) -> str:
    s = str(p.get("source") or p.get("station") or "").lower()
    return next((v for k, v in SOURCE if k in s), s.split(":")[0] or "–")


def lane(name: str, hours: int = 6) -> tuple[str, list[dict], float, str | None]:
    """The ships of one lane: (lane, ships, milliseconds the answer took, what went wrong)."""
    s, n, w, e = LANES[name]
    t = time.perf_counter()
    try:
        for i in range(4):  # the tracker asks for a pause when asked too often at once
            try:
                v = _get(f"{API}/vessels?bbox={s},{w},{n},{e}&kind=vessel&type=70-89&max_age={hours}h")
                break
            except urllib.error.HTTPError as x:
                if x.code != 429 or i == 3:
                    raise
                time.sleep(1.5 * (i + 1))
        got = [{"lane": name, **f["properties"], "lat": f["geometry"]["coordinates"][1], "lon": f["geometry"]["coordinates"][0]} for f in v.get("features") or []
               if f.get("geometry") and f.get("properties", {}).get("mmsi")]
        return name, got, (time.perf_counter() - t) * 1000, None
    except Exception as x:  # one lane failing leaves the others
        return name, [], (time.perf_counter() - t) * 1000, str(x)[:80]


KEEP = 300  # seconds a lane's answer is kept: the tracker allows about one question every two seconds


def _kept() -> Path:
    return app.data() / "transport" / "live_ships.json"


def fleet(lanes: list[str], hours: int = 6) -> tuple[list[dict], list[tuple]]:
    """Each lane asked once every five minutes at most; the answers are kept in data/transport, so filters come back at once."""
    try:
        kept = json.loads(_kept().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = {}
    now, ask = time.time(), []
    for n in lanes:
        k = kept.get(f"{n}|{hours}")
        if not (k and now - k["at"] < KEEP and not k["error"]):
            ask.append(n)

    def slow(n):
        r = lane(n, hours)
        time.sleep(0.8)
        return r

    with ThreadPoolExecutor(2) as pool:
        for n, got, ms, err in pool.map(slow, ask):
            kept[f"{n}|{hours}"] = {"at": time.time(), "ships": got, "ms": ms, "error": err}
    try:
        _kept().parent.mkdir(parents=True, exist_ok=True)
        _kept().write_text(json.dumps({k: v for k, v in kept.items() if now - v["at"] < 86400}), encoding="utf-8")
    except OSError:
        pass
    answers = [(n, kept[f"{n}|{hours}"]["ships"], kept[f"{n}|{hours}"]["ms"], kept[f"{n}|{hours}"]["error"]) for n in lanes]
    seen, ships = set(), []
    for _, got, _, _ in answers:
        for p in got:
            if p["mmsi"] not in seen:
                seen.add(p["mmsi"])
                ships.append(p)
    return ships, [(n, len(g), ms, err) for n, g, ms, err in answers]


def ago(stamp) -> str:
    try:
        m = (datetime.now(timezone.utc) - datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))).total_seconds() / 60
    except ValueError:
        return "–"
    return "now" if m < 1.5 else f"{m:.0f} min" if m < 90 else f"{m / 60:.0f} h"


def _want(words: list[str]) -> tuple[list[str], str | None, str, int]:
    text, hours = " ".join(words).lower(), 6
    if m := re.search(r"\b(\d{1,2})\s*h(?:ours?)?\b", text):
        hours, text = max(1, min(48, int(m.group(1)))), text.replace(m.group(0), " ")
    lanes = []
    if re.search(r"\bindia\b", text):
        lanes += INDIA
        text = re.sub(r"\bindia\b", " ", text)
    for k, v in sorted(SAID.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{re.escape(k)}\b", text):
            lanes.append(v)
            text = re.sub(rf"\b{re.escape(k)}\b", " ", text)
    kd = None
    for k, v in KINDS.items():
        if re.search(rf"\b{k}\b", text):
            kd, text = v, re.sub(rf"\b{k}\b", " ", text)
    return list(dict.fromkeys(lanes)) or list(LANES), kd, " ".join(text.replace("all", " ").split()), hours


def show(a) -> None:
    words = list(a.words or [])
    if words and re.fullmatch(r"\d{9}", words[0]):
        return one(int(words[0]))
    lanes, kd, find, hours = _want(words)
    with app.loading():
        ships, links = fleet(lanes, hours)
    now = datetime.now(timezone.utc)
    counts, heard_all = {k: sum(kind(p) == k for p in ships) for k in ("Tanker", "Gas carrier", "Cargo")}, len(ships)
    if kd:
        ships = [p for p in ships if kind(p) == kd]
    if find:
        ships = [p for p in ships if find in f"{p.get('name')} {p.get('mmsi')} {p.get('destination')} {p['lane']} {p.get('flag')}".lower()]
    ships.sort(key=lambda p: (list(LANES).index(p["lane"]), -(p.get("sog") or 0)))
    heard = sum(1 for _, n, _, e in links if n and not e)
    app.out.print(Text.assemble(("● LIVE ", f"bold {app.LIME}"), (now.strftime("%H:%M:%S UTC"), "bold"), ("   Live ships ", ""), (f"{heard_all}", f"bold {app.LIME}"),
                                ((f", {len(ships)} shown" if len(ships) != heard_all else "") + f"  ({counts['Tanker']} tankers, {counts['Gas carrier']} gas carriers, {counts['Cargo']} cargo)   heard in the last {hours} h on {heard} of {len(links)} lanes", "#d8c39a")))
    # the lanes and how fast each answered: the links of the picture
    app.show(["Lane", "Ships", "Answer ms", "Link"], [(n, c, round(ms), "error: " + e if e else ("ok" if c else "ok, no receiver heard a ship")) for n, c, ms, e in links],
             title="Links: each sea lane and port, asked now")
    rows = []
    for p in ships:
        sog, cog = p.get("sog"), p.get("cog")
        rows.append((p.get("name") or "(no name)", str(p["mmsi"]), p.get("flag") or "", kind(p), p["lane"], (p.get("destination") or "").strip() or "–", p.get("eta") or "–",
                     f"{sog:.1f}" if isinstance(sog, (int, float)) and sog < 100 else "–", f"{cog:.0f}°" if isinstance(cog, (int, float)) and cog < 360 else "–",
                     STATUS.get(p.get("nav_status"), "–"), f"{p['lat']:.2f}, {p['lon']:.2f}", ago(p.get("seen")), source(p)))
    title = "Live ships" + (f": {kd.lower()}s" if kd else "") + (f", '{find}'" if find else "") + ("" if len(lanes) == len(LANES) else ", " + ", ".join(lanes))
    app.show(["Vessel", "MMSI", "Flag", "Type", "Lane or port", "Going to (crew)", "Due (UTC)", "Knots", "Heading", "Status", "Position", "Heard", "Source"], rows, title=title,
             end="Open one: ships MMSI (its path over 10 days and a MarineTraffic link). Filter: ships tankers | gas | cargo, a lane (hormuz, suez, malacca, rotterdam,\n"
                 "mumbai, india ...), a name, or 24h. Ships are heard only near a receiver: an empty lane is not an empty sea. Positions: Open Waters AIS (ODbL), non-commercial.")


def one(mmsi: int) -> None:
    now = datetime.now(timezone.utc)
    day = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
    with app.loading():
        try:
            v = _get(f"{API}/vessels/{mmsi}/track?from={day(now - timedelta(days=10))}&to={day(now)}&interval=6h&limit=200")
        except Exception as x:
            raise app.Stop(f"The ship tracker has nothing for MMSI {mmsi}: {str(x)[:80]}")
    pts = []
    for f in v.get("features") or [v]:
        g = f.get("geometry") or {}
        c, times = g.get("coordinates") or [], (f.get("properties") or {}).get("times") or []
        if g.get("type") == "Point":
            c, times = [c], [f.get("properties", {}).get("time") or f.get("properties", {}).get("seen")]
        for xy, t in zip(c, times):
            pts.append((t, xy[1], xy[0]))
    near = lambda lat, lon: next((n for n, (s, nn, w, e) in LANES.items() if s <= lat <= nn and w <= lon <= e), "open sea")
    app.show(["When (UTC)", "Position", "Lane or port"], [(str(t)[:16].replace("T", " "), f"{la:.2f}, {lo:.2f}", near(la, lo)) for t, la, lo in sorted(pts, reverse=True)[:60]],
             title=f"Ship {mmsi}: where it was over 10 days",
             end=f"More about it: https://www.marinetraffic.com/en/ais/details/ships/mmsi:{mmsi}")
