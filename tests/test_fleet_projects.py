"""Live ships and infrastructure projects (News and events): reading what is asked, offline."""
from hedgedelta import fleet, projects


def test_ship_words():
    lanes, kind, find, hours = fleet._want(["tankers", "hormuz", "24h"])
    assert lanes == ["Hormuz"] and kind == "Tanker" and hours == 24 and find == ""
    lanes, kind, find, _ = fleet._want(["india", "ever", "given"])
    assert lanes == list(fleet.INDIA) and kind is None and find == "ever given"
    assert fleet._want([])[0] == list(fleet.LANES)


def test_ship_kind_and_source():
    assert fleet.kind({"type": 84, "name": "FRONT ALTAIR"}) == "Tanker"
    assert fleet.kind({"type": 80, "name": "Q-MAX LNG MOZAH"}) == "Gas carrier"
    assert fleet.kind({"type": 70, "name": "MSC GULSUN"}) == "Cargo"
    assert fleet.source({"source": "digitraffic"}) == "Finland digitraffic"
    assert fleet.source({"source": "udp:9b8f"}) == "volunteer receiver"


def test_project_words():
    w = projects._want(["upcoming", "private", "power", "tamil", "nadu"])
    assert w["stage"] == "Upcoming" and w["owner"] == "Private" and w["sector"] == "Energy" and w["state"] == "Tamil Nadu" and w["text"] == ""
    w = projects._want(["completed", "roads", "delayed", "expressway"])
    assert w["stage"] == "Completed" and w["sector"] == "Roads" and w["delayed"] and w["text"] == "expressway"
    assert projects.crore(2.5e9, "INR") == "250" and projects.crore(None, "INR") == "–"


def test_financing_words():
    from datetime import date
    w = projects._want(["financing", "ongoing", "railways"])
    assert w["finance"] and w["stage"] == "Ongoing" and w["sector"] == "Railways" and w["text"] == ""
    assert projects.months(date(2022, 3, 31), date(2025, 12, 31)) == "45"
    assert projects.months(date(2028, 7, 31), date(2028, 7, 31)) == "on time"
    assert projects.months(None, date(2028, 7, 31)) == "–"
