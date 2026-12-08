from fastapi import HTTPException, status

from kardex.repos.v1.bank_accounts import (
    BankAccountInDb,
    BankAccountsRepository,
    CreateBankAccount,
    UpdateBankAccount,
)
from responses.v1 import ListResponse


class BankAccountsController:
    def __init__(self, bank_accounts_repo: BankAccountsRepository) -> None:
        self.bank_accounts_repo = bank_accounts_repo

    async def create_bank_account(self, body: CreateBankAccount) -> BankAccountInDb:
        return await self.bank_accounts_repo.create_bank_account(body)

    async def create_country_presets(
        self, country_code: str
    ) -> ListResponse[BankAccountInDb]:
        created = await self.bank_accounts_repo.create_country_presets(country_code)
        return ListResponse(
            count=len(created),
            data=created,
        )

    async def get_all_bank_accounts(
        self, *, only_active: bool = False
    ) -> ListResponse[BankAccountInDb]:
        bank_accounts = await self.bank_accounts_repo.get_all_bank_accounts(
            only_active=only_active
        )
        return ListResponse(
            count=len(bank_accounts),
            data=bank_accounts,
        )

    async def get_bank_account_by_id(self, bank_account_id: str) -> BankAccountInDb:
        bank_account = await self.bank_accounts_repo.get_bank_account_by_id(
            bank_account_id
        )
        if bank_account is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="BankAccount not found",
            )
        return bank_account

    async def update_bank_account_by_id(
        self, bank_account_id: str, body: UpdateBankAccount
    ) -> BankAccountInDb:
        updated_bank_account = (
            await self.bank_accounts_repo.update_bank_account_by_id(
                bank_account_id, body
            )
        )
        if updated_bank_account is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="BankAccount not found",
            )
        return updated_bank_account

    async def delete_bank_account_by_id(
        self, bank_account_id: str
    ) -> BankAccountInDb:
        deleted_bank_account = (
            await self.bank_accounts_repo.delete_bank_account_by_id(bank_account_id)
        )
        if deleted_bank_account is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="BankAccount not found",
            )
        return deleted_bank_account


bank_accounts_controller = BankAccountsController(
    bank_accounts_repo=BankAccountsRepository.get_instance(),
)
