from pydantic import BaseModel, Field
from kardex.repos.v1.invoices.models.invoice_totals_model import InvoiceTotals
from kardex.repos.v1.receipts.models.receipt_total import ReceiptTotal
from kardex.repos.v1.invoices import InvoiceInDb
from kardex.repos.v1.receipts import ReceiptInDb
from kardex.repos.v1.expenses import ExpenseTotals
from kardex.repos.v1.shift_cash_movements import ShiftCashMovementInDb


class BranchTotalsSummary(BaseModel):
    branchId: str
    branchName: str = ""
    cashSalesTotal: int = 0
    creditSalesTotal: int = 0
    salesTotal: int = 0
    salesCost: int = 0
    invoiceCount: int = 0
    receiptTotal: int = 0
    receiptCount: int = 0
    expensesTotal: int = 0
    expensesPaid: int = 0
    cashInTotal: int = 0
    cashOutTotal: int = 0
    devolutionTotal: int = 0
    creditNoteTotal: int = 0
    netCashFlow: int = 0


class TotalsResult(BaseModel):
    branchId: str | None = None
    receipts: list[ReceiptTotal]
    detailReceipts: list[ReceiptInDb]
    invoices: list[InvoiceTotals]
    detailInvoices: list[InvoiceInDb]
    expenses: ExpenseTotals | None = None
    shiftCashMovements: list[ShiftCashMovementInDb] = Field(default_factory=list)
    devolutionTotal: int = 0
    devolutionCount: int = 0
    creditNoteTotal: int = 0
    creditNoteCount: int = 0
    branchBreakdown: list[BranchTotalsSummary] = Field(default_factory=list)


class DetailsResult(BaseModel):
    branchId: str
    receipts: list[ReceiptInDb]
    invoices: list[InvoiceInDb]
