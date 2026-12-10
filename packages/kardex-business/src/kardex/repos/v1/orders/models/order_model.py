from typing import Literal
from kardex.repos.v1.common.models import (
    DiscountType,
    SaleItem,
    PaymentType,
    ClientInfo,
    UserInfo,
    validate_sale_item_tracking,
)
from pydantic import BaseModel, model_validator

OrderStatus = Literal[
    "draft",
    "open",
    "completed",
    "cancelled",
]


class BaseOrder(BaseModel):
    branchId: str
    clientId: str
    clientInfo: ClientInfo
    docNumber: str = ""
    invoiceId: str = ""
    saleItems: list[SaleItem]
    description: str = ""
    amountPaid: int = 0
    status: OrderStatus
    paymentType: PaymentType
    discountType: DiscountType | None = None
    discountValue: int = 0
    invoiceDiscount: int = 0
    totalCost: int
    total: int
    createdBy: UserInfo


class CreateOrder(BaseOrder):
    @model_validator(mode="after")
    def _validate_tracking(self) -> "CreateOrder":
        validate_sale_item_tracking(self.saleItems)
        return self


class UpdateOrder(BaseModel):
    saleItems: list[SaleItem] | None = None
    description: str | None = None
    amountPaid: int | None = None
    status: OrderStatus | None = None
    paymentType: PaymentType | None = None
    discountType: DiscountType | None = None
    discountValue: int | None = None
    invoiceDiscount: int | None = None
    totalCost: int | None = None
    total: int | None = None

    @model_validator(mode="after")
    def _validate_tracking(self) -> "UpdateOrder":
        if self.saleItems is not None:
            validate_sale_item_tracking(self.saleItems)
        return self


class OrderInDb(BaseOrder):
    id: str
    createdAt: int
    updatedAt: int | None = None
