from fastapi import APIRouter, Depends

from app_middleware import auth_middleware, require_settings_access
from kardex.repos.v1.bank_accounts import (
    BankAccountInDb,
    CreateBankAccount,
    UpdateBankAccount,
)
from responses.v1 import ListResponse

from .bank_accounts_controller import bank_accounts_controller

bank_accounts_router = APIRouter(
    tags=["bank_accountsV1"],
    dependencies=[Depends(auth_middleware)],
)


@bank_accounts_router.post(
    "",
    dependencies=[Depends(require_settings_access)],
)
async def create_bank_account(body: CreateBankAccount) -> BankAccountInDb:
    return await bank_accounts_controller.create_bank_account(body)


@bank_accounts_router.post(
    "/presets/{country_code}",
    dependencies=[Depends(require_settings_access)],
)
async def create_country_presets(
    country_code: str,
) -> ListResponse[BankAccountInDb]:
    return await bank_accounts_controller.create_country_presets(country_code)


@bank_accounts_router.get("")
async def get_all_bank_accounts(
    onlyActive: bool = False,
) -> ListResponse[BankAccountInDb]:
    return await bank_accounts_controller.get_all_bank_accounts(
        only_active=onlyActive
    )


@bank_accounts_router.get("/{bank_account_id}")
async def get_bank_account_by_id(bank_account_id: str) -> BankAccountInDb:
    return await bank_accounts_controller.get_bank_account_by_id(bank_account_id)


@bank_accounts_router.patch(
    "/{bank_account_id}",
    dependencies=[Depends(require_settings_access)],
)
async def update_bank_account_by_id(
    bank_account_id: str, body: UpdateBankAccount
) -> BankAccountInDb:
    return await bank_accounts_controller.update_bank_account_by_id(
        bank_account_id, body
    )


@bank_accounts_router.delete(
    "/{bank_account_id}",
    dependencies=[Depends(require_settings_access)],
)
async def delete_bank_account_by_id(bank_account_id: str) -> BankAccountInDb:
    return await bank_accounts_controller.delete_bank_account_by_id(bank_account_id)
