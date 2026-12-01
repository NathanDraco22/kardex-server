from typing import Any
from kardex.repos.v1.counters import CountersRepository, CountersDataSource


class CounterManager:
    _instance: "CounterManager|None" = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(cls, cls).__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        self.counters_repository = CountersRepository(CountersDataSource())

    async def next_invoice_number(self, session: Any) -> str:
        res = await self.counters_repository.increment_counter("invoiceNumber", session)
        return str(res.value)

    async def next_receipt_number(self, session: Any) -> str:
        res = await self.counters_repository.increment_counter("receiptNumber", session)
        return str(res.value)

    async def next_order_number(self, session: Any = None) -> str:
        res = await self.counters_repository.increment_counter("orderNumber", session)
        return str(res.value)

    async def next_devolution_number(self, session: Any = None) -> str:
        res = await self.counters_repository.increment_counter(
            "devolutionNumber", session
        )
        return str(res.value)

    async def next_credit_note_number(self, session: Any = None) -> str:
        res = await self.counters_repository.increment_counter(
            "creditNoteNumber", session
        )
        return str(res.value)

    async def next_product_number(self, session: Any = None) -> str:
        res = await self.counters_repository.increment_counter("productNumber", session)
        formatted = str(res.value).zfill(5)
        return formatted

    async def next_user_number(self, session: Any = None) -> str:
        res = await self.counters_repository.increment_counter("userNumber", session)
        formatted = str(res.value).zfill(4)
        return formatted

    async def next_client_number(self, session: Any = None) -> str:
        res = await self.counters_repository.increment_counter("clientNumber", session)
        formatted = str(res.value).zfill(4)
        return formatted

    async def set_client_number(self, number: int, session: Any = None) -> str:
        res = await self.counters_repository.set_counter(
            "clientNumber", number, session
        )
        formatted = str(res.value).zfill(4)
        return formatted

    async def next_tranfer_number(self, session: Any) -> str:
        res = await self.counters_repository.increment_counter(
            "transferNumber", session
        )
        formatted = str(res.value)
        return formatted

    async def next_supplier_number(self, session: Any = None) -> str:
        res = await self.counters_repository.increment_counter(
            "supplierNumber", session
        )
        formatted = str(res.value).zfill(4)
        return formatted

    async def set_supplier_number(self, number: int, session: Any = None) -> str:
        res = await self.counters_repository.set_counter(
            "supplierNumber", number, session
        )
        formatted = str(res.value).zfill(4)
        return formatted

    async def next_adjust_number(self, session: Any) -> str:
        res = await self.counters_repository.increment_counter("adjustNumber", session)
        formatted = str(res.value).zfill(4)
        return formatted

    async def next_purchase_entry_number(self, session: Any = None) -> str:
        res = await self.counters_repository.increment_counter(
            "purchaseEntryNumber", session
        )
        return f"C-{str(res.value).zfill(4)}"

    async def next_expense_number(self, session: Any = None) -> str:
        res = await self.counters_repository.increment_counter("expenseNumber", session)
        formatted = str(res.value).zfill(4)
        return formatted

    async def set_expense_number(self, number: int, session: Any = None) -> str:
        res = await self.counters_repository.set_counter(
            "expenseNumber", number, session
        )
        formatted = str(res.value).zfill(4)
        return formatted

    async def next_adjustment_request_number(self, session: Any = None) -> str:
        res = await self.counters_repository.increment_counter(
            "adjustmentRequestNumber", session
        )
        formatted = str(res.value).zfill(4)
        return formatted

    async def next_shift_number(self, session: Any = None) -> str:
        res = await self.counters_repository.increment_counter("shiftNumber", session)
        formatted = str(res.value).zfill(4)
        return formatted

    async def next_cash_movement_number(self, session: Any = None) -> str:
        res = await self.counters_repository.increment_counter(
            "cashMovementNumber", session
        )
        formatted = str(res.value).zfill(4)
        return formatted

    async def next_invoice_cancellation_request_number(
        self, session: Any = None
    ) -> str:
        res = await self.counters_repository.increment_counter(
            "invoiceCancellationRequestNumber", session
        )
        formatted = str(res.value).zfill(4)
        return formatted

    async def next_receipt_cancellation_request_number(
        self, session: Any = None
    ) -> str:
        res = await self.counters_repository.increment_counter(
            "receiptCancellationRequestNumber", session
        )
        formatted = str(res.value).zfill(4)
        return formatted
