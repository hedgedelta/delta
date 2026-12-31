"""Full results from BSE: the data file (XBRL) behind every quarterly and yearly result a company sent since about 2020.

NSE has these files only for its own companies. BSE's archive has them for every company listed there, also the 2,700 that trade on BSE alone."""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

from . import financials, waiting
from .clients import Clients
from .more import bse, table
from .storage import Store

log = logging.getLogger("hedgedelta.financials")
SITE = "https://www.bseindia.com"


def folder(code: str) -> str:
    return f"financials/xbrl/BSE{code}"


def archive(c: Clients, code: str) -> list[dict]:
    """Every result with a data file, the newest first: url, name of the file here, consolidated or not, whole year or not, when it was filed."""
    out: dict[str, dict] = {}
    for r in table(bse(c, "Result_Arch_ng", scrip_cd=code)):
        at = str(r.get("Filing_Date_Time") or "")[:19]
        if not at:
            continue
        at = datetime.fromisoformat(at)
        for col, con in (("conso_xbrl_link", True), ("stand_xbrl_link", False)):
            link = str(r.get(col) or "").strip()
            if not link.lower().endswith(".xml"):
                continue
            x = out.setdefault(link, {"url": SITE + "/" + link.lstrip("/"), "key": f"BSE_{code}_{'C' if con else 'S'}_{at:%d%m%Y%H%M%S}_{len(out)}", "con": con, "at": at, "year": False, "qtr": 0.0})
            x["year"] |= str(r.get("Fld_QuarterName")) == "Year"  # one file can hold the last quarter and the whole year
            x["qtr"] = max(x["qtr"], float(r.get("qtr") or 0))
    for x in out.values():  # the name stays the same when newer files come on top
        x["key"] = x["key"].rsplit("_", 1)[0] + "_" + "".join(ch for ch in Path(x["url"]).stem[-14:] if ch.isalnum())
    return sorted(out.values(), key=lambda x: (x["qtr"], x["at"]), reverse=True)


def wanted(files: list[dict], years: int = 6, quarters: int = 6, both: bool = False) -> list[dict]:
    """The yearly ones and the latest quarters; only consolidated where a company has that, unless `both`."""
    out = []
    for con in (True, False):
        mine = [x for x in files if x["con"] == con]
        out += [x for i, x in enumerate(mine) if i < quarters or x["year"]][:quarters + years]
        if mine and not both:
            break
    return out


def fetch(c: Clients, store: Store, code: str, symbol: str | None = None, years: int = 6, quarters: int = 6, both: bool = False, at_once: int = 1) -> int:
    """Save the files that are not here yet. How many came."""
    n, bad, todo = 0, [], [x for x in wanted(archive(c, code), years, quarters, both) if not store.exists(folder(code), x["key"])]
    place = store.cache / "xbrl"
    place.mkdir(parents=True, exist_ok=True)

    def one(x: dict) -> bool:
        time.sleep(0.25)
        p = place / f"{x['key']}.xml"
        try:
            r = c.bse.session.get(x["url"], timeout=30)
            if r.status_code == 404 and "/NBFCUploadDocument/Integrated" in x["url"]:  # the list has the wrong folder for lenders
                r = c.bse.session.get(x["url"].replace("/NBFCUpload", "/IFNBFCUpload"), timeout=30)
            if r.status_code == 404 or b"<html" in r.content[:200].lower():  # the list names a file that BSE does not have
                return False
            r.raise_for_status()
            p.write_bytes(r.content)
            df = financials.parse_xbrl(p)
        except Exception as e:  # noqa: BLE001 - the others can still come
            bad.append(f"{x['url']}: {type(e).__name__}")
            return False
        finally:
            p.unlink(missing_ok=True)
        if df.empty:
            return False
        df.insert(0, "symbol", symbol)
        df.insert(1, "source_file", f"{x['key']}.xml")
        df["source_url"], df["bse_code"] = x["url"], code
        store.write(df, folder(code), x["key"])
        return True

    with ThreadPoolExecutor(at_once) as pool:
        for i, came in enumerate(pool.map(one, todo), 1):
            waiting.part(i, len(todo), "file")
            n += came
    if bad:
        log.warning("BSE results %s: %s", code, "; ".join(bad)[:300])
        if not n and len(bad) == len(todo):
            raise RuntimeError(f"BSE results of {code}: {bad[0]}")
    return n
