from typing import Any
from kardex.services.mongo_collections.v1 import ReceiptsCollection


class ReceiptsDataSource:
    async def create_receipt(self, receipt: dict[str, Any]) -> dict[str, Any]:
        collection = ReceiptsCollection.get_instance()
        await collection.create_receipt(receipt)
        return receipt

    async def get_all_receipts(self, **kwargs) -> list[dict[str, Any]]:
        collection = ReceiptsCollection.get_instance()
        return await collection.fetch_all_receipts(**kwargs)

    async def get_receipts_by_invoice_id(self, invoice_id: str) -> list[dict[str, Any]]:
        collection = ReceiptsCollection.get_instance()
        return await collection.fetch_receipts_by_invoice_id(invoice_id)

    async def get_totals_from_receipts(self, **kwargs) -> dict[str, Any]:
        collection = ReceiptsCollection.get_instance()
        return await collection.get_totals_from_receipts(**kwargs)

    async def get_cash_totals_by_users_and_date(
        self,
        branch_id: str,
        user_ids: list[str],
        start_date: int,
        end_date: int,
    ) -> list[dict[str, Any]]:
        collection = ReceiptsCollection.get_instance()
        return await collection.get_cash_totals_by_users_and_date(
            branch_id, user_ids, start_date, end_date
        )

    async def get_mixed_card_transfer_totals_by_users_and_date(
        self,
        branch_id: str,
        user_ids: list[str],
        start_date: int,
        end_date: int,
    ) -> list[dict[str, Any]]:
        collection = ReceiptsCollection.get_instance()
        return await collection.get_mixed_card_transfer_totals_by_users_and_date(
            branch_id, user_ids, start_date, end_date
        )

    async def get_card_transfer_bank_breakdown_by_users_and_date(
        self,
        branch_id: str,
        user_ids: list[str],
        start_date: int,
        end_date: int,
    ) -> list[dict[str, Any]]:
        collection = ReceiptsCollection.get_instance()
        return await collection.get_card_transfer_bank_breakdown_by_users_and_date(
            branch_id, user_ids, start_date, end_date
        )

    async def get_totals_from_receipts_by_payment_method(
        self, **kwargs
    ) -> list[dict[str, Any]]:
        collection = ReceiptsCollection.get_instance()
        return await collection.get_totals_from_receipts_by_payment_method(**kwargs)

    async def get_receipt_by_id(self, receipt_id: str) -> dict[str, Any] | None:
        collection = ReceiptsCollection.get_instance()
        return await collection.fetch_receipt_by_id(receipt_id)

    async def get_receipt_by_doc_number(self, docNumber: str) -> dict[str, Any] | None:
        collection = ReceiptsCollection.get_instance()
        return await collection.fetch_receipt_by_doc_number(docNumber)

    async def update_receipt_by_id(
        self, receipt_id: str, receipt: dict[str, Any]
    ) -> dict[str, Any] | None:
        collection = ReceiptsCollection.get_instance()
        return await collection.update_receipt_by_id(receipt_id, receipt)

    async def delete_receipt_by_id(self, receipt_id: str) -> dict[str, Any] | None:
        collection = ReceiptsCollection.get_instance()
        return await collection.delete_receipt_by_id(receipt_id)

    async def fetch_receipt_history(self, **kwargs) -> list[dict[str, Any]]:
        collection = ReceiptsCollection.get_instance()
        return await collection.fetch_receipt_history(**kwargs)

    async def get_applied_amounts_by_branch(self, **kwargs) -> list[dict[str, Any]]:
        collection = ReceiptsCollection.get_instance()
        return await collection.get_applied_amounts_by_branch(**kwargs)
