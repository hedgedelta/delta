"""Long downloads wait for an exchange that limits them, and then go on with the same item."""
import httpx
import pytest

from hedgedelta import patience


def test_waits_longer_and_longer_and_then_goes_on(tmp_path):
    slept, asked, up = [], [], [False]

    def sleep(s):
        slept.append(s)
        if s >= 60:
            assert patience.waiting(tmp_path, "NSE")["tries"] == sum(x >= 60 for x in slept)
        up[0] = sum(x >= 60 for x in slept) >= 3

    def probe():
        if not up[0]:
            raise httpx.ReadTimeout("no answer")

    def send(x):
        asked.append(x)
        if not up[0]:
            raise httpx.ReadTimeout("no answer")
        return x

    ask = patience.Patient("NSE", tmp_path, probe, sleep)(send)
    assert ask("TCS") == "TCS" and asked == ["TCS", "TCS"]  # only the small question is asked meanwhile
    assert slept[:3] == [600, 1200, 2400] and patience.waiting(tmp_path, "NSE") is None
    assert ask("INFY") == "INFY" and slept[-1] == patience.SLOWER  # more slowly from now on


def test_after_a_while_without_trouble_it_goes_faster_again(tmp_path, monkeypatch):
    now, slept = [10_000.0], []
    monkeypatch.setattr(patience.time, "monotonic", lambda: now[0])
    p = patience.Patient("NSE", tmp_path, lambda: None, slept.append)
    for _ in range(2):  # two limits soon after each other
        p.wait(httpx.ReadTimeout("no answer"))
    assert p.slow == 2 * patience.SLOWER
    ask, paces = p(lambda: 1), []
    for _ in range(6):
        now[0] += patience.EASE + 1
        ask()
        paces.append(p.slow)
    assert paces == [1.0, 0.5, 0.25, 0.125, 0.0, 0.0]


def test_several_at_once_keep_one_pace_and_wait_together(tmp_path, monkeypatch):
    """When the limit comes, only one asks whether it is over, and nothing is lost."""
    import threading
    import time

    from hedgedelta import bse_now

    monkeypatch.setitem(patience.GAP, "BSE", 0.01)
    monkeypatch.setattr(patience, "SLOWER", 0.001)
    down, probes, sent, lock = [False], [], [], threading.Lock()

    def sleep(s):
        if s >= 60:
            time.sleep(0.05)
            down[0] = False
        else:
            time.sleep(s)

    def probe():
        probes.append(1)
        if down[0]:
            raise httpx.ReadTimeout("no answer")

    def send(x):
        with lock:
            sent.append(time.monotonic())
            if len(sent) == 20:
                down[0] = True
        time.sleep(0.02)
        if down[0]:
            raise httpx.ReadTimeout("no answer")
        return x

    ask, t = patience.Patient("BSE", tmp_path, probe, sleep)(send), time.monotonic()
    got = list(bse_now.several(ask, [str(i) for i in range(40)], 3))
    assert sorted(int(k) for k, _ in got) == list(range(40)) and not any(e for _, e in got) and len(probes) == 2
    assert (len(sent) - 1) * 0.001 < time.monotonic() - t < 10


def test_a_problem_with_one_item_is_not_a_limit(tmp_path):
    slept = []
    ask = patience.Patient("BSE", tmp_path, lambda: None, slept.append)

    def wrong(e):
        def send():
            raise e
        return ask(send)

    with pytest.raises(httpx.ReadTimeout):
        wrong(httpx.ReadTimeout("this one only"))()
    with pytest.raises(ValueError):
        wrong(ValueError("not a number"))()
    refused = httpx.Response(403, request=httpx.Request("GET", "https://x"))
    assert ask(lambda: refused)() is refused and max(slept, default=0) < 1


def test_without_internet_it_looks_again_soon(tmp_path):
    slept = []

    def probe():
        if len(slept) < 2:
            raise httpx.ConnectError("[Errno 11001] getaddrinfo failed")

    def send():
        if len(slept) < 2:
            raise httpx.ConnectError("[Errno 11001] getaddrinfo failed")
        return "ok"

    assert patience.Patient("NSE", tmp_path, probe, slept.append)(send)() == "ok" and slept == [60, 120]
