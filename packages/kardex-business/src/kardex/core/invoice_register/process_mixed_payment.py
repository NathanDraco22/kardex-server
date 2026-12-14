from __future__ import annotations

from typing import Any, Sequence

from kardex.core.counter_manager.counter_manager import CounterManager
from kardex.core.policies.fiscal import FiscalPolicy
from kardex.core.policies.invoices.mixed_payment_policy import (
    MixedPaymentDecision,
    MixedPaymentPolicy,
)
from kardex.repos.v1.common.models import MixedPaymentPart, PaymentType
from kardex.repos.v1.invoices import InvoiceInDb
from kardex.repos.v1.receipts import AppliedInvoice, CreateReceipt, ReceiptInDb
from kardex.services.mongo_collections.v1 import ReceiptsCollection
from kardex.tools import InvalidOperation, TimeTools, UuidTool
from kardex.tools.app_settings_tool import AppSettingsTool


async def ensure_mixed_payments_enabled() -> None:
    """Valida que los pagos combinados estén habilitados en AppSettings."""
    settings = await AppSettingsTool().get_current_app_settings()
    if settings is not None and not FiscalPolicy(settings.fiscal).allows_mixed_payments:
        raise InvalidOperation(
            "Los pagos combinados no están permitidos cuando el régimen fiscal está activo."
        )
    if settings is None or not settings.useMixedPayments:
        raise InvalidOperation(
            "Los pagos combinados no están habilitados en la configuración."
        )


def validate_mixed_payment(
    *,
    payment_type: PaymentType,
    total: int,
    parts: Sequence[MixedPaymentPart],
) -> MixedPaymentDecision:
    """Valida los tramos de pago combinado usando MixedPaymentPolicy."""
    decision = MixedPaymentPolicy.evaluate(
        payment_type=payment_type,
        total=total,
        parts=parts,
    )
    if not decision.allowed:
        raise InvalidOperation(decision.reason or "Pago combinado inválido.")
    return decision


def normalize_mixed_payments(
    parts: Sequence[MixedPaymentPart],
    decision: MixedPaymentDecision,
) -> list[MixedPaymentPart]:
    """Devuelve los tramos con su monto neto aplicado (sin incluir vuelto)."""
    return [
        part.model_copy(update={"amount": applied_amount})
        for part, applied_amount in zip(parts, decision.applied_amounts)
        if applied_amount > 0
    ]


async def process_mixed_payment(
    *,
    invoice: InvoiceInDb,
    mixed_payments: Sequence[MixedPaymentPart],
    decision: MixedPaymentDecision,
    session: Any,
    receipt_col: ReceiptsCollection | None = None,
) -> list[ReceiptInDb]:
    """Genera los recibos individuales correspondientes a una factura con pago combinado.

    Se ejecuta dentro de la transacción de facturación únicamente cuando
    `invoice.paymentType == "mixed"`. No modifica el saldo del cliente en
    `ClientsCollection` porque la factura de contado ya registró el cargo y
    el abono inmediato (o es venta anónima sin cuenta por cobrar).
    """
    if invoice.paymentType != "mixed":
        return []

    target_receipt_col = receipt_col or ReceiptsCollection.get_instance()
    now_ms = TimeTools.get_now_in_milliseconds()
    counter_manager = CounterManager()
    created_receipts: list[ReceiptInDb] = []

    for part, applied_amount in zip(mixed_payments, decision.applied_amounts):
        if applied_amount <= 0:
            continue

        doc_number = await counter_manager.next_receipt_number(session=session)
        receipt_payload = CreateReceipt(
            branchId=invoice.branchId,
            clientId=invoice.clientId,
            clientInfo=invoice.clientInfo,
            docNumber=doc_number,
            appliedInvoices=[
                AppliedInvoice(
                    invoiceId=invoice.id,
                    docNumber=invoice.docNumber,
                    amountApplied=applied_amount,
                )
            ],
            paymentMethod=part.method,
            bankReference=part.bankReference,
            paymentDetail=part.paymentDetail,
            bankAccountId=part.bankAccountId,
            bankAccountSnapshot=part.bankAccountSnapshot,
            total=applied_amount,
            createdBy=invoice.createdBy,
            shiftId=invoice.shiftId,
            isMixedPayment=True,
        ).model_dump()

        receipt_payload["id"] = UuidTool.generate_uuid()
        receipt_payload["createdAt"] = now_ms

        inserted = await target_receipt_col.create_receipt_with_session(
            receipt_payload,
            session=session,
        )
        created_receipts.append(ReceiptInDb.model_validate(inserted))

    return created_receipts
