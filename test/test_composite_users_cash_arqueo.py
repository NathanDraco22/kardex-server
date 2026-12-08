from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.api.v1.composite.composite_controller import CompositeController
from app.api.v1.composite.composite_router import (
    composite_router,
    get_users_cash_arqueo,
    parse_user_ids,
)
from app_middleware.depends.auth_middleware import auth_middleware
from kardex.repos.v1.app_settings import AppSettingInDb


def _build_controller(*, use_bank_accounts: bool = False) -> CompositeController:
    app_settings_tool = MagicMock()
    app_settings_tool.get_current_app_settings = AsyncMock(
        return_value=AppSettingInDb(
            id="Default",
            createdAt=0,
            useBankAccounts=use_bank_accounts,
        )
    )
    return CompositeController(
        invoices_repo=MagicMock(),
        devolutions_repo=MagicMock(),
        credit_notes_repo=MagicMock(),
        receipts_repo=MagicMock(),
        shift_cash_movements_repo=MagicMock(),
        app_settings_tool=app_settings_tool,
    )


def _repo(controller: CompositeController, name: str) -> Any:
    return getattr(controller, name)


@pytest.mark.asyncio
async def test_users_cash_arqueo_combines_rows_and_zero_fills_missing_users() -> None:
    controller = _build_controller()
    invoices_repo = _repo(controller, "invoices_repo")
    receipts_repo = _repo(controller, "receipts_repo")
    movements_repo = _repo(controller, "shift_cash_movements_repo")
    devolutions_repo = _repo(controller, "devolutions_repo")
    credit_notes_repo = _repo(controller, "credit_notes_repo")

    invoices_repo.get_payment_totals_by_users_and_date = AsyncMock(
        return_value=[
            {"userId": "u-1", "paymentType": "cash", "total": 1_000, "count": 1},
            {"userId": "u-1", "paymentType": "card", "total": 2_500, "count": 2},
            {"userId": "u-1", "paymentType": "transfer", "total": 1_800, "count": 1},
            {"userId": "u-1", "paymentType": "credit", "total": 3_500, "count": 3},
            {"_id": {"userId": "u-2", "paymentType": "cash"}, "total": 2_000, "count": 2},
            {"_id": {"userId": "u-2", "paymentType": "card"}, "total": 500, "count": 1},
        ]
    )
    receipts_repo.get_cash_totals_by_users_and_date = AsyncMock(
        return_value=[{"userId": "u-1", "total": 300, "count": 1}]
    )
    receipts_repo.get_mixed_card_transfer_totals_by_users_and_date = AsyncMock(
        return_value=[
            {"userId": "u-2", "paymentMethod": "transfer", "total": 600, "count": 1}
        ]
    )
    movements_repo.get_type_totals_by_users_and_date = AsyncMock(
        return_value=[
            {
                "_id": {"userId": "u-1", "type": "in"},
                "total": 400,
                "count": 1,
            },
            {
                "userId": "u-1",
                "type": "in",
                "isOpeningBalance": True,
                "total": 5_000,
                "count": 1,
            },
            {"userId": "u-1", "type": "out", "total": 100, "count": 1},
            {"userId": "u-2", "type": "in", "total": 50, "count": 1},
            {
                "_id": {"userId": "u-2", "type": "in", "isOpeningBalance": True},
                "total": 200,
                "count": 1,
            },
        ]
    )
    devolutions_repo.get_confirmed_totals_by_users_and_date = AsyncMock(
        return_value=[{"userId": "u-1", "total": 200, "count": 1}]
    )
    credit_notes_repo.get_amount_totals_by_users_and_date = AsyncMock(
        return_value=[{"userId": "u-1", "total": 100, "count": 1}]
    )
    invoices_repo.get_card_transfer_bank_breakdown_by_users_and_date = AsyncMock(
        return_value=[]
    )
    receipts_repo.get_card_transfer_bank_breakdown_by_users_and_date = AsyncMock(
        return_value=[]
    )

    result = await controller.get_users_cash_arqueo(
        branch_id="branch-1",
        start_date=1_700_000_000_000,
        end_date=1_700_086_400_000,
        user_ids=["u-1", "u-2", "u-3"],
    )

    assert result.branchId == "branch-1"
    assert [user.userId for user in result.users] == ["u-1", "u-2", "u-3"]

    first = result.users[0]
    assert first.cashInvoicesTotal == 1_000
    assert first.cashInvoicesCount == 1
    assert first.cardInvoicesTotal == 2_500
    assert first.cardInvoicesCount == 2
    assert first.transferInvoicesTotal == 1_800
    assert first.transferInvoicesCount == 1
    assert first.creditInvoicesTotal == 3_500
    assert first.creditInvoicesCount == 3
    assert first.cashReceiptsTotal == 300
    assert first.cashReceiptsCount == 1
    assert first.cashInMovementsTotal == 5_400
    assert first.cashInMovementsCount == 2
    assert first.cashOutMovementsTotal == 100
    assert first.cashOutMovementsCount == 1
    assert first.initialBalanceTotal == 5_000
    assert first.initialBalanceCount == 1
    assert first.devolutionTotal == 200
    assert first.devolutionCount == 1
    assert first.creditNoteTotal == 100
    assert first.creditNoteCount == 1

    second = result.users[1]
    assert second.cashInvoicesTotal == 2_000
    assert second.cashInvoicesCount == 2
    assert second.cardInvoicesTotal == 500
    assert second.cardInvoicesCount == 1
    assert second.transferInvoicesTotal == 600
    assert second.transferInvoicesCount == 1
    assert second.creditInvoicesTotal == 0
    assert second.creditInvoicesCount == 0
    assert second.cashInMovementsTotal == 250
    assert second.cashInMovementsCount == 2
    assert second.initialBalanceTotal == 200
    assert second.initialBalanceCount == 1

    third = result.users[2]
    assert third.cashInvoicesTotal == 0
    assert third.cardInvoicesTotal == 0
    assert third.transferInvoicesTotal == 0
    assert third.creditInvoicesTotal == 0
    assert third.cashReceiptsTotal == 0
    assert third.cashInMovementsTotal == 0
    assert third.cashOutMovementsTotal == 0
    assert third.initialBalanceTotal == 0
    assert third.initialBalanceCount == 0
    assert third.devolutionTotal == 0
    assert third.creditNoteTotal == 0

    for repo_method in [
        invoices_repo.get_payment_totals_by_users_and_date,
        receipts_repo.get_cash_totals_by_users_and_date,
        movements_repo.get_type_totals_by_users_and_date,
        devolutions_repo.get_confirmed_totals_by_users_and_date,
        credit_notes_repo.get_amount_totals_by_users_and_date,
    ]:
        repo_method.assert_awaited_once_with(
            "branch-1",
            ["u-1", "u-2", "u-3"],
            1_700_000_000_000,
            1_700_086_400_000,
        )


def test_parse_user_ids_trims_deduplicates_and_rejects_empty() -> None:
    assert parse_user_ids(" u-1, u-2 ,u-1, , ") == ["u-1", "u-2"]
    assert parse_user_ids(" , ,, ") == []


@pytest.mark.asyncio
async def test_users_cash_arqueo_endpoint_rejects_empty_user_ids() -> None:
    with pytest.raises(HTTPException) as exc:
        await get_users_cash_arqueo(
            branch_id="branch-1",
            start_date=1,
            end_date=2,
            user_ids=" , , ",
        )

    assert exc.value.status_code == 422


def test_composite_router_requires_authentication() -> None:
    dependencies = [
        getattr(dependency, "dependency", None)
        for dependency in composite_router.dependencies
    ]

    assert auth_middleware in dependencies


@pytest.mark.asyncio
async def test_users_cash_arqueo_bank_breakdown_use_bank_accounts_true() -> None:
    controller = _build_controller(use_bank_accounts=True)
    invoices_repo = _repo(controller, "invoices_repo")
    receipts_repo = _repo(controller, "receipts_repo")
    movements_repo = _repo(controller, "shift_cash_movements_repo")
    devolutions_repo = _repo(controller, "devolutions_repo")
    credit_notes_repo = _repo(controller, "credit_notes_repo")

    invoices_repo.get_payment_totals_by_users_and_date = AsyncMock(return_value=[])
    receipts_repo.get_cash_totals_by_users_and_date = AsyncMock(return_value=[])
    receipts_repo.get_mixed_card_transfer_totals_by_users_and_date = AsyncMock(
        return_value=[]
    )
    movements_repo.get_type_totals_by_users_and_date = AsyncMock(return_value=[])
    devolutions_repo.get_confirmed_totals_by_users_and_date = AsyncMock(return_value=[])
    credit_notes_repo.get_amount_totals_by_users_and_date = AsyncMock(return_value=[])

    invoices_repo.get_card_transfer_bank_breakdown_by_users_and_date = AsyncMock(
        return_value=[
            {
                "userId": "u-1",
                "method": "card",
                "bankAccountId": "ba-bac",
                "bankCode": "HN_BAC",
                "bankName": "BAC Credomatic Honduras",
                "accountName": "BAC POS",
                "bankReference": "IGN",
                "total": 3_000,
                "count": 2,
            },
            # Documento histórico sin snapshot -> fallback a bankReference
            {
                "userId": "u-1",
                "method": "card",
                "bankAccountId": None,
                "bankCode": None,
                "bankName": None,
                "accountName": None,
                "bankReference": "Ficohsa - 4455",
                "total": 1_200,
                "count": 1,
            },
            {
                "userId": "u-1",
                "method": "transfer",
                "bankAccountId": "ba-other",
                "bankCode": "OTHER",
                "bankName": "Cooperativa Sagrada Familia",
                "accountName": "Cooperativa Sagrada Familia",
                "bankReference": "",
                "total": 2_000,
                "count": 1,
            },
        ]
    )
    receipts_repo.get_card_transfer_bank_breakdown_by_users_and_date = AsyncMock(
        return_value=[
            # Se combina con la factura en ba-bac
            {
                "userId": "u-1",
                "method": "card",
                "bankAccountId": "ba-bac",
                "bankCode": "HN_BAC",
                "bankName": "BAC Credomatic Honduras",
                "accountName": "BAC POS",
                "bankReference": "",
                "total": 1_000,
                "count": 1,
            },
            {
                "userId": "u-1",
                "method": "transfer",
                "bankAccountId": None,
                "bankCode": None,
                "bankName": None,
                "accountName": None,
                "bankReference": "123456",
                "total": 5_000,
                "count": 1,
            },
        ]
    )

    result = await controller.get_users_cash_arqueo(
        branch_id="branch-1",
        start_date=1,
        end_date=2,
        user_ids=["u-1"],
    )

    user = result.users[0]
    assert len(user.cardByBank) == 2
    assert user.cardByBank[0].bankAccountId == "ba-bac"
    assert user.cardByBank[0].bankCode == "HN_BAC"
    assert user.cardByBank[0].label == "BAC Credomatic — BAC POS"
    assert user.cardByBank[0].total == 4_000
    assert user.cardByBank[0].count == 3

    assert user.cardByBank[1].bankAccountId is None
    assert user.cardByBank[1].bankCode is None
    assert user.cardByBank[1].label == "FICOHSA"
    assert user.cardByBank[1].total == 1_200
    assert user.cardByBank[1].count == 1

    assert len(user.transferByBank) == 2
    assert user.transferByBank[0].bankAccountId == "ba-other"
    assert user.transferByBank[0].bankCode == "OTHER"
    assert user.transferByBank[0].label == "Cooperativa Sagrada Familia"
    assert user.transferByBank[0].total == 2_000

    # Aunque "Sin especificar" tenga mayor monto (5_000 > 2_000), queda relegado al final
    assert user.transferByBank[1].bankAccountId is None
    assert user.transferByBank[1].label == "Sin especificar"
    assert user.transferByBank[1].total == 5_000


@pytest.mark.asyncio
async def test_users_cash_arqueo_bank_breakdown_use_bank_accounts_false() -> None:
    controller = _build_controller(use_bank_accounts=False)
    invoices_repo = _repo(controller, "invoices_repo")
    receipts_repo = _repo(controller, "receipts_repo")
    movements_repo = _repo(controller, "shift_cash_movements_repo")
    devolutions_repo = _repo(controller, "devolutions_repo")
    credit_notes_repo = _repo(controller, "credit_notes_repo")

    invoices_repo.get_payment_totals_by_users_and_date = AsyncMock(return_value=[])
    receipts_repo.get_cash_totals_by_users_and_date = AsyncMock(return_value=[])
    receipts_repo.get_mixed_card_transfer_totals_by_users_and_date = AsyncMock(
        return_value=[]
    )
    movements_repo.get_type_totals_by_users_and_date = AsyncMock(return_value=[])
    devolutions_repo.get_confirmed_totals_by_users_and_date = AsyncMock(return_value=[])
    credit_notes_repo.get_amount_totals_by_users_and_date = AsyncMock(return_value=[])

    invoices_repo.get_card_transfer_bank_breakdown_by_users_and_date = AsyncMock(
        return_value=[
            {
                "userId": "u-1",
                "method": "transfer",
                "bankAccountId": "ba-bac",
                "bankCode": "HN_BAC",
                "bankName": "BAC Credomatic Honduras",
                "accountName": "BAC POS",
                "bankReference": "BAC — REF123",
                "total": 2_500,
                "count": 2,
            }
        ]
    )
    receipts_repo.get_card_transfer_bank_breakdown_by_users_and_date = AsyncMock(
        return_value=[
            {
                "userId": "u-1",
                "method": "transfer",
                "bankAccountId": None,
                "bankCode": None,
                "bankName": None,
                "accountName": None,
                "bankReference": "BAC - REF999",
                "total": 1_000,
                "count": 1,
            }
        ]
    )

    result = await controller.get_users_cash_arqueo(
        branch_id="branch-1",
        start_date=1,
        end_date=2,
        user_ids=["u-1"],
    )

    user = result.users[0]
    assert len(user.transferByBank) == 1
    assert user.transferByBank[0].bankAccountId is None
    assert user.transferByBank[0].bankCode is None
    assert user.transferByBank[0].label == "BAC"
    assert user.transferByBank[0].total == 3_500
    assert user.transferByBank[0].count == 3
