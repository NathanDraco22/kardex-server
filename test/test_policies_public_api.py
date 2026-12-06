import kardex.core.policies as policies

EXPECTED_MODULES = {
    "AppSettingsPolicy": (
        "kardex.core.policies.app_settings.app_settings_policy"
    ),
    "CancellationDecision": (
        "kardex.core.policies.decisions.cancellation_decision"
    ),
    "CashMovementPolicy": (
        "kardex.core.policies.cash_movements.cash_movement_policy"
    ),
    "ConvertedOrderShiftPolicy": (
        "kardex.core.policies.app_settings.app_settings_policy"
    ),
    "CreditNotePolicy": "kardex.core.policies.credit_notes.credit_note_policy",
    "DevolutionPolicy": "kardex.core.policies.devolutions.devolution_policy",
    "FiscalCountryEnum": "kardex.core.policies.fiscal.fiscal_policy",
    "FiscalInvoiceTemplatePolicy": "kardex.core.policies.fiscal.fiscal_policy",
    "FiscalPolicy": "kardex.core.policies.fiscal.fiscal_policy",
    "FiscalRegimeEnum": "kardex.core.policies.fiscal.fiscal_policy",
    "InvoiceCancellationPolicy": (
        "kardex.core.policies.invoices.invoice_cancellation_policy"
    ),
    "InvoiceRoundingPolicy": (
        "kardex.core.policies.invoices.invoice_rounding_policy"
    ),
    "InvoiceTemplateDecision": "kardex.core.policies.fiscal.fiscal_policy",
    "InvoiceTemplateKind": "kardex.core.policies.fiscal.fiscal_policy",
    "NegativeStockPolicy": (
        "kardex.core.policies.inventory.negative_stock_policy"
    ),
    "PolicyDecision": "kardex.core.policies.decisions.policy_decision",
    "PurchaseEntryFeaturePolicy": (
        "kardex.core.policies.inventory.purchase_entry_feature_policy"
    ),
    "PurchaseEntryLineCalculation": (
        "kardex.core.policies.inventory.purchase_entry_pricing_policy"
    ),
    "PurchaseEntryPricingPolicy": (
        "kardex.core.policies.inventory.purchase_entry_pricing_policy"
    ),
    "PurchaseEntryTotalsCalculation": (
        "kardex.core.policies.inventory.purchase_entry_pricing_policy"
    ),
    "ReceiptApplicationPolicy": (
        "kardex.core.policies.receipts.receipt_application_policy"
    ),
    "ReceiptCancellationPolicy": (
        "kardex.core.policies.receipts.receipt_cancellation_policy"
    ),
    "ReceiptPaymentDecision": (
        "kardex.core.policies.receipts.receipt_payment_policy"
    ),
    "ReceiptPaymentPolicy": (
        "kardex.core.policies.receipts.receipt_payment_policy"
    ),
}


def test_public_api_exports_all_policies_and_decisions():
    assert set(policies.__all__) == set(EXPECTED_MODULES)

    for name, module in EXPECTED_MODULES.items():
        exported = getattr(policies, name)
        assert exported.__module__ == module
