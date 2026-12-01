from typing import Any

from kardex.repos.v1.common.filter_params import PurchaseEntryFilterParams

from .data.purchase_entries_datasource import PurchaseEntriesDataSource
from .models.purchase_entry_model import (
    PurchaseEntryInDb,
    PurchaseEntrySummaryInDb,
)


class PurchaseEntriesRepository:
    _instance: "PurchaseEntriesRepository | None" = None

    def __init__(self, purchase_entries_ds: PurchaseEntriesDataSource) -> None:
        self.purchase_entries_ds = purchase_entries_ds

    @classmethod
    def get_instance(cls) -> "PurchaseEntriesRepository":
        if cls._instance is None:
            cls._instance = cls(PurchaseEntriesDataSource())
        return cls._instance

    async def get_all_purchase_entries(self) -> list[PurchaseEntryInDb]:
        results = await self.purchase_entries_ds.get_all_purchase_entries()
        return [PurchaseEntryInDb.model_validate(result) for result in results]

    async def get_paginated_purchase_entries(
        self, params: PurchaseEntryFilterParams
    ) -> list[PurchaseEntrySummaryInDb]:
        results = await self.purchase_entries_ds.get_paginated_purchase_entries(
            branch_id=params.branchId,
            supplier_id=params.supplierId,
            doc_number=params.docNumber,
            supplier_doc_number=params.supplierDocNumber,
            payment_type=params.paymentType,
            status=params.status,
            start_date=params.startDate,
            end_date=params.endDate,
            offset=params.offset,
            limit=params.limit,
        )
        return [
            PurchaseEntrySummaryInDb.model_validate(result) for result in results
        ]

    async def get_purchase_entry_by_id(
        self,
        purchase_entry_id: str,
        branch_id: str,
        session: Any = None,
    ) -> PurchaseEntryInDb | None:
        result = await self.purchase_entries_ds.get_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
            session=session,
        )
        if result is None:
            return None
        return PurchaseEntryInDb.model_validate(result)

    async def get_purchase_entry_by_supplier_doc_number(
        self,
        supplier_id: str,
        supplier_doc_number: str,
        exclude_id: str | None = None,
        session: Any = None,
    ) -> PurchaseEntryInDb | None:
        result = (
            await self.purchase_entries_ds.get_purchase_entry_by_supplier_doc_number(
                supplier_id,
                supplier_doc_number,
                exclude_id=exclude_id,
                session=session,
            )
        )
        if result is None:
            return None
        return PurchaseEntryInDb.model_validate(result)

    async def create_purchase_entry_with_session(
        self,
        purchase_entry: dict[str, Any],
        session: Any,
    ) -> PurchaseEntryInDb:
        result = await self.purchase_entries_ds.create_purchase_entry_with_session(
            purchase_entry,
            session,
        )
        return PurchaseEntryInDb.model_validate(result)

    async def update_purchase_entry_by_id(
        self,
        purchase_entry_id: str,
        branch_id: str,
        data: dict[str, Any],
    ) -> PurchaseEntryInDb | None:
        result = await self.purchase_entries_ds.update_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
            data,
        )
        if result is None:
            return None
        return PurchaseEntryInDb.model_validate(result)

    async def soft_delete_purchase_entry_by_id(
        self,
        purchase_entry_id: str,
        branch_id: str,
        deleted_at: int,
    ) -> PurchaseEntryInDb | None:
        result = await self.purchase_entries_ds.soft_delete_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
            deleted_at,
        )
        if result is None:
            return None
        return PurchaseEntryInDb.model_validate(result)

    async def cancel_purchase_entry_by_id(
        self,
        purchase_entry_id: str,
        branch_id: str,
        cancelled_by: dict[str, Any],
        cancelled_at: int,
        reason: str,
    ) -> PurchaseEntryInDb | None:
        result = await self.purchase_entries_ds.cancel_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
            cancelled_by,
            cancelled_at,
            reason,
        )
        if result is None:
            return None
        return PurchaseEntryInDb.model_validate(result)

    async def mark_approved_with_session(
        self,
        purchase_entry_id: str,
        branch_id: str,
        update_fields: dict[str, Any],
        session: Any,
    ) -> bool:
        return await self.purchase_entries_ds.mark_approved_with_session(
            purchase_entry_id,
            branch_id,
            update_fields,
            session,
        )
