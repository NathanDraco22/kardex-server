from typing import Any

from kardex.services.mongo_collections.v1 import PurchaseEntriesCollection


class PurchaseEntriesDataSource:
    def __init__(
        self, collection: PurchaseEntriesCollection | None = None
    ) -> None:
        self._collection = collection

    @property
    def collection(self) -> PurchaseEntriesCollection:
        return self._collection or PurchaseEntriesCollection.get_instance()

    async def create_purchase_entry_with_session(
        self,
        purchase_entry: dict[str, Any],
        session: Any,
    ) -> dict[str, Any]:
        return await self.collection.create_purchase_entry_with_session(
            purchase_entry,
            session=session,
        )

    async def get_all_purchase_entries(self) -> list[dict[str, Any]]:
        return await self.collection.fetch_all_purchase_entries()

    async def get_purchase_entry_by_id(
        self,
        purchase_entry_id: str,
        branch_id: str,
        session: Any = None,
    ) -> dict[str, Any] | None:
        return await self.collection.fetch_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
            session=session,
        )

    async def get_purchase_entry_by_supplier_doc_number(
        self,
        supplier_id: str,
        supplier_doc_number: str,
        exclude_id: str | None = None,
        session: Any = None,
    ) -> dict[str, Any] | None:
        return await self.collection.fetch_by_supplier_doc_number(
            supplier_id,
            supplier_doc_number,
            exclude_id=exclude_id,
            session=session,
        )

    async def get_paginated_purchase_entries(
        self,
        branch_id: str,
        supplier_id: str | None,
        doc_number: str | None,
        supplier_doc_number: str | None,
        payment_type: str | None,
        status: str | None,
        start_date: int | None,
        end_date: int | None,
        offset: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        return await self.collection.fetch_paginated_purchase_entries(
            branch_id=branch_id,
            supplier_id=supplier_id,
            doc_number=doc_number,
            supplier_doc_number=supplier_doc_number,
            payment_type=payment_type,
            status=status,
            start_date=start_date,
            end_date=end_date,
            offset=offset,
            limit=limit,
        )

    async def update_purchase_entry_by_id(
        self,
        purchase_entry_id: str,
        branch_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any] | None:
        return await self.collection.update_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
            data,
        )

    async def soft_delete_purchase_entry_by_id(
        self,
        purchase_entry_id: str,
        branch_id: str,
        deleted_at: int,
    ) -> dict[str, Any] | None:
        return await self.collection.soft_delete_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
            deleted_at,
        )

    async def cancel_purchase_entry_by_id(
        self,
        purchase_entry_id: str,
        branch_id: str,
        cancelled_by: dict[str, Any],
        cancelled_at: int,
        reason: str,
    ) -> dict[str, Any] | None:
        return await self.collection.cancel_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
            cancelled_by,
            cancelled_at,
            reason,
        )

    async def mark_approved_with_session(
        self,
        purchase_entry_id: str,
        branch_id: str,
        update_fields: dict[str, Any],
        session: Any,
    ) -> bool:
        return await self.collection.mark_approved_with_session(
            purchase_entry_id,
            branch_id,
            update_fields,
            session,
        )

    async def get_approved_purchase_entries_by_product_id(
        self,
        product_id: str,
    ) -> list[dict[str, Any]]:
        return await self.collection.fetch_approved_purchase_entries_by_product_id(
            product_id
        )
