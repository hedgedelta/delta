"""Income statement, balance sheet and cash flow statement of a company: `delta financials TCS`, number 26.

Every line comes from the data file (XBRL) the company sent to the exchange with its results; nothing is estimated."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from rich.text import Text

from . import app, files
from .lines import LINES

KINDS = {"income": "Income statement", "balance": "Balance sheet", "cash": "Cash flow statement", "quarters": "Income statement by quarter"}
# The same line under the names of older and newer files, and names that read badly when they are only taken apart.
LABELS = {
    "RevenueFromOperations": "Revenue from operations", "OtherIncome": "Other income", "Income": "Total income", "Revenue": "Total income", "OperatingIncome": "Operating income",
    "CostOfMaterialsConsumed": "Cost of materials", "PurchasesOfStockInTrade": "Goods bought for resale", "ChangesInInventoriesOfFinishedGoodsWorkInProgressAndStockInTrade": "Change in inventories",
    "EmployeeBenefitExpense": "Employee costs", "EmployeesCost": "Employee costs", "FinanceCosts": "Finance costs", "DepreciationDepletionAndAmortisationExpense": "Depreciation and amortisation",
    "DepreciationAndAmortisationExpense": "Depreciation and amortisation", "OtherExpenses": "Other expenses", "Expenses": "Total expenses",
    "ProfitBeforeExceptionalItemsAndTax": "Profit before exceptional items and tax", "ProfitBeforeExceptionalAndExtraordinaryItemsAndTax": "Profit before exceptional items and tax",
    "ExceptionalItemsBeforeTax": "Exceptional items", "ProfitLossFromOrdinaryActivitiesBeforeTax": "Profit before tax", "ProfitLossBeforeTax": "Profit before tax", "ProfitOrLossBeforeTax": "Profit before tax",
    "ProfitBeforeTax": "Profit before tax", "TaxExpense": "Total tax", "ProvisionForTax": "Total tax", "ProvisionsForTaxes": "Total tax", "DefferedTax": "Deferred tax", "DefferedTaxes": "Deferred tax", "CurrentTaxes": "Current tax",
    "NetMovementInRegulatoryDeferralAccountBalancesRelatedToProfitOrLossAndTheRelatedDeferredTaxMovement": "Movement in regulatory balances",
    "ProfitLossForPeriodFromContinuingOperations": "Profit from continuing operations", "ProfitLossForThePeriodFromContinuingOperations": "Profit from continuing operations",
    "ProfitLossFromDiscontinuedOperationsAfterTax": "Profit from discontinued operations", "ProfitLossFromDiscontinuingOperationAfterTax": "Profit from discontinued operations",
    "ShareOfProfitLossOfAssociatesAndJointVenturesAccountedForUsingEquityMethod": "Share of associates and joint ventures", "ShareOfProfitLossOfAssociates": "Share of associates and joint ventures",
    "ProfitLossForPeriod": "Net profit", "ProfitLossForThePeriod": "Net profit", "ProfitLossAfterTaxAndExtraordinaryItems": "Net profit", "ProfitLossAfterTax": "Net profit",
    "OtherComprehensiveIncomeNetOfTaxes": "Other comprehensive income", "ComprehensiveIncomeForThePeriod": "Total comprehensive income",
    "ProfitOrLossAttributableToOwnersOfParent": "Net profit, owners of the company", "ProfitOrLossAttributableToNonControllingInterests": "Net profit, minority shareholders",
    "ComprehensiveIncomeForThePeriodAttributableToOwnersOfParent": "", "ComprehensiveIncomeForThePeriodAttributableToOwnersOfParentNonControllingInterests": "",
    "ProfitLossAfterTaxesMinorityInterestAndShareOfProfitLossOfAssociates": "Net profit after minority interest", "ProfitLossForPeriodBeforeMinorityInterest": "",
    "BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations": "EPS, basic (₹)", "DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations": "EPS, diluted (₹)",
    "BasicEarningsPerShareAfterExtraordinaryItems": "EPS, basic (₹)", "DilutedEarningsPerShareAfterExtraordinaryItems": "EPS, diluted (₹)",
    "BasicAndDilutedEPSAfterExtraordinaryItemsNetOfTaxExpenseForThePeriodNotToBeAnnualized": "EPS, basic (₹)", "BasicAndDilutedEPSBeforeExtraordinaryItemsNetOfTaxExpenseForThePeriodNotToBeAnnualized": "",
    "BasicEarningsLossPerShareFromContinuingOperations": "", "DilutedEarningsLossPerShareFromContinuingOperations": "", "BasicEarningsLossPerShareFromDiscontinuedOperations": "",
    "DilutedEarningsLossPerShareFromDiscontinuedOperations": "", "BasicEarningsPerShareBeforeExtraordinaryItems": "", "DilutedEarningsPerShareBeforeExtraordinaryItems": "",
    "InterestEarned": "Interest earned", "InterestExpended": "Interest paid to depositors and lenders", "InterestOrDiscountOnAdvancesOrBills": "Interest on loans", "RevenueOnInvestments": "Interest on investments",
    "InterestOnBalancesWithReserveBankOfIndiaAndOtherInterBankFunds": "Interest from RBI and other banks", "OtherInterest": "Other interest", "OperatingExpenses": "Operating expenses",
    "ExpenditureExcludingProvisionsAndContingencies": "Total expenses before provisions", "OperatingProfitBeforeProvisionAndContingencies": "Operating profit before provisions",
    "ProvisionsOtherThanTaxAndContingencies": "Provisions for bad loans and other", "ProfitLossFromOrdinaryActivitiesAfterTax": "Profit after tax", "ImpairmentOnFinancialInstruments": "Provisions for bad loans",
    "PropertyPlantAndEquipment": "Property, plant and equipment", "TangibleAssets": "Property, plant and equipment", "CapitalWorkInProgress": "Capital work in progress", "TangibleAssetsCapitalWorkInProgress": "Capital work in progress",
    "IntangibleAssetsUnderDevelopmentOrWorkInProgress": "Intangible assets under development", "OtherIntangibleAssets": "Intangible assets", "InvestmentsAccountedForUsingEquityMethod": "Investments in associates",
    "NoncurrentInvestments": "Long-term investments", "CurrentInvestments": "Short-term investments", "NoncurrentAssets": "Total non-current assets", "CurrentAssets": "Total current assets",
    "TradeReceivablesCurrent": "Trade receivables", "TradeReceivables": "Trade receivables", "TradeReceivablesNoncurrent": "Trade receivables, long-term", "CashAndCashEquivalents": "Cash and cash equivalents",
    "BankBalanceOtherThanCashAndCashEquivalents": "Other bank balances", "LoansCurrent": "Loans given, short-term", "ShortTermLoansAndAdvances": "Loans given, short-term", "LoansNoncurrent": "Loans given, long-term",
    "LongTermLoansAndAdvances": "Loans given, long-term", "NoncurrentFinancialAssets": "", "CurrentFinancialAssets": "", "NoncurrentFinancialLiabilities": "", "CurrentFinancialLiabilities": "", "DeferredTaxAssetsNet": "Deferred tax assets",
    "Assets": "Total assets", "EquityShareCapital": "Share capital", "ShareCapital": "Share capital", "Capital": "Share capital", "OtherEquity": "Reserves", "ReservesAndSurplus": "Reserves",
    "EquityAttributableToOwnersOfParent": "Equity of the owners", "NonControllingInterest": "Minority interest", "Equity": "Total equity", "ShareholdersFunds": "Total equity",
    "BorrowingsNoncurrent": "Long-term borrowings", "LongTermBorrowings": "Long-term borrowings", "BorrowingsCurrent": "Short-term borrowings", "ShortTermBorrowings": "Short-term borrowings",
    "TradePayablesCurrent": "Trade payables", "TradePayablesNoncurrent": "Trade payables, long-term", "ProvisionsNoncurrent": "Long-term provisions", "ProvisionsCurrent": "Short-term provisions", "DeferredTaxLiabilitiesNet": "Deferred tax liabilities",
    "TotalOutstandingDuesOfMicroEnterpriseAndSmallEnterpriseCurrent": "", "TotalOutstandingDuesOfCreditorsOtherThanMicroEnterpriseAndSmallEnterpriseCurrent": "",
    "TotalOutstandingDuesOfMicroEnterpriseAndSmallEnterpriseNoncurrent": "", "TotalOutstandingDuesOfCreditorsOtherThanMicroEnterpriseAndSmallEnterpriseNoncurrent": "",
    "OutstandingDuesOfMicroEnterprisesAndSmallEnterprises": "Trade payables, small firms", "OutstandingDuesOfCreditorsOtherThanMicroEnterprisesAndSmallEnterprises": "Trade payables, others",
    "TotalOutstandingDuesOfMicroEnterpriseAndSmallEnterprise": "Trade payables, small firms", "TotalOutstandingDuesOfCreditorsOtherThanMicroEnterpriseAndSmallEnterprise": "Trade payables, others",
    "TotalOutstandingDuesOfMicroEnterpriseAndSmallEnterpriseOtherPayables": "Other payables, small firms", "TotalOutstandingDuesOfCreditorsOtherThanMicroEnterpriseAndSmallEnterpriseOtherPayables": "Other payables, others",
    "OtherNoncurrentAssets": "Other non-current assets", "OtherNoncurrentFinancialAssets": "Other non-current financial assets", "OtherNoncurrentLiabilities": "Other non-current liabilities", "OtherLongTermLiabilities": "Other non-current liabilities",
    "OtherNoncurrentFinancialLiabilities": "Other non-current financial liabilities", "NoncurrentLiabilities": "Total non-current liabilities", "CurrentLiabilities": "Total current liabilities", "Liabilities": "Total liabilities",
    "Advances": "Loans given", "CashAndBalancesWithReserveBankOfIndia": "Cash and balance with RBI", "BalancesWithBanksAndMoneyAtCallAndShortNotice": "Balances with other banks", "OtherLiabilitiesAndProvisions": "Other liabilities and provisions",
    "AdjustmentsForReconcileProfitLoss": "Total adjustments", "CashFlowsFromUsedInOperations": "Cash generated before tax and interest", "CashFlowsFromUsedInOperatingActivities": "Cash from operations",
    "CashFlowsFromUsedInInvestingActivities": "Cash from investing", "CashFlowsFromUsedInFinancingActivities": "Cash from financing", "IncreaseDecreaseInCashAndCashEquivalents": "Change in cash",
    "CashFlowsFromUsedInOperatingActivitiesBeforeExtraordinaryItems": "", "CashFlowsFromUsedInInvestingActivitiesBeforeExtraordinaryItems": "", "CashFlowsFromUsedInFinancingActivitiesBeforeExtraordinaryItems": "",
    "IncreaseDecreaseInCashAndCashEquivalentsBeforeEffectOfExchangeRateChanges": "", "EffectOfExchangeRateChangesOnCashAndCashEquivalents": "Effect of exchange rates", "AdjustmentsToProfitLoss": "", "AdjustmentsForWorkingCapital": "",
    "OtherAdjustmentsForWhichCashEffectsAreInvestingOrFinancingCashFlow": "Items of investing or financing", "ShareOfProfitAndLossFromPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships": "Share of partnership firms",
    "AdjustmentsForImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss": "Impairment and bad loans", "AdjustmentsForDepreciationAndAmortisationExpense": "Depreciation and amortisation", "AdjustmentsForUnrealisedForeignExchangeLossesGains": "Unrealised exchange differences",
    "CashFlowsFromLosingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities": "Sale of subsidiaries", "CashFlowsUsedInObtainingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities": "Purchase of subsidiaries",
    "OtherCashReceiptsFromSalesOfEquityOrDebtInstrumentsOfOtherEntitiesClassifiedAsInvestingActivities": "Sale of investments", "OtherCashPaymentsToAcquireEquityOrDebtInstrumentsOfOtherEntitiesClassifiedAsInvestingActivities": "Purchase of investments",
    "OtherCashReceiptsFromSalesOfInterestsInJointVenturesClassifiedAsInvestingActivities": "Sale of joint ventures", "OtherCashPaymentsToAcquireInterestsInJointVenturesClassifiedAsInvestingActivities": "Purchase of joint ventures",
    "CashReceiptsFromShareOfProfitsOfPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships": "Profits from partnership firms", "CashPaymentForInvestmentInPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships": "Money put into partnership firms",
    "ProceedsFromSalesOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": "Sale of property and equipment", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": "Purchase of property and equipment",
    "ProceedsFromSalesOfTangibleAssetsClassifiedAsInvestingActivities": "Sale of property and equipment", "PurchaseOfTangibleAssetsClassifiedAsInvestingActivities": "Purchase of property and equipment",
    "CashAdvancesAndLoansMadeToOtherPartiesClassifiedAsInvestingActivities": "Loans given to others", "CashReceiptsFromRepaymentOfAdvancesAndLoansMadeToOtherPartiesClassifiedAsInvestingActivities": "Loans paid back by others",
    "CashPaymentsForFutureContractsForwardContractsOptionContractsAndSwapContractsClassifiedAsInvestingActivities": "Payments for derivatives", "CashReceiptsFromFutureContractsForwardContractsOptionContractsAndSwapContractsClassifiedAsInvestingActivities": "Receipts from derivatives",
    "OtherInflowsOutflowsOfCashClassifiedAsOperatingActivities": "Other operating cash", "OtherInflowsOutflowsOfCashClassifiedAsInvestingActivities": "Other investing cash", "OtherInflowsOutflowsOfCashClassifiedAsFinancingActivities": "Other financing cash",
    "IncomeTaxesPaidRefundClassifiedAsOperatingActivities": "Income tax paid", "IncomeTaxesPaidRefundClassifiedAsInvestingActivities": "Income tax paid, investing", "IncomeTaxesPaidRefundClassifiedAsFinancingActivities": "Income tax paid, financing",
    "InterestPaidClassifiedAsOperatingActivities": "Interest paid, operating", "InterestPaidClassifiedAsFinancingActivities": "Interest paid", "DividendsPaidClassifiedAsFinancingActivities": "Dividends paid",
    "InterestReceivedClassifiedAsOperatingActivities": "Interest received, operating", "InterestReceivedClassifiedAsInvestingActivities": "Interest received", "DividendsReceivedClassifiedAsOperatingActivities": "Dividends received, operating",
    "DividendsReceivedClassifiedAsInvestingActivities": "Dividends received", "ProceedsFromBorrowingsClassifiedAsFinancingActivities": "New borrowings", "RepaymentsOfBorrowingsClassifiedAsFinancingActivities": "Borrowings paid back",
    "ProceedsFromIssuingSharesClassifiedAsFinancingActivities": "New shares issued", "ProceedsFromIssuingShares": "New shares issued", "ProceedsFromIssuingDebenturesNotesBondsEtc": "Bonds and debentures issued",
    "PaymentsToAcquireOrRedeemEntitysShares": "Shares bought back", "PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities": "Lease payments",
}
TOTALS = {"Total income", "Total expenses", "Profit before tax", "Net profit", "Total assets", "Total equity", "Total liabilities", "Total non-current assets", "Total current assets", "Total non-current liabilities", "Total current liabilities",
          "Cash from operations", "Cash from investing", "Cash from financing", "Change in cash", "Interest earned", "Revenue from operations", "Operating profit before provisions", "Sources Of Funds", "Application Of Funds"}
OUT = re.compile(r"^Purchases?Of|^Payments?(Of|To|For|From)|^RepaymentsOf|^CashPayment|^OtherCashPayment|^CashAdvances|^CashFlowsUsedIn|PaidClassified|PaidRefund|^AdjustmentsFor(Dividend|Interest)Income$")  # the files give what goes out without a minus


def label(element: str) -> str:
    """A readable name; empty for a line that only repeats others."""
    if element in LABELS:
        return LABELS[element]
    s = re.sub(r"ClassifiedAs\w+Activities$|^AdjustmentsFor(?=\w)", "", element)
    s = re.sub(r"^(DecreaseIncrease|IncreaseDecrease)In", "Change in ", s)
    s = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", s)
    s = re.sub(r" Noncurrent$", ", long-term", re.sub(r" Current$", "", s))
    for wrong, right in (("Finanical", "Financial"), ("Noncurrent", "Non-current"), ("Noncash", "Non-cash"), ("Sharebased", "Share-based"), ("Non Financial", "Non-financial")):
        s = s.replace(wrong, right)
    return (s[:1].upper() + " ".join(w if w.isupper() and len(w) > 1 else w.lower() for w in s.split(" "))[1:]).strip()


def order(kind: str, present: list[str]) -> list[str]:
    """The elements of this statement in the order of print: the list that fits these best, and the lines that only other files have where they belong."""
    have = set(present)
    lists = sorted((x[kind] for x in LINES.values()), key=lambda x: -len(set(x) & have))
    out, names = list(lists[0]), [label(e) for e in lists[0]]
    for x in lists[1:]:
        at = -1
        for e in x:
            if e in out:
                at = out.index(e)
            elif e in have and label(e):
                if label(e) in names:  # the same line under another name
                    out.append(e)
                    names.append(label(e))
                    at = names.index(label(e))
                else:
                    at += 1
                    out.insert(at, e)
                    names.insert(at, label(e))
    return out


FACTS = """SELECT nature, element, context, period_start, period_end, value, source_file, coalesce(try_strptime(regexp_extract(source_file, '_(\\d{14})[_.]', 1), '%d%m%Y%H%M%S')::VARCHAR, '') AS filed,
    fetched_at, fetched_approx FROM financial_facts JOIN (SELECT part AS source_file, min(fetched_at) AS fetched_at, bool_or(fetched_approx) AS fetched_approx FROM fetch_times WHERE table_name = 'financial_facts' GROUP BY 1) USING (source_file)
    WHERE ticker = ? AND dimensions IS NULL AND value IS NOT NULL AND period_end IS NOT NULL AND context IN ('OneD', 'FourD', 'OneI')
    ORDER BY filed"""


def just_loaded(ticker: str) -> bool:
    """Did the download of every company's results bring this one within a day? Then there is no need to ask the exchange again."""
    return bool(app.query(app.db_path(), """SELECT 1 FROM financial_facts JOIN fetch_times ON part = source_file AND table_name = 'financial_facts'
        WHERE ticker = ? AND source_file LIKE 'BSE%' AND NOT coalesce(fetched_approx, false) AND fetched_at > ? LIMIT 1""", [ticker, datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)])[1])


class Book:
    """The figures of one company, consolidated or not: {(end of the period, months): {element: value}}, months 0 for a balance sheet."""

    def __init__(self, rows: list[tuple], nature: str):
        self.at: dict[tuple[date, int], dict[str, dict[str, float]]] = {}
        for nat, e, _, a, b, v, file, *_ in rows:  # in the order of filing
            if nat == nature:
                self.at.setdefault((b, round((b - a).days / 30.4) if a else 0), {}).setdefault(file, {})[e] = v

    def of(self, kind: str, k: tuple) -> dict[str, float]:
        """The figures of one period, from the latest file that has this statement: a corrected one replaces the first."""
        return next((x for x in reversed(list(self.at.get(k, {}).values())) if self.has(kind, x)), {})

    def has(self, kind: str, x: dict) -> bool:
        return any(x.get(e) for e in {"balance": ("Assets", "ApplicationOfFunds"), "cash": ("CashFlowsFromUsedInOperatingActivities", "IncreaseDecreaseInCashAndCashEquivalents")}
                   .get(kind, ("Income", "Revenue", "RevenueFromOperations", "InterestEarned", "ProfitLossForPeriod", "ProfitLossForThePeriod", "GrossPremiumIncome", "PremiumEarned", "ProfitLossAfterTax")))

    def periods(self, kind: str, most: int) -> list[tuple[date, int]]:
        """What to show side by side, the newest first."""
        have = sorted((k for k in self.at if (k[1] == 0) == (kind == "balance") and self.of(kind, k)), reverse=True)
        if kind == "balance":  # each year end, and the latest half year
            years = {b for b, m in self.at if m == 12}
            return [k for i, k in enumerate(have) if i == 0 or k[0] in years or not years and k[0].month == 3][:most]
        if kind == "quarters":  # small companies report by the half year
            some = max(([k for k in have if k[1] == m] for m in (3, 6)), key=lambda x: (x[0][0] if x else date.min, len(x)))
            gap = next((i for i, (a, b) in enumerate(zip(some, some[1:]), 1) if (a[0] - b[0]).days > 40 * some[0][1]), len(some))  # further back only the last quarter of each year is here
            return some[:min(gap, most)]
        return [k for k in have if k[1] == 12][:most]

    def table(self, kind: str, most: int = 6) -> tuple[list[str], list[tuple]]:
        what, at = "income" if kind == "quarters" else kind, self.periods(kind, most)
        if not at:
            return [], []
        rows: dict[str, list] = {}
        x = [self.of(kind, k) for k in at]
        if kind == "cash":
            rows["Profit before tax"] = [next((self.of("income", k)[e] / 1e7 for e in ("ProfitBeforeTax", "ProfitLossFromOrdinaryActivitiesBeforeTax") if e in self.of("income", k)), None) for k in at]
        for e in order(what, [e for y in x for e in y]):
            name = label(e)
            if not name:
                continue
            share = "(₹)" in name
            row = rows.setdefault(name, [None] * len(at))
            for i, y in enumerate(x):
                v = y.get(e)
                if v is not None and not row[i]:
                    row[i] = v if share else (-v if OUT.search(e) and what == "cash" and v else v) / 1e7
        if what == "income":  # files before 2018 give these only for what goes on
            for word, e in (("basic", "BasicEarningsLossPerShareFromContinuingOperations"), ("diluted", "DilutedEarningsLossPerShareFromContinuingOperations")):
                row = rows.setdefault(f"EPS, {word} (₹)", [None] * len(at))
                for i, y in enumerate(x):
                    row[i] = row[i] if row[i] is not None else y.get(e)
        rows = {n: [None if v is None else round(v, 2) + 0.0 for v in r] for n, r in rows.items() if any(r)}
        whole = all(v is None or v == int(v) for n, r in rows.items() if "(₹)" not in n for v in r)  # large companies report in whole crores
        return [f"{b:%b %Y}" for b, _ in at], [(n, *(int(v) if whole and v is not None and "(₹)" not in n else v for v in r)) for n, r in rows.items()]


def style(text: str) -> str:
    return f"bold {app.LIME}" if text.strip() in TOTALS else ""


def fit(heads: list[str], rows: list[tuple]) -> int:
    """How many periods fit the window side by side."""
    room, n = app.out.width - 6 - max(len(r[0]) for r in rows), 0
    for i, h in enumerate(heads, 1):
        room -= 2 + max(len(h), *(len(app.cell(r[i], h)) for r in rows))
        if room < 0:
            break
        n = i
    return max(n, 1)


def show(a) -> None:
    p = files.target(a.csv, a.force) if a.csv else None
    app.need_db()
    with app.connect() as con:
        t, name = app.resolve(con, a.ticker)[:2]
        why = app.not_for(con, t)
    if why:
        raise app.Stop(why)
    said = None if just_loaded(t) else app.live_data(["statements"], t, app.since(app.ALL)).get("statements")
    res = app.lookup(FACTS, [t], said)
    natures = {r[0] for r in res.rows}
    nature = "Standalone" if a.standalone or "Consolidated" not in natures else "Consolidated"
    book, kinds = Book(res.rows, nature), [a.type] if a.type != "all" else list(KINDS)
    tables = {k: book.table(k, 24 if p else 8 if k == "quarters" else 6) for k in kinds}
    if p:
        rows = [(KINDS[k], r[0], h, v) for k, (heads, body) in tables.items() for r in body for h, v in zip(heads, r[1:]) if v is not None]
        if not rows:
            raise app.Stop("Nothing to save: there are no statements.")
        return files.save_rows(["Statement", "Line", "Period", "₹ crore, or ₹ per share"], rows, p)

    def parts():
        yield Text("")
        yield Text(f"Financials: {name} ({t})", "bold")
        yield Text(f"{nature} accounts{', with the subsidiaries' if nature == 'Consolidated' else ''}. ₹ crore." + (f" {said}" if said else ""), "dim")
        for k, (heads, body) in tables.items():
            yield Text("")
            half = k == "quarters" and book.periods(k, 1) and book.periods(k, 1)[0][1] == 6
            yield Text({"income": "Income statement, years to", "cash": "Cash flow statement, years to", "balance": "Balance sheet, at the end of", "quarters": f"Income statement, {'half years' if half else 'quarters'} to"}[k], f"bold {app.LIME}")
            if not body:
                yield Text(NONE[k])
                continue
            n = fit(heads, body)
            yield from app.grid(["₹ crore", *heads[:n]], [r[:n + 1] for r in body if any(r[1:n + 1])], narrow=24, paint={"₹ crore": style})[1]
            if n < len(heads):
                yield Text(f"{len(heads) - n} older in a wider window.", "dim")
        if any(body for _, body in tables.values()):
            yield Text("")
            yield Text("From the data files the company sent to the exchanges with its results. In the cash flow a minus is money that went out.", "dim")
            if nature == "Consolidated" and "Standalone" in natures:
                yield Text(f"The company alone: financials {t} --standalone", "dim")
            if res.fetched:
                yield Text(res.fetched, "dim")
        else:
            yield Text(f"The short results are there all the same: results {t}", "dim")

    app.emit(parts())


NONE = {"income": "No yearly income statement has been filed as data.", "balance": "No balance sheet has been filed as data.", "cash": "No cash flow statement has been filed as data.",
        "quarters": "No quarterly results have been filed as data."}


def fetch(c, store, co: dict, today: date) -> None:
    """The data files of one company: from BSE's archive, else from NSE."""
    from . import bse_results

    if co["bse"]:
        bse_results.fetch(c, store, co["bse"], co["nse"], at_once=3)  # somebody is waiting
        if any((store.root / bse_results.folder(co["bse"])).glob("*.parquet")):
            return
    if co["nse"]:
        nse(c, store, co["nse"])


def nse(c, store, symbol: str, years: int = 6, quarters: int = 6) -> None:
    from . import corp, waiting
    from .financials import _download_and_parse

    ask = lambda path, **k: corp.ask(c, path, index="equities", symbol=symbol, **k)  # noqa: E731
    rows = []
    for period in ("Annual", "Quarterly", "Half-Yearly"):
        rows += [(app_date(r.get("toDate")), period == "Annual", r.get("consolidated"), r.get("xbrl")) for r in ask("corporates-financial-results", period=period)]
    rows += [(app_date(r.get("qe_Date")), str(r.get("qe_Date")).upper()[3:6] == "MAR", r.get("consolidated"), r.get("xbrl")) for r in ask("integrated-filing-results", type="Integrated Filing- Financials", size=500, page=1)]
    rows = sorted({(d, y, n, x) for d, y, n, x in rows if d and x and x.lower().endswith(".xml")}, reverse=True)
    if any(r[2] == "Consolidated" for r in rows):
        rows = [r for r in rows if r[2] == "Consolidated"]
    files = list(dict.fromkeys(r[3] for r in [*[r for r in rows if r[1]][:years], *rows[:quarters]]))
    for i, x in enumerate(files, 1):
        waiting.part(i, len(files), "file")
        _download_and_parse(c, store, symbol, x)


def app_date(s) -> date | None:
    from datetime import datetime

    try:
        return datetime.strptime(str(s), "%d-%b-%Y").date()
    except ValueError:
        return None
