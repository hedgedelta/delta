"""Shared NSE / BSE client construction and small helpers."""
from __future__ import annotations

import logging
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterator

log = logging.getLogger("hedgedelta")


class Clients:
    """Lazily opens one NSE and one BSE session for the whole run."""

    def __init__(self, cache_dir: Path, wait_in: Path | None = None):
        """`wait_in`: for long downloads, which wait when an exchange limits them; the folder where they say so."""
        self.cache_dir, self.wait_in, self._lock = Path(cache_dir), wait_in, threading.Lock()

    def _patient(self, name: str, client):
        from . import patience

        return getattr(patience, name)(client, self.wait_in) if self.wait_in else client

    def _once(self, name: str, make):
        """The same one for everything that asks at the same time."""
        with self._lock:
            if name not in self.__dict__:
                self.__dict__[name] = self._patient(name, make())
            return self.__dict__[name]

    def __getattr__(self, name: str):  # only called for what is not there yet
        if name == "nse":
            from nse import NSE

            return self._once(name, lambda: NSE(download_folder=self.cache_dir / "nse", timeout=30))
        if name == "bse":
            from bse import BSE

            d = self.cache_dir / "bse"
            d.mkdir(parents=True, exist_ok=True)
            return self._once(name, lambda: BSE(download_folder=d))
        raise AttributeError(name)

    def close(self):
        for name in ("nse", "bse"):
            if name in self.__dict__:
                try:
                    self.__dict__[name].exit()
                except Exception:  # noqa: BLE001
                    pass


def to_date(s: str | date | None) -> date | None:
    if s is None or isinstance(s, date):
        return s
    return datetime.strptime(s, "%Y-%m-%d").date()


def business_days(start: date, end: date) -> Iterator[date]:
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def chunks(start: date, end: date, days: int) -> Iterator[tuple[date, date]]:
    """Split [start, end] into consecutive windows of at most `days` days."""
    s = start
    while s <= end:
        e = min(s + timedelta(days=days - 1), end)
        yield s, e
        s = e + timedelta(days=1)
