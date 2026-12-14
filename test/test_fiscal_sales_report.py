from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from kardex.core.policies.fiscal import (
    FiscalSalesReportPolicy,
)
from kardex.core.report_manager.fiscal_sales_report import get_fiscal_sales_report


def _make_invoice_doc(
    *,
    inv_id: str,
    created_at: int,
    fiscal_number: str,
    total: int,
    branch_id: str = "branch-1",
    client_name: str = "Cliente Demo",
    buyer_id_number: str = "08011999000011",
    cai: str = "CAI-001",
    status: str = "paid",
    fiscal_status: str = "issued",
    regime: str = "hondurasSar",
    tax_lines: list[dict[str, Any]] | None = None,
    exempt_amount: int = 0,
    exonerated_amount: int = 0,
    zero_rate_amount: int = 0,
    item_discounts: int = 0,
    invoice_discount: int = 0,
    currency_code: str = "HNL",
) -> dict[str, Any]:
    return {
        "id": inv_id,
        "createdAt": created_at,
        "branchId": branch_id,
        "clientInfo": {"name": client_name},
        "status": status,
        "total": total,
        "itemDiscounts": item_discounts,
        "invoiceDiscount": invoice_discount,
        "saleItems": [],
        "fiscalData": {
            "country": "HN",
            "regime": regime,
            "documentType": "01",
            "fiscalStatus": fiscal_status,
            "fiscalNumber": fiscal_number,
            "currencyCode": currency_code,
            "taxBreakdown": {
                "taxLines": tax_lines or [],
                "exemptAmount": exempt_amount,
                "exoneratedAmount": exonerated_amount,
                "zeroRateAmount": zero_rate_amount,
            },
            "props": {
                "cai": cai,
                "buyerIdNumber": buyer_id_number,
            },
        },
    }


def _make_credit_note_doc(
    *,
    cn_id: str,
    created_at: int,
    fiscal_number: str,
    amount: int,
    source_fiscal_number: str = "000-001-01-00000001",
    branch_id: str = "branch-1",
    client_name: str = "Cliente Demo",
    buyer_id_number: str = "08011999000011",
    cai: str = "CAI-NC-001",
    status: str = "approved",
    fiscal_status: str = "issued",
    regime: str = "hondurasSar",
    tax_lines: list[dict[str, Any]] | None = None,
    exempt_amount: int = 0,
    exonerated_amount: int = 0,
    zero_rate_amount: int = 0,
    returned_items_discount: int = 0,
    currency_code: str = "HNL",
) -> dict[str, Any]:
    return {
        "id": cn_id,
        "createdAt": created_at,
        "branchId": branch_id,
        "clientInfo": {"name": client_name},
        "status": status,
        "amount": amount,
        "returnedItems": (
            [{"totalDiscount": returned_items_discount}]
            if returned_items_discount
            else []
        ),
        "fiscalData": {
            "country": "HN",
            "regime": regime,
            "documentType": "06",
            "fiscalStatus": fiscal_status,
            "fiscalNumber": fiscal_number,
            "currencyCode": currency_code,
            "taxBreakdown": {
                "taxLines": tax_lines or [],
                "exemptAmount": exempt_amount,
                "exoneratedAmount": exonerated_amount,
                "zeroRateAmount": zero_rate_amount,
            },
            "props": {
                "cai": cai,
                "buyerIdNumber": buyer_id_number,
                "sourceInvoiceFiscalNumber": source_fiscal_number,
            },
        },
    }


def test_build_report_calculates_15_18_exempt_exonerated_and_net_totals() -> None:
    inv_15_18 = _make_invoice_doc(
        inv_id="inv-1",
        created_at=2000,
        fiscal_number="000-001-01-00000002",
        total=23300,
        tax_lines=[
            {"rate": 15.0, "baseAmount": 10000, "taxAmount": 1500},
            {"rate": 18.0, "baseAmount": 10000, "taxAmount": 1800},
        ],
        item_discounts=500,
        invoice_discount=200,
    )
    inv_exempt_exonerated = _make_invoice_doc(
        inv_id="inv-2",
        created_at=1000,
        fiscal_number="000-001-01-00000001",
        total=8000,
        exempt_amount=5000,
        exonerated_amount=2000,
        zero_rate_amount=1000,
    )
    inv_non_fiscal = {
        "id": "inv-non-fiscal",
        "createdAt": 1500,
        "branchId": "branch-1",
        "clientInfo": {"name": "No Fiscal"},
        "status": "paid",
        "total": 99999,
        "fiscalData": None,
    }
    cn_15 = _make_credit_note_doc(
        cn_id="cn-1",
        created_at=3000,
        fiscal_number="000-001-06-00000001",
        amount=5750,
        source_fiscal_number="000-001-01-00000002",
        tax_lines=[{"rate": 15.0, "baseAmount": 5000, "taxAmount": 750}],
        returned_items_discount=100,
    )

    report = FiscalSalesReportPolicy.build_report(
        invoices=[inv_15_18, inv_exempt_exonerated, inv_non_fiscal],
        credit_notes=[cn_15],
        start_date=500,
        end_date=4000,
        branch_id="branch-1",
    )

    # Orden ascendente por fecha y número fiscal
    assert [r.id for r in report.rows] == ["inv-2", "inv-1", "cn-1"]
    assert report.rows[2].documentType == "06"
    assert report.rows[2].sourceInvoiceFiscalNumber == "000-001-01-00000002"

    s = report.summary
    assert s.invoicesIssuedCount == 2
    assert s.invoicesInvalidatedCount == 0
    assert s.creditNotesIssuedCount == 1
    assert s.creditNotesInvalidatedCount == 0

    assert s.invoicesTotal == 31300
    assert s.invoicesTaxedBase15 == 10000
    assert s.invoicesTaxedBase18 == 10000
    assert s.invoicesIsv15 == 1500
    assert s.invoicesIsv18 == 1800
    assert s.invoicesExempt == 5000
    assert s.invoicesExonerated == 2000
    assert s.invoicesZeroRated == 1000
    assert s.invoicesDiscount == 700

    assert s.creditNotesTotal == 5750
    assert s.creditNotesTaxedBase15 == 5000
    assert s.creditNotesIsv15 == 750
    assert s.creditNotesDiscount == 100

    assert s.netTotal == 25550
    assert s.netTaxedBase15 == 5000
    assert s.netTaxedBase18 == 10000
    assert s.netIsv15 == 750
    assert s.netIsv18 == 1800
    assert s.netExempt == 5000
    assert s.netExonerated == 2000
    assert s.netZeroRated == 1000
    assert s.netDiscount == 600


def test_invalidated_documents_appear_in_rows_but_do_not_affect_financial_totals() -> None:
    inv_valid = _make_invoice_doc(
        inv_id="inv-valid",
        created_at=1000,
        fiscal_number="000-001-01-00000001",
        total=11500,
        tax_lines=[{"rate": 15.0, "baseAmount": 10000, "taxAmount": 1500}],
    )
    inv_cancelled = _make_invoice_doc(
        inv_id="inv-cancelled",
        created_at=2000,
        fiscal_number="000-001-01-00000002",
        total=50000,
        status="cancelled",
        fiscal_status="invalidated",
        tax_lines=[{"rate": 15.0, "baseAmount": 43478, "taxAmount": 6522}],
    )
    cn_cancelled = _make_credit_note_doc(
        cn_id="cn-cancelled",
        created_at=3000,
        fiscal_number="000-001-06-00000001",
        amount=11500,
        status="cancelled",
        fiscal_status="invalidated",
        tax_lines=[{"rate": 15.0, "baseAmount": 10000, "taxAmount": 1500}],
    )

    report_with_invalidated = FiscalSalesReportPolicy.build_report(
        invoices=[inv_valid, inv_cancelled],
        credit_notes=[cn_cancelled],
        include_invalidated=True,
    )
    assert len(report_with_invalidated.rows) == 3
    assert report_with_invalidated.rows[1].status == "invalidated"
    assert report_with_invalidated.rows[2].status == "invalidated"
    assert report_with_invalidated.summary.invoicesIssuedCount == 1
    assert report_with_invalidated.summary.invoicesInvalidatedCount == 1
    assert report_with_invalidated.summary.creditNotesIssuedCount == 0
    assert report_with_invalidated.summary.creditNotesInvalidatedCount == 1
    assert report_with_invalidated.summary.invoicesTotal == 11500
    assert report_with_invalidated.summary.creditNotesTotal == 0
    assert report_with_invalidated.summary.netTotal == 11500

    report_without_invalidated = FiscalSalesReportPolicy.build_report(
        invoices=[inv_valid, inv_cancelled],
        credit_notes=[cn_cancelled],
        include_invalidated=False,
    )
    assert [r.id for r in report_without_invalidated.rows] == ["inv-valid"]
    assert report_without_invalidated.summary.netTotal == 11500


@pytest.mark.asyncio
async def test_orchestrator_queries_collections_with_fiscal_filters() -> None:
    inv_doc = _make_invoice_doc(
        inv_id="inv-1",
        created_at=1500,
        fiscal_number="000-001-01-00000001",
        total=11500,
        tax_lines=[{"rate": 15.0, "baseAmount": 10000, "taxAmount": 1500}],
    )
    cn_doc = _make_credit_note_doc(
        cn_id="cn-1",
        created_at=1600,
        fiscal_number="000-001-06-00000001",
        amount=1150,
        tax_lines=[{"rate": 15.0, "baseAmount": 1000, "taxAmount": 150}],
    )

    def _mock_collection(docs: list[dict[str, Any]]) -> MagicMock:
        cursor = MagicMock()
        cursor.sort.return_value = cursor
        cursor.to_list = AsyncMock(return_value=docs)
        cursor.close = AsyncMock()
        coll = MagicMock()
        coll._collection.find.return_value = cursor
        return coll

    inv_coll = _mock_collection([inv_doc])
    cn_coll = _mock_collection([cn_doc])

    with (
        patch(
            "kardex.core.report_manager.fiscal_sales_report.InvoicesCollection.get_instance",
            return_value=inv_coll,
        ),
        patch(
            "kardex.core.report_manager.fiscal_sales_report.CreditNotesCollection.get_instance",
            return_value=cn_coll,
        ),
    ):
        report = await get_fiscal_sales_report(
            start_date=1000,
            end_date=2000,
            branch_id="branch-1",
        )

    expected_query = {
        "fiscalData.regime": "hondurasSar",
        "branchId": "branch-1",
        "createdAt": {"$gte": 1000, "$lte": 2000},
    }
    inv_coll._collection.find.assert_called_once_with(expected_query)
    cn_coll._collection.find.assert_called_once_with(expected_query)
    assert len(report.rows) == 2
    assert report.summary.netTotal == 10350
