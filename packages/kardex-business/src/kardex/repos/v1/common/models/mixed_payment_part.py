from typing import Literal

from pydantic import BaseModel, Field

from .payment_detail import PaymentDetail

MixedPaymentMethod = Literal["cash", "card", "transfer"]


class MixedPaymentPart(BaseModel):
    """Tramo individual dentro de un pago combinado (efectivo, tarjeta o transferencia)."""

    method: MixedPaymentMethod
    amount: int = Field(gt=0)
    bankReference: str = ""
    paymentDetail: PaymentDetail | None = None
