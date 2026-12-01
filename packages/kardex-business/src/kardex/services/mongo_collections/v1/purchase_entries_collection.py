from typing import Any

from pymongo import IndexModel, ReturnDocument

from kardex.services import BaseMongoCollection


class PurchaseEntriesCollection(BaseMongoCollection):
    collection_name = "PurchaseEntries"

    async def create_purchase_entry(self, purchase_entry: dict) -> None:
        collection = self._collection
        await collection.insert_one(purchase_entry)

    async def fetch_all_purchase_entries(self) -> list[dict[str, Any]]:
        collection = self._collection
        cursor = collection.find()
        result = await cursor.to_list(length=None)
        await cursor.close()
        return result

    async def fetch_purchase_entry_by_id(
        self, purchase_entry_id: str
    ) -> dict[str, Any] | None:
        collection = self._collection
        return await collection.find_one({"id": purchase_entry_id})

    async def update_purchase_entry_by_id(
        self, purchase_entry_id: str, purchase_entry: dict
    ) -> dict[str, Any] | None:
        collection = self._collection
        return await collection.find_one_and_update(
            {"id": purchase_entry_id},
            {"$set": purchase_entry},
            return_document=ReturnDocument.AFTER,
        )

    async def delete_purchase_entry_by_id(
        self, purchase_entry_id: str
    ) -> dict[str, Any] | None:
        collection = self._collection
        return await collection.find_one_and_delete({"id": purchase_entry_id})

    async def create_index(self) -> None:
        collection = self._collection
        await collection.create_indexes(
            [
                IndexModel([("id", 1)], unique=True),
            ]
        )
