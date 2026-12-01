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

    async def get_all_purchase_entries(self) -> list[dict[str, Any]]:
        return await self.collection.fetch_all_purchase_entries()
