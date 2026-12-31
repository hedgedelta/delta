"""What the long downloads do when an exchange limits them: wait, longer and longer, ask once whether it answers again, then go on.

Nothing is skipped because of a limit, and nothing is done to get around it: no new visitor, no other address. Afterwards the requests
come more slowly, so that the limit is not reached again so soon."""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger("hedgedelta.patience")
LIMITED = [10, 20, 40, 60, 120]  # minutes; the last one again and again
OFFLINE = [1, 2, 5, 10]  # when the internet connection itself is gone
SLOWER, SLOWEST = 1.0, 4.0  # seconds between requests after a limit; after another one soon after it twice as many
EASE = 1800  # seconds without trouble after which half of that is enough
GAP = {"BSE": 0.4}  # seconds from one request to the next at the quickest, however many wait; the nse package keeps to 3 a second itself
PROBES = {"NSE": "https://www.nseindia.com/api/marketStatus", "BSE": "https://api.bseindia.com/BseIndiaAPI/api/advanceDecline/w?val=Index"}
REFUSED = (403, 429, 502, 503, 504)


def path(cache: Path, name: str) -> Path:
    return Path(cache) / f"limit_{name.lower()}.json"


def waiting(cache: Path, name: str) -> dict | None:
    """Is a download waiting for this exchange now? {since, next, tries}"""
    try:
        s = json.loads(path(cache, name).read_text())
        return s if datetime.fromisoformat(s["next"]) > datetime.now() - timedelta(minutes=5) else None  # else it was stopped meanwhile
    except (OSError, ValueError, KeyError):
        return None


def says(s: dict, name: str) -> str:
    return f"{name} has not answered since {datetime.fromisoformat(s['since']):%H:%M}, probably a limit on its side. Asking again at {datetime.fromisoformat(s['next']):%H:%M}; the download then goes on by itself."


def _trouble(e: BaseException) -> bool:
    """Could this be a limit or a lost connection, and not a problem of the one item asked for?"""
    code = getattr(getattr(e, "response", None), "status_code", None)
    if code is not None:
        return code in REFUSED
    return any(x.__name__ in ("TransportError", "Timeout", "ConnectionError", "TimeoutError") for x in type(e).__mro__)


def _offline(e: BaseException) -> bool:
    return any(x in repr(e) for x in ("getaddrinfo", "NameResolution", "11001", "10051", "10065"))


class Patient:
    """Goes around the function that sends the requests of one exchange. `probe` asks once for something small and raises if there is no answer."""

    def __init__(self, name: str, cache: Path, probe, sleep=time.sleep):
        self.name, self.cache, self.probe, self.sleep, self.slow = name, cache, probe, sleep, 0.0
        self.lock, self.waits, self.eased, self.last = threading.RLock(), 0, 0.0, 0.0

    def answers(self) -> BaseException | None:
        """None if it does."""
        try:
            self.probe()
            return None
        except Exception as e:  # noqa: BLE001
            return e

    def wait(self, e: BaseException) -> None:
        since, tries, offline = datetime.now(), 0, _offline(e)
        log.warning("%s does not answer (%s); waiting", self.name, type(e).__name__)
        while e:
            steps = OFFLINE if _offline(e) else LIMITED
            minutes = steps[min(tries, len(steps) - 1)]
            tries += 1
            then = datetime.now() + timedelta(minutes=minutes)
            try:
                path(self.cache, self.name).write_text(json.dumps({"since": since.isoformat(timespec="seconds"), "next": then.isoformat(timespec="seconds"), "tries": tries}))
            except OSError:
                pass
            self.sleep(minutes * 60)
            e = self.answers()
            log.info("%s %s", self.name, f"still does not answer ({type(e).__name__})" if e else f"answers again after {(datetime.now() - since).total_seconds() / 60:.0f} minutes")
        path(self.cache, self.name).unlink(missing_ok=True)
        if not offline:
            self.slow, self.eased = min(SLOWEST, max(SLOWER, 2 * self.slow)), time.monotonic()
        self.waits += 1

    def pace(self) -> int:
        """Until the next request may go. While one waits for the exchange, all do."""
        with self.lock:
            if self.slow and time.monotonic() - self.eased > EASE:
                self.slow, self.eased = self.slow / 2 if self.slow > 0.2 else 0.0, time.monotonic()
            if self.slow:
                self.sleep(self.slow)
            elif (left := self.last + GAP.get(self.name, 0) - time.monotonic()) > 0:
                self.sleep(left)
            self.last = time.monotonic()
            return self.waits

    def __call__(self, send):
        def patiently(*a, **k):
            for again in (True, True, False):
                before = self.pace()
                try:
                    r = send(*a, **k)
                    if getattr(r, "status_code", 200) not in REFUSED:
                        return r
                    e = None
                except Exception as x:  # noqa: BLE001
                    if not again or not _trouble(x):
                        raise
                    r, e = None, x
                if not again:
                    return r
                with self.lock:
                    if self.waits != before:  # another request met the same limit, and it is over
                        continue
                    wrong = self.answers()
                    if wrong is None:  # the exchange is there: the trouble is with this one item
                        if e:
                            raise e
                        return r
                    self.wait(e or wrong)
        return patiently


def checked(r):
    if r.status_code in REFUSED:
        r.raise_for_status()
    return r


def nse(client, cache: Path):
    t = client._transport
    p = Patient("NSE", cache, lambda: checked(t._session.get(PROBES["NSE"], timeout=20)))
    t.request, t.download = p(t.request), p(t.download)
    return client


def bse(client, cache: Path):
    s = client.session
    send = s.get
    s.get = Patient("BSE", cache, lambda: checked(send(PROBES["BSE"], timeout=20)))(send)
    return client
