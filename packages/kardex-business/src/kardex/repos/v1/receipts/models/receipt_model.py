from typing import Literal
from pydantic import BaseModel
from kardex.repos.v1.bank_accounts.models.bank_account_model import BankAccountSnapshot
from kardex.repos.v1.common.models import ClientInfo, UserInfo, PaymentDetail

PaymentMethod = Literal[
    "cash",
    "transfer",
    "card",
    "check",
    "other",
]


class AppliedInvoice(BaseModel):
    invoiceId: str
    docNumber: str
    amountApplied: int


class AppliedDevolution(BaseModel):
    devolutionId: str
    docNumber: str
    amountApplied: int


class AppliedCreditNote(BaseModel):
    creditNoteId: str
    docNumber: str
    amountApplied: int


class BaseReceipt(BaseModel):
    branchId: str
    clientId: str
    clientInfo: ClientInfo
    docNumber: str = ""
    appliedInvoices: list[AppliedInvoice] = []
    appliedDevolutions: list[AppliedDevolution] = []
    appliedCreditNotes: list[AppliedCreditNote] = []
    paymentMethod: PaymentMethod
    bankReference: str = ""
    paymentDetail: PaymentDetail | None = None
    bankAccountId: str | None = None
    bankAccountSnapshot: BankAccountSnapshot | None = None
    total: int
    createdBy: UserInfo
    shiftId: str | None = None
    isMixedPayment: bool = False
    cancelledAt: int | None = None
    cancelledBy: UserInfo | None = None
    cancellationReason: str | None = None
    cancellationRequestId: str | None = None


class CreateReceipt(BaseReceipt):
    pass


class UpdateReceipt(BaseModel):
    pass


class ReceiptInDb(BaseReceipt):
    id: str
    createdAt: int
    updatedAt: int | None = None
    isDeleted: bool = False
    deletedAt: int | None = None
