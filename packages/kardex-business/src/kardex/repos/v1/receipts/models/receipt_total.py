from pydantic import BaseModel
from .receipt_model import PaymentMethod


class ReceiptTotal(BaseModel):
    paymentMethod: PaymentMethod | None = None
    total: int
    count: int = 0
    mixedTotal: int = 0
    mixedCount: int = 0
