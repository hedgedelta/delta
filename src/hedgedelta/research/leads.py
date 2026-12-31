"""Patterns worth a closer look. None of them proves anything: each says what was seen, where it was filed, and what else could explain it.

round    a company lends to or invests in somebody who buys from it, or the money comes back over two or three others
ring     the same two sides trade the same share with each other again and again, or pass it round
timing   an insider bought or sold on the market after the quarter had ended and before the results were out, and the price then moved their way
rating   an insider sold shortly before a credit rating was cut
pledge   lenders took or sold shares that a promoter had pledged"""
from __future__ import annotations

import logging
import re
from collections import defaultdict

log = logging.getLogger("hedgedelta.research")
CRORE = 1e7
NAMES = {"round": "Money that goes round", "ring": "Trading with each other", "timing": "Insider trades before results", "rating": "Sold before a rating cut", "pledge": "Pledged shares taken"}
BUT = {
    "round": "Deals inside a group are legal and common, and often have a business reason. The filings give totals for half a year, not single payments, and some companies fill in who lent to whom the wrong way round.",
    "ring": "The same quantity at the same price on the same day suggests that these two dealt with each other; the exchange does not say who was on the other side. Transfers inside a family or group look the same.",
    "timing": "Companies normally close trading for insiders in this time, but there are exceptions, for example approved plans, and dates in the disclosures can be typed wrong.",
    "rating": "The sale can have had any reason, and the cut need not have been known.",
    "pledge": "Shares are also moved for technical reasons."}
FINANCE = re.compile(r"\b(BANK|GOLDMAN|MORGAN|CITIGROUP|BARCLAYS|NOMURA|MERRILL|BOFA|UBS|SOCIETE|PARIBAS|JPMORGAN|CREDIT SUISSE|DEUTSCHE|MACQUARIE|COPTHALL|INTEGRATED CORE|FINANCE|FINANCIAL|FINCORP|CAPITAL|INSURANCE|HOUSING|CREDIT|NBFC|SECURITIES|MUTUAL|FUND|TRUSTEE\w*)\b", re.I)


def crore(v) -> str:
    v = (v or 0) / CRORE
    return f"₹{v:,.0f} crore" if v >= 10 else f"₹{v:,.2f} crore"


VERB = {"loan": "lent or advanced", "invest": "put money into", "trade": "paid for goods, services or assets", "funds": "bought new shares", "order": "gave an order", "other": "paid", "swap": "bought shares from"}


def find(m, con) -> list[dict]:
    nodes = list(m.nodes.values())
    out = [*rounds(m, nodes), *rings(m, nodes)]
    for part in (timing, cuts, pledged):
        try:
            got = part(m, con)
            log.info("%s: %d", part.__name__, len(got))
            out += got
        except Exception:
            log.exception("%s", part.__name__)
    for x in out:
        x["but"] = BUT[x["kind"]]
    return sorted(out, key=lambda x: -x["score"])


def finance(n) -> bool:
    return n[4].get("sector") == "Financial Services" or bool(FINANCE.search(n[2]))


def flows(m, kinds, least: float) -> dict:
    """{from: {to: {kind: [amount, last, facts]}}}"""
    out: dict = defaultdict(lambda: defaultdict(dict))
    for (a, b, k, way), e in m.edges.items():
        if way and k in kinds and e[2] >= least:
            s, d = (a, b) if way > 0 else (b, a)
            old = out[s][d].get(k)
            if not old or old[0] < e[2]:
                out[s][d][k] = [e[2], e[1], e[4], e[0]]
    return out


INSIDE = re.compile(r"fellow|wholly|holding company|group company|\bsubsidiar", re.I)


def inside(*legs) -> float:
    """Less for money inside one group of companies, where it goes round every day; more when the other side belongs to a director or promoter."""
    texts = [" ".join(f[1] for f in x[2]) for x in legs]
    if any(re.search(r"director|promoter|relative|significant influence|kmp|key manag|\bcontrol", t, re.I) and not INSIDE.search(t) for t in texts):
        return 1.5
    return 0.35 if all(INSIDE.search(t) for t in texts) else 0.8


def step(nodes, s, d, k, x) -> dict:
    top = max(x[2], key=lambda f: f[2] or 0) if x[2] else [x[1], "", None, "", None]
    return {"from": s, "to": d, "kind": k, "text": f"{nodes[s][2]} {VERB[k]}{' of' if k == 'funds' else ''} {nodes[d][2]}" if k != "trade" else f"{nodes[s][2]} paid {nodes[d][2]} for goods, services or assets", "amount": x[0], "last": x[1], "source": top[3], "link": top[4], "fact": top[1]}


def rounds(m, nodes) -> list[dict]:
    kinds = ("loan", "invest", "trade", "funds", "other")
    f, out, seen = flows(m, kinds, 1 * CRORE), [], set()
    give = ("loan", "invest", "funds")
    for a in list(f):
        for b in list(f[a]):
            if a not in f.get(b, {}):
                continue
            for k1, x1 in f[a][b].items():
                for k2, x2 in f[b][a].items():
                    if k1 in give and k2 == "trade" or k1 == k2 == "trade" and a < b:
                        low, high = sorted((x1[0], x2[0]))
                        if low < 5 * CRORE or low / high < 0.4 or finance(nodes[a]) or finance(nodes[b]) or abs(int(x1[1][:4]) - int(x2[1][:4])) > 1:
                            continue
                        kind = "lends to and sells to the same party" if k1 in give else "buys from and sells to the same party"
                        out.append({"kind": "round", "title": f"{nodes[a][2]} {kind}: {nodes[b][2]}", "nodes": [a, b], "steps": [step(nodes, a, b, k1, x1), step(nodes, b, a, k2, x2)], "amount": low, "first": min(x1[3] or x1[1], x2[3] or x2[1]), "last": max(x1[1], x2[1]),
                                    "score": (2.0 if k1 in give else 1.0) * low / high * size(low) * inside(x1, x2), "why": f"{crore(x1[0])} went one way and {crore(x2[0])} came back" + (", so part of the sales may have been paid for with money that came from the seller." if k1 in give else ", nearly the same amount.")})
    # over two or three others; money that goes to a bank or a very large hub and back says nothing
    small = {a: {b: max(v.items(), key=lambda kv: kv[1][0]) for b, v in to.items() if not finance(nodes[b])} for a, to in f.items() if not finance(nodes[a])}
    into = defaultdict(int)
    for a, to in small.items():
        for b in to:
            into[b] += 1
    small = {a: {b: x for b, x in to.items() if into[b] < 60} for a, to in small.items() if len(to) < 60}
    for a in small:
        for b in small[a]:
            for c in small.get(b, {}):
                if c in (a, b):
                    continue
                paths = [(a, b, c)] if a in small.get(c, {}) else []
                paths += [(a, b, c, d) for d in small.get(c, {}) if d not in (a, b, c) and a in small.get(d, {})]
                for p in paths:
                    k = p.index(min(p))
                    ring = p[k:] + p[:k]
                    if ring in seen:
                        continue
                    seen.add(ring)
                    legs = [(s, d, *small[s][d]) for s, d in zip(ring, ring[1:] + ring[:1])]
                    amounts = [x[0] for *_, x in legs]
                    low, high = min(amounts), max(amounts)
                    years = [int(x[1][:4]) for *_, x in legs]
                    if low < 2 * CRORE or low / high < 0.1 or max(years) - min(years) > 1:
                        continue
                    out.append({"kind": "round", "title": " → ".join(nodes[i][2] for i in (*ring, ring[0])), "nodes": list(ring), "steps": [step(nodes, *leg) for leg in legs], "amount": low, "first": min(x[3] or x[1] for *_, x in legs), "last": max(x[1] for *_, x in legs),
                                "score": 3.0 * (low / high) ** 0.5 * size(low) * (1.3 if any(k in give for _, _, k, _ in legs) else 1) * inside(*(x for *_, x in legs)) * (1 if len(ring) == 3 else 0.8), "why": f"Money can be followed over {len(ring)} parties back to where it began; the smallest step is {crore(low)}."})
    return best(out, 400)


def size(v: float) -> float:
    import math

    return math.log10(max(v, 1e6) / 1e6)


def best(out: list[dict], most: int, each: int = 6) -> list[dict]:
    """The strongest, and not the same company again and again."""
    count, kept = defaultdict(int), []
    for x in sorted(out, key=lambda x: -x["score"]):
        k = max((count[i] for i in x["nodes"]), default=0)
        if k < each:
            kept.append(x)
            for i in x["nodes"]:
                count[i] += 1
        if len(kept) >= most:
            break
    return kept


def kin(a: str, b: str) -> float:
    """1, less for two names that share a surname, 0 for two spellings of one name."""
    import difflib

    if difflib.SequenceMatcher(None, a.lower().replace(" ", ""), b.lower().replace(" ", "")).ratio() > 0.8:
        return 0
    return 0.5 if {w for w in a.lower().split() if len(w) > 3} & {w for w in b.lower().split() if len(w) > 3} - {"limited", "private", "company", "holdings", "investments", "securities", "india", "enterprises", "trading"} else 1


def rings(m, nodes) -> list[dict]:
    pair, out = defaultdict(list), []
    for (a, b, k, way), e in m.edges.items():
        if k == "swap":
            pair[a, b].append(e)
    f = {p: [sum(e[2] for e in es), max(e[1] for e in es), [x for e in es for x in e[4]], min(e[0] for e in es), sum(e[3] for e in es)] for p, es in pair.items()}
    for (a, b), x in f.items():
        y = f.get((b, a))
        if (y and a < b and x[4] + y[4] >= 3) or (not y and x[4] >= 6):
            legs = [step(nodes, a, b, "swap", x), *([step(nodes, b, a, "swap", y)] if y else [])]
            n, v = x[4] + (y[4] if y else 0), x[0] + (y[0] if y else 0)
            out.append({"kind": "ring", "title": f"{nodes[a][2]} and {nodes[b][2]} traded with each other {n} times", "nodes": [a, b], "steps": legs, "amount": v, "first": min(x[3], y[3] if y else x[3]), "last": max(x[1], y[1] if y else x[1]),
                        "score": size(v) * (1 + min(n, 20) / 10) * (1.6 if y else 0.6) * (0.4 if finance(nodes[a]) or finance(nodes[b]) else 1) * kin(nodes[a][2], nodes[b][2]), "why": f"{crore(x[0])} one way" + (f" and {crore(y[0])} the other way" if y else ", always in the same direction") + "."})
    to = defaultdict(set)
    for a, b in f:
        to[a].add(b)
    for a in list(to):
        for b in to[a]:
            for c in to.get(b, ()):
                if a < b and a < c and b != c and a in to.get(c, ()):
                    legs = [(a, b), (b, c), (c, a)]
                    v = min(f[p][0] for p in legs)
                    out.append({"kind": "ring", "title": f"Shares passed round: {nodes[a][2]}, {nodes[b][2]}, {nodes[c][2]}", "nodes": [a, b, c], "steps": [step(nodes, *p, "swap", f[p]) for p in legs], "amount": v, "first": min(f[p][3] for p in legs), "last": max(f[p][1] for p in legs),
                                "score": size(v) * 2.2 * (0.4 if any(finance(nodes[i]) for i in (a, b, c)) else 1), "why": f"Each of the three bought from the next one; the smallest step is {crore(v)}."})
    return best([x for x in out if x["score"] > 0], 300)


TRADE = "source ILIKE 'Form C%' AND mode IN ('Market Sale', 'Market Purchase') AND side IN ('Buy', 'Sell') AND d > DATE '2018-01-01'"


def timing(m, con) -> list[dict]:
    got = con.execute(f"""WITH t AS (SELECT person, ticker, side, d, value, quantity, link, label, (date_trunc('quarter', d) - INTERVAL 1 DAY)::DATE AS q FROM it WHERE {TRADE} AND value >= 5e6),
        r AS (SELECT ticker, q::DATE AS q, min(day)::TIMESTAMP AS out FROM sat GROUP BY 1, 2),
        g AS (SELECT person, t.ticker, side, q, any_value(label) AS label, min(d) AS first, max(d) AS last, sum(value) AS value, count(*) AS n, any_value(link) AS link, any_value(r.out) AS out FROM t JOIN r USING (ticker, q)
            WHERE d < r.out::DATE AND r.out::DATE - q BETWEEN 5 AND 75 GROUP BY 1, 2, 3, 4),
        w AS (SELECT g.*, before.close AS c0, after.close AS c1 FROM g ASOF JOIN px before ON g.ticker = before.ticker AND g.out::DATE - 1 >= before.date ASOF JOIN px after ON g.ticker = after.ticker AND g.out::DATE + 3 >= after.date)
        SELECT person, ticker, side, label, first, last, value, n, link, out, q, c1 / c0 - 1 AS move FROM w WHERE c0 > 0 AND ((side = 'Buy' AND c1 / c0 > 1.05) OR (side = 'Sell' AND c1 / c0 < 0.95)) AND abs(c1 / c0 - 1) < 0.45 ORDER BY abs(move) * log10(value) DESC LIMIT 900""").fetchall()
    out = []
    for p, t, side, label, first, last, v, n, link, when, q, move in got:
        i, c = m.anyone(p, t), m.company(t)
        if i is None or c is None or i == c:
            continue
        name, co, verb = m.nodes[m.back(i)][2], m.nodes[m.back(c)][2], "bought" if side == "Buy" else "sold"
        out.append({"kind": "timing", "title": f"{name} {verb} {t} before the results of {q:%b %Y}", "nodes": [i, c], "amount": v, "first": str(first), "last": str(last), "score": size(v) * (1 + abs(move) * 8),
                    "steps": [{"from": i, "to": c, "kind": "insider", "text": f"{label}: {verb} shares for {crore(v)} on the market" + (f", in {n} trades" if n > 1 else ""), "amount": v, "last": str(last), "source": "Insider disclosure, NSE (Form C)", "link": link if isinstance(link, str) else None, "fact": ""},
                              {"from": c, "to": c, "kind": "results", "text": f"the board of {co} approved the results of the quarter to {q:%d %b %Y}; from the day before to three days after, the share moved {move:+.1%}", "amount": None, "last": str(when)[:10], "source": "Date of the board meeting in the results; prices of NSE and BSE", "link": None, "fact": ""}],
                    "why": f"The quarter had ended, the board met on the results {(when.date() - last).days} days after the last trade, and the price then moved {move:+.1%}."})
    return best(out, 350, 4)


def cuts(m, con) -> list[dict]:
    got = con.execute(f"""WITH t AS (SELECT person, ticker, label, d, value, link FROM it WHERE {TRADE} AND side = 'Sell' AND value >= 5e6), r AS (SELECT DISTINCT ticker, rated_on::DATE AS cut, agency, rating, link AS paper FROM credit_ratings WHERE action ILIKE '%downgrad%')
        SELECT person, ticker, any_value(label), min(d), max(d), sum(value), count(*), any_value(t.link), cut, any_value(agency), any_value(rating), any_value(paper) FROM t JOIN r USING (ticker) WHERE cut - d BETWEEN 1 AND 60 GROUP BY 1, 2, cut ORDER BY 6 DESC LIMIT 200""").fetchall()
    out = []
    for p, t, label, first, last, v, n, link, cut, agency, rating, paper in got:
        i, c = m.anyone(p, t), m.company(t)
        if i is None or c is None or i == c:
            continue
        name = m.nodes[m.back(i)][2]
        out.append({"kind": "rating", "title": f"{name} sold {t} before its rating was cut", "nodes": [i, c], "amount": v, "first": str(first), "last": str(cut), "score": size(v) * (1.5 + (60 - (cut - last).days) / 60),
                    "steps": [{"from": i, "to": c, "kind": "insider", "text": f"{label}: sold shares for {crore(v)} on the market", "amount": v, "last": str(last), "source": "Insider disclosure, NSE (Form C)", "link": link if isinstance(link, str) else None, "fact": ""},
                              {"from": c, "to": c, "kind": "rates", "text": f"{agency} cut the rating to {rating}", "amount": None, "last": str(cut), "source": "Credit rating", "link": paper if isinstance(paper, str) else None, "fact": ""}],
                    "why": f"The cut came {(cut - last).days} days after the last sale."})
    return best(out, 100, 4)


def pledged(m, con) -> list[dict]:
    got = con.execute("""SELECT promoter, p.ticker, min(event_date)::DATE, max(event_date)::DATE, count(*), least(sum(shares), max(held)), least(sum(shares), max(held)) * avg(px.close), string_agg(DISTINCT lender, ', '), min(held_pct), max(held_pct) FROM (SELECT DISTINCT ON (ticker, promoter, event_date, shares) * FROM pledge_changes) p
        ASOF JOIN px ON p.ticker = px.ticker AND p.event_date::DATE >= px.date WHERE event ILIKE '%invocation%' AND event NOT ILIKE '%margin%' AND held_pct > 0.5 AND shares > 0 GROUP BY 1, 2 HAVING sum(shares * px.close) > 1e7 ORDER BY 7 DESC LIMIT 400""").fetchall()
    out = []
    for p, t, first, last, n, shares, v, lenders, low, high in got:
        i, c = m.anyone(p, t), m.company(t)
        if i is None or c is None or i == c:
            continue
        name = m.nodes[m.back(i)][2]
        out.append({"kind": "pledge", "title": f"Pledged {t} shares of {name} were taken", "nodes": [i, c], "amount": v, "first": str(first), "last": str(last), "score": size(v) * (0.6 + 0.12 * max(0, last.year - 2018)),
                    "steps": [{"from": i, "to": c, "kind": "pledge", "text": f"{int(shares):,} pledged shares taken on {n} occasions" + (f", by {lenders[:200]}" if lenders else ""), "amount": v, "last": str(last), "source": "Pledge data of the depositories", "link": None, "fact": ""}],
                    "why": f"A lender takes pledged shares when a loan is not paid or the price has fallen too far. Between {first:%b %Y} and {last:%b %Y} this was worth about {crore(v)}."})
    return best(out, 200, 3)
