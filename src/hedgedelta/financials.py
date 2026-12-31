"""Financial statements: filings metadata, XBRL line items, result summaries, shareholding.

The richest source is the XBRL file that every listed company files with its
quarterly / annual results. Each XBRL fact becomes one row in a long table:
symbol, period_start, period_end, instant, element, value, unit, dimensions...
Pivot it on `element` to get a balance sheet / P&L / cash flow for each period.
"""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

from tqdm import tqdm

from .clients import Clients
from .storage import Store
from .universe import bse_code, nse_symbol
from .system import Later

pd = Later("pandas")

log = logging.getLogger("hedgedelta.financials")

# Facts that are worth pulling to the top when pivoting (Ind-AS / SEBI taxonomy names).
KEY_ELEMENTS = [
    "RevenueFromOperations", "OtherIncome", "Income", "Expenses", "FinanceCosts",
    "DepreciationDepletionAndAmortisationExpense", "ProfitBeforeTax", "TaxExpense",
    "ProfitLossForPeriod", "ProfitLossForPeriodFromContinuingOperations",
    "BasicEarningsLossPerShareFromContinuingOperations", "DilutedEarningsLossPerShareFromContinuingOperations",
    "PaidUpValueOfEquityShareCapital", "Equity", "EquityAttributableToOwnersOfParent", "Assets",
    "CurrentAssets", "NoncurrentAssets", "Liabilities", "CurrentLiabilities", "NoncurrentLiabilities",
    "CashAndCashEquivalents", "BorrowingsCurrent", "BorrowingsNoncurrent",
    "Inventories", "TradeReceivablesCurrent", "TradePayablesCurrent",
    "CashFlowsFromUsedInOperatingActivities", "CashFlowsFromUsedInInvestingActivities",
    "CashFlowsFromUsedInFinancingActivities",
    # banks
    "InterestEarned", "InterestExpended", "ProfitLossFromOrdinaryActivitiesBeforeTax", "ProfitLossForThePeriod",
    "Deposits", "Advances", "Capital", "ReservesAndSurplus",
]


# --------------------------------------------------------------------------- XBRL
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_xbrl(path: str | Path) -> pd.DataFrame:
    """Parse an XBRL instance document into a long table of facts."""
    root = ET.parse(path).getroot()
    contexts: dict[str, dict] = {}
    for ctx in root.iter():
        if _local(ctx.tag) != "context":
            continue
        info = {"period_start": None, "period_end": None, "instant": None, "dimensions": None}
        dims = []
        for el in ctx.iter():
            name = _local(el.tag)
            if name == "startDate":
                info["period_start"] = (el.text or "").strip()
            elif name == "endDate":
                info["period_end"] = (el.text or "").strip()
            elif name == "instant":
                info["instant"] = (el.text or "").strip()
            elif name in ("explicitMember", "typedMember"):
                dims.append(f"{_local(el.get('dimension', ''))}={(el.text or ''.join(el.itertext())).strip()}")
        info["dimensions"] = ";".join(dims) or None
        contexts[ctx.get("id")] = info
    rows = []
    for el in root:
        ref = el.get("contextRef")
        if ref is None:
            continue
        text = (el.text or "").strip()
        if not text or len(text) > 2000:
            continue
        rows.append(
            {
                "element": _local(el.tag),
                "taxonomy": el.tag.split("}")[0].strip("{") if "}" in el.tag else None,
                "value": text,
                "unit": el.get("unitRef"),
                "decimals": el.get("decimals"),
                "context": ref,
                **contexts.get(ref, {}),
            }
        )
    # Filings up to Dec 2024 stamp the year-to-date contexts ("Four...D") with the quarter's
    # dates, and those up to early 2022 omit the main contexts altogether. The true dates are
    # the DateOfStart/EndOfReportingPeriod facts reported in OneD (quarter) and FourD (YTD).
    facts = {(r["context"], r["element"]): r["value"] for r in rows}
    for r in rows:
        prefix = next((p for p in ("One", "Four") if r["context"].startswith(p)), None)
        start = facts.get((f"{prefix}D", "DateOfStartOfReportingPeriod"))
        end = facts.get((f"{prefix}D", "DateOfEndOfReportingPeriod"))
        if not start and end and prefix == "Four":  # older bank filings give no start date
            start = facts.get(("OneD", "DateOfStartOfFinancialYear"))
        elif not start and end and ("OneD", "InterestEarned") in facts:  # banks always report quarters
            start = str((pd.Timestamp(end) + pd.Timedelta(days=1) - pd.DateOffset(months=3)).date())
        if r["context"].endswith("D"):
            if start and (prefix == "Four" or not r.get("period_start")):
                r["period_start"] = start
            r["period_end"] = r.get("period_end") or end
        elif r["context"].endswith("I"):
            r["instant"] = r.get("instant") or end
    for r in rows:
        for k in ("period_start", "period_end", "instant", "dimensions"):
            r.setdefault(k, None)
    df = pd.DataFrame(rows)
    if not df.empty:
        df["value_num"] = pd.to_numeric(df["value"], errors="coerce")
    return df


def statement(xbrl_long: pd.DataFrame, elements: list[str] | None = None, consolidated_only: bool = False) -> pd.DataFrame:
    """Pivot long XBRL facts to one row per (symbol, filing, period), one column per element."""
    df = xbrl_long[xbrl_long["dimensions"].isna()].copy()  # drop segment / dimensional breakdowns
    if "source_file" in df.columns:
        nature = df[df["element"] == "NatureOfReportStandaloneConsolidated"].groupby("source_file")["value"].first()
        df["nature"] = df["source_file"].map(nature).fillna("")
        if consolidated_only:
            df = df[df["nature"] == "Consolidated"]
    if elements:
        df = df[df["element"].isin(elements)]
    df["period"] = df["period_end"].fillna(df["instant"])
    df["period_start"] = df["period_start"].fillna("")  # "" = balance-sheet (instant) row; NaN keys would be dropped
    idx = [c for c in ("symbol", "nature", "source_file", "period_start", "period") if c in df.columns]
    return df.pivot_table(index=idx, columns="element", values="value_num", aggfunc="first").reset_index()


def _xbrl_links(rec: dict) -> list[str]:
    links = []
    for k, v in rec.items():
        if isinstance(v, str) and v.lower().endswith(".xml") and v.startswith("http"):
            links.append(v)
        elif "xbrl" in k.lower() and isinstance(v, str) and v.startswith("http") and "ixbrl" not in k.lower():
            links.append(v)
    return [u for u in dict.fromkeys(links) if not u.endswith("/-")]  # ".../xbrl/-" = no XBRL attached


def _download_and_parse(c: Clients, store: Store, sym: str, url: str) -> None:
    fname = url.rsplit("/", 1)[-1].split("?")[0]
    key = Path(fname).stem
    if store.exists(f"financials/xbrl/{sym}", key):
        return
    folder = store.cache / "xbrl"
    folder.mkdir(exist_ok=True)
    try:
        path = c.nse.download_document(url, folder=folder)
        df = parse_xbrl(path)
        Path(path).unlink(missing_ok=True)
    except Exception as e:  # noqa: BLE001
        log.warning("XBRL %s %s: %s", sym, url, e)
        return
    if not df.empty:
        df.insert(0, "symbol", sym)
        df.insert(1, "source_file", fname)
        df["source_url"] = url
        store.write(df, f"financials/xbrl/{sym}", key)


# --------------------------------------------------------------------------- collectors
def _nse_filings(c: Clients, sym: str, start: date, end: date) -> pd.DataFrame:
    rows: list[dict] = []
    if start < date(2025, 4, 1):  # older filings live on the legacy endpoint
        for period in ("quarterly", "annual", "half-yearly"):
            try:  # one company's whole list comes in one answer, so there is no need to ask year by year
                got = c.nse.financial_results(period=period, symbol=sym) or []
            except Exception as ex:  # noqa: BLE001
                raise RuntimeError(f"{period}: {ex!r}") from ex
            for r in got:
                at = pd.to_datetime(r.get("broadCastDate"), errors="coerce")
                if pd.notna(at) and start <= at.date() <= end:
                    rows.append({**r, "_endpoint": f"financial-results/{period}"})
    if end >= date(2025, 1, 1):
        try:
            for r in c.nse.iter_financial_results_with_xbrl(symbol=sym, from_date=max(start, date(2025, 1, 1)), to_date=end):
                rows.append({**r, "_endpoint": "integrated-filing-results"})
        except Exception as ex:  # noqa: BLE001
            raise RuntimeError(f"integrated filings: {ex!r}") from ex
    return pd.DataFrame(rows)


def collect(c: Clients, store: Store, companies: pd.DataFrame, start: date, end: date,
            xbrl: bool = True, refresh: bool = False) -> None:
    for _, row in tqdm(companies.iterrows(), total=len(companies), desc="financials", unit="co"):
        sym, code = nse_symbol(row), bse_code(row)
        if sym:
            if refresh or not store.exists("financials/nse_results_comparison", sym):
                try:
                    data = c.nse.results_comparison(sym)
                    store.write(pd.DataFrame(data.get("resCmpData") or []).assign(symbol=sym),
                                "financials/nse_results_comparison", sym)
                except Exception as e:  # noqa: BLE001
                    log.warning("results_comparison %s: %s", sym, e)
            if refresh or not store.exists("shareholding/nse", sym):
                try:
                    store.write(pd.DataFrame(c.nse.shareholding(sym)).assign(symbol=sym), "shareholding/nse", sym)
                except Exception as e:  # noqa: BLE001
                    log.warning("shareholding %s: %s", sym, e)
            if refresh or not store.exists("financials/nse_filings", sym):
                try:  # save only a complete list, so that a re-run retries a company that failed part-way
                    filings = _nse_filings(c, sym, start, end)
                    store.write(filings.assign(symbol=sym) if not filings.empty else filings, "financials/nse_filings", sym)
                except Exception as e:  # noqa: BLE001
                    log.warning("NSE filings %s not saved: %s", sym, e)
            if xbrl and store.exists("financials/nse_filings", sym):
                filings = pd.read_parquet(store.path("financials/nse_filings", sym))
                for rec in filings.to_dict("records"):
                    for url in _xbrl_links(rec):
                        _download_and_parse(c, store, sym, url)
        if code and (refresh or not store.exists("financials/bse_results_snapshot", code)):
            try:
                snap = c.bse.resultsSnapshot(code)
                frames = []
                for section, block in snap.items():
                    if isinstance(block, dict) and "fields" in block and block.get("data"):
                        f = pd.DataFrame(block["data"], columns=block["fields"])
                        frames.append(f.melt(id_vars="title", var_name="period", value_name="value").assign(section=section))
                if frames:
                    store.write(pd.concat(frames).assign(bse_code=code), "financials/bse_results_snapshot", code)
            except Exception as e:  # noqa: BLE001
                log.warning("BSE resultsSnapshot %s: %s", code, e)


def load_statements(store: Store, elements: list[str] | None = KEY_ELEMENTS) -> pd.DataFrame:
    """Every parsed XBRL filing pivoted to a wide table of key line items."""
    long = store.read("financials/xbrl")
    if long.empty:
        return long
    return statement(long, elements)
