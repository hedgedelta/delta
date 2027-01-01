"""Buys and sells by the predictions, with costs, and compares the result with luck and with the market.

A prediction is made in the evening; the shares are bought at the first price of the next trading day and kept until the first price after the next
decision. The money is spread equally over the places; a place without a share is cash and earns nothing. Whole shares, taxes, and the effect of
the own orders on the price are left out."""
from __future__ import annotations

LUCK = 200  # portfolios of shares drawn by chance


def decisions(days, every: int):
    """The evenings on which the predictor is asked. After the last one there is at least one more day."""
    return list(range(days.first, len(days.days) - 1, every))


def choose(p, places: int, least: float):
    """The shares with the highest predictions above `least` for each decision; -1 is cash."""
    import numpy as np

    q = np.where(np.isfinite(p) & (p > least), p, -np.inf)
    order = np.argsort(-q, axis=1, kind="stable")[:, :places]
    out = np.where(np.isfinite(np.take_along_axis(q, order, 1)), order, -1)
    return out if out.shape[1] == places else np.pad(out, ((0, 0), (0, places - out.shape[1])), constant_values=-1)


def trade(days, ask, picks, cost: float):
    """The value of many portfolios at the end of each day. picks: portfolio x decision x place.

    Returns the values (starting at 1), what was turned over, what the costs took, and how many places held a share that stopped trading.
    In Rust when delta's core is built (imc/native.py); trade_numpy gives the same numbers without it."""
    from ... import native

    fast = native.lab_trade(days.close, days.open, ask, picks, cost)
    if fast is not None:
        return fast
    return trade_numpy(days, ask, picks, cost)


def trade_numpy(days, ask, picks, cost: float):
    import numpy as np

    many, _, places = picks.shape
    first, D = ask[0], len(days.days)
    # the last known price stands in for a day without trading; a share that never trades again stays at it
    close = days.close.copy()
    for k in range(1, D):
        gone = np.isnan(close[k])
        close[k, gone] = close[k - 1, gone]
    shares = close.shape[1]
    close = np.hstack([close, np.ones((D, 1))])  # the last column is cash: index -1
    opened = np.hstack([days.open, np.ones((D, 1))])
    later = np.zeros((D, shares), bool)  # does it trade on this day or later?
    seen = np.zeros(shares, bool)
    for k in range(D - 1, -1, -1):
        seen |= np.isfinite(days.close[k])
        later[k] = seen
    value = np.ones((many, D - first))
    hold, amount = np.full((many, places), -1), np.full((many, places), 1.0 / places)  # rupees in each place
    turned, paid, stuck = np.zeros(many), np.zeros(many), 0
    wide = np.arange(many)[:, None] * (shares + 1)
    spread = lambda hold, v: np.bincount((wide + hold % (shares + 1)).ravel(), v.ravel(), many * (shares + 1)).reshape(many, shares + 1)[:, :-1]  # noqa: E731 - rupees in each share, without the cash
    for i, d in enumerate(ask):  # bought at the first price of the day after the decision, and left alone until the next one
        k, end = d + 1, ask[i + 1] + 1 if i + 1 < len(ask) else D
        before = close[k - 1]
        now = np.where(np.isfinite(opened[k]), opened[k], before)
        amount = amount * now[hold] / before[hold]
        total = amount.sum(1)
        want = picks[:, i]
        want = np.where((want >= 0) & np.isfinite(opened[k][want]), want, -1)  # no trading that morning: nothing can be bought
        moved = np.abs(spread(want, np.repeat(total[:, None] / places, places, 1)) - spread(hold, amount)).sum(1)
        fee = moved * cost
        turned += moved / total
        paid += fee / total
        stuck += int(((hold[0] >= 0) & ~later[k][np.minimum(hold[0], shares - 1)]).sum())
        hold, each = want, (total - fee) / places
        with np.errstate(divide="ignore", invalid="ignore"):
            grown = (close[k:end] / now)[:, hold]  # day x portfolio x place
        value[:, k - first:end - first] = grown.sum(2).T * each[:, None]
        amount = grown[-1] * each[:, None]
    return value, turned, paid, stuck


def shape(v, days) -> dict:
    """The usual figures of a line of values."""
    import numpy as np

    r = v[1:] / v[:-1] - 1
    years = max(float((days[-1] - days[0]).astype(int)) / 365.25, 1 / 365.25)
    top = np.maximum.accumulate(v)
    fall = v / top - 1
    return {"total": float(v[-1] / v[0] - 1), "year": float((v[-1] / v[0]) ** (1 / years) - 1) if years >= 0.5 and v[-1] > 0 else None, "swing": float(r.std() * np.sqrt(250)), "sharpe": float(r.mean() / r.std() * np.sqrt(250)) if r.std() > 0 else None, "fall": float(fall.min()), "fall_on": str(days[int(fall.argmin())])}


def judge(p, days, ask, every: int) -> dict:
    """How good the predictions themselves were, whatever is bought with them."""
    import numpy as np

    n = len(days.days)
    use = [i for i, d in enumerate(ask) if d + 1 + every < n]
    if not use:
        return {"asked": int(np.isfinite(p).sum()), "tested": 0}
    a = np.array([ask[i] for i in use])
    with np.errstate(divide="ignore", invalid="ignore"):
        real = days.open[a + 1 + every] / days.open[a + 1] - 1  # what one could have had
    q = np.where(np.isfinite(real), p[use], np.nan)
    ok = np.isfinite(q)
    if not ok.any():
        return {"asked": int(np.isfinite(p).sum()), "tested": 0}
    middle = np.array([np.median(r[o]) if o.any() else np.nan for r, o in zip(real, ok)])[:, None]
    say = ok & (q != 0)
    out = {"asked": int(np.isfinite(p).sum()), "tested": int(ok.sum()), "direction": float(((q > 0) == (real > 0))[say].mean()) if say.any() else None, "up": float((real > 0)[say].mean()) if say.any() else None}
    ics, sides, groups = [], [], [[] for _ in range(5)]
    rank = lambda v: np.argsort(np.argsort(v, kind="stable"), kind="stable").astype(float)  # noqa: E731
    for x, r, o, m in zip(q, real, ok, middle):
        if o.sum() < 10 or np.ptp(x[o]) == 0:
            continue
        a_, b_ = rank(x[o]), rank(r[o])
        ics.append(np.corrcoef(a_, b_)[0, 1])
        sides.append(((a_ >= len(a_) / 2) == (r[o] > m)).mean())
        for g in range(5):
            groups[g].append((r[o] - m)[(a_ * 5 // len(a_)) == g].mean())
    if ics:
        s = np.std(ics)
        out |= {"ic": float(np.mean(ics)), "ic_sure": float(np.mean(ics) / s * np.sqrt(len(ics))) if s > 0 and len(ics) > 5 else None, "side": float(np.mean(sides)), "groups": [float(np.mean(g)) for g in groups]}
    return out


def beaten(mine: float, luck) -> float:
    """The part of the portfolios drawn by chance that did worse; those that did the same count half."""
    import numpy as np

    same = np.isclose(luck, mine, rtol=1e-9)
    return float(((luck < mine) & ~same).mean() + same.mean() / 2)


def test(days, ask, p, every: int, places: int, least: float, cost: float, told=lambda t: None, seed: int = 1) -> dict:
    """Everything the page shows of one test."""
    import numpy as np

    told({"step": "Buying and selling"})
    p = np.where(days.pick[ask], p, np.nan)
    places = min(places, max(1, int(days.pick[ask].sum(1).max())))
    mine = choose(p, places, least)
    rng = np.random.default_rng(seed)
    drawn = np.full((LUCK, len(ask), places), -1)
    for i, d in enumerate(ask):  # as many shares as the predictor held, but any of those it could have chosen
        can, n = np.flatnonzero(days.pick[d] & np.isfinite(days.close[d])), int((mine[i] >= 0).sum())
        if n:
            drawn[:, i, :n] = rng.permuted(np.repeat(can[None], LUCK, 0), axis=1)[:, :n]
    value, turned, paid, stuck = trade(days, ask, np.concatenate([mine[None], drawn]), cost)
    # everything that could be chosen, equally, without costs
    line = days.days[ask[0]:]
    close = days.close
    with np.errstate(divide="ignore", invalid="ignore"):
        r = close[1:] / close[:-1] - 1
    r = np.where(days.pick[:-1] & np.isfinite(r), r, np.nan)[ask[0]:]
    many = np.isfinite(r).sum(1)
    all_ = np.concatenate([[1.0], np.cumprod(1 + np.where(many > 0, np.nansum(r, 1) / np.maximum(many, 1), 0))])
    bench = days.bench[ask[0]:]
    v, luck = value[0], value[1:]
    # the entry pays the first cost, which the drawn ones pay as well
    out = {"line": [[str(d), round(float(a), 5), round(float(b), 5), None if not np.isfinite(c) else round(float(c / bench[0]), 5), round(float(lo), 5), round(float(hi), 5)] for d, a, b, c, lo, hi in zip(line, v, all_, bench, *np.quantile(luck, (0.05, 0.95), axis=0))],
           "mine": shape(v, line), "all": shape(all_, line), "sensex": shape(bench, line) if np.isfinite(bench).all() else None,
           "luck": {"many": LUCK, "better": beaten(v[-1], luck[:, -1]), "middle": float(np.median(luck[:, -1]) - 1)},
           "turned": float(turned[0] / max((line[-1] - line[0]).astype(int) / 365.25, 0.01)), "paid": float(paid[0]), "decisions": len(ask), "places": places, "held": float((mine >= 0).sum(1).mean()), "stuck": stuck, "said": judge(p, days, ask, every)}
    years = line.astype("datetime64[Y]").astype(int) + 1970
    out["years"] = []
    for y in np.unique(years):
        k = np.flatnonzero(years == y)
        a, b = max(k[0] - 1, 0), k[-1]
        i = [j for j, d in enumerate(ask) if days.days[d].astype("datetime64[Y]").astype(int) + 1970 == y]
        out["years"].append({"year": int(y), "mine": float(v[b] / v[a] - 1), "all": float(all_[b] / all_[a] - 1), "sensex": float(bench[b] / bench[a] - 1) if np.isfinite(bench[[a, b]]).all() else None, "ic": judge(p[i], days, [ask[j] for j in i], every).get("ic") if i else None})
    # the last third apart: what was tried out on the whole time looks better than it is
    cut = len(line) * 2 // 3
    if len(line) > 90:
        out["last"] = {"from": str(line[cut]), "mine": shape(v[cut:], line[cut:]), "all": shape(all_[cut:], line[cut:]), "better": beaten(v[-1] / v[cut], luck[:, -1] / luck[:, cut])}
    # what it held last, and what it would buy now
    names = days.names
    held: dict = {}
    for row in mine:
        for s in row[row >= 0]:
            held[s] = held.get(s, 0) + 1
    out["often"] = [[str(names[s]), n] for s, n in sorted(held.items(), key=lambda x: -x[1])[:12]]
    out["now"] = [[str(names[s]), float(p[-1][s])] for s in mine[-1] if s >= 0][:30]
    out["now_on"] = str(days.days[ask[-1]])
    return out
