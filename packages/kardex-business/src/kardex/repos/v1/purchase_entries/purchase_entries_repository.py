from .data.purchase_entries_datasource import PurchaseEntriesDataSource
from .models.purchase_entry_model import (
    CreatePurchaseEntry,
    PurchaseEntryInDb,
    UpdatePurchaseEntry,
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

    async def create_purchase_entry(
        self, create_purchase_entry: CreatePurchaseEntry
    ) -> PurchaseEntryInDb:
        raise NotImplementedError()

    async def update_purchase_entry_by_id(
        self, purchase_entry_id: str, purchase_entry: UpdatePurchaseEntry
    ) -> PurchaseEntryInDb | None:
        raise NotImplementedError()

    async def get_purchase_entry_by_id(
        self, purchase_entry_id: str
    ) -> PurchaseEntryInDb | None:
        raise NotImplementedError()

    async def delete_purchase_entry_by_id(
        self, purchase_entry_id: str
    ) -> PurchaseEntryInDb | None:
        raise NotImplementedError()
