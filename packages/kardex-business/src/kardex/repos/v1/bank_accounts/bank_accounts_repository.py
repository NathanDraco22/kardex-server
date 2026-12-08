from kardex.core.constants import (
    COUNTRY_BANK_PRESETS,
    get_preset_banks_by_country,
)
from kardex.core.policies.finance import BankAccountPolicy
from kardex.tools import TimeTools, UuidTool
from kardex.tools.kardex_exceptions import InvalidOperation

from .data.bank_accounts_datasource import BankAccountsDataSource
from .models.bank_account_model import (
    BankAccountInDb,
    CreateBankAccount,
    UpdateBankAccount,
)


class BankAccountsRepository:
    _instance: "BankAccountsRepository | None" = None

    def __init__(self, bank_accounts_ds: BankAccountsDataSource) -> None:
        self.bank_accounts_ds = bank_accounts_ds

    @classmethod
    def get_instance(cls) -> "BankAccountsRepository":
        if cls._instance is None:
            cls._instance = cls(BankAccountsDataSource())
        return cls._instance

    async def create_bank_account(
        self, create_bank_account: CreateBankAccount
    ) -> BankAccountInDb:
        bank_code, bank_name, account_name, holder_name = (
            BankAccountPolicy.validate_bank_account_fields(
                create_bank_account.bankCode,
                create_bank_account.bankName,
                create_bank_account.accountName,
                create_bank_account.holderName,
                create_bank_account.accountNumber,
            )
        )

        new_bank_account = BankAccountInDb(
            id=UuidTool.generate_uuid(),
            bankCode=bank_code,
            bankName=bank_name,
            countryCode=create_bank_account.countryCode.strip(),
            accountName=account_name,
            holderName=holder_name,
            accountNumber=create_bank_account.accountNumber.strip(),
            isActive=create_bank_account.isActive,
            isDeleted=False,
            createdAt=TimeTools.get_now_in_milliseconds(),
        )

        result = await self.bank_accounts_ds.create_bank_account(
            new_bank_account.model_dump()
        )
        return BankAccountInDb.model_validate(result)

    async def get_all_bank_accounts(
        self, *, only_active: bool = False
    ) -> list[BankAccountInDb]:
        results = await self.bank_accounts_ds.get_all_bank_accounts(
            only_active=only_active
        )
        return [BankAccountInDb.model_validate(result) for result in results]

    async def get_bank_account_by_id(
        self, bank_account_id: str
    ) -> BankAccountInDb | None:
        result = await self.bank_accounts_ds.get_bank_account_by_id(bank_account_id)
        if result is None:
            return None
        return BankAccountInDb.model_validate(result)

    async def update_bank_account_by_id(
        self, bank_account_id: str, bank_account: UpdateBankAccount
    ) -> BankAccountInDb | None:
        existing = await self.bank_accounts_ds.get_bank_account_by_id(bank_account_id)
        if existing is None:
            return None

        update_data = bank_account.model_dump(exclude_unset=True)

        merged_code = (
            update_data["bankCode"]
            if "bankCode" in update_data
            else existing.get("bankCode", "")
        )
        merged_bank_name = (
            update_data["bankName"]
            if "bankName" in update_data
            else existing.get("bankName", "")
        )
        merged_account_name = (
            update_data["accountName"]
            if "accountName" in update_data
            else existing.get("accountName", "")
        )
        merged_holder_name = (
            update_data["holderName"]
            if "holderName" in update_data and update_data["holderName"] is not None
            else existing.get("holderName", "")
        )
        merged_account_number = (
            update_data["accountNumber"]
            if "accountNumber" in update_data
            and update_data["accountNumber"] is not None
            else existing.get("accountNumber", "")
        )

        clean_code, clean_bank_name, clean_account_name, clean_holder_name = (
            BankAccountPolicy.validate_bank_account_fields(
                merged_code,
                merged_bank_name,
                merged_account_name,
                merged_holder_name,
                merged_account_number,
            )
        )

        if "bankCode" in update_data:
            update_data["bankCode"] = clean_code
        if "bankName" in update_data:
            update_data["bankName"] = clean_bank_name
        if "accountName" in update_data:
            update_data["accountName"] = clean_account_name
        if "holderName" in update_data:
            update_data["holderName"] = clean_holder_name
        if "countryCode" in update_data and update_data["countryCode"] is not None:
            update_data["countryCode"] = update_data["countryCode"].strip().upper()
        if "accountNumber" in update_data and update_data["accountNumber"] is not None:
            update_data["accountNumber"] = update_data["accountNumber"].strip()

        update_data["updatedAt"] = TimeTools.get_now_in_milliseconds()

        result = await self.bank_accounts_ds.update_bank_account_by_id(
            bank_account_id, update_data
        )
        if result is None:
            return None
        return BankAccountInDb.model_validate(result)

    async def create_country_presets(
        self, country_code: str
    ) -> list[BankAccountInDb]:
        normalized_country = country_code.strip().upper()
        if normalized_country not in COUNTRY_BANK_PRESETS:
            raise InvalidOperation(
                f"Código de país inválido para presets bancarios: '{country_code}'"
            )

        existing = await self.get_all_bank_accounts(only_active=False)
        existing_codes = {acc.bankCode.strip().upper() for acc in existing}

        created: list[BankAccountInDb] = []
        for bank in get_preset_banks_by_country(normalized_country):
            if bank.code.upper() in existing_codes:
                continue
            account = await self.create_bank_account(
                CreateBankAccount(
                    bankCode=bank.code,
                    bankName=bank.name,
                    countryCode=bank.countryCode,
                    accountName=bank.shortName,
                    holderName="",
                    accountNumber="",
                    isActive=True,
                )
            )
            created.append(account)
            existing_codes.add(bank.code.upper())

        return created

    async def delete_bank_account_by_id(
        self, bank_account_id: str
    ) -> BankAccountInDb | None:
        result = await self.bank_accounts_ds.delete_bank_account_by_id(
            bank_account_id, TimeTools.get_now_in_milliseconds()
        )
        if result is None:
            return None
        return BankAccountInDb.model_validate(result)
