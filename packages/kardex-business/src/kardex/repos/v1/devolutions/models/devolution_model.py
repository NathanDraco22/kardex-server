from pydantic import BaseModel, model_validator
from typing import Literal

from kardex.repos.v1.common.models import (
    SaleItem,
    ClientInfo,
    UserInfo,
    validate_sale_item_tracking,
)

DevolutionStatus = Literal["open", "confirmed", "cancelled", "applied"]


class BaseDevolution(BaseModel):
    branchId: str
    clientId: str
    clientInfo: ClientInfo
    docNumber: str = ""
    originalInvoiceId: str = ""
    originalInvoiceDocNumber: str = ""
    originalInvoicePaymentType: str | None = None
    returnedItems: list[SaleItem]
    description: str
    status: DevolutionStatus = "open"
    totalCost: int
    total: int
    createdBy: UserInfo
    shiftId: str | None = None


class CreateDevolution(BaseDevolution):
    @model_validator(mode="after")
    def _validate_tracking(self) -> "CreateDevolution":
        validate_sale_item_tracking(self.returnedItems)
        return self


class UpdateDevolution(BaseModel):
    status: DevolutionStatus | None = None
    originalInvoicePaymentType: str | None = None


class DevolutionInDb(BaseDevolution):
    id: str
    createdAt: int
    updatedAt: int | None = None
