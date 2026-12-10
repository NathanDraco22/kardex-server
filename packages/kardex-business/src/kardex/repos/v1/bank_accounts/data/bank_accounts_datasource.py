from typing import Any

from kardex.services.mongo_collections.v1 import BankAccountsCollection


class BankAccountsDataSource:
    async def create_bank_account(
        self, bank_account: dict[str, Any]
    ) -> dict[str, Any]:
        collection = BankAccountsCollection.get_instance()
        await collection.create_bank_account(bank_account)
        return bank_account

    async def get_all_bank_accounts(
        self, *, only_active: bool = False
    ) -> list[dict[str, Any]]:
        collection = BankAccountsCollection.get_instance()
        return await collection.fetch_all_bank_accounts(only_active=only_active)

    async def get_bank_account_by_id(
        self, bank_account_id: str
    ) -> dict[str, Any] | None:
        collection = BankAccountsCollection.get_instance()
        return await collection.fetch_bank_account_by_id(bank_account_id)

    async def update_bank_account_by_id(
        self, bank_account_id: str, bank_account: dict[str, Any]
    ) -> dict[str, Any] | None:
        collection = BankAccountsCollection.get_instance()
        return await collection.update_bank_account_by_id(
            bank_account_id, bank_account
        )

    async def delete_bank_account_by_id(
        self, bank_account_id: str, updated_at: int
    ) -> dict[str, Any] | None:
        collection = BankAccountsCollection.get_instance()
        return await collection.soft_delete_bank_account_by_id(
            bank_account_id, updated_at
        )
