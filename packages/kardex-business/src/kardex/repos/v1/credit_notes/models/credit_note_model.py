from typing import Literal
from pydantic import BaseModel, model_validator

from kardex.repos.v1.common.models import (
    ClientInfo,
    InvoiceFiscalData,
    SaleItem,
    UserInfo,
    validate_sale_item_tracking,
)

CreditNoteType = Literal["devolution", "amount"]
CreditNoteStatus = Literal[
    "emitted",
    "open",
    "approved",
    "confirmed",
    "rejected",
    "cancelled",
    "applied",
]


class BaseCreditNote(BaseModel):
    branchId: str
    clientId: str
    clientInfo: ClientInfo
    type: CreditNoteType
    docNumber: str = ""
    originalInvoiceId: str = ""
    originalInvoiceDocNumber: str = ""
    returnedItems: list[SaleItem] = []
    amount: int
    description: str = ""
    status: CreditNoteStatus = "emitted"
    createdBy: UserInfo
    approvedBy: UserInfo | None = None
    approvedAt: int | None = None
    rejectedBy: UserInfo | None = None
    rejectedAt: int | None = None
    rejectionReason: str | None = None
    appliedReceiptId: str | None = None
    appliedReceiptDocNumber: str | None = None
    appliedAt: int | None = None
    fiscalData: InvoiceFiscalData | None = None
    idempotencyKey: str | None = None
    shiftId: str | None = None
    fiscalData: InvoiceFiscalData | None = None


class CreateCreditNote(BaseCreditNote):
    @model_validator(mode="after")
    def _validate_tracking(self) -> "CreateCreditNote":
        validate_sale_item_tracking(self.returnedItems)
        return self


class ApproveCreditNote(BaseModel):
    approvedBy: UserInfo


class RejectCreditNote(BaseModel):
    rejectedBy: UserInfo
    reason: str = ""


class UpdateCreditNote(BaseModel):
    status: CreditNoteStatus | None = None
    approvedBy: UserInfo | None = None
    approvedAt: int | None = None
    rejectedBy: UserInfo | None = None
    rejectedAt: int | None = None
    rejectionReason: str | None = None
    appliedReceiptId: str | None = None
    appliedReceiptDocNumber: str | None = None
    appliedAt: int | None = None
    fiscalData: InvoiceFiscalData | None = None


class CreditNoteInDb(BaseCreditNote):
    id: str
    createdAt: int
    updatedAt: int | None = None
