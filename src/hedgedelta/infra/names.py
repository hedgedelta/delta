"""Reading names and facts from text: which spellings are one company, and sector, state, role, money and dates.

Rules only, no guessing by a model. What they find is marked "Read by program", and the text itself is kept next to it."""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime
from functools import lru_cache

# --------------------------------------------------------------------------- companies
LEGAL = re.compile(r"\b(PRIVATE|PVT|LTD|LIMITED|LIMTED|LIMITTED|LLP|P LTD)\b")
# A name that says AG, GmbH or Inc is another legal entity than its Indian company of the same name, so these words stay.


def key(name: str) -> str:
    """The same for every spelling of one company: L&T Ltd. and M/s L & T Limited."""
    s = (name or "").upper().replace("’", "'")
    s = re.sub(r"^\W*(?:\d{1,2}[.)]\s*)?(M/?S\.?|MESSRS\.?)\s+(?=\w)|^\d{1,2}[.)]\s*(?=[A-Z])", "", s.strip())
    s = re.sub(r"\((INDIA|I)\)", " INDIA ", s)
    s = re.sub(r"\(.*?\)", " ", s)
    if m := re.match(r"(.*?\b(?:LTD|LIMITED|LLP|LLC|INC|PVT|CORPORATION)\b\.?)\s*,\s*(?!(?:LTD|LIMITED|PVT|INC|LLC|LLP|CO)\b)", s):  # Afcons Infrastructure Ltd., Mumbai
        s = m[1]
    s = re.sub(r"\s*&\s*", " AND ", s).replace("'", "")
    s = re.sub(r"(?<=\b\w)\.(?=\w\b)", "", s)  # N.C.C. is NCC
    s = re.sub(r"[^A-Z0-9 ]+", " ", s)
    for a, b in ((r"\bINFRASTRUCTURES\b", "INFRASTRUCTURE"), (r"\bCONSTRUCTIONS\b", "CONSTRUCTION"), (r"\b(CORPN|CORP)\b", "CORPORATION"), (r"\bENGG\b", "ENGINEERING"), (r"\bCOAL ?FIELDS?\b", "COALFIELDS"), (r"\bCO\b", "COMPANY"), (r"\bELECTRICAL$", "ELECTRICALS")):
        s = re.sub(a, b, s)
    s = re.sub(r"\s+", " ", LEGAL.sub(" ", s)).strip()
    s = re.sub(r"^(?:[A-Z] )+[A-Z](?= |$)", lambda m: m[0].replace(" ", ""), s)  # K N R Constructions is KNR
    return re.sub(r"^THE ", "", s)


SHORT = {"ABB", "KEC", "ECI", "IVRCL", "UEM", "ITD", "ECIL", "HCL", "AG", "SA", "IRCON", "RITES", "GE", "IL", "IOT", "EMS", "JMC", "ITI", "ACC", "ICT", "EPC"}


def tidy(name: str) -> str:
    """The name as it is shown: without M/s, and not in capitals only."""
    s = re.sub(r"\s+", " ", re.sub(r"^\W*(?:\d{1,2}[.)]\s*)?(M/?s\.?|Messrs\.?)\s+(?=\w)|^\d{1,2}[.)]\s*(?=[A-Z])", "", (name or "").strip(), flags=re.I)).strip(" ,;-")
    if s.isupper() and len(s) > 6:
        low = {"AND", "OF", "THE", "FOR", "IN"}
        s = " ".join(w.lower() if w in low else w if w.strip(".,()") in SHORT or re.search(r"[&\d(/]", w) and len(w) <= 5 or re.fullmatch(r"(?:\w\.)+\w?", w) or len(w) <= 4 and not re.search(r"[AEIOUY]", w) and w.strip(".") not in ("LTD", "PVT") else w.capitalize()
                     for w in s.split())
        s = s[:1].upper() + s[1:]
    return re.sub(r"\bPvt\b\.?", "Private", re.sub(r"\bLtd\b\.?", "Limited", s))


BARE = {"PROJECTS", "INFRASTRUCTURE", "INDIA", "CONSTRUCTION", "ENGINEERING", "POWER", "ENERGY", "NA", "N A", "NIL", "NONE", "NOT APPLICABLE", "VARIOUS", "OTHERS", "INDIVIDUAL", "JV", "COMPANY", "SELF", "MULTIPLE", "", "TBD", "COMPANIES"}
JV = re.compile(r"\b(?:J\.? ?V\b\.?|JOINT[ -]VENTURE|CONSORTIUM)", re.I)
_LTD = r"(?<=\bltd)|(?<=\bltd\.)|(?<=\blimited)"


def members(name: str) -> tuple[bool, list[str]]:
    """Is this a joint venture, and whose? `X in JV with M/s Y`, `X - Y JV`. Members are only split where the name is clear about it."""
    if not JV.search(name or ""):
        return False, []
    s = re.sub(r"\(\s*lead\s*(member|partner)?\s*\)|[\[\]]", " ", name, flags=re.I)
    two = re.split(r"\b(?:in\s+)?(?:jv|j\.v\.?|joint venture|consortium)\s+(?:with|of|between)\b", s, maxsplit=1, flags=re.I)
    if len(two) == 2:
        parts = [two[0], *re.split(r"\s*;\s*|\s*(?:,|&|\band\b)\s*(?=m/s)", two[1], flags=re.I)]
    else:
        bare = JV.sub(" ", re.sub(r"\(\s*(?:" + JV.pattern + r")\s*\)", " ", s, flags=re.I))
        parts = re.split(rf"\s+[-–]+\s+|\s*[-–/&,]\s*(?=m/s)|\s*\+\s*|\s*;\s*|(?<!m)/(?!s\b)|(?:{_LTD})\s*(?:[-–&,]|\band\b)\s*|\s+and\s+(?=m/s)", bare, flags=re.I)
        if len(parts) == 1 and re.fullmatch(r"\s*[A-Z][\w.]+\s*-\s*[A-Z][\w.]+\s*", bare):  # HCC-VCCL JV
            parts = bare.split("-")
    parts = [re.sub(r"\s+", " ", p).strip(" ()-,&") for p in parts if p]
    parts = [tidy(p) for p in parts if len(key(p)) > 2 and key(p) not in BARE and key(p).lower() not in _PLACES]
    return True, parts if len(parts) > 1 else []


def person(name: str) -> bool:
    """Consultants hired as a person are not companies, and their names need not be kept."""
    return bool(re.match(r"^\W*(mr|mrs|ms|dr|shri|smt|kum|prof|er)\b[. ]+(?!/)", name or "", re.I)) and not re.search(
        r"\b(ltd|limited|pvt|llp|reddy's|constructions?|infra|engineers?|enterprises?|associates|builders|company|co)\b", name, re.I)


# --------------------------------------------------------------------------- places
STATES = ["Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya",
          "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Andaman and Nicobar Islands", "Chandigarh",
          "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Jammu and Kashmir", "Ladakh", "Lakshadweep", "Puducherry"]
NORTHEAST = ["Arunachal Pradesh", "Assam", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Sikkim", "Tripura"]
OLD = {"orissa": "Odisha", "uttaranchal": "Uttarakhand", "pondicherry": "Puducherry", "j&k": "Jammu and Kashmir", "jammu & kashmir": "Jammu and Kashmir", "new delhi": "Delhi", "nct of delhi": "Delhi", "tamilnadu": "Tamil Nadu",
       "chattisgarh": "Chhattisgarh", "andaman & nicobar": "Andaman and Nicobar Islands", "andaman and nicobar": "Andaman and Nicobar Islands", "telengana": "Telangana", "jammu": "Jammu and Kashmir", "kashmir": "Jammu and Kashmir",
       "daman": "Dadra and Nagar Haveli and Daman and Diu", "dadra": "Dadra and Nagar Haveli and Daman and Diu", "maharastra": "Maharashtra"}
CITIES = {c: s for s, cs in {
    "Maharashtra": "Mumbai,Navi Mumbai,Pune,Nagpur,Thane,Nashik,Raigad,Dahanu,Solapur,Kolhapur,Palghar,Chandrapur", "Gujarat": "Ahmedabad,Surat,Vadodara,Rajkot,Mundra,Kutch,Khavda,Jamnagar,Gandhinagar,Bharuch,Dahej,Bhavnagar",
    "Karnataka": "Bengaluru,Bangalore,Mysuru,Mysore,Hubballi,Mangaluru,Mangalore,Belagavi,Ballari", "Tamil Nadu": "Chennai,Coimbatore,Madurai,Tiruchirappalli,Tuticorin,Thoothukudi,Ennore,Neyveli",
    "Telangana": "Hyderabad,Warangal,Karimnagar,Ramagundam", "Andhra Pradesh": "Visakhapatnam,Vijayawada,Amaravati,Tirupati,Guntur,Nellore,Kurnool,Anantapur,Kakinada,Polavaram",
    "Uttar Pradesh": "Lucknow,Kanpur,Varanasi,Agra,Noida,Greater Noida,Ghaziabad,Prayagraj,Allahabad,Meerut,Gorakhpur,Ayodhya,Khurja,Jhansi", "Rajasthan": "Jaipur,Jodhpur,Udaipur,Kota,Bikaner,Jaisalmer,Ajmer,Barmer",
    "Madhya Pradesh": "Bhopal,Indore,Jabalpur,Gwalior,Ujjain,Rewa,Singrauli", "West Bengal": "Kolkata,Howrah,Siliguri,Durgapur,Haldia,Kharagpur,Asansol", "Bihar": "Patna,Gaya,Muzaffarpur,Bhagalpur,Darbhanga,Barauni,Nabinagar",
    "Odisha": "Bhubaneswar,Cuttack,Sambalpur,Paradip,Rourkela,Jharsuguda,Angul", "Jharkhand": "Ranchi,Jamshedpur,Dhanbad,Bokaro", "Chhattisgarh": "Raipur,Bilaspur,Korba,Bhilai,Raigarh",
    "Punjab": "Ludhiana,Amritsar,Jalandhar,Bathinda,Mohali", "Haryana": "Gurugram,Gurgaon,Faridabad,Panipat,Hisar,Sonipat", "Kerala": "Kochi,Cochin,Thiruvananthapuram,Kozhikode,Vizhinjam,Thrissur",
    "Assam": "Guwahati,Dibrugarh,Silchar,Jorhat,Numaligarh", "Uttarakhand": "Dehradun,Haridwar,Rishikesh,Haldwani,Pithoragarh", "Himachal Pradesh": "Shimla,Kullu,Kangra", "Jammu and Kashmir": "Srinagar,Udhampur,Katra,Kishtwar",
    "Ladakh": "Leh,Kargil", "Goa": "Panaji,Mormugao,Mopa", "Tripura": "Agartala", "Manipur": "Imphal", "Meghalaya": "Shillong", "Mizoram": "Aizawl", "Nagaland": "Kohima,Dimapur", "Arunachal Pradesh": "Itanagar,Tawang",
    "Sikkim": "Gangtok"}.items() for c in cs.split(",")}
_CITY = {c.lower(): c for c in CITIES}
_FIX = {**{s.lower(): s for s in STATES}, **OLD}
_PLACES = {*_FIX, *_CITY}
_PLACE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, [*_FIX, *_CITY]), key=len, reverse=True)) + r")\b", re.I)


def place(text: str) -> tuple[str | None, str | None]:
    """(state, city). No state if the text names several: then nobody can tell where the work is."""
    states, cities = [], []
    for m in _PLACE.findall(text or ""):
        low = m.lower()
        states.append(_FIX[low]) if low in _FIX else cities.append(_CITY[low])
    found = set(states)
    if len(found) == 1:
        return states[0], next((c for c in cities if CITIES[c] == states[0]), None)
    by = {CITIES[c] for c in cities}
    return (by.pop(), cities[0]) if not found and len(by) == 1 else (None, None)


# --------------------------------------------------------------------------- sector and role
SECTORS = [(a, b, re.compile(p, re.I)) for a, b, p in [  # of two at the same place the first one, so the special ones stand first
    ("Digital", "Data centres", r"\bdata[ -]?cent(?:re|er)s?\b|\bhyperscale\b"),
    ("Railways", "Metro rail", r"\bmetro\b|\brrts\b|\bregional rapid|\bmonorail\b"),
    ("Airports", "Airports", r"\bairports?\b|\baerodrome|\brunway\b|\bair ?side\b"),
    ("Ports and waterways", "Ports", r"\bports?\b|\bjett(?:y|ies)\b|\bberths?\b|\bbreakwater|\bdredging\b|\bharbour|\bwaterways?\b|\biwt\b|\bship ?yard|\bcontainer terminal"),
    ("Roads", "Tunnels and bridges", r"\btunnels?\b(?!.{0,20}rail)|\bbridges?\b(?!.{0,40}railway)|\bfly ?overs?\b|\bviaduct|\belevated corridor"),
    ("Railways", "Railways", r"\brail(?:way|ways)?\b|\brolling stock|\blocomotives?\b|\bwagons?\b|\bkavach\b|\bdoubling\b|\bgauge conversion|\bvande bharat|\bover ?head equipment|\bOHE\b|\bthird line\b|\broad over bridge|\bR\.?O\.?B\b"),
    ("Energy", "Power transmission", r"\btransmission (?:line|system|network|scheme|tower|element)|\btransmission\b(?=.{0,20}distribution)|\bsub-?stations?\b|\b\d+(?:/\d+)* ?kv\b|\bhvdc\b|\bstatcom\b|\btransformers?\b|\bT&D\b|\bbays?\b.{0,20}\bkv\b"),
    ("Energy", "Power distribution", r"\brdss\b|\bsmart (?:pre ?paid )?meter|\bfeeder (?:segregation|separation)|\belectrification\b|\bdistribution (?:infrastructure|network|loss|sector)|\bamisp\b|\bpower distribution"),
    ("Energy", "Solar", r"\bsolar\b|\bphotovoltaic|\bpv\b"),
    ("Energy", "Wind", r"\bwind (?:energy|power|farm|turbine|project|programme)|\boffshore wind|\bwtgs?\b"),
    ("Energy", "Battery storage", r"\bbattery energy|\bbess\b|\benergy storage"),
    ("Energy", "Hydro power", r"\bhydro ?-?(?:electric|power)|\bhydel\b|\bpumped storage|\bh\.? ?e\.? project|\bhep\b|\bhe project"),
    ("Energy", "Nuclear power", r"\bnuclear\b|\batomic power"),
    ("Energy", "Thermal power", r"\bthermal power|\bsuper ?-?critical|\bstpp\b|\btpp\b|\bflue gas|\bfgd\b|\bboilers?\b|\bsteam turbine|\bash (?:dyke|pond|handling)|\bpond ash|\bpower (?:plant|project|station|generation)|\b\d+ ?x ?\d+ ?mw\b"),
    ("Oil and gas", "Oil and gas", r"\brefiner(?:y|ies)\b|\bpipelines?\b.{0,40}\b(?:gas|oil|petroleum|lpg|crude)\b|\b(?:gas|oil|petroleum|lpg|crude|lng)\b.{0,40}\bpipelines?\b|\bcgd\b|\bcity gas|\blng\b|\bpetrochemical|\boffshore\b|\bsubsea\b|\bmarketing terminal|\boil ?field|\bhydrocarbon"),
    ("Water", "Water supply and sewerage", r"\bwater supply|\bdrinking water|\bjal jeevan|\bmld\b|\bsewage|\bsewer(?:age|s)?\b|\bstp\b|\bwtp\b|\betp\b|\bwater treatment|\bwaste ?water|\bdesalination|\bwater (?:pipe|distribution|transmission|project|sector)|\beffluent|\bsanitation\b|\brising main|\bdrainage\b"),
    ("Water", "Irrigation and dams", r"\birrigation\b|\bdams?\b|\bbarrage|\bcanals?\b|\blift scheme|\bflood\b|\bembankment|\breservoir|\briver (?:link|front|training)|\bspillway"),
    ("Roads", "Roads and highways", r"\bhighways?\b|\bexpressways?\b|\bnh[- ]?\d+|\broads?\b|\b(?:two|four|six|eight)[- ]lan|\b\d[- ]?lan(?:e|ing)|\bbypass\b|\btoll\b|\bfee plaza|\bhybrid annuity|\bHAM\b|\bnhai\b|\bnhidcl\b|\bmorth\b|\bcarriageway|\bpavement"),
    ("Coal and mining", "Coal and mining", r"\bcoal\b|\bmines?\b|\bmining\b|\bopen ?cast|\boverburden|\bwashery|\bocp\b"),
    ("Urban", "Urban and buildings", r"\bsmart cit(?:y|ies)\b|\bhousing\b|\bresidential\b|\bhospitals?\b|\bmedical college|\baiims\b|\biit\b|\bbuildings?\b|\bcampus\b|\bstadium|\bindustrial (?:park|corridor|area)|\burban\b|\bsolid waste|\bwaste to energy|\blandfill|\bconvention cent|\bredevelopment|\bstreet ?light|\bparking\b"),
    ("Digital", "Telecom", r"\bbharat ?net\b|\boptical fib(?:re|er)|\bofc\b|\btelecom|\b[45]g\b|\bmobile towers?|\bbroadband"),
    ("Industrial", "Industrial plants", r"\bsteel plant|\bcement\b|\bsmelter|\bfertili[sz]er plant|\bsemiconductor|\bgrinding unit|\bblast furnace|\bbulk terminal|\bwarehous|\blogistics park"),
]]


def sector(text: str) -> tuple[str | None, str | None]:
    """The sector that the text speaks of first; of two close to each other the more special one."""
    best, text = None, re.sub(r"\bkhurda road", "khurda", text or "", flags=re.I)
    for i, (a, b, p) in enumerate(SECTORS):
        if m := p.search(text or ""):
            rank = (m.start() // 60, i)
            if best is None or rank < best[0]:
                best = (rank, a, b)
    return (best[1], best[2]) if best else (None, None)


ROLES = [(r, re.compile(yes, re.I), re.compile(no, re.I) if no else None) for r, yes, no in [
    ("Consultant", r"\bconsultan|\bindependent engineer|\bauthority'?s engineer|\bproject management (?:services|consult)|\bdetailed project report|\bsupervision\b", None),
    ("Concessionaire", r"\bconcession(?:aire)?\b|\bBOT\b|\bDBFOT\b|\bhybrid annuity|\bTBCB\b|\bbuild[ ,-]+own|\btariff based competitive", None),
    ("EPC contractor", r"\bEPC\b|\bengineering,? ?(?:&|and)? ?procurement|\bturn ?-?key|\bdesign(?:ing)?,? (?:and |& )?(?:build|engineering|supply|manufactur|construct)", None),
    ("Technology provider", r"\bsignal+ing|\btrain control|\btelecom(?:munication)? system|\bscada\b|\bautomation\b|\bkavach\b|\bcommunication system|\bautomatic fare|\bcontrol system", None),
    ("Operator", r"\boperations? (?:and|&) maintenance|\bO&M\b|\btoll collection|\bfee plaza", r"construct|install|erect"),
    ("Equipment supplier", r"\bsuppl(?:y|ies)\b|\bmanufactur|\bpurchase order|\bprocurement of", r"construct|civil work|erection|laying|install"),
    ("Electrical contractor", r"\belectri(?:cal|fication)|\bsub-?station|\btransmission line|\bOHE\b|\bcabling", None),
    ("Mechanical contractor", r"\bmechanical\b|\bpiping\b|\bboiler|\bHVAC\b", None),
    ("Civil contractor", r"construct|\bcivil\b|\bbuilding|\bbridge|\broad|\bwidening|\blan(?:e|ing)\b|\btunnel|\brehabilitat|\bearthwork|\brepair|\brestoration|\bworks?\b", None),
]]


def role(text: str) -> str:
    """What a contractor does, from the words of the order."""
    for r, yes, no in ROLES:
        if yes.search(text or "") and not (no and no.search(text)):
            return r
    return "Contractor"


# --------------------------------------------------------------------------- money and dates
_NUM = r"(\d[\d,]*(?:\.\d+)?)"
_UNIT = r"(la(?:kh|c)s?\s*crores?|crores?|crs?\b|la(?:kh|c)s?|millions?|mn\b|billions?|bn\b)"
MONEY = re.compile(rf"(?:(?:₹|\brs\b\.?|\binr\b|\brupees\b)\s*\.?\s*{_NUM}\s*(?:/-)?\s*{_UNIT}?)|(?:(?<![\d.,]){_NUM}\s*(la(?:kh|c)s?\s*crores?|crores?|crs?\b|la(?:kh|c)s?))", re.I)  # millions without a currency are passengers or tonnes
TIMES = {"lakh crore": 1e12, "crore": 1e7, "cr": 1e7, "lakh": 1e5, "lac": 1e5, "million": 1e6, "mn": 1e6, "billion": 1e9, "bn": 1e9, "": 1}
NOT_VALUE = re.compile(r"order ?book|turnover|order in(?:take|flow)|year to date|\bytd\b|penalt|backlog|revenue|net worth|guarantee|security deposit|market cap|paid-?up|\bfine of|cumulative orders|so far|total orders|surpassed|added new orders|aggregate order", re.I)


def money(text: str) -> float | None:
    """The size of the order in rupees: the largest amount that is not the order book, a penalty or the like."""
    found = []
    for m in MONEY.finditer(text or ""):
        before = re.split(r"(?<!rs)(?<!no)\.\s", text[max(0, m.start() - 80):m.start()], flags=re.I)[-1]
        if NOT_VALUE.search(before) or re.search(r"(?:usd|us\$|\$|€|eur|aed)\s*$", before, re.I) or re.match(r"\s*(?:us dollars?|usd|kilomet|units?|tonnes?|met(?:er|re)s?|people|shares)", text[m.end():m.end() + 14], re.I):
            continue
        num, unit = (m[1], m[2]) if m[1] else (m[3], m[4])
        if re.match(r"[\s/-]*(?:only\s*)?(?:per|/)\s*(?:mw|mwh|kwh?|unit|month|annum|year|day|tonne|mt|km|sq|wp)", text[m.end():m.end() + 24], re.I):  # a tariff
            continue
        if not m[1] and unit.lower().startswith("la") and "cr" not in unit.lower() and not re.search(r"(?:worth|value|valued|amount|amounting|size|consideration|price|approx\.?|approximately|order of|total(?:l?ing)?)\W*(?:is|of|to|at|x)?\W*(?:approx\w*\W*)?$", text[max(0, m.start() - 40):m.start()] or "size", re.I):  # an answer may be just the amount
            continue  # 48 lakhs of people
        if not m[1] and re.match(r"[\s-]*(?:sq|running|r\.?mt|acres?|hectares?|ha\b|house|household|people|persons?|population|metric|cubic|cum\b|cu\.?|lit(?:re|er)|passengers?|farmers?|smart|meters?|nos|numbers|tap|bags|bales|kl\b|mt\b)", text[m.end():m.end() + 14], re.I):
            continue  # 2.68 lakh sq. ft of floor
        unit = re.sub(r"\s+", " ", (unit or "").lower()).strip(". ")
        unit = "lakh crore" if unit.startswith("la") and "crore" in unit else unit.rstrip("s")
        if unit in ("crore", "cr") and re.fullmatch(r"\d{1,3},\d\d", num):  # "386,87 Crores": the comma stands for the point
            num = num.replace(",", ".")
        v = float(num.replace(",", "")) * TIMES[unit]
        if 1e5 <= v <= 2e12:
            found.append(v)
    return round(max(found), 2) if found else None


_M = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_D = rf"(\d{{1,2}}(?:st|nd|rd|th)?[ -]{_M},?[ -]\d{{4}}|{_M} \d{{1,2}}(?:st|nd|rd|th)?,? \d{{4}}|\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{4}}|{_M} \d{{4}}\b)"


def a_date(s: str) -> date | None:
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", (s or "").strip(), flags=re.I).replace(",", "")
    s = s.replace(".", "/") if re.match(r"\d+\.\d+\.", s) else s.replace(".", "")
    for f in ("%d %B %Y", "%B %d %Y", "%d %b %Y", "%b %d %Y", "%d-%b-%Y", "%d-%B-%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            pass
    for f in ("%B %Y", "%b %Y", "%m/%Y"):  # a month: its last day
        try:
            d = datetime.strptime(s, f)
            return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])
        except ValueError:
            pass
    return None


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, min(d.day, calendar.monthrange(d.year + y, m + 1)[1]))


def finish(text: str, start: date) -> date | None:
    """When the order has to be done: a date that is named, or a number of months from the award."""
    for m in re.finditer(r"\b(?:complet\w*|execut\w*|deliver\w*|till|until|on or before|scheduled)\b[^.]{0,60}?\b" + _D, text or "", re.I):
        d = a_date(m[1])
        if d and d > start and d.year <= start.year + 40:
            return d
    for m in re.finditer(r"\b(\d{1,3})(?:\s*\([^)]{0,30}\))?[ -]*(months?|years?|days)\b", text or "", re.I):
        n = int(m[1])
        near = text[max(0, m.start() - 90):m.end() + 60]
        if not re.search(r"complet|execut|duration|period|within|timeline|deliver|valid", near, re.I) or re.search(r"defect|warranty|payment|credit", text[max(0, m.start() - 40):m.end() + 25], re.I):
            continue
        months = n * 12 if m[2].lower().startswith("y") else round(n / 30.4) if m[2].lower().startswith("d") else n
        if 1 <= months <= 480:
            return add_months(start, months)
    return None


# --------------------------------------------------------------------------- an order as the exchanges publish it
NO_ORDER = re.compile(r"\b(?:gst|tax|penalt\w*|demand|adjudicat\w*|nclt|court|tribunal|show ?cause|customs|assessment|litigation|appellate|excise)\b.{0,40}\b(?:order|notice|demand|department|authority)\b"
                      r"|\barbitra|\bincome tax|\border\b.{0,40}\b(?:under section|passed by|of the court|commissioner|tribunal)", re.I)
LOWEST = re.compile(r"\blowest (?:bidder|price)|\bL-?1\b|\bpreferred bidder", re.I)
ENDED = re.compile(r"\bterminat|\bcancel(?:l?ed|lation)|\bforeclos|\bshort ?clos|\brescind|\bsurrender", re.I)
ABROAD = re.compile(r"\b(thailand|united arab emirates|uae|dubai|abu dhabi|saudi|oman|qatar|kuwait|bahrain|bangladesh|nepal|bhutan|sri lanka|africa|kenya|tanzania|ethiopia|uganda|nigeria|ghana|mozambique|zambia|egypt|algeria|americas?|usa|united states|"
                    r"europe|germany|france|united kingdom|uk|australia|malaysia|indonesia|philippines|vietnam|singapore|japan|middle east|brazil|chile|mexico|canada|iraq|israel|maldives|myanmar|mauritius|export|overseas|mongolia|"
                    r"tennet|dmcc|uzbekistan|tashkent|kazakhstan|croatia|abroad|international markets?|saudi arabia|serbia|romania|poland|spain|italy|netherlands|norway|russia|guyana|senegal|niger|cameroon|rwanda|malawi|benin|togo|guinea|angola|namibia|zimbabwe|botswana|madagascar|jordan|turkey|taiwan|korea|hong kong|new zealand|fiji|aramco|adnoc|entity (?:is|being) international|international entity)\b", re.I)


def clean(text: str) -> str:
    """The text of a filing in one line, without the letterhead in front of it."""
    s = re.sub(r"<[^>]+>|&nbsp;", " ", text or "").replace("&amp;", "&").replace("&#39;", "'")
    s = re.sub(r"\s+", " ", s).strip()
    if m := re.search(r"dear\s+(?:sirs?|madam)(?:\s*/?\s*\(?s\)?)?(?:\s*/?\s*(?:or\s+)?madam)?\W*", s[:900], re.I):
        s = s[m.end():]
    return s


_AWARD = re.compile(r"\b(?:orders?|contracts?|LOA|LOI|award(?:ed)?|acceptance|intent|projects?|tenders?|bids?|received|floated|bagged|secured|works?|notice|agreement)\b(?:[^.]|\.(?=\S)){0,130}?\b(?:from|by|with)\s+(?:the\s+|M/s\.?\s*)?(?=[A-Z])", re.I)
_NAME = re.compile(r"(?:[A-Z0-9][\w&()'/-]*\.?|of|and|the|for|&)(?:(?:,? )(?:[A-Z0-9(][\w&()'/-]*\.?|of|and|the|for|&))*")
_STOP = re.compile(r",? \b(?:dated|worth|valued|amounting|under|vide|through|LOA|LOI|Letter|Rs|INR|Regulation|having|on|in|at|to|is|has|was|which|a|an)\b|\. |;|,(?! ?(?:Ltd|Limited|Government|Govt|Ministry|Department))| for (?:the )?(?=[a-z\d]|Supply|Design|Construction|EPC|Execution|Procurement|Work)")
_NOBODY = re.compile(r"(?:JANUARY|FEBRUARY|MARCH|APRIL|MAY|JUNE|JULY|AUGUST|SEPTEMBER|OCTOBER|NOVEMBER|DECEMBER|\d+|PARA|COD|SOLE ARBITRATOR|PRECAST|ANNEXURE|POINT|OPERATIONS?|MAINTENANCE|SUPPLY|DESIGN|CONSTRUCTION|EPC|DIRECTORATE$|THEM|OLD|KM|NH|PROJECT|EXISTING|VILLAGE|DATE|TODAY|A|AN|ONE|OUR|ITS|THIS|THESE|VARIOUS|DOMESTIC|REGULATION|SEBI|RS|INR|REPUTED|PROMOTER|LETTER|COMPANY|STATE GOVERNMENT|EMAIL|E MAIL|CUSTOMERS?|CLIENTS?)\b")


def awarded_by(text: str, company: str = "") -> str | None:
    """Who gave the order."""
    own = key(company)
    for m in _AWARD.finditer(text or ""):
        w = _NAME.match(text[m.end():m.end() + 170])
        if not w or re.match(r"\s*(?:to|upto|till|up to)\s", text[m.end() + w.end():]) and m[0].rstrip().lower().endswith("from"):  # from one place to another
            continue
        if re.search(r"\bwith\s+(?:the\s+|M/s\.?\s*)?$", m[0], re.I) and not re.search(r"\b(?:agreement|contract|signed|entered)\b[^.]{0,30}\bwith\s+(?:the\s+|M/s\.?\s*)?$", m[0], re.I):
            continue
        name = re.sub(r"\s+(?:of|and|the|for|&|We|The|Our|This)$|- Intimation$", "", re.split(r"(?<!Centre)(?<!Institute)(?<!Society)(?<!Department)(?<!Council) for ", _STOP.split(w[0])[0])[0].strip(" .,;&-("))
        k = key(name)
        if len(k) > 2 and k not in BARE and k.lower() not in _PLACES and not ABROAD.fullmatch(name) and k not in ("L AND T", "MAJOR", "LARGE", "MEGA", "SIGNIFICANT") and not _NOBODY.match(k) and not (own and (k in own or own in k)):
            return tidy(name)[:160]
    return None


_SCOPE = re.compile(r"\b(?:for(?: the)?|(?:project|order|contract|scope|work|tender)s? (?:of work )?(?:involves?|includes?|covers?|entails?|is for|is|comprises?)|work of|namely|viz\.?|titled|to install)\s+(.{12,400})", re.I | re.S)
_ENDS = re.compile(r"\s+(?:worth|valued|amounting|aggregating|at (?:a |an )?(?:total |contract |project )?(?:cost|value|price)|for (?:a |an )?(?:total |contract |consideration|value|amount|order|period)|with a|having|dated|from (?:M/s|the )|We (?:send|are|hereby|wish|request|enclose)|on (?=\d|[A-Z][a-z]+ \d)|"
                   r"to be |within|received|floated by|awarded by|issued by|under (?:Regulation|reg))\b|\s*(?:\bRs\b\.?|₹|\bINR\b)\s*\d|,? which\b|\. (?=[A-Z])|\.$|;", re.I)


def scope(text: str) -> str | None:
    """What has to be built, in the words of the filing: the name of a project that has no better one."""
    best, rank = None, None
    for sentence in re.split(r"(?<=[a-z\d)])\.\s+(?=[A-Z])", text or ""):
        at = 0
        while m := _SCOPE.search(sentence, at):
            at = m.start(1)
            part = re.sub(r"^(?:the|a|an)\s+", "", _ENDS.split(m[1])[0]).strip(" .,:;-\"'“”")
            part = re.sub(r"\s+(?:of|for|in|at|to|and|the|with|by)$", "", part)
            part = re.split(r"[”\"] (?=[A-Z])", part)[0]
            if len(part) >= 15 and not re.search(r"\b(?:[Bb]usiness|[Vv]ertical|[Dd]ivision|[Mm]arkets?)$|work order to|been awarded by|has granted|proud to|pleased to|major .{0,20}player|leading", part) and sector(part)[0]:
                r = (bool(place(part)[0]) + (40 <= len(part) <= 260), -len(part) if len(part) > 260 else len(part))
                if rank is None or r > rank:
                    best, rank = part, r
    return best


# what stands in front of the name of the work or of the client: leftovers of the question, and the kind of letter
LEAD = re.compile(r"^(?:(?:[a-zA-Z0-9|]{0,2}\s*)?(?:order\s*\(s\)\s*/?\s*)?contracts?\s*\(s\)\W*|(?:in )?(?:awarded )?in brief\W*|.{3,70}? has informed the exchange (?:about|regarding|that)\s*|(?:receipt of )?letter of (?:intent|award|acceptance)\b(?:\s*\(LO[AI]\))?(?:\s*received on [\d.]+)?(?:\s*(?:for|towards|from)\b)?(?:\s*the\b)?\W*|turnkey contract for\s+)", re.I)


def lead(s: str) -> str:
    while (m := LEAD.match(s)) and len(s) - m.end() > 3:
        s = s[m.end():]
    return s


def short(s: str, n: int = 240) -> str:
    s = lead(re.sub(r"\s+", " ", s).strip())
    if len(s) > n:
        s = s[:n].rsplit(" ", 1)[0].rstrip(" ,;:-") + " ..."
    return s[:1].upper() + s[1:]


# the table that SEBI asks for with every order: the same questions in every filing
_ORD = r"(?:(?:the )?orders?\s*[\[(]?\s*s?\s*[\])]?\s*(?:[/&\]]|and|or)?\s*(?:contracts?\s*[\[(]?\s*s?\s*[\])]?)?)"
_ASKED = [(k, re.compile(p, re.I)) for k, p in [
    ("giver", r"names?\s*(?:\(s\)|s)?\s*of\s*(?:the\s*)?(?:entity|entities|customer|client|party)[\w() /]{0,14}?\s*award(?:ing|ed)(?:\s*the)?\s*(?:" + _ORD + ")?"),
    ("terms", r"significant\s*terms\s*(?:and|&)\s*conditions?(?:\s*of)?\s*(?:" + _ORD + r")?\s*(?:awarded)?\s*,?\s*(?:in\s*brief)?"),
    ("whom", r"whether\s*(?:the\s*)?" + _ORD + r"\s*(?:have|has)\s*been\s*awarded\s*by\s*(?:a\s*)?domestic\s*(?:/|or)?\s*(?:international)?\s*(?:entity|entities)?"),
    ("nature", r"(?<!, )(?<!yes )nature\s*of\s*" + _ORD),
    ("where", r"whether\s*(?:the\s*)?(?:" + _ORD + r"\s*(?:is|are)\s*)?domestic\s*(?:or|/)\s*international"),
    ("time", r"time\s*period\s*(?:by|in|within)\s*which\s*(?:" + _ORD + r")?\s*(?:is|are)?\s*(?:to\s*be)?\s*(?:executed)?"),
    ("size", r"(?:(?:broad\s*)?(?:commercial\s*)?consideration\s*(?:or|/|and)\s*(?:the\s*)?)?\bsize\s*of\s*(?:" + _ORD + r")?\s*(?:\(?in INR\)?)?"),
    ("end", r"whether\s*(?:the\s*)?promoters?\b|whether\s*(?:the\s*)?" + _ORD + r"\s*would\s*fall|in\s*case\s*of\s*(?:amendment|termination)|thanking\s*you|yours\s*(?:faithfully|truly)"),
]]


def order_table(paper: str) -> dict:
    """The answers of the table in a filing about an order: giver, terms, nature, where, time, size. Empty if it has none."""
    t = re.sub(r"\s+", " ", paper or "")
    at = []
    for k, p in _ASKED:
        if m := p.search(t):
            at.append((m.start(), m.end(), k))
    at.sort()
    if not {"giver", "end"} & {k for *_, k in at} or len(at) < 4:
        return {}
    out = {}
    for (a, b, k), after in zip(at, [*at[1:], (len(t), 0, "")]):
        if k == "end":
            continue
        v = t[b:min(after[0], b + 1500)]
        v = re.sub(r"^\W*(?:Reply|Response|Answer)\s*[:–-]\s*", "", v, flags=re.I)
        v = re.split(r"\s*Time period,? if any", v)[0] if k in ("nature", "terms") else v
        v = re.sub(r"\s*(?:\(?\b(?:\d{1,2}|[a-z]|[ivx]{1,4})\s*[.)]+|\b\d{1,2})\s*$", "", v).strip(" ;:,.-–|?")
        if v and not re.fullmatch(r"(?:as per|refer|please refer|see)?\s*(?:the\s*)?(?:enclosed\s*)?annex\w*.*|n\.?a\.?|not applicable|nil|-", v, re.I):
            out[k] = v
    return out


def giver(answer: str | None) -> str | None:
    """The name in the first answer of that table, without its address."""
    s = lead(re.sub(r"\bor contract\s*\(s\)|&#\d+;", " ", answer or "", flags=re.I).strip())
    s = re.sub(r"^\W*(?:(?:the )?(?:(?:chief|executive|superintending) ?engineer|general manager|project director)\W+(?:\([^)]*\)\W*)?)?(?:M/?s\.?\s+)?", "", s, flags=re.I)
    if m := re.match(r"(.{4,}?\b(?:Corporation|Authority|Railway|Nigam|Limited|Ltd\.?|Department|Board)(?: \([^)]{2,20}\))?)\s+(?!(?:Limited|Ltd|Department|Division|Zone|Authority|Corporation|Board|Nigam|Railway|Company|Private|Infrastructure|Development|Project|Design)\b)[A-Z0-9]", s):
        s = m[1]
    s = re.split(r"(?<=limited)[ ,.;(]|(?<=\bltd)[. ,;(]|(?<!Pvt)(?<!Co)(?<!Dr)(?<! [A-Z])\. (?=[A-Z])|;|, (?!(?:Ltd|Limited|Government|Govt|Ministry|Department|[\w ]{2,30} (?:Department|Railway|Corporation|Authority|Board|Circle|Division)))| (?:through|vide|for|has|is|having|located|situated)\b", s, maxsplit=1, flags=re.I)[0].strip(" .,;:-–'\"“”")
    s = re.split(r"[\"“”]", s)[-1 if s.rstrip().endswith("Limited") else 0].strip()
    s = re.sub(r"\s*\([^)]*$", "", s)  # a bracket that was cut open
    if not 2 < len(s) <= 130 or ABROAD.fullmatch(s) or re.fullmatch(r"L&T|Major|Large|Mega|Significant", s) or key(s) in BARE or re.search(r"confiden|disclos|domestic|reputed|leading|renowned|undisclosed|not be named|customer|client|various|order\b|annex|award|^due to|^letter of|one of the|^private limited|^chief project manager$|under bridge|engagement|sale deed|^our |private entity|^gst$|^as |^the company|mentioned|not applicable|below|above", s, re.I) or not re.match(r"[A-Z0-9]", s) or key(s).lower() in _PLACES:
        return None
    return tidy(s)


def plain_rupees(text: str) -> float | None:
    """51,40,66,349 in an answer that asks for rupees."""
    got = [float(x.replace(",", "")) for x in re.findall(r"(?<![\d.])\d{1,3}(?:,\d{2,3})+(?:\.\d+)?", text or "")]
    got = [x for x in got if 1e5 <= x <= 2e12]
    return None if not got or re.search(r"usd|us\$|\$|€|eur|aed", text, re.I) else max(got)


def body(paper: str) -> str:
    """What a letter or press release says about the order, without addresses, praise and the portrait of the company."""
    t = re.sub(r"\s+", " ", paper or "")
    if m := re.search(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}(?:st|nd|rd|th)?,?\s+20\d\d\s*[:–|-]+\s+(?=[A-Z])", t[200:]):
        t = t[200 + m.end():]
    else:
        t = clean(t)
    t = re.split(r"\bAbout (?:the )?[A-Z]|\bBackground\s*:|\bcommented\b|\bsaid,|\bM[rs]s?\.? [A-Z]|\bThanking you|\bYours (?:faithfully|truly|sincerely)|\bKindly take|\bThis is for your (?:information|kind)|\bWe request you", t, maxsplit=1)[0]
    return t[:1500].strip()


DROP = {"the", "of", "in", "and", "for", "at", "to", "on", "a", "project", "work", "works", "construction", "development", "proposed", "with", "from", "under", "state"}


@lru_cache(maxsize=200_000)
def project_key(name: str) -> str:
    """For the same project on another portal. Numbers stay: package 3 is not package 4."""
    s = re.sub(r"[^a-z0-9.]+", " ", name.lower())
    s = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", s)
    return " ".join(w for w in s.split() if w not in DROP) or s.strip()


def size(cost, currency: str | None) -> str | None:
    """Mega from 1,000 crore, large from 150 crore (the limit of MoSPI's monitoring). Only for amounts in rupees."""
    if not cost or currency != "INR":
        return None
    crore = float(cost) / 1e7
    return "Mega (₹1,000 crore or more)" if crore >= 1000 else "Large (₹150 to 1,000 crore)" if crore >= 150 else "Medium (₹25 to 150 crore)" if crore >= 25 else "Small (below ₹25 crore)"
