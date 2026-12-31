"""Which spellings are the same person or firm.

A person is known by the words of the name in any order. For a name that many people have, such as Rajesh Kumar, that is not enough:
such a person gets one entry for each company, unless a register number in the filings shows that it is the same one. The numbers
(PAN, DIN) are only compared while the graph is made; they are not kept."""
from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache

from ..infra import names as firms

FIRM = re.compile(r"\b(LIMITED|LTD|LIMTED|LLP|PRIVATE|PVT|COMPANY|CO|CORP|CORPORATION|INC|LLC|PLC|PTE|LP|AG|GMBH|SA|NV|BV|FUNDS?|TRUSTS?|TRUSTEES?|TRUSTEESHIP|BANK|HOLDINGS?|INVESTMENTS?|INVESTORS?|INVESTMENT|CAPITAL|SECURITIES|FINANCE|FINANCIAL|FINVEST|FINCAP|"
                  r"FINTRADE|VENTURES?|PARTNERS|ENTERPRISES?|INDUSTRIES|INDIA|HUF|ASSOCIATES|SERVICES|TRADING|TRADERS|TRADEX|EXPORTS|INFRA\w*|PROPERTIES|REALTY|DEVELOPERS|BUILDERS|CONSTRUCTIONS?|SOLUTIONS|TECHNOLOG\w+|SYSTEMS|MANAGEMENT|INSURANCE|MUTUAL|ETF|SCHEME|"
                  r"PORTFOLIO|EQUITY|EQUITIES|OPPORTUNIT\w+|BROKING|BROKERS|STOCKS?|ADVISORS?|ADVISORY|CONSULTANT\w*|CONSULTANCY|GROUP|GOVERNMENT|MINISTRY|AUTHORITY|RAILWAYS?|UNIVERSITY|FOUNDATION|SOCIETY|HOSPITALS?|HOTELS?|PHARMA\w*|CHEMICALS?|STEELS?|POWER|ENERGY|"
                  r"TEXTILES?|MILLS|MOTORS|MARKETS?|GLOBAL|INTERNATIONAL|MAURITIUS|SINGAPORE|FIRM|AND CO|SPV|VCC|ESOPS?|WELFARE|MEDIA|LABS?|LABORATORIES|COMMODIT\w+|CLIENT|ACCOUNT|NOMINEES?|CUSTODY|STICHTING|PENSION|LOGISTICS|PRODUCTS|AGENCIES|FARMS?|FOODS?|RESOURCES|OVERSEAS|ESTATES?)\b")
TITLE = re.compile(r"^(?:\W|\b(?:MR|MRS|MS|MISS|DR|SHRI|SHREE|SMT|KUM|KUMARI|PROF|ER|CA|CS|ADV|LATE|SRI|M/?S|MASTER|MESSRS|THE|JUSTICE|COL|GEN|LT)\b(?!/)[. ]*)+")
RELATIVE = re.compile(r"relative|wife|husband|spouse|\bson\b|daughter|mother|father|brother|sister|in-law", re.I)
JUNK = {"", "NA", "N A", "NIL", "NONE", "NOT APPLICABLE", "VARIOUS", "OTHERS", "OTHER", "SELF", "MULTIPLE", "TOTAL", "NOT DISCLOSURE", "NOT DISCLOSED", "INDIVIDUAL", "SHAREHOLDERS", "PROMOTER", "PROMOTERS", "PUBLIC", "DIRECTOR", "DIRECTORS", "KMP", "EMPLOYEES", "RELATED PARTY",
        "KEY MANAGERIAL PERSONNEL", "KEY MANAGEMENT PERSONNEL", "RELATED PARTIES", "SUBSIDIARY", "SUBSIDIARIES", "LIMITED", "PRIVATE LIMITED", "COMPANY", "OTHER RELATED PARTIES", "RELATIVES OF KMP", "NOT AVAILABLE"}


def bare(name: str) -> str:
    s = re.sub(r"\s+", " ", re.sub(r"[’`']", "", str(name or "").upper())).strip()
    return TITLE.sub("", s).strip(" .,;-")


def words(name: str) -> list[str]:
    return [w for w in re.sub(r"[^\w]+|_", " ", re.sub(r"\(.*?\)|\bJ(?:OIN)?TLY\b.*", " ", bare(name))).split() if w]


@lru_cache(400_000)
def look(name: str) -> tuple[str, str] | None:
    """("p" or "f", what it is known by). None for words that name nobody."""
    s = bare(name)
    if len(s) < 3 or s in JUNK or not re.search(r"[A-Z]{2}", s):
        return None
    w = words(name)
    if FIRM.search(re.sub(r"[^A-Z0-9]+", " ", s)) or "&" in s or re.search(r"\d", s) or len(w) > 6 or len(w) == 1 or re.match(r"^\W*M/?S\b", str(name).upper()):
        k = firms.key(s)
        if not k or k in JUNK or len(k) < 2:
            return None
        return "f", k + (" LLP" if re.search(r"\bL\.?L\.?P\b", s) else "") + (" HUF" if "HUF" in s and "HUF" not in k else "")
    return "p", " ".join(sorted(w))


def shown(name: str) -> str:
    """The name for the screen: Mukul Agrawal, Tata Sons Private Limited."""
    s = firms.tidy(re.sub(r"\s+", " ", str(name or "")).strip(" .,"))
    s = re.sub(r"^(?:Mr|Mrs|Ms|Miss|Dr|Shri|Smt|M/s)\b\.? *", "", s, flags=re.I) or s
    if s.isupper() and look(name) and look(name)[0] == "p":
        s = s.title()
    return re.sub(r"\b(Llp|Huf|Plc|Llc|Etf|Vcc)\b", lambda m: m[1].upper(), s)[:120]


class People:
    """Decides, once all names are known, which person names stand for one person."""

    def __init__(self):
        self.count: Counter = Counter()  # how many different names have this word
        self.seen: set[str] = set()
        self.ids: dict[str, set[str]] = {}

    def add(self, key: str, number: str | None = None) -> None:
        if key not in self.seen:
            self.seen.add(key)
            self.count.update(set(key.split()))
        if number:
            self.ids.setdefault(number, set()).add(key)

    def settle(self) -> None:
        self.same: dict[str, str] = {}
        numbers: dict[str, set] = {}
        for n, keys in self.ids.items():
            keys = sorted(keys, key=lambda k: (-len(k), k))
            for k in keys:
                numbers.setdefault(k, set()).add(n)
            if 1 < len(keys) <= 4:
                for k in keys[1:]:
                    if {w for w in k.split() if len(w) > 2} & {w for w in keys[0].split() if len(w) > 2}:
                        self.same.setdefault(k, keys[0])
        self.several = {k for k, v in numbers.items() if len(v) > 1}
        self.one = {k for k, v in numbers.items() if len(v) == 1}

    def common(self, key: str) -> bool:
        """Do probably several people have this name?"""
        if key in self.several:
            return True
        if key in self.one:
            return False
        n, chance = max(len(self.seen), 1), max(len(self.seen), 1)
        for w in key.split():
            chance *= max(self.count[w], 1) / n
        return chance > 1
