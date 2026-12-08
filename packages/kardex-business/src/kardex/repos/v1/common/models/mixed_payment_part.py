from typing import Literal

from pydantic import BaseModel, Field

from kardex.repos.v1.bank_accounts.models.bank_account_model import BankAccountSnapshot

from .payment_detail import PaymentDetail

MixedPaymentMethod = Literal["cash", "card", "transfer"]


class MixedPaymentPart(BaseModel):
    """Tramo individual dentro de un pago combinado (efectivo, tarjeta o transferencia)."""

    method: MixedPaymentMethod
    amount: int = Field(gt=0)
    bankReference: str = ""
    paymentDetail: PaymentDetail | None = None
    bankAccountId: str | None = None
    bankAccountSnapshot: BankAccountSnapshot | None = None
