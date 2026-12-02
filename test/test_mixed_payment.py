from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from kardex.core.invoice_register.process_mixed_payment import (
    ensure_mixed_payments_enabled,
    normalize_mixed_payments,
    process_mixed_payment,
    validate_mixed_payment,
)
from kardex.core.policies.invoices.mixed_payment_policy import MixedPaymentPolicy
from kardex.core.policies.receipts.receipt_cancellation_policy import (
    ReceiptCancellationPolicy,
)
from kardex.core.shift_register.shift_totals import payment_breakdown_from_aggregation
from kardex.repos.v1.common.models import (
    ClientInfo,
    MixedPaymentPart,
    PaymentDetail,
    PaymentType,
    ProductItem,
    SaleItem,
    UserInfo,
)
from kardex.repos.v1.invoices import InvoiceInDb
from kardex.repos.v1.receipts import AppliedInvoice, ReceiptInDb
from kardex.tools import InvalidOperation


def _sample_invoice(payment_type: PaymentType = "mixed", total: int = 10000) -> InvoiceInDb:
    return InvoiceInDb(
        id="inv-1",
        branchId="branch-1",
        clientId="client-1",
        clientInfo=ClientInfo(name="Cliente Demo"),
        docNumber="FAC-001",
        saleItems=[
            SaleItem(
                product=ProductItem(id="p-1", name="Producto", unitName="Unidad"),
                quantity=1,
                price=total,
                subTotal=total,
                total=total,
                cost=5000,
            )
        ],
        amountPaid=total,
        status="paid",
        paymentType=payment_type,
        totalCost=5000,
        total=total,
        createdBy=UserInfo(id="u-1", name="Cajero"),
        shiftId="shift-1",
        createdAt=1700000000000,
    )


def test_mixed_payment_policy_valid_with_cash_change() -> None:
    parts = [
        MixedPaymentPart(
            method="cash",
            amount=5000,
            paymentDetail=PaymentDetail(
                paidCurrency="NIO",
                tenderedAmount=5000,
                exchangeRate=1.0,
                changeAmount=1000,
            ),
        ),
        MixedPaymentPart(method="card", amount=6000, bankReference="BAC-123"),
    ]
    decision = MixedPaymentPolicy.evaluate(
        payment_type="mixed",
        total=10000,
        parts=parts,
    )
    assert decision.allowed is True
    assert decision.change_amount == 1000
    assert decision.applied_amounts == [4000, 6000]


def test_mixed_payment_policy_rejects_excess_without_cash() -> None:
    parts = [
        MixedPaymentPart(method="card", amount=6000),
        MixedPaymentPart(method="transfer", amount=5000),
    ]
    decision = MixedPaymentPolicy.evaluate(
        payment_type="mixed",
        total=10000,
        parts=parts,
    )
    assert decision.allowed is False
    assert "efectivo" in (decision.reason or "").lower()


def test_mixed_payment_policy_rejects_single_part_or_non_mixed_with_parts() -> None:
    single = [MixedPaymentPart(method="cash", amount=10000)]
    assert (
        MixedPaymentPolicy.evaluate(
            payment_type="mixed",
            total=10000,
            parts=single,
        ).allowed
        is False
    )
    with pytest.raises(InvalidOperation):
        validate_mixed_payment(payment_type="cash", total=10000, parts=single)


@pytest.mark.asyncio
async def test_process_mixed_payment_creates_receipts_with_applied_amounts() -> None:
    invoice = _sample_invoice(payment_type="mixed", total=10000)
    parts = [
        MixedPaymentPart(method="cash", amount=5000),
        MixedPaymentPart(method="transfer", amount=6000, bankReference="LAFISE-99"),
    ]
    decision = MixedPaymentPolicy.evaluate(
        payment_type="mixed",
        total=10000,
        parts=parts,
    )
    receipt_col = MagicMock()
    receipt_col.create_receipt_with_session = AsyncMock(side_effect=lambda doc, session: doc)

    with patch(
        "kardex.core.invoice_register.process_mixed_payment.CounterManager"
    ) as mock_cm:
        mock_cm.return_value.next_receipt_number = AsyncMock(
            side_effect=["REC-001", "REC-002"]
        )
        created = await process_mixed_payment(
            invoice=invoice,
            mixed_payments=parts,
            decision=decision,
            session=MagicMock(),
            receipt_col=receipt_col,
        )

    assert len(created) == 2
    assert created[0].paymentMethod == "cash"
    assert created[0].total == 4000
    assert created[0].isMixedPayment is True
    assert created[1].paymentMethod == "transfer"
    assert created[1].total == 6000
    assert created[1].bankReference == "LAFISE-99"
    assert created[1].isMixedPayment is True


def test_shift_breakdown_skips_mixed_invoices_to_avoid_double_count() -> None:
    breakdown = payment_breakdown_from_aggregation(
        [
            {"_id": "cash", "total": 5000, "count": 1},
            {"_id": "mixed", "total": 10000, "count": 1},
        ]
    )
    assert breakdown.cash == 5000
    assert breakdown.other == 0
    assert breakdown.count == 1


def test_receipt_cancellation_policy_blocks_mixed_payment_receipt() -> None:
    receipt = ReceiptInDb(
        id="rec-1",
        branchId="branch-1",
        clientId="client-1",
        clientInfo=ClientInfo(name="Cliente Demo"),
        docNumber="REC-001",
        appliedInvoices=[
            AppliedInvoice(invoiceId="inv-1", docNumber="FAC-001", amountApplied=4000)
        ],
        paymentMethod="cash",
        total=4000,
        createdBy=UserInfo(id="u-1", name="Cajero"),
        isMixedPayment=True,
        createdAt=1700000000000,
    )
    decision = ReceiptCancellationPolicy(receipt).header_decision()
    assert decision.allowed is False


def test_normalize_mixed_payments_strips_cash_change() -> None:
    parts = [
        MixedPaymentPart(method="cash", amount=5000),
        MixedPaymentPart(method="card", amount=6000),
    ]
    decision = MixedPaymentPolicy.evaluate(
        payment_type="mixed",
        total=10000,
        parts=parts,
    )
    normalized = normalize_mixed_payments(parts, decision)
    assert [p.amount for p in normalized] == [4000, 6000]
    assert sum(p.amount for p in normalized) == 10000


@pytest.mark.asyncio
async def test_report_manager_daily_summary_avoids_double_count() -> None:
    from kardex.core.report_manager.report_manager import ReportManager
    from kardex.repos.v1.invoices import BranchPortfolioSummary
    from kardex.repos.v1.receipts import BranchAppliedReceiptsAmountsSummary

    branch = MagicMock(id="b-1")
    manager = ReportManager()
    manager.branches_repo = MagicMock()
    manager.branches_repo.get_all_commerce_branches = AsyncMock(return_value=[branch])

    manager.invoices_repo = MagicMock()
    manager.invoices_repo.get_invoice_summary = AsyncMock(
        return_value=[
            BranchPortfolioSummary(
                branchId="b-1",
                totalSales=1000,
                totalCost=500,
                totalPaid=1000,
                totalOwed=0,
                creditSales=0,
                cashSales=0,  # mixed excluido de cashSales en get_invoice_resume
                totalInvoices=1,
            )
        ]
    )

    manager.receipts_repo = MagicMock()
    manager.receipts_repo.get_branch_receipt_amounts_summary = AsyncMock(
        return_value=[
            BranchAppliedReceiptsAmountsSummary(
                branchId="b-1",
                totalAppliedInvoices=0,
                totalAppliedDevolutions=0,
                totalReceipts=0,
                receiptCount=0,
                totalMixedReceipts=1000,
            )
        ]
    )

    manager.devolutions_repo = MagicMock()
    manager.devolutions_repo.get_confirmed_devolutions_total = AsyncMock(
        return_value=0
    )

    summary = await manager.get_invoice_summary(startDate=1000, endDate=2000)
    assert summary is not None
    assert summary.cashSales == 1000
    assert summary.totalReceiptCash == 0
    assert summary.totalReceipts == 0
    assert summary.receiptCount == 0
    assert summary.cashSales + summary.totalReceiptCash == 1000


@pytest.mark.asyncio
async def test_ensure_mixed_payments_enabled_checks_app_settings() -> None:
    from kardex.repos.v1.app_settings import AppSettingInDb

    disabled = AppSettingInDb(id="Default", createdAt=1, useMixedPayments=False)
    enabled = AppSettingInDb(id="Default", createdAt=1, useMixedPayments=True)

    with patch(
        "kardex.core.invoice_register.process_mixed_payment.AppSettingsTool"
    ) as mock_tool:
        mock_tool.return_value.get_current_app_settings = AsyncMock(
            return_value=disabled
        )
        with pytest.raises(InvalidOperation):
            await ensure_mixed_payments_enabled()

        mock_tool.return_value.get_current_app_settings = AsyncMock(
            return_value=enabled
        )
        await ensure_mixed_payments_enabled()


