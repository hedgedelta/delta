"""The lines of the statements, as the data files of the exchanges name them, in the order of the printed statements. One list for each kind of company."""

LINES = {
    "company": {
        "income": """
            RevenueFromOperations OtherIncome Income CostOfMaterialsConsumed PurchasesOfStockInTrade
            ChangesInInventoriesOfFinishedGoodsWorkInProgressAndStockInTrade EmployeeBenefitExpense FinanceCosts
            DepreciationDepletionAndAmortisationExpense OtherExpenses Expenses ProfitBeforeExceptionalItemsAndTax ExceptionalItemsBeforeTax
            ProfitBeforeTax CurrentTax DeferredTax TaxExpense
            NetMovementInRegulatoryDeferralAccountBalancesRelatedToProfitOrLossAndTheRelatedDeferredTaxMovement
            ProfitLossForPeriodFromContinuingOperations ProfitLossFromDiscontinuedOperationsBeforeTax TaxExpenseOfDiscontinuedOperations
            ProfitLossFromDiscontinuedOperationsAfterTax ShareOfProfitLossOfAssociatesAndJointVenturesAccountedForUsingEquityMethod
            ProfitLossForPeriod OtherComprehensiveIncomeNetOfTaxes ComprehensiveIncomeForThePeriod ProfitOrLossAttributableToOwnersOfParent
            ProfitOrLossAttributableToNonControllingInterests ComprehensiveIncomeForThePeriodAttributableToOwnersOfParent
            ComprehensiveIncomeForThePeriodAttributableToOwnersOfParentNonControllingInterests BasicEarningsLossPerShareFromContinuingOperations
            DilutedEarningsLossPerShareFromContinuingOperations BasicEarningsLossPerShareFromDiscontinuedOperations
            DilutedEarningsLossPerShareFromDiscontinuedOperations BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations
            DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations""".split(),
        "balance": """
            PropertyPlantAndEquipment CapitalWorkInProgress InvestmentProperty Goodwill OtherIntangibleAssets IntangibleAssetsUnderDevelopment
            BiologicalAssetsOtherThanBearerPlants InvestmentsAccountedForUsingEquityMethod NoncurrentInvestments TradeReceivablesNoncurrent
            LoansNoncurrent OtherNoncurrentFinancialAssets NoncurrentFinancialAssets DeferredTaxAssetsNet OtherNoncurrentAssets NoncurrentAssets
            Inventories CurrentInvestments TradeReceivablesCurrent CashAndCashEquivalents BankBalanceOtherThanCashAndCashEquivalents LoansCurrent
            OtherCurrentFinancialAssets CurrentFinancialAssets CurrentTaxAssets OtherCurrentAssets CurrentAssets
            NoncurrentAssetsClassifiedAsHeldForSale RegulatoryDeferralAccountDebitBalancesAndRelatedDeferredTaxAssets Assets EquityShareCapital
            OtherEquity EquityAttributableToOwnersOfParent NonControllingInterest Equity BorrowingsNoncurrent
            TotalOutstandingDuesOfMicroEnterpriseAndSmallEnterpriseNoncurrent
            TotalOutstandingDuesOfCreditorsOtherThanMicroEnterpriseAndSmallEnterpriseNoncurrent TradePayablesNoncurrent
            OtherNoncurrentFinancialLiabilities NoncurrentFinancialLiabilities ProvisionsNoncurrent DeferredTaxLiabilitiesNet
            DeferredGovernmentGrantsNoncurrent OtherNoncurrentLiabilities NoncurrentLiabilities BorrowingsCurrent
            TotalOutstandingDuesOfMicroEnterpriseAndSmallEnterpriseCurrent
            TotalOutstandingDuesOfCreditorsOtherThanMicroEnterpriseAndSmallEnterpriseCurrent TradePayablesCurrent OtherCurrentFinancialLiabilities
            CurrentFinancialLiabilities OtherCurrentLiabilities ProvisionsCurrent CurrentTaxLiabilities DeferredGovernmentGrantsCurrent
            CurrentLiabilities LiabilitiesDirectlyAssociatedWithAssetsInDisposalGroupClassifiedAsHeldForSale
            RegulatoryDeferralAccountCreditBalancesAndRelatedDeferredTaxLiability Liabilities""".split(),
        "cash": """
            AdjustmentsForFinanceCosts AdjustmentsForDecreaseIncreaseInInventories AdjustmentsForDecreaseIncreaseInTradeReceivablesCurrent
            AdjustmentsForDecreaseIncreaseInTradeReceivablesNoncurrent AdjustmentsForDecreaseIncreaseInOtherCurrentAssets
            AdjustmentsForDecreaseIncreaseInOtherNoncurrentAssets AdjustmentsForOtherFinancialAssetsNoncurrent
            AdjustmentsForOtherFinancialAssetsCurrent AdjustmentsForOtherBankBalances AdjustmentsForIncreaseDecreaseInTradePayablesCurrent
            AdjustmentsForIncreaseDecreaseInTradePayablesNoncurrent AdjustmentsForIncreaseDecreaseInOtherCurrentLiabilities
            AdjustmentsForIncreaseDecreaseInOtherNoncurrentLiabilities AdjustmentsForDepreciationAndAmortisationExpense
            AdjustmentsForImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss AdjustmentsForProvisionsCurrent
            AdjustmentsForProvisionsNoncurrent AdjustmentsForOtherFinancialLiabilitiesCurrent AdjustmentsForOtherFinancialLiabilitiesNoncurrent
            AdjustmentsForUnrealisedForeignExchangeLossesGains AdjustmentsForDividendIncome AdjustmentsForInterestIncome
            AdjustmentsForSharebasedPayments AdjustmentsForFairValueGainsLosses AdjustmentsForUndistributedProfitsOfAssociates
            OtherAdjustmentsForWhichCashEffectsAreInvestingOrFinancingCashFlow OtherAdjustmentsToReconcileProfitLoss OtherAdjustmentsForNoncashItems
            ShareOfProfitAndLossFromPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships AdjustmentsForReconcileProfitLoss
            CashFlowsFromUsedInOperations DividendsReceivedClassifiedAsOperatingActivities InterestPaidClassifiedAsOperatingActivities
            InterestReceivedClassifiedAsOperatingActivities IncomeTaxesPaidRefundClassifiedAsOperatingActivities
            OtherInflowsOutflowsOfCashClassifiedAsOperatingActivities CashFlowsFromUsedInOperatingActivities
            CashFlowsFromLosingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities
            CashFlowsUsedInObtainingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities
            OtherCashReceiptsFromSalesOfEquityOrDebtInstrumentsOfOtherEntitiesClassifiedAsInvestingActivities
            OtherCashPaymentsToAcquireEquityOrDebtInstrumentsOfOtherEntitiesClassifiedAsInvestingActivities
            OtherCashReceiptsFromSalesOfInterestsInJointVenturesClassifiedAsInvestingActivities
            OtherCashPaymentsToAcquireInterestsInJointVenturesClassifiedAsInvestingActivities
            CashReceiptsFromShareOfProfitsOfPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships
            CashPaymentForInvestmentInPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships
            ProceedsFromSalesOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities
            PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities ProceedsFromSalesOfInvestmentPropertyClassifiedAsInvestingActivities
            PurchaseOfInvestmentPropertyClassifiedAsInvestingActivities ProceedsFromSalesOfIntangibleAssetsClassifiedAsInvestingActivities
            PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities ProceedsFromSalesOfIntangibleAssetsUnderDevelopment
            PurchaseOfIntangibleAssetsUnderDevelopment ProceedsFromSalesOfGoodwillClassifiedAsInvestingActivities
            PurchaseOfGoodwillClassifiedAsInvestingActivities ProceedsFromBiologicalAssetsOtherThanBearerPlantsClassifiedAsInvestingActivities
            PurchaseOfBiologicalAssetsOtherThanBearerPlantsClassifiedAsInvestingActivities ProceedsFromGovernmentGrantsClassifiedAsInvestingActivities
            ProceedsFromSalesOfOtherLongTermAssetsClassifiedAsInvestingActivities PurchaseOfOtherLongTermAssetsClassifiedAsInvestingActivities
            CashAdvancesAndLoansMadeToOtherPartiesClassifiedAsInvestingActivities
            CashReceiptsFromRepaymentOfAdvancesAndLoansMadeToOtherPartiesClassifiedAsInvestingActivities
            CashPaymentsForFutureContractsForwardContractsOptionContractsAndSwapContractsClassifiedAsInvestingActivities
            CashReceiptsFromFutureContractsForwardContractsOptionContractsAndSwapContractsClassifiedAsInvestingActivities
            DividendsReceivedClassifiedAsInvestingActivities InterestReceivedClassifiedAsInvestingActivities
            IncomeTaxesPaidRefundClassifiedAsInvestingActivities OtherInflowsOutflowsOfCashClassifiedAsInvestingActivities
            CashFlowsFromUsedInInvestingActivities ProceedsFromChangesInOwnershipInterestsInSubsidiaries
            PaymentsFromChangesInOwnershipInterestsInSubsidiaries ProceedsFromIssuingSharesClassifiedAsFinancingActivities
            ProceedsFromIssuingOtherEquityInstruments PaymentsToAcquireOrRedeemEntitysShares PaymentsOfOtherEquityInstruments
            ProceedsFromExerciseOfStockOptions ProceedsFromIssuingDebenturesNotesBondsEtc ProceedsFromBorrowingsClassifiedAsFinancingActivities
            RepaymentsOfBorrowingsClassifiedAsFinancingActivities PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities
            DividendsPaidClassifiedAsFinancingActivities InterestPaidClassifiedAsFinancingActivities
            IncomeTaxesPaidRefundClassifiedAsFinancingActivities OtherInflowsOutflowsOfCashClassifiedAsFinancingActivities
            CashFlowsFromUsedInFinancingActivities IncreaseDecreaseInCashAndCashEquivalentsBeforeEffectOfExchangeRateChanges
            EffectOfExchangeRateChangesOnCashAndCashEquivalents IncreaseDecreaseInCashAndCashEquivalents""".split(),
    },
    "old": {
        "income": """
            RevenueFromOperations OtherIncome Revenue CostOfMaterialsConsumed PurchasesOfStockInTrade
            ChangesInInventoriesOfFinishedGoodsWorkInProgressAndStockInTrade EmployeeBenefitExpense FinanceCosts DepreciationAndAmortisationExpense
            OtherExpenses Expenses ProfitBeforeExceptionalAndExtraordinaryItemsAndTax ExceptionalItems ProfitBeforeExtraordinaryItemsAndTax
            ExtraordinaryItems ProfitBeforeTax CurrentTax DeferredTax TaxExpense ProfitLossForThePeriodFromContinuingOperations
            ProfitLossFromDiscontinuingOperationsBeforeTax TaxExpenseOfDiscontinuingOperations ProfitLossFromDiscontinuingOperationAfterTax
            ProfitLossForPeriodBeforeMinorityInterest ProfitLossForThePeriod BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations
            DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations""".split(),
        "balance": """
            ShareCapital ReservesAndSurplus MoneyReceivedAgainstShareWarrants ShareholdersFunds ShareApplicationMoneyPendingAllotment
            DeferredGovernmentGrants LongTermBorrowings DeferredTaxLiabilitiesNet ForeignCurrencyMonetaryItemTranslationDifferenceLiabilityAccount
            OtherLongTermLiabilities LongTermProvisions NoncurrentLiabilities ShortTermBorrowings OutstandingDuesOfMicroEnterprisesAndSmallEnterprises
            OutstandingDuesOfCreditorsOtherThanMicroEnterprisesAndSmallEnterprises OtherCurrentLiabilities ShortTermProvisions CurrentLiabilities
            TangibleAssets ProducingProperties IntangibleAssets PreproducingProperties TangibleAssetsCapitalWorkInProgress
            IntangibleAssetsUnderDevelopmentOrWorkInProgress FixedAssets NoncurrentInvestments DeferredTaxAssetsNet
            ForeignCurrencyMonetaryItemTranslationDifferenceAssetAccount LongTermLoansAndAdvances OtherNoncurrentAssets NoncurrentAssets
            CurrentInvestments Inventories TradeReceivables CashAndCashEquivalents BankBalanceOtherThanCashAndCashEquivalents
            ShortTermLoansAndAdvances OtherCurrentAssets CurrentAssets Assets""".split(),
        "cash": """
            AdjustmentsForFinanceCosts AdjustmentsForDepreciationAndAmortisationExpense
            AdjustmentsForImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss AdjustmentsForUnrealisedForeignExchangeLossesGains
            AdjustmentsForDividendIncome AdjustmentsForSharebasedPayments OtherAdjustmentsForWhichCashEffectsAreInvestingOrFinancingCashFlow
            OtherAdjustmentsToReconcileProfitLoss OtherAdjustmentsForNoncashItems
            ShareOfProfitAndLossFromPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships AdjustmentsToProfitLoss
            AdjustmentsForDecreaseIncreaseInInventories AdjustmentsForDecreaseIncreaseInTradeReceivables
            AdjustmentsForDecreaseIncreaseInOtherCurrentAssets AdjustmentsForIncreaseDecreaseInTradePayables
            AdjustmentsForIncreaseDecreaseInOtherCurrentLiabilities AdjustmentsForProvisions AdjustmentsForWorkingCapital
            AdjustmentsForReconcileProfitLoss CashFlowsFromUsedInOperations DividendsReceivedClassifiedAsOperatingActivities
            InterestPaidClassifiedAsOperatingActivities InterestReceivedClassifiedAsOperatingActivities
            IncomeTaxesPaidRefundClassifiedAsOperatingActivities OtherInflowsOutflowsOfCashClassifiedAsOperatingActivities
            CashFlowsFromUsedInOperatingActivitiesBeforeExtraordinaryItems ProceedsFromExtraordinaryItemsClassifiedAsOperatingActivities
            PaymentForExtraordinaryItemsClassifiedAsOperatingActivities CashFlowsFromUsedInOperatingActivities
            CashFlowsFromLosingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities
            CashFlowsUsedInObtainingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities
            OtherCashReceiptsFromSalesOfEquityOrDebtInstrumentsOfOtherEntitiesClassifiedAsInvestingActivities
            OtherCashPaymentsToAcquireEquityOrDebtInstrumentsOfOtherEntitiesClassifiedAsInvestingActivities
            OtherCashReceiptsFromSalesOfInterestsInJointVenturesClassifiedAsInvestingActivities
            OtherCashPaymentsToAcquireInterestsInJointVenturesClassifiedAsInvestingActivities
            CashReceiptsFromShareOfProfitsOfPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships
            CashPaymentForInvestmentInPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships
            ProceedsFromSalesOfTangibleAssetsClassifiedAsInvestingActivities PurchaseOfTangibleAssetsClassifiedAsInvestingActivities
            ProceedsFromSalesOfIntangibleAssetsClassifiedAsInvestingActivities PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities
            CashAdvancesAndLoansMadeToOtherPartiesClassifiedAsInvestingActivities
            CashReceiptsFromRepaymentOfAdvancesAndLoansMadeToOtherPartiesClassifiedAsInvestingActivities
            CashPaymentsForFutureContractsForwardContractsOptionContractsAndSwapContractsClassifiedAsInvestingActivities
            CashReceiptsFromFutureContractsForwardContractsOptionContractsAndSwapContractsClassifiedAsInvestingActivities
            DividendsReceivedClassifiedAsInvestingActivities InterestReceivedClassifiedAsInvestingActivities
            IncomeTaxesPaidRefundClassifiedAsInvestingActivities OtherInflowsOutflowsOfCashClassifiedAsInvestingActivities
            ProceedsFromGovernmentGrantsClassifiedAsInvestingActivities CashFlowsFromUsedInInvestingActivitiesBeforeExtraordinaryItems
            ProceedsFromExtraordinaryItemsClassifiedAsInvestingActivities PaymentForExtraordinaryItemsClassifiedAsInvestingActivities
            CashFlowsFromUsedInInvestingActivities ProceedsFromIssuingShares ProceedsFromIssuingOtherEquityInstruments
            ProceedsFromIssuingDebenturesNotesBondsEtc ProceedsFromBorrowingsClassifiedAsFinancingActivities
            RepaymentsOfBorrowingsClassifiedAsFinancingActivities DividendsPaidClassifiedAsFinancingActivities
            InterestPaidClassifiedAsFinancingActivities IncomeTaxesPaidRefundClassifiedAsFinancingActivities
            OtherInflowsOutflowsOfCashClassifiedAsFinancingActivities CashFlowsFromUsedInFinancingActivitiesBeforeExtraordinaryItems
            ProceedsFromExtraordinaryItemsClassifiedAsFinancingActivities PaymentForExtraordinaryItemsClassifiedAsFinancingActivities
            CashFlowsFromUsedInFinancingActivities IncreaseDecreaseInCashAndCashEquivalentsBeforeEffectOfExchangeRateChanges
            EffectOfExchangeRateChangesOnCashAndCashEquivalents IncreaseDecreaseInCashAndCashEquivalents""".split(),
    },
    "bank": {
        "income": """
            InterestOrDiscountOnAdvancesOrBills RevenueOnInvestments InterestOnBalancesWithReserveBankOfIndiaAndOtherInterBankFunds OtherInterest
            InterestEarned OtherIncome Income InterestExpended EmployeesCost OtherOperatingExpenses OperatingExpenses
            ExpenditureExcludingProvisionsAndContingencies OperatingProfitBeforeProvisionAndContingencies ProvisionsOtherThanTaxAndContingencies
            ExceptionalItems ProfitLossFromOrdinaryActivitiesBeforeTax TaxExpense ProfitLossFromOrdinaryActivitiesAfterTax ExtraordinaryItems
            ProfitLossForThePeriod ShareOfProfitLossOfAssociates ProfitLossOfMinorityInterest
            ProfitLossAfterTaxesMinorityInterestAndShareOfProfitLossOfAssociates BasicEarningsPerShareBeforeExtraordinaryItems
            DilutedEarningsPerShareBeforeExtraordinaryItems BasicEarningsPerShareAfterExtraordinaryItems
            DilutedEarningsPerShareAfterExtraordinaryItems ProfitBeforeExtraordinaryItemsAndTax""".split(),
        "balance": """
            Capital ReservesAndSurplus Deposits Borrowings OtherLiabilitiesAndProvisions CashAndBalancesWithReserveBankOfIndia
            BalancesWithBanksAndMoneyAtCallAndShortNotice Investments Advances FixedAssets OtherAssets Assets""".split(),
        "cash": """
            AdjustmentsForFinanceCosts AdjustmentsForDepreciationAndAmortisationExpense
            AdjustmentsForImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss AdjustmentsForUnrealisedForeignExchangeLossesGains
            AdjustmentsForDividendIncome AdjustmentsForSharebasedPayments OtherAdjustmentsForWhichCashEffectsAreInvestingOrFinancingCashFlow
            OtherAdjustmentsToReconcileProfitLoss OtherAdjustmentsForNoncashItems
            ShareOfProfitAndLossFromPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships AdjustmentsToProfitLoss
            AdjustmentsForDecreaseIncreaseInInventories AdjustmentsForDecreaseIncreaseInTradeReceivables
            AdjustmentsForDecreaseIncreaseInOtherCurrentAssets AdjustmentsForIncreaseDecreaseInTradePayables
            AdjustmentsForIncreaseDecreaseInOtherCurrentLiabilities AdjustmentsForProvisions AdjustmentsForWorkingCapital
            AdjustmentsForReconcileProfitLoss CashFlowsFromUsedInOperations DividendsReceivedClassifiedAsOperatingActivities
            InterestPaidClassifiedAsOperatingActivities InterestReceivedClassifiedAsOperatingActivities
            IncomeTaxesPaidRefundClassifiedAsOperatingActivities OtherInflowsOutflowsOfCashClassifiedAsOperatingActivities
            CashFlowsFromUsedInOperatingActivitiesBeforeExtraordinaryItems ProceedsFromExtraordinaryItemsClassifiedAsOperatingActivities
            PaymentForExtraordinaryItemsClassifiedAsOperatingActivities CashFlowsFromUsedInOperatingActivities
            CashFlowsFromLosingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities
            CashFlowsUsedInObtainingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities
            OtherCashReceiptsFromSalesOfEquityOrDebtInstrumentsOfOtherEntitiesClassifiedAsInvestingActivities
            OtherCashPaymentsToAcquireEquityOrDebtInstrumentsOfOtherEntitiesClassifiedAsInvestingActivities
            OtherCashReceiptsFromSalesOfInterestsInJointVenturesClassifiedAsInvestingActivities
            OtherCashPaymentsToAcquireInterestsInJointVenturesClassifiedAsInvestingActivities
            CashReceiptsFromShareOfProfitsOfPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships
            CashPaymentForInvestmentInPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships
            ProceedsFromSalesOfTangibleAssetsClassifiedAsInvestingActivities PurchaseOfTangibleAssetsClassifiedAsInvestingActivities
            ProceedsFromSalesOfIntangibleAssetsClassifiedAsInvestingActivities PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities
            CashAdvancesAndLoansMadeToOtherPartiesClassifiedAsInvestingActivities
            CashReceiptsFromRepaymentOfAdvancesAndLoansMadeToOtherPartiesClassifiedAsInvestingActivities
            CashPaymentsForFutureContractsForwardContractsOptionContractsAndSwapContractsClassifiedAsInvestingActivities
            CashReceiptsFromFutureContractsForwardContractsOptionContractsAndSwapContractsClassifiedAsInvestingActivities
            DividendsReceivedClassifiedAsInvestingActivities InterestReceivedClassifiedAsInvestingActivities
            IncomeTaxesPaidRefundClassifiedAsInvestingActivities OtherInflowsOutflowsOfCashClassifiedAsInvestingActivities
            ProceedsFromGovernmentGrantsClassifiedAsInvestingActivities CashFlowsFromUsedInInvestingActivitiesBeforeExtraordinaryItems
            ProceedsFromExtraordinaryItemsClassifiedAsInvestingActivities PaymentForExtraordinaryItemsClassifiedAsInvestingActivities
            CashFlowsFromUsedInInvestingActivities ProceedsFromIssuingShares ProceedsFromIssuingOtherEquityInstruments
            ProceedsFromIssuingDebenturesNotesBondsEtc ProceedsFromBorrowingsClassifiedAsFinancingActivities
            RepaymentsOfBorrowingsClassifiedAsFinancingActivities DividendsPaidClassifiedAsFinancingActivities
            InterestPaidClassifiedAsFinancingActivities IncomeTaxesPaidRefundClassifiedAsFinancingActivities
            OtherInflowsOutflowsOfCashClassifiedAsFinancingActivities CashFlowsFromUsedInFinancingActivitiesBeforeExtraordinaryItems
            ProceedsFromExtraordinaryItemsClassifiedAsFinancingActivities PaymentForExtraordinaryItemsClassifiedAsFinancingActivities
            CashFlowsFromUsedInFinancingActivities IncreaseDecreaseInCashAndCashEquivalentsBeforeEffectOfExchangeRateChanges
            EffectOfExchangeRateChangesOnCashAndCashEquivalents IncreaseDecreaseInCashAndCashEquivalents""".split(),
    },
    "lender": {
        "income": """
            InterestEarned DividendIncome RentalIncome FeesAndCommissionIncome NetGainOnFairValueChanges
            NetGainOnDerecognitionOfFinancialInstrumentsUnderAmortisedCostCategory RevenueFromSaleOfProduct RevenueFromSaleOfServices
            OtherRevenueFromOperations RevenueFromOperations OtherIncome Income CostOfMaterialsConsumed PurchasesOfStockInTrade
            ChangesInInventoriesOfFinishedGoodsWorkInProgressAndStockInTrade EmployeeBenefitExpense FinanceCosts
            DepreciationDepletionAndAmortisationExpense FeesAndCommissionExpense NetLossOnFairValueChanges
            NetLossOnDerecognitionOfFinancialInstrumentsUnderAmortisedCostCategory ImpairmentOnFinancialInstruments OtherExpenses Expenses
            ProfitBeforeExceptionalItemsAndTax ExceptionalItemsBeforeTax ProfitBeforeTax CurrentTax DeferredTax TaxExpense
            ProfitLossForPeriodFromContinuingOperations ProfitLossFromDiscontinuedOperationsBeforeTax TaxExpenseOfDiscontinuedOperations
            ProfitLossFromDiscontinuedOperationsAfterTax ShareOfProfitLossOfAssociatesAndJointVenturesAccountedForUsingEquityMethod
            ProfitLossForPeriod OtherComprehensiveIncomeNetOfTaxes ComprehensiveIncomeForThePeriod ProfitOrLossAttributableToOwnersOfParent
            ProfitOrLossAttributableToNonControllingInterests ComprehensiveIncomeForThePeriodAttributableToOwnersOfParent
            ComprehensiveIncomeForThePeriodAttributableToOwnersOfParentNonControllingInterests BasicEarningsLossPerShareFromContinuingOperations
            DilutedEarningsLossPerShareFromContinuingOperations BasicEarningsLossPerShareFromDiscontinuedOperations
            DilutedEarningsLossPerShareFromDiscontinuedOperations BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations
            DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations""".split(),
        "balance": """
            CashAndCashEquivalents BankBalanceOtherThanCashAndCashEquivalents DerivativeFinancialInstrumentsFinancialAssets TradeReceivables
            OtherReceivables Loans Investments OtherFinancialAssets FinanicalAssets Inventories CurrentTaxAssetsNet DeferredTaxAssetsNet
            InvestmentProperty BiologicalAssetsOtherThanBearerPlants PropertyPlantAndEquipment CapitalWorkInProgress IntangibleAssetsUnderDevelopment
            Goodwill OtherIntangibleAssets OtherNonFinancialAssets NonFinancialAssets Assets EquityShareCapital OtherEquity
            EquityAttributableToOwnersOfParent NonControllingInterest Equity DerivativeFinancialInstrumentsFinancialLiabilities
            TotalOutstandingDuesOfMicroEnterpriseAndSmallEnterprise TotalOutstandingDuesOfCreditorsOtherThanMicroEnterpriseAndSmallEnterprise
            TotalOutstandingDuesOfMicroEnterpriseAndSmallEnterpriseOtherPayables
            TotalOutstandingDuesOfCreditorsOtherThanMicroEnterpriseAndSmallEnterpriseOtherPayables DebtSecurities Borrowings Deposits
            SubordinatedLiabilities OtherFinancialLiabilities FinancialLiabilities CurrentTaxLiabilities Provisions DeferredTaxLiabilitiesNet
            OtherNonFinancialLiabilities NonFinancialLiabilities Liabilities""".split(),
        "cash": """
            AdjustmentsForFinanceCosts AdjustmentsForDecreaseIncreaseInInventories AdjustmentsForDecreaseIncreaseInTradeReceivablesCurrent
            AdjustmentsForDecreaseIncreaseInTradeReceivablesNoncurrent AdjustmentsForDecreaseIncreaseInOtherCurrentAssets
            AdjustmentsForDecreaseIncreaseInOtherNoncurrentAssets AdjustmentsForOtherFinancialAssetsNoncurrent
            AdjustmentsForOtherFinancialAssetsCurrent AdjustmentsForOtherBankBalances AdjustmentsForIncreaseDecreaseInTradePayablesCurrent
            AdjustmentsForIncreaseDecreaseInTradePayablesNoncurrent AdjustmentsForIncreaseDecreaseInOtherCurrentLiabilities
            AdjustmentsForIncreaseDecreaseInOtherNoncurrentLiabilities AdjustmentsForDepreciationAndAmortisationExpense
            AdjustmentsForImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss AdjustmentsForProvisionsCurrent
            AdjustmentsForProvisionsNoncurrent AdjustmentsForOtherFinancialLiabilitiesCurrent AdjustmentsForOtherFinancialLiabilitiesNoncurrent
            AdjustmentsForUnrealisedForeignExchangeLossesGains AdjustmentsForDividendIncome AdjustmentsForInterestIncome
            AdjustmentsForSharebasedPayments AdjustmentsForFairValueGainsLosses AdjustmentsForUndistributedProfitsOfAssociates
            OtherAdjustmentsForWhichCashEffectsAreInvestingOrFinancingCashFlow OtherAdjustmentsToReconcileProfitLoss OtherAdjustmentsForNoncashItems
            ShareOfProfitAndLossFromPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships AdjustmentsForReconcileProfitLoss
            CashFlowsFromUsedInOperations DividendsReceivedClassifiedAsOperatingActivities InterestPaidClassifiedAsOperatingActivities
            InterestReceivedClassifiedAsOperatingActivities IncomeTaxesPaidRefundClassifiedAsOperatingActivities
            OtherInflowsOutflowsOfCashClassifiedAsOperatingActivities CashFlowsFromUsedInOperatingActivities
            CashFlowsFromLosingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities
            CashFlowsUsedInObtainingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities
            OtherCashReceiptsFromSalesOfEquityOrDebtInstrumentsOfOtherEntitiesClassifiedAsInvestingActivities
            OtherCashPaymentsToAcquireEquityOrDebtInstrumentsOfOtherEntitiesClassifiedAsInvestingActivities
            OtherCashReceiptsFromSalesOfInterestsInJointVenturesClassifiedAsInvestingActivities
            OtherCashPaymentsToAcquireInterestsInJointVenturesClassifiedAsInvestingActivities
            CashReceiptsFromShareOfProfitsOfPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships
            CashPaymentForInvestmentInPartnershipFirmOrAssociationOfPersonsOrLimitedLiabilityPartnerships
            ProceedsFromSalesOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities
            PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities ProceedsFromSalesOfInvestmentPropertyClassifiedAsInvestingActivities
            PurchaseOfInvestmentPropertyClassifiedAsInvestingActivities ProceedsFromSalesOfIntangibleAssetsClassifiedAsInvestingActivities
            PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities ProceedsFromSalesOfIntangibleAssetsUnderDevelopment
            PurchaseOfIntangibleAssetsUnderDevelopment ProceedsFromSalesOfGoodwillClassifiedAsInvestingActivities
            PurchaseOfGoodwillClassifiedAsInvestingActivities ProceedsFromBiologicalAssetsOtherThanBearerPlantsClassifiedAsInvestingActivities
            PurchaseOfBiologicalAssetsOtherThanBearerPlantsClassifiedAsInvestingActivities ProceedsFromGovernmentGrantsClassifiedAsInvestingActivities
            ProceedsFromSalesOfOtherLongTermAssetsClassifiedAsInvestingActivities PurchaseOfOtherLongTermAssetsClassifiedAsInvestingActivities
            CashAdvancesAndLoansMadeToOtherPartiesClassifiedAsInvestingActivities
            CashReceiptsFromRepaymentOfAdvancesAndLoansMadeToOtherPartiesClassifiedAsInvestingActivities
            CashPaymentsForFutureContractsForwardContractsOptionContractsAndSwapContractsClassifiedAsInvestingActivities
            CashReceiptsFromFutureContractsForwardContractsOptionContractsAndSwapContractsClassifiedAsInvestingActivities
            DividendsReceivedClassifiedAsInvestingActivities InterestReceivedClassifiedAsInvestingActivities
            IncomeTaxesPaidRefundClassifiedAsInvestingActivities OtherInflowsOutflowsOfCashClassifiedAsInvestingActivities
            CashFlowsFromUsedInInvestingActivities ProceedsFromChangesInOwnershipInterestsInSubsidiaries
            PaymentsFromChangesInOwnershipInterestsInSubsidiaries ProceedsFromIssuingSharesClassifiedAsFinancingActivities
            ProceedsFromIssuingOtherEquityInstruments PaymentsToAcquireOrRedeemEntitysShares PaymentsOfOtherEquityInstruments
            ProceedsFromExerciseOfStockOptions ProceedsFromIssuingDebenturesNotesBondsEtc ProceedsFromBorrowingsClassifiedAsFinancingActivities
            RepaymentsOfBorrowingsClassifiedAsFinancingActivities PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities
            DividendsPaidClassifiedAsFinancingActivities InterestPaidClassifiedAsFinancingActivities
            IncomeTaxesPaidRefundClassifiedAsFinancingActivities OtherInflowsOutflowsOfCashClassifiedAsFinancingActivities
            CashFlowsFromUsedInFinancingActivities IncreaseDecreaseInCashAndCashEquivalentsBeforeEffectOfExchangeRateChanges
            EffectOfExchangeRateChangesOnCashAndCashEquivalents IncreaseDecreaseInCashAndCashEquivalents""".split(),
    },
    "life": {
        "income": """
            IncomeFirstYearPremium IncomeRenewalPremium IncomeSinglePremium GrossPremiumIncome NetPremiumIncome IncomeFromInvestmentsNet
            PolicyholdersAccountOtherIncome TransferOfFundsFromShareholdersAccount Income CommissionFirstYearPremium CommissionRenewalPremium
            CommissionSinglePremium Commission NetCommission EmployeesRemunerationAndWelfareExpenses AdministrationExpenses AdvertisementAndPublicity
            OtherOperatingExpenses OperatingExpensesRelatedToInsuranceBusiness ExpensesOfManagement
            ProvisionsForDoubtfulDebtsIncludingBadDebtsWrittenOff ProvisionsForDiminutionInValueOfInvestments GoodsAndServiceTaxChargeOnLinkedCharges
            CurrentTax DefferedTax ProvisionForTax BenefitsPaidNet ChangeInActuarialLiability Expenses NetSurplusDeficit
            TransferredToShareholdersAccount FundsForFutureAppropriation InterimBonusPaid AllocationOfBonusToPolicyholders
            SurplusShownInTheRevenueAccount TerminalBonusPaid SurplusDeficit TransferFromPolicyholdersAccount InvestmentIncome
            IncomeUnderShareholdersAccount ShareholdersAccountIncome ExpensesOtherThanThoseRelatedToInsuranceBusiness
            TransferOfFundsToPolicyholdersAccount ProvisionsForDoubtfulDebtsIncludingWriteOff
            ShareholdersAccountProvisionsForDiminutionInValueOfInvestments ShareholdersAccountExpenses ProfitLossBeforeTax ProvisionsForTaxes
            CurrentTaxes DefferedTaxes ProfitLossAfterTaxBeforeExtraordinaryItems ExtraordinaryItemsNetOfTaxExpenses
            ProfitLossAfterTaxAndExtraordinaryItems InterimDividend FinalDividend ProfitLossCarriedToBalanceSheet
            BasicAndDilutedEPSBeforeExtraordinaryItemsNetOfTaxExpenseForThePeriodNotToBeAnnualized
            BasicAndDilutedEPSAfterExtraordinaryItemsNetOfTaxExpenseForThePeriodNotToBeAnnualized GrossNPAsShareholdersFund NetNPAsShareholdersFund""".split(),
        "balance": """
            ShareCapital ReservesAndSurplus ShareApplicationMoneyReceivedPendingAllotmentOfShares CreditDebitFairValueChangeAccount ShareholdersFunds
            Borrowings CreditDebitFairValueChangeAccountPolicyholdersFunds PolicyLiabilities InsuranceReserve RevaluationReserveInvestmentProperty
            ProvisionForLinkedLiabilities ChangeInFairvalueAccount DiscontinuedOnAccountOfNonPaymentOfPremium
            CreditDebitFairValueChangeAccountFundsForDiscontinuedPolicies OthersDiscontinuance LinkedLiabilities PolicyholdersFunds
            FundsForFutureAppropriations SourcesOfFunds InvestmentsShareholders InvestmentsPolicyholders AssetsHeldToCoverLinkLiabilities Loans
            FixedAssets DeferredTaxAsset CashAndBankBalances AdvancesAndOtherAssets CurrentAssets CurrentLiabilities Provisions
            CurrentLiabilitiesAndProvisions NetCurrentAssets MiscellaneousExpenditureToTheExtentNotWrittenOffOrAdjusted
            DebitBalanceInProfitAndLossAccountShareholdersAccount ApplicationOfFunds""".split(),
        "cash": """
            ReceiptsFromSalesOfGoodsAndRenderingOfServices ReceiptsFromRoyaltiesFeesCommissionsAndOtherRevenue
            ReceiptsFromContractsHeldForDealingOrTradingPurpose ReceiptsFromPremiumsAndClaimsAnnuitiesAndOtherPolicyBenefits
            ReceiptsFromRentsAndSubsequentSalesOfAssetsHeldForRentalToOthersAndSubsequentlyHeldForSale OtherCashReceiptsFromOperatingActivities
            OtherCashPaymentsFromOperatingActivities PaymentsToSuppliersForGoodsAndServices PaymentsFromContractsHeldForDealingOrTradingPurpose
            PaymentsToAndOnBehalfOfEmployees PaymentsForPremiumsAndClaimsAnnuitiesAndOtherPolicyBenefits
            PaymentsToManufactureOrAcquireAssetsHeldForRentalToOthersAndSubsequentlyHeldForSale CashFlowsFromUsedInOperations
            DividendsReceivedClassifiedAsOperatingActivities InterestPaidClassifiedAsOperatingActivities
            InterestReceivedClassifiedAsOperatingActivities IncomeTaxesPaidRefundClassifiedAsOperatingActivities
            OtherInflowsOutflowsOfCashClassifiedAsOperatingActivities CashFlowsFromUsedInOperatingActivities
            CashFlowsFromLosingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities
            CashFlowsUsedInObtainingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities
            OtherCashReceiptsFromSalesOfEquityOrDebtInstrumentsOfOtherEntitiesClassifiedAsInvestingActivities
            OtherCashPaymentsToAcquireEquityOrDebtInstrumentsOfOtherEntitiesClassifiedAsInvestingActivities
            OtherCashReceiptsFromSalesOfInterestsInJointVenturesClassifiedAsInvestingActivities
            OtherCashPaymentsToAcquireInterestsInJointVenturesClassifiedAsInvestingActivities
            ProceedsFromSalesOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities
            PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities ProceedsFromSalesOfInvestmentPropertyClassifiedAsInvestingActivities
            PurchaseOfInvestmentPropertyClassifiedAsInvestingActivities ProceedsFromSalesOfGoodwillClassifiedAsInvestingActivities
            PurchaseOfGoodwillClassifiedAsInvestingActivities ProceedsFromSalesOfIntangibleAssetsClassifiedAsInvestingActivities
            PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities ProceedsFromBiologicalAssetsOtherThanBearerPlantsClassifiedAsInvestingActivities
            PurchaseOfBiologicalAssetsOtherThanBearerPlantsClassifiedAsInvestingActivities
            ProceedsFromSalesOfOtherLongTermAssetsClassifiedAsInvestingActivities PurchaseOfOtherLongTermAssetsClassifiedAsInvestingActivities
            CashAdvancesAndLoansMadeToOtherPartiesClassifiedAsInvestingActivities
            CashReceiptsFromRepaymentOfAdvancesAndLoansMadeToOtherPartiesClassifiedAsInvestingActivities
            CashPaymentsForFutureContractsForwardContractsOptionContractsAndSwapContractsClassifiedAsInvestingActivities
            CashReceiptsFromFutureContractsForwardContractsOptionContractsAndSwapContractsClassifiedAsInvestingActivities
            DividendsReceivedClassifiedAsInvestingActivities InterestReceivedClassifiedAsInvestingActivities
            IncomeTaxesPaidRefundClassifiedAsInvestingActivities OtherInflowsOutflowsOfCashClassifiedAsInvestingActivities
            ProceedsFromGovernmentGrantsClassifiedAsInvestingActivities CashFlowsFromUsedInInvestingActivities
            ProceedsFromChangesInOwnershipInterestsInSubsidiaries PaymentsFromChangesInOwnershipInterestsInSubsidiaries
            ProceedsFromIssuingSharesClassifiedAsFinancingActivities ProceedsFromIssuingOtherEquityInstruments PaymentsToAcquireOrRedeemEntitysShares
            PaymentsOfOtherEquityInstruments ProceedsFromExerciseOfStockOptions ProceedsFromIssuingDebenturesNotesBondsEtc
            ProceedsFromBorrowingsClassifiedAsFinancingActivities RepaymentsOfBorrowingsClassifiedAsFinancingActivities
            PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities DividendsPaidClassifiedAsFinancingActivities
            InterestPaidClassifiedAsFinancingActivities IncomeTaxesPaidRefundClassifiedAsFinancingActivities
            OtherInflowsOutflowsOfCashClassifiedAsFinancingActivities CashFlowsFromUsedInFinancingActivities
            IncreaseDecreaseInCashAndCashEquivalentsBeforeEffectOfExchangeRateChanges EffectOfExchangeRateChangesOnCashAndCashEquivalents
            IncreaseDecreaseInCashAndCashEquivalents""".split(),
    },
    "general": {
        "income": """
            GrossPremiumsWritten NetPremiumWritten PremiumEarned IncomeFromInvestmentsNet OtherIncome OperatingIncome CommissionsAndBrokerageNet
            NetCommission EmployeesRemunerationAndWelfareExpenses OtherOperatingExpenses OperatingExpensesRelatedToInsuranceBusiness PremiumDeficiency
            ClaimsPaid ChangeInOutstandingClaims IncurredClaims OperatingExpenses UnderwritingProfitOrLoss
            ProvisionsForDoubtfulDebtsIncludingBadDebtsWrittenOff ProvisionsForDiminutionInValueOfInvestments OperatingProfitOrLoss
            TransferToProfitAndLossAccount TransferToReserves ShareholdersAccountTransferFromPolicyholdersFund
            ShareholdersAccountIncomeFromInvestments ShareholdersAccountOtherIncome IncomeInShareholdersAccount
            NonOperatingExpensesOtherThanThoseRelatedToInsuranceBusiness NonOperatingProvisionsForDoubtfulDebtsIncludingBadDebtsWrittenOff
            NonOperatingProvisionsForDiminutionInValueOfInvestments NonOperatingExpense ProfitOrLossBeforeExtraordinaryItems ExtraordinaryItems
            ProfitOrLossBeforeTax ProvisionForTax ProfitLossAfterTax InterimDividend FinalDividend ProfitLossCarriedToBalanceSheet
            BasicAndDilutedEPSBeforeExtraordinaryItemsNetOfTaxExpenseForThePeriodNotToBeAnnualized
            BasicAndDilutedEPSAfterExtraordinaryItemsNetOfTaxExpenseForThePeriodNotToBeAnnualized GrossNPAsPolicyholdersFund NetNPAsPolicyholdersFund""".split(),
        "balance": """
            ShareCapital ReservesAndSurplus ShareApplicationMoneyReceivedPendingAllotmentOfShares PolicyholdersFunds ShareholdersFunds Borrowings
            MinorityInterest SourcesOfFunds InvestmentsShareholders InvestmentsPolicyholders Loans FixedAssets DeferredTaxAsset CashAndBankBalances
            AdvancesAndOtherAssets CurrentAssets CurrentLiabilities Provisions CurrentLiabilitiesAndProvisions NetCurrentAssets
            MiscellaneousExpenditureToTheExtentNotWrittenOffOrAdjusted DebitBalanceInProfitAndLossAccountShareholdersAccount ApplicationOfFunds""".split(),
        "cash": """
            ReceiptsFromSalesOfGoodsAndRenderingOfServices ReceiptsFromRoyaltiesFeesCommissionsAndOtherRevenue
            ReceiptsFromContractsHeldForDealingOrTradingPurpose ReceiptsFromPremiumsAndClaimsAnnuitiesAndOtherPolicyBenefits
            ReceiptsFromRentsAndSubsequentSalesOfAssetsHeldForRentalToOthersAndSubsequentlyHeldForSale OtherCashReceiptsFromOperatingActivities
            OtherCashPaymentsFromOperatingActivities PaymentsToSuppliersForGoodsAndServices PaymentsFromContractsHeldForDealingOrTradingPurpose
            PaymentsToAndOnBehalfOfEmployees PaymentsForPremiumsAndClaimsAnnuitiesAndOtherPolicyBenefits
            PaymentsToManufactureOrAcquireAssetsHeldForRentalToOthersAndSubsequentlyHeldForSale CashFlowsFromUsedInOperations
            DividendsReceivedClassifiedAsOperatingActivities InterestPaidClassifiedAsOperatingActivities
            InterestReceivedClassifiedAsOperatingActivities IncomeTaxesPaidRefundClassifiedAsOperatingActivities
            OtherInflowsOutflowsOfCashClassifiedAsOperatingActivities CashFlowsFromUsedInOperatingActivities
            CashFlowsFromLosingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities
            CashFlowsUsedInObtainingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities
            OtherCashReceiptsFromSalesOfEquityOrDebtInstrumentsOfOtherEntitiesClassifiedAsInvestingActivities
            OtherCashPaymentsToAcquireEquityOrDebtInstrumentsOfOtherEntitiesClassifiedAsInvestingActivities
            OtherCashReceiptsFromSalesOfInterestsInJointVenturesClassifiedAsInvestingActivities
            OtherCashPaymentsToAcquireInterestsInJointVenturesClassifiedAsInvestingActivities
            ProceedsFromSalesOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities
            PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities ProceedsFromSalesOfInvestmentPropertyClassifiedAsInvestingActivities
            PurchaseOfInvestmentPropertyClassifiedAsInvestingActivities ProceedsFromSalesOfGoodwillClassifiedAsInvestingActivities
            PurchaseOfGoodwillClassifiedAsInvestingActivities ProceedsFromSalesOfIntangibleAssetsClassifiedAsInvestingActivities
            PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities ProceedsFromBiologicalAssetsOtherThanBearerPlantsClassifiedAsInvestingActivities
            PurchaseOfBiologicalAssetsOtherThanBearerPlantsClassifiedAsInvestingActivities
            ProceedsFromSalesOfOtherLongTermAssetsClassifiedAsInvestingActivities PurchaseOfOtherLongTermAssetsClassifiedAsInvestingActivities
            CashAdvancesAndLoansMadeToOtherPartiesClassifiedAsInvestingActivities
            CashReceiptsFromRepaymentOfAdvancesAndLoansMadeToOtherPartiesClassifiedAsInvestingActivities
            CashPaymentsForFutureContractsForwardContractsOptionContractsAndSwapContractsClassifiedAsInvestingActivities
            CashReceiptsFromFutureContractsForwardContractsOptionContractsAndSwapContractsClassifiedAsInvestingActivities
            DividendsReceivedClassifiedAsInvestingActivities InterestReceivedClassifiedAsInvestingActivities
            IncomeTaxesPaidRefundClassifiedAsInvestingActivities OtherInflowsOutflowsOfCashClassifiedAsInvestingActivities
            ProceedsFromGovernmentGrantsClassifiedAsInvestingActivities CashFlowsFromUsedInInvestingActivities
            ProceedsFromChangesInOwnershipInterestsInSubsidiaries PaymentsFromChangesInOwnershipInterestsInSubsidiaries
            ProceedsFromIssuingSharesClassifiedAsFinancingActivities ProceedsFromIssuingOtherEquityInstruments PaymentsToAcquireOrRedeemEntitysShares
            PaymentsOfOtherEquityInstruments ProceedsFromExerciseOfStockOptions ProceedsFromIssuingDebenturesNotesBondsEtc
            ProceedsFromBorrowingsClassifiedAsFinancingActivities RepaymentsOfBorrowingsClassifiedAsFinancingActivities
            PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities DividendsPaidClassifiedAsFinancingActivities
            InterestPaidClassifiedAsFinancingActivities IncomeTaxesPaidRefundClassifiedAsFinancingActivities
            OtherInflowsOutflowsOfCashClassifiedAsFinancingActivities CashFlowsFromUsedInFinancingActivities
            IncreaseDecreaseInCashAndCashEquivalentsBeforeEffectOfExchangeRateChanges EffectOfExchangeRateChangesOnCashAndCashEquivalents
            IncreaseDecreaseInCashAndCashEquivalents""".split(),
    },
}
