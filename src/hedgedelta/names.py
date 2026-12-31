"""Which companies a text names: by name, well known short name or ticker, in Latin letters."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import duckdb

BIG = 1000  # only companies among the most traded are recognised by the first words of their name; the others need the full name
FAMOUS = 300  # and only these by a ticker, or by the first word of a long name: Mishra is mostly a person, not Mishra Dhatu Nigam
ALIASES = {"reliance": "RELIANCE", "ril": "RELIANCE", "reliance infra": "RELINFRA", "reliance capital": None, "reliance group": None, "sbi": "SBIN", "l&t": "LT", "m&m": "M&M", "hul": "HINDUNILVR", "airtel": "BHARTIARTL", "bharti airtel": "BHARTIARTL", "lic": "LICI",
           "zomato": "ETERNAL", "paytm": "PAYTM", "nykaa": "NYKAA", "indigo": "INDIGO", "maruti": "MARUTI", "hcltech": "HCLTECH", "hcl tech": "HCLTECH", "infy": "INFY", "vi": None,
           "policybazaar": "POLICYBZR", "bajaj finserv": "BAJAJFINSV", "jio financial": "JIOFIN", "icici bank": "ICICIBANK", "hal": "HAL", "bhel": "BHEL", "sun pharma": "SUNPHARMA",
           "tech mahindra": "TECHM", "oil india": "OIL", "ultratech": "ULTRACEMCO", "indusind": "INDUSINDBK", "ola electric": "OLAELEC", "adani group": None, "tata group": None}
NOT_THEM = ("reserve bank of india", "central bank", "life insurance", "general insurance", "health insurance", "new india", "stock exchange", "bombay stock exchange", "national stock exchange")
WORDS = set("""india indian bharat global premier prime capital national general central standard united universal modern royal star sun moon gold silver oil gas power energy steel bank banks finance
    market markets live news trade trading world global first best good future focus action active max one zen ideal idea ideas apollo action signal control advance advanced alpha delta omega
    media network network18 tv18 tv today business money profit growth value sky ocean orient eastern western southern northern asian american europe city metro urban home homes house
    life health care trust trent target shakti jai om sri shree the new next time times just dial ace pace race king queen crown victory win winner smart digital data cloud cyber tech
    black white blue green red orange pearl diamond crystal summit peak pioneer liberty freedom unity heritage legacy classic elite grand supreme imperial empire dynamic vision mission
    entertainment movies sports games fashion food foods water air fire earth nature natural organic hind hindustan rama krishna ganesh laxmi balaji kiri uni vital indo asia bond bonds
    mcx bse nse ipo cpse psu fii dii rbi sebi gdp cpi etf sip nav emi gst fmcg nbfc ceo cfo usa live today clean force sonata social atlanta""".split())
CONTEXT = re.compile(r"\b(stocks?|shares?|nifty|sensex|q[1-4]|results?|earnings|ipo|profit|dividend|target|brokerages?|analysts?|investors?|crore|cr|bonus|stake|revenue|bull|bear|buy|sell|nse|bse|mcap)\b|₹|शेयर|स्टॉक|बाजार|निफ्टी|मुनाफ", re.I)


def tokens(text: str) -> list[str]:
    """The words as written. `and` and & are the same, 's is dropped."""
    text = re.sub(r"[’']s\b", "", re.sub(r"https?://\S+|\bwww\.\S+|\S+@\S+", " . ", text))
    return re.findall(r"[^\W_]+(?:&[^\W_]+)*|&|[.,;:|!?\n]", text)


def norm(words) -> tuple[str, ...]:
    return tuple("&" if w.lower() == "and" else w.lower() for w in words)


class Names:
    """What companies are called: {words: (ticker, how)}."""

    def __init__(self, rows: list[tuple[str, str, float | None]]):
        self.by: dict[tuple, tuple[str | None, str]] = {}
        ranked = [t for t, _, _ in sorted((r for r in rows if r[2]), key=lambda r: -r[2])[:BIG]]
        big, famous = set(ranked), set(ranked[:FAMOUS])
        have, clean = {t for t, _, _ in rows}, {}
        for t, name, _ in rows:
            n = norm(w for w in tokens(re.sub(r"\(.*?\)", " ", name or "")) if w[0].isalnum() or w == "&")
            while n and n[-1] in ("limited", "ltd", "&"):
                n = n[:-1]
            clean[t] = n[1:] if n[:1] == ("the",) else n
        first, two = Counter(n[0] for n in clean.values() if n), Counter(n[:2] for n in clean.values() if len(n) > 1)
        for t in big:
            n = clean[t]
            if len(n) > 2 and two[n[:2]] == 1 and n[1] != "&" and not set(n[:2]) <= WORDS and n[1] not in ("of", "bank"):
                self.by[n[:2]] = t, "name"  # Adani Ports
            if n and first[n[0]] == 1 and (t in famous or len(n) == 1) and len(n[0]) > 4 and n[0] not in WORDS:
                self.by[n[:1]] = t, "word" if len(n) == 1 else "first"  # Infosys; Social of Social Worth Technologies counts in a title only
            if t in famous and 3 <= len(t) and t.isalnum() and not t.isdigit() and t.lower() not in WORDS:
                self.by.setdefault((t.lower(),), (t, "ticker"))
        for t, n in clean.items():
            if len(n) > 1 and not set(n) <= WORDS:
                old = self.by.get(n)
                if not old or old[0] not in big:
                    self.by[n] = t, "name"
        for a, t in ALIASES.items():
            if t is None or t in have:
                self.by[norm(a.split())] = t, "word"
        for a in NOT_THEM:
            self.by[norm(a.split())] = None, "name"
        self.longest = max(map(len, self.by), default=0)
        self.whole = {n: t for t, n in clean.items() if n}
        self.symbols: dict[str, str] = {}

    def full(self, name: str) -> str | None:
        """The ticker of this complete name, with or without Limited."""
        n = norm(w for w in tokens(re.sub(r"\(.*?\)", " ", name)) if w[0].isalnum() or w == "&")
        while n and n[-1] in ("limited", "ltd", "&"):
            n = n[:-1]
        return self.whole.get(n[1:] if n[:1] == ("the",) else n)

    def find(self, text: str, context: bool, title: bool = True) -> dict[str, str]:
        """{ticker: the words that name it}. The longest name wins, so State Bank of India is not Bank of India."""
        seen = tokens(text)
        low, out, i = norm(seen), {}, 0
        letters = [w for w in seen if w.isascii() and w.isalpha() and len(w) > 1]
        shouted = sum(w.isupper() for w in letters) > len(letters) / 2
        while i < len(seen):
            for n in range(min(self.longest, len(seen) - i), 0, -1):
                hit = self.by.get(low[i:i + n])
                if not hit:
                    continue
                said = seen[i:i + n]
                small = ("&", "and", "of", "the")
                if not all(w[0].isupper() or w[0].isdigit() or w in small for w in said) and not (i and text.find("#" + said[0]) >= 0):
                    continue
                if hit[1] == "ticker" and (shouted or not context or not said[0].isupper()) or hit[1] in ("word", "first") and not context or hit[1] == "first" and not title:
                    continue
                if hit[0]:
                    out.setdefault(hit[0], " ".join(said))
                i += n - 1
                break
            i += 1
        return out


def _ask(root: Path, sql: str) -> list[tuple] | None:
    """None while the market database cannot be read."""
    p = Path(root) / "market.duckdb"
    if not p.exists():
        return None
    try:
        con = duckdb.connect(str(p), read_only=True)
    except duckdb.Error:
        return None
    try:
        return con.execute(sql).fetchall()
    except duckdb.Error:
        return None
    finally:
        con.close()


def companies(root: Path) -> list[tuple] | None:
    """Listed shares and how much they trade."""
    return _ask(root, """SELECT ticker, c.company_name, avg_turnover_1m FROM companies c LEFT JOIN latest l USING (ticker)
        WHERE c.security_type = 'Equity' AND coalesce(c.instrument_type, 'Equity') = 'Equity' AND c.currently_listed""")


def symbols(root: Path) -> dict[str, str]:
    """{NSE symbol: ticker}, old symbols too: the address of a filing has it."""
    return dict(_ask(root, "SELECT id, ticker FROM company_ids WHERE id_type = 'nse_symbol'") or [])


_known: tuple = (None, None)


def known(root: Path) -> Names | None:
    """The names of the companies, read again only when the market database has changed."""
    global _known
    p = Path(root) / "market.duckdb"
    at = p.stat().st_mtime_ns if p.exists() else None
    if _known[0] != (p, at) or _known[1] is None:
        rows = companies(root)
        _known = ((p, at), Names(rows) if rows else None)
        if _known[1]:
            _known[1].symbols = symbols(root)
    return _known[1]
