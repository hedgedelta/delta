"""Reads the days one by one and asks the predictor. The days after today are not in memory yet."""
import importlib.util
import struct
import sys
import time

import numpy as np


KEPT = []  # the figures (figure x share x day), how many days each share has, and the date of its last one


class Data:
    """Everything known about one share up to this evening. d.close[-1] is today, d.close[-2] the trading day before."""

    __slots__ = ("share", "ticker", "ahead", "_a")

    @property
    def n(self):
        return int(KEPT[1][self.share])

    @property
    def today(self):
        return int(KEPT[2][self.share])

    def __getattr__(self, name):
        try:
            return self._a[name][:KEPT[1][self.share]]
        except KeyError:
            raise AttributeError(f"there is no '{name}' in the data; choose it at the side. There is: {', '.join(self._a)}") from None


def main(code, source, target, ahead, fields):
    spec = importlib.util.spec_from_file_location("predictor", code)
    user = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(user)
    if not hasattr(user, "predict"):
        sys.exit("The code needs a function predict(d)")
    out, told = open(target, "wb"), time.time()
    with open(source, "rb") as f:
        _, shares, days, many, longest = struct.unpack("<5i", f.read(20))
        kind = np.dtype([("s", "<i4"), ("ask", "<i4"), ("v", "<f8", (many,))])
        names, all_ = ("date", *fields), []
        figures, count, last = np.full((len(names), shares, longest), np.nan), np.zeros(shares, "int64"), np.zeros(shares, "int64")
        KEPT.extend((figures, count, last))
        for s in range(shares):
            d = Data()
            d.share, d.ahead, d.ticker = s, ahead, f.read(32).rstrip(b"\0").decode()
            d._a = {name: figures[i, s] for i, name in enumerate(names)}
            all_.append(d)
        for k in range(days):
            today, _, here = struct.unpack("<3i", f.read(12))
            rows = np.frombuffer(f.read(here * kind.itemsize), kind)
            s = rows["s"]
            at = count[s]
            figures[0, s, at] = today
            figures[1:, s, at] = rows["v"].T
            count[s], last[s] = at + 1, today
            for i in s[rows["ask"] != 0].tolist():
                y = user.predict(all_[i])
                out.write(struct.pack("<d", float("nan") if y is None else float(y)))
            if time.time() - told > 0.5:
                told = time.time()
                print(f"\x01{k + 1} {days}", file=sys.stderr, flush=True)
    out.close()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5].split(","))
