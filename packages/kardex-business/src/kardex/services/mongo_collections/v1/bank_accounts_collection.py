from typing import Any

from pymongo import IndexModel, ReturnDocument

from kardex.services import BaseMongoCollection


class BankAccountsCollection(BaseMongoCollection):
    collection_name = "BankAccounts"

    async def create_bank_account(self, bank_account: dict[str, Any]) -> None:
        collection = self._collection
        await collection.insert_one(bank_account)

    async def fetch_all_bank_accounts(
        self, *, only_active: bool = False
    ) -> list[dict[str, Any]]:
        collection = self._collection
        query: dict[str, Any] = {"isDeleted": False}
        if only_active:
            query["isActive"] = True

        cursor = collection.find(query).sort("accountName", 1)
        result = await cursor.to_list(length=None)
        await cursor.close()
        return result

    async def fetch_bank_account_by_id(
        self, bank_account_id: str, session: Any = None
    ) -> dict[str, Any] | None:
        collection = self._collection
        return await collection.find_one(
            {"id": bank_account_id, "isDeleted": False},
            session=session,
        )

    async def update_bank_account_by_id(
        self,
        bank_account_id: str,
        bank_account: dict[str, Any],
        session: Any = None,
    ) -> dict[str, Any] | None:
        collection = self._collection
        return await collection.find_one_and_update(
            {"id": bank_account_id, "isDeleted": False},
            {"$set": bank_account},
            session=session,
            return_document=ReturnDocument.AFTER,
        )

    async def soft_delete_bank_account_by_id(
        self,
        bank_account_id: str,
        updated_at: int,
        session: Any = None,
    ) -> dict[str, Any] | None:
        collection = self._collection
        return await collection.find_one_and_update(
            {"id": bank_account_id, "isDeleted": False},
            {
                "$set": {
                    "isDeleted": True,
                    "isActive": False,
                    "updatedAt": updated_at,
                }
            },
            session=session,
            return_document=ReturnDocument.AFTER,
        )

    async def create_indexes(self) -> None:
        collection = self._collection
        await collection.create_indexes(
            [
                IndexModel([("id", 1)], unique=True),
                IndexModel([("isDeleted", 1), ("isActive", 1), ("accountName", 1)]),
            ]
        )
