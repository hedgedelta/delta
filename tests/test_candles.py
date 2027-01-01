"""The live candles: prices fold into the candle of their minute, and the chart fits the window."""
from datetime import datetime

from hedgedelta import candles, live_stream


class Quiet:
    name, state = "test", "streaming"

    def __init__(self, *a):
        pass


def test_ticks_build_candles_and_the_chart_fits(monkeypatch):
    monkeypatch.setattr(candles, "history", lambda symbol, minutes: [candles.Candle(datetime(2027, 1, 1, 9, 15), 100, 101, 99, 100.5, 1000)])
    monkeypatch.setattr(live_stream, "Yahoo", Quiet)
    monkeypatch.setattr(candles, "_daily", lambda t, co=None: [])
    w = candles.Watching("TCS", {"ticker": "TCS", "nse": "TCS", "name": "TCS Ltd"}, 5)
    tick = lambda h, m, s, p, v: live_stream.Tick("TCS", "NSE", datetime(2027, 1, 1, h, m, s), p, volume=v)  # noqa: E731
    w.tick(tick(9, 17, 0, 102.0, 5000))  # same 5 minutes as 9:15: the candle grows
    w.tick(tick(9, 19, 59, 98.0, 5600))
    w.tick(tick(9, 20, 1, 98.5, 6000))  # a new candle from 9:20
    w.tick(tick(9, 10, 0, 50.0, 6100))  # older than the last candle: left out
    assert w.zoom == 1  # 5-minute candles, as asked
    shown, _ = w.view()
    assert [(c.at.minute, c.o, c.h, c.l, c.c) for c in shown] == [(15, 100, 102.0, 98.0, 98.0), (20, 98.5, 98.5, 98.5, 98.5)]
    assert shown[0].v == 1000 + 600 and shown[1].v == 400  # volume of the day, as differences
    w.zoom = 0
    assert [c.at.minute for c in w.view()[0]] == [15, 17, 19, 20]  # each minute its own candle
    for width, height in ((80, 20), (160, 40)):
        lines = candles.chart(shown, width, height)
        assert len(lines) <= height and all(len(x.plain) <= width for x in lines)
    assert candles.bucket(datetime(2027, 1, 1, 9, 29, 30), 15) == datetime(2027, 1, 1, 9, 15)


def test_averages_bands_macd_and_a_compare_line():
    from datetime import datetime, timedelta

    from hedgedelta import candles as cd
    xs = [100 + i % 7 - i % 3 + i * 0.5 for i in range(80)]
    assert cd.sma([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5]
    up, lo = cd.bands(xs)
    assert up[18] is None and up[19] > lo[19]
    line, sig, hist = cd.macd(xs)
    assert len(line) == len(sig) == len(hist) == 80 and abs(hist[-1] - (line[-1] - sig[-1])) < 1e-9
    day = datetime(2026, 1, 1)
    cs = [cd.Candle(day + timedelta(days=i), x, x + 1, x - 1, x + 0.5, 100) for i, x in enumerate(xs)]
    out = cd.chart(cs, 120, 30, "%d %b", [(cd.sma(xs, 20), "•", cd.MA1), ([x * 1.01 for x in xs], "●", cd.VS)], cd.macd(xs))
    text = "\n".join(x.plain for x in out)
    assert "●" in text and "•" in text and "MACD(12,26,9)" in text


def test_an_index_is_named_many_ways():
    from hedgedelta import candles
    assert candles.index_named("NIFTYIT") == "Nifty IT" and candles.index_named("nifty 50") == "Nifty 50"
    assert candles.index_named("bank nifty") == "Nifty Bank" and candles.index_named("Sensex") == "Sensex"
    assert candles.index_named("auto") is None and candles.index_named("auto", loose=True) == "Nifty Auto"
    assert candles.index_named("TCS") is None
    assert candles.index_company("Nifty IT")["yahoo"] == "^CNXIT"


def test_the_mouse_picks_a_candle_and_the_wheel_zooms(monkeypatch):
    from datetime import datetime, timedelta

    from rich.console import Console

    from hedgedelta import app, candles
    from hedgedelta.workspace import keys
    assert keys.parse("\x1b[<35;10;5M\x1b[<0;3;4M\x1b[<0;3;4m", motion=True)[0] == ["move:10:5", "click:3:4"]
    assert keys.parse("\x1b[<35;10;5M")[0] == []  # the workspaces ask for no moves
    c = Console(width=150, height=40, record=True)
    monkeypatch.setattr(app, "out", c)
    day = [candles.Candle(datetime(2026, 1, 1) + timedelta(days=i), 100 + i, 102 + i, 99 + i, 101 + i, 1000) for i in range(300)]
    w = candles.Watching.__new__(candles.Watching)
    w.__dict__.update(t="X", co={"name": "X"}, zoom=5, candles=[], daily=day, lock=__import__("threading").Lock(), moved=None, told="", told_vs="", vs=None,
                      show_ma=True, show_bands=True, show_macd=True, span=None, back=0, hover=None, pinned=False, geo=None, ticks=0,
                      source=type("S", (), {"name": "Live feed", "state": "closed"})())
    c.print(w.screen("closed", True))
    s, e, col, top, bottom = w.geo
    assert e - s > 40 and col == 2
    assert w.mouse(f"move:{3 + col * 5}:{top + 3}") and w.hover == s + 5
    full, _ = w.view()
    c.print(w.screen("closed", True))
    assert f"{full[s + 5].at:%a %d %b %Y}" in c.export_text()
    before = e - s
    w.wheel(True)
    s2, e2 = w.window(len(full))
    assert e2 - s2 < before and s2 <= s + 5 < e2  # in, around the candle under the mouse
    assert w.mouse(f"click:{3 + col * 5}:{top + 3}") and w.pinned
    w.step(1)
    assert w.hover == s + 6 and w.pinned
