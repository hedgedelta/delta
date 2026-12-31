"""Many possible futures, drawn from the past: pieces of 1 to 20 real days in a new order, or a normal random walk.

They show how wide the outcomes are if the future is like the chosen past. They do not know what is going to happen."""
from __future__ import annotations

PIECE = 10  # trading days that stay together, so that calm and wild times last as they do


def paths(r, days: int, many: int, how: str = "past", drift: float | None = None, wild: float = 1.0, shock: float = 0.0, seed: int = 0):
    """many x (days + 1) values, starting at 1. r: past daily changes. drift: change a year to assume instead of that of the past."""
    import numpy as np

    r = np.log1p(np.clip(np.asarray(r, float)[np.isfinite(r)], -0.95, 5))
    if len(r) < 60:
        raise ValueError("There are fewer than 60 past days to draw from")
    rng, mean = np.random.default_rng(seed), r.mean()
    if how == "walk":
        x = rng.normal(0, r.std(), (many, days))
    else:
        n = -(-days // PIECE)
        begin = rng.integers(0, len(r), (many, n, 1))
        x = r[(begin + np.arange(PIECE)) % len(r)].reshape(many, -1)[:, :days] - mean
    x = x * wild
    # the drift is that of the middle path
    x = x + (mean if drift is None else np.log1p(drift) / 250)
    x[:, 0] += np.log1p(shock)
    return np.exp(np.hstack([np.zeros((many, 1)), np.cumsum(x, 1)]))


def tell(v, start: float, target: float | None = None, stop: float | None = None) -> dict:
    """The fan of the paths, some of them, and how often a price was reached."""
    import numpy as np

    end, v = v[:, -1], v * start
    fan = np.quantile(v, (0.05, 0.25, 0.5, 0.75, 0.95), axis=0)
    low, high = v.min(1), v.max(1)
    fall = (v / np.maximum.accumulate(v, 1) - 1).min(1)
    hist, edges = np.histogram(v[:, -1], 40, range=tuple(np.quantile(v[:, -1], (0.005, 0.995))))
    out = {"fan": np.round(fan, 4).tolist(), "some": np.round(v[:12], 4).tolist(), "start": start, "many": len(v), "up": float((end > 1).mean()), "ends": np.round(np.quantile(v[:, -1], (0.05, 0.25, 0.5, 0.75, 0.95)), 4).tolist(), "fall": float(np.median(fall)), "bars": [hist.tolist(), np.round(edges, 4).tolist()]}
    if target:
        out["target"] = float((high >= target).mean() if target >= start else (low <= target).mean())
    if stop:
        out["stop"] = float((low <= stop).mean() if stop <= start else (high >= stop).mean())
    if target and stop and stop < start < target:
        up, down = np.where(high >= target, (v >= target).argmax(1), v.shape[1]), np.where(low <= stop, (v <= stop).argmax(1), v.shape[1])
        out["first"] = [float((up < down).mean()), float((down < up).mean())]
    return out
