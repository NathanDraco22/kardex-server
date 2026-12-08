from pydantic import BaseModel

from kardex.repos.v1.credit_notes import CreditNoteInDb
from kardex.repos.v1.devolutions import DevolutionInDb
from kardex.repos.v1.invoices import InvoiceInDb


class PendingCheckoutSummary(BaseModel):
    totalInvoices: int
    totalDevolutions: int
    totalCreditNotes: int
    netTotalPayable: int


class ClientPendingInvoicesCompositeResponse(BaseModel):
    invoices: list[InvoiceInDb]
    devolutions: list[DevolutionInDb]
    creditNotes: list[CreditNoteInDb]
    summary: PendingCheckoutSummary


class BankBreakdownItem(BaseModel):
    bankAccountId: str | None = None
    bankCode: str | None = None
    label: str
    count: int = 0
    total: int = 0


class UserCashArqueoSummaryResponse(BaseModel):
    userId: str
    cashInvoicesTotal: int = 0
    cashInvoicesCount: int = 0
    cardInvoicesTotal: int = 0
    cardInvoicesCount: int = 0
    transferInvoicesTotal: int = 0
    transferInvoicesCount: int = 0
    creditInvoicesTotal: int = 0
    creditInvoicesCount: int = 0
    cashReceiptsTotal: int = 0
    cashReceiptsCount: int = 0
    cashInMovementsTotal: int = 0
    cashInMovementsCount: int = 0
    cashOutMovementsTotal: int = 0
    cashOutMovementsCount: int = 0
    initialBalanceTotal: int = 0
    initialBalanceCount: int = 0
    devolutionTotal: int = 0
    devolutionCount: int = 0
    creditNoteTotal: int = 0
    creditNoteCount: int = 0
    cardByBank: list[BankBreakdownItem] = []
    transferByBank: list[BankBreakdownItem] = []


class UsersCashArqueoCompositeResponse(BaseModel):
    branchId: str
    startDate: int
    endDate: int
    users: list[UserCashArqueoSummaryResponse]
