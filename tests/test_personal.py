"""Personal portfolio: returns over each span and the worst fall, from a line of [date, portfolio, _, sensex]."""
from datetime import date, timedelta

from hedgedelta.research import personal


def _line(days, f, g):
    d0 = date(2026, 1, 1)
    return [[str(d0 + timedelta(days=i)), f(i), None, g(i)] for i in range(days)]


def test_spans_and_fall():
    # the portfolio rises 10% over the year with one dip of 20%; the Sensex stays flat
    def mine(i):
        return 1.2 if i == 100 else (1.5 if 100 < i < 110 else 1.0) if i <= 110 else 1.0 + 0.1 * (i - 110) / 254
    s = personal._spans(_line(365, lambda i: 1.0 + 0.1 * i / 364, lambda i: 1.0))
    assert abs(s["spans"]["1Y"]["mine"] - 0.1) < 0.002
    assert s["spans"]["1Y"]["sensex"] == 0
    assert s["fall"] == 0 and s["fall_sensex"] == 0
    s = personal._spans(_line(365, lambda i: 1.0 if i < 200 else (0.8 if i < 250 else 1.1), lambda i: 1.0))
    assert abs(s["fall"] - (-0.2)) < 1e-9
    assert s["spans"]["1W"]["mine"] == 0


def test_early_january_uses_the_year_just_ended():
    s = personal._spans(_line(366, lambda i: 1.0 + i / 365, lambda i: 1.0))  # ends 1 Jan 2027
    assert s["ytd_label"] == "2026"
    assert s["spans"]["YTD"]["mine"] > 0.9


def test_too_short():
    assert personal._spans([["2026-12-30", 1.0, None, 1.0]]) == {}
    assert personal.overview(None, None) == {"user": None, "portfolios": []}
