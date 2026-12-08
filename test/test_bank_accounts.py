from copy import deepcopy
from typing import Any

import pytest
from fastapi import HTTPException
from pydantic import BaseModel, ValidationError

from api.v1.bank_accounts import BankAccountsController, bank_accounts_router
from app_middleware import require_settings_access
from kardex.core.constants import (
    CENTRAL_AMERICA_BANKS,
    COUNTRY_BANK_PRESETS,
    get_bank_by_code,
    get_banks_by_country,
    get_preset_banks_by_country,
)
from kardex.core.policies.finance import BankAccountPolicy
from kardex.repos.v1.app_settings import BaseAppSetting, UpdateAppSetting
from kardex.repos.v1.bank_accounts import (
    BankAccountInDb,
    BankAccountSnapshot,
    BankAccountsDataSource,
    BankAccountsRepository,
    CreateBankAccount,
    UpdateBankAccount,
)
from kardex.repos.v1.bank_accounts.data import bank_accounts_datasource as ds_module
from kardex.tools.kardex_exceptions import InvalidOperation


class _FakeBankAccountsCollection:
    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []

    async def create_bank_account(self, bank_account: dict[str, Any]) -> None:
        self.docs.append(deepcopy(bank_account))

    async def fetch_all_bank_accounts(
        self, *, only_active: bool = False
    ) -> list[dict[str, Any]]:
        items = [
            deepcopy(doc)
            for doc in self.docs
            if not doc.get("isDeleted", False)
            and (not only_active or doc.get("isActive", True))
        ]
        items.sort(key=lambda d: d.get("accountName", ""))
        return items

    async def fetch_bank_account_by_id(
        self, bank_account_id: str, session: Any = None
    ) -> dict[str, Any] | None:
        for doc in self.docs:
            if doc.get("id") == bank_account_id and not doc.get("isDeleted", False):
                return deepcopy(doc)
        return None

    async def update_bank_account_by_id(
        self,
        bank_account_id: str,
        bank_account: dict[str, Any],
        session: Any = None,
    ) -> dict[str, Any] | None:
        for doc in self.docs:
            if doc.get("id") == bank_account_id and not doc.get("isDeleted", False):
                doc.update(deepcopy(bank_account))
                return deepcopy(doc)
        return None

    async def soft_delete_bank_account_by_id(
        self,
        bank_account_id: str,
        updated_at: int,
        session: Any = None,
    ) -> dict[str, Any] | None:
        for doc in self.docs:
            if doc.get("id") == bank_account_id and not doc.get("isDeleted", False):
                doc["isDeleted"] = True
                doc["isActive"] = False
                doc["updatedAt"] = updated_at
                return deepcopy(doc)
        return None


class _MixedPartModel(BaseModel):
    paymentType: str
    amount: int
    bankAccountId: str | None = None


def test_app_settings_use_bank_accounts_defaults() -> None:
    base = BaseAppSetting()
    assert base.useBankAccounts is False

    upd = UpdateAppSetting(useBankAccounts=True)
    assert upd.useBankAccounts is True


def test_central_america_banks_catalog_icons_and_presets() -> None:
    hn_bac = get_bank_by_code("HN_BAC")
    assert hn_bac is not None
    assert hn_bac.countryCode == "HN"
    assert hn_bac.iconAsset == "assets/images/banks/bac.png"
    assert get_bank_by_code("hn_bac") == hn_bac

    gt_bi = get_bank_by_code("GT_INDUSTRIAL")
    assert gt_bi is not None
    assert gt_bi.iconAsset == "assets/images/banks/bi.png"

    pa_gyt = get_bank_by_code("PA_GYT")
    assert pa_gyt is not None
    assert pa_gyt.iconAsset == "assets/images/banks/gt_continental.png"

    hn_ficensa = get_bank_by_code("HN_FICENSA")
    assert hn_ficensa is not None
    assert hn_ficensa.iconAsset is None

    other = get_bank_by_code("OTHER")
    assert other is not None
    assert other.countryCode == ""
    assert other.iconAsset is None

    assert get_bank_by_code("NON_EXISTENT") is None

    hn_banks = get_banks_by_country("HN")
    assert len(hn_banks) == 16
    assert all(b.countryCode == "HN" for b in hn_banks)

    hn_with_other = get_banks_by_country("hn", include_other=True)
    assert len(hn_with_other) == 17
    assert hn_with_other[-1].code == "OTHER"

    # Todos los códigos de COUNTRY_BANK_PRESETS existen en el catálogo y su shortName <= 24
    for country_code, expected_codes in COUNTRY_BANK_PRESETS.items():
        preset_entries = get_preset_banks_by_country(country_code.lower())
        assert tuple(entry.code for entry in preset_entries) == expected_codes
        assert all(entry in CENTRAL_AMERICA_BANKS for entry in preset_entries)
        assert all(len(entry.shortName) <= 24 for entry in preset_entries)


def test_bank_account_policy_requires_and_validate_payment() -> None:
    assert BankAccountPolicy.requires_bank_account(False, "transfer") is False
    assert BankAccountPolicy.requires_bank_account(False, "card") is False
    assert BankAccountPolicy.requires_bank_account(True, "cash") is False
    assert BankAccountPolicy.requires_bank_account(True, "credit") is False
    assert BankAccountPolicy.requires_bank_account(True, "mixed") is False
    assert BankAccountPolicy.requires_bank_account(True, "transfer") is True
    assert BankAccountPolicy.requires_bank_account(True, "card") is True

    assert BankAccountPolicy.validate_payment_bank_account(True, "cash", "ba_1") is None
    assert (
        BankAccountPolicy.validate_payment_bank_account(True, "credit", "ba_1") is None
    )

    with pytest.raises(InvalidOperation):
        BankAccountPolicy.validate_payment_bank_account(True, "transfer", None)
    with pytest.raises(InvalidOperation):
        BankAccountPolicy.validate_payment_bank_account(True, "card", "   ")

    assert (
        BankAccountPolicy.validate_payment_bank_account(True, "transfer", "  ba_1  ")
        == "ba_1"
    )
    assert (
        BankAccountPolicy.validate_payment_bank_account(False, "transfer", None) is None
    )


def test_bank_account_policy_validate_mixed_payment_parts() -> None:
    parts = [
        _MixedPartModel(paymentType="cash", amount=500, bankAccountId="ba_ignored"),
        _MixedPartModel(paymentType="transfer", amount=1000, bankAccountId=" ba_1 "),
        {"paymentType": "card", "amount": 500, "bankAccountId": "ba_2"},
    ]
    validated = BankAccountPolicy.validate_mixed_payment_bank_accounts(True, parts)
    assert validated[0].bankAccountId is None
    assert validated[1].bankAccountId == "ba_1"
    assert validated[2]["bankAccountId"] == "ba_2"

    with pytest.raises(InvalidOperation):
        BankAccountPolicy.validate_mixed_payment_bank_accounts(
            True,
            [_MixedPartModel(paymentType="card", amount=500, bankAccountId=None)],
        )


def test_bank_account_policy_validate_fields_uppercase_and_optional_holder() -> None:
    cleaned = BankAccountPolicy.validate_bank_account_fields(
        "  hn_bac ",
        " BAC Credomatic Honduras ",
        " BAC POS ",
        "   ",
    )
    assert cleaned == (
        "HN_BAC",
        "BAC Credomatic Honduras",
        "BAC POS",
        "",
    )

    with pytest.raises(InvalidOperation):
        BankAccountPolicy.validate_bank_account_fields(
            "   ", "BAC", "BAC POS", "Titular"
        )

    with pytest.raises(InvalidOperation):
        BankAccountPolicy.validate_bank_account_fields(
            "HN_BAC", "BAC", "A" * 25, "Titular"
        )
    with pytest.raises(InvalidOperation):
        BankAccountPolicy.validate_bank_account_fields(
            "HN_BAC", "BAC", "BAC POS", "T" * 65
        )
    with pytest.raises(InvalidOperation):
        BankAccountPolicy.validate_bank_account_fields(
            "HN_BAC", "BAC", "BAC POS", "Titular", "1" * 33
        )

    with pytest.raises(ValidationError):
        CreateBankAccount(
            bankCode="HN_BAC",
            bankName="BAC",
            accountName="A" * 25,
        )
    with pytest.raises(ValidationError):
        CreateBankAccount(
            bankCode="HN_BAC",
            bankName="BAC",
            accountName="BAC POS",
            holderName="T" * 65,
        )
    with pytest.raises(ValidationError):
        CreateBankAccount(
            bankCode="HN_BAC",
            bankName="BAC",
            accountName="BAC POS",
            accountNumber="1" * 33,
        )
    with pytest.raises(ValidationError):
        UpdateBankAccount(accountName="A" * 25)
    with pytest.raises(ValidationError):
        UpdateBankAccount(holderName="T" * 65)
    with pytest.raises(ValidationError):
        UpdateBankAccount(accountNumber="1" * 33)


@pytest.mark.asyncio
async def test_bank_accounts_crud_and_soft_delete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_collection = _FakeBankAccountsCollection()
    monkeypatch.setattr(
        ds_module.BankAccountsCollection,
        "get_instance",
        lambda: fake_collection,
    )

    repo = BankAccountsRepository(BankAccountsDataSource())
    controller = BankAccountsController(repo)

    created_a = await controller.create_bank_account(
        CreateBankAccount(
            bankCode=" hn_bac ",
            bankName=" BAC Credomatic Honduras ",
            countryCode=" HN ",
            accountName=" BAC Ventas POS ",
            holderName="   ",
            accountNumber=" 741234567 ",
            isActive=True,
        )
    )
    assert isinstance(created_a, BankAccountInDb)
    assert created_a.bankCode == "HN_BAC"
    assert created_a.accountName == "BAC Ventas POS"
    assert created_a.holderName == ""
    assert created_a.accountNumber == "741234567"
    assert created_a.isActive is True
    assert created_a.isDeleted is False

    created_b = await controller.create_bank_account(
        CreateBankAccount(
            bankCode="other",
            bankName="Cooperativa Local",
            countryCode="",
            accountName="Ahorro Reserva",
            isActive=False,
        )
    )
    assert created_b.bankCode == "OTHER"
    assert created_b.holderName == ""

    all_accounts = await controller.get_all_bank_accounts(only_active=False)
    assert all_accounts.count == 2
    assert [a.accountName for a in all_accounts.data] == [
        "Ahorro Reserva",
        "BAC Ventas POS",
    ]

    active_accounts = await controller.get_all_bank_accounts(only_active=True)
    assert active_accounts.count == 1
    assert active_accounts.data[0].id == created_a.id

    fetched = await controller.get_bank_account_by_id(created_a.id)
    assert fetched.id == created_a.id

    updated = await controller.update_bank_account_by_id(
        created_a.id,
        UpdateBankAccount(
            bankCode=" hn_ficohsa ",
            accountName="  BAC Caja Principal  ",
            holderName="",
            isActive=False,
        ),
    )
    assert updated.bankCode == "HN_FICOHSA"
    assert updated.accountName == "BAC Caja Principal"
    assert updated.holderName == ""
    assert updated.isActive is False
    assert updated.updatedAt is not None

    with pytest.raises(InvalidOperation):
        await controller.update_bank_account_by_id(
            created_a.id,
            UpdateBankAccount(accountName="   "),
        )

    deleted = await controller.delete_bank_account_by_id(created_a.id)
    assert deleted.isDeleted is True
    assert deleted.isActive is False

    remaining = await controller.get_all_bank_accounts(only_active=False)
    assert remaining.count == 1
    assert remaining.data[0].id == created_b.id

    with pytest.raises(HTTPException) as exc_info:
        await controller.get_bank_account_by_id(created_a.id)
    assert exc_info.value.status_code == 404

    snapshot = BankAccountSnapshot(
        id=created_b.id,
        bankCode=created_b.bankCode,
        bankName=created_b.bankName,
        accountName=created_b.accountName,
        holderName=created_b.holderName,
        accountNumber=created_b.accountNumber,
    )
    assert snapshot.id == created_b.id


@pytest.mark.asyncio
async def test_bank_accounts_create_country_presets_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_collection = _FakeBankAccountsCollection()
    monkeypatch.setattr(
        ds_module.BankAccountsCollection,
        "get_instance",
        lambda: fake_collection,
    )

    repo = BankAccountsRepository(BankAccountsDataSource())
    controller = BankAccountsController(repo)

    # Pre-crear uno de los bancos de HN en minúsculas para probar deduplicación
    await controller.create_bank_account(
        CreateBankAccount(
            bankCode="hn_bac",
            bankName="BAC Credomatic Honduras",
            countryCode="HN",
            accountName="BAC Personalizado",
        )
    )

    first_run = await controller.create_country_presets("hn")
    expected_hn_codes = COUNTRY_BANK_PRESETS["HN"]
    assert first_run.count == len(expected_hn_codes) - 1
    assert all(acc.bankCode != "HN_BAC" for acc in first_run.data)
    assert all(acc.holderName == "" and acc.accountNumber == "" for acc in first_run.data)

    # Segunda ejecución es completamente idempotente
    second_run = await controller.create_country_presets("HN")
    assert second_run.count == 0
    assert second_run.data == []

    all_accounts = await controller.get_all_bank_accounts(only_active=False)
    assert all_accounts.count == len(expected_hn_codes)

    with pytest.raises(InvalidOperation):
        await controller.create_country_presets("XX")


def test_bank_accounts_router_permissions() -> None:
    route_deps: dict[tuple[str, str], list[Any]] = {}
    for route in bank_accounts_router.routes:
        methods = getattr(route, "methods", set())
        path = getattr(route, "path", "")
        deps = [dep.dependency for dep in getattr(route, "dependencies", [])]
        for method in methods:
            route_deps[(method, path)] = deps

    assert require_settings_access not in route_deps[("GET", "")]
    assert require_settings_access not in route_deps[("GET", "/{bank_account_id}")]
    assert require_settings_access in route_deps[("POST", "")]
    assert require_settings_access in route_deps[("POST", "/presets/{country_code}")]
    assert require_settings_access in route_deps[("PATCH", "/{bank_account_id}")]
    assert require_settings_access in route_deps[("DELETE", "/{bank_account_id}")]
