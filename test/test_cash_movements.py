from typing import Literal

import pytest

from kardex.core.policies import AppSettingsPolicy, CashMovementPolicy
from kardex.core.shift_cash_movement_register import delete_cash_movement as delete_module
from kardex.core.shift_cash_movement_register import process_cash_movement as process_module
from kardex.repos.v1.app_settings import AppSettingInDb
from kardex.repos.v1.common.filter_params import ShiftCashMovementFilterParams
from kardex.repos.v1.common.models import UserInfo
from kardex.repos.v1.shift_cash_movements import (
    CreateShiftCashMovement,
    ShiftCashMovementInDb,
    ShiftCashMovementsDataSource,
    ShiftCashMovementsRepository,
)
from kardex.tools import (
    CashMovementDeletionForbidden,
    InvalidOperation,
    ShiftNotOpen,
)
from kardex.tools.app_settings_tool import AppSettingsTool


class _ReachedPersistence(RuntimeError):
    """Centinela para detener el flujo después de las validaciones de dominio."""


def _stop_at_persistence() -> None:
    raise _ReachedPersistence


def _settings(**overrides: object) -> AppSettingInDb:
    data: dict[str, object] = {"id": "Default", "createdAt": 0}
    data.update(overrides)
    return AppSettingInDb.model_validate(data)


def _movement(
    *,
    shift_id: str | None = None,
    movement_type: Literal["in", "out"] = "in",
) -> CreateShiftCashMovement:
    return CreateShiftCashMovement(
        branchId="branch-1",
        shiftId=shift_id,
        type=movement_type,
        amount=1_000,
        reason="Fondo adicional",
        createdBy=UserInfo(id="user-1", name="Cajero"),
    )


def _movement_document(*, shift_id: str | None = None) -> dict[str, object]:
    return {
        "id": "movement-1",
        "branchId": "branch-1",
        "shiftId": shift_id,
        "createdBy": {"id": "user-1", "name": "Cajero"},
        "expenseId": None,
    }


def _patch_delete_dependencies(
    monkeypatch: pytest.MonkeyPatch,
    *,
    movement: dict[str, object],
    shift: dict[str, object] | None = None,
) -> None:
    class FakeMovementCollection:
        async def fetch_shift_cash_movement_by_id(self, movement_id: str):
            return movement

    class FakeShiftsCollection:
        async def fetch_shift_by_id(self, shift_id: str):
            return shift

    monkeypatch.setattr(
        delete_module.ShiftCashMovementsCollection,
        "get_instance",
        lambda: FakeMovementCollection(),
    )
    monkeypatch.setattr(
        delete_module.ShiftsCollection,
        "get_instance",
        lambda: FakeShiftsCollection(),
    )
    monkeypatch.setattr(
        delete_module.ExpensesRepository, "get_instance", lambda: object()
    )


@pytest.mark.parametrize("use_shifts", [False, True])
def test_app_settings_policy_use_shifts(use_shifts: bool):
    policy = AppSettingsPolicy(_settings(useShifts=use_shifts))

    assert policy.use_shifts is use_shifts


def test_app_settings_policy_use_shifts_defaults_to_false():
    assert AppSettingsPolicy(None).use_shifts is False


@pytest.mark.parametrize(
    ("use_shifts", "allowed"),
    [(False, True), (True, False)],
)
def test_link_decision_without_shift(use_shifts: bool, allowed: bool):
    policy = CashMovementPolicy(_settings(useShifts=use_shifts))

    decision = policy.link_decision(None)

    assert decision.allowed is allowed
    if not allowed:
        assert decision.reason


@pytest.mark.parametrize("use_shifts", [False, True])
def test_link_decision_with_shift_is_allowed(use_shifts: bool):
    policy = CashMovementPolicy(_settings(useShifts=use_shifts))

    assert policy.link_decision("shift-1").allowed is True


@pytest.mark.parametrize("use_shifts", [False, True])
def test_requires_open_shift_follows_use_shifts(use_shifts: bool):
    policy = CashMovementPolicy(_settings(useShifts=use_shifts))

    assert policy.requires_open_shift is use_shifts


@pytest.mark.parametrize(
    ("auth_user_id", "auth_user_role", "created_by_id", "allowed"),
    [
        ("user-1", "Cajero", "user-1", True),
        ("user-2", "Cajero", "user-1", False),
        ("root", "Cajero", "user-1", True),
        ("user-2", "Admin", "user-1", True),
        (None, "Admin", "user-1", False),
        ("user-2", "Supervisor", "user-1", False),
    ],
)
def test_standalone_deletion_decision(
    auth_user_id: str | None,
    auth_user_role: str | None,
    created_by_id: str,
    allowed: bool,
):
    policy = CashMovementPolicy()

    decision = policy.standalone_deletion_decision(
        auth_user_id=auth_user_id,
        auth_user_role=auth_user_role,
        created_by_id=created_by_id,
    )

    assert decision.allowed is allowed
    if not allowed:
        assert decision.reason


def test_filter_params_by_created_by_do_not_restrict_shift_id():
    params = ShiftCashMovementFilterParams(
        branchId="branch-1",
        createdBy="user-1",
    )

    assert params.createdBy == "user-1"
    assert params.shiftId is None


@pytest.mark.asyncio
async def test_repository_created_by_query_does_not_send_shift_filter():
    class FakeDataSource(ShiftCashMovementsDataSource):
        def __init__(self) -> None:
            self.captured: dict[str, object] = {}

        async def get_all_shift_cash_movements(self, **kwargs):
            self.captured.update(kwargs)
            return []

    datasource = FakeDataSource()
    repository = ShiftCashMovementsRepository(datasource)

    await repository.get_all_shift_cash_movements(
        ShiftCashMovementFilterParams(
            branchId="branch-1",
            createdBy="user-1",
        )
    )

    assert datasource.captured["createdBy"] == "user-1"
    assert datasource.captured["branchId"] == "branch-1"
    assert datasource.captured["shiftId"] is None


def test_null_shift_id_is_valid_and_serializes_none():
    movement = _movement(shift_id=None)

    assert movement.shiftId is None
    assert movement.model_dump()["shiftId"] is None


def test_empty_shift_id_normalizes_to_none():
    movement = _movement(shift_id="")

    assert movement.shiftId is None

    in_db = ShiftCashMovementInDb.model_validate(
        {
            "id": "movement-1",
            "branchId": "branch-1",
            "shiftId": "",
            "type": "in",
            "amount": 1_000,
            "reason": "Fondo adicional",
            "createdBy": {"id": "user-1", "name": "Cajero"},
            "createdAt": 0,
        }
    )

    assert in_db.shiftId is None


@pytest.mark.asyncio
async def test_process_cash_movement_allows_standalone_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
):
    settings = _settings(useShifts=False)

    async def fake_get_current_app_settings(self: AppSettingsTool) -> AppSettingInDb:
        return settings

    monkeypatch.setattr(
        AppSettingsTool, "get_current_app_settings", fake_get_current_app_settings
    )
    monkeypatch.setattr(process_module, "MongoService", _stop_at_persistence)

    with pytest.raises(_ReachedPersistence):
        await process_module.process_cash_movement(_movement(shift_id=None))


@pytest.mark.asyncio
async def test_process_cash_movement_rejects_missing_shift_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
):
    settings = _settings(useShifts=True)

    async def fake_get_current_app_settings(self: AppSettingsTool) -> AppSettingInDb:
        return settings

    monkeypatch.setattr(
        AppSettingsTool, "get_current_app_settings", fake_get_current_app_settings
    )

    with pytest.raises(InvalidOperation):
        await process_module.process_cash_movement(_movement(shift_id=None))


@pytest.mark.asyncio
async def test_process_cash_movement_validates_shift_when_present(
    monkeypatch: pytest.MonkeyPatch,
):
    settings = _settings(useShifts=True)
    calls: list[tuple[str | None, str, bool]] = []

    async def fake_get_current_app_settings(self: AppSettingsTool) -> AppSettingInDb:
        return settings

    async def fake_validate_shift_link(
        shift_id: str | None,
        branch_id: str,
        *,
        require_open: bool = True,
    ) -> None:
        calls.append((shift_id, branch_id, require_open))
        raise InvalidOperation("stop after shift validation")

    monkeypatch.setattr(
        AppSettingsTool, "get_current_app_settings", fake_get_current_app_settings
    )
    monkeypatch.setattr(
        process_module, "validate_shift_link", fake_validate_shift_link
    )

    with pytest.raises(InvalidOperation):
        await process_module.process_cash_movement(_movement(shift_id="shift-1"))

    assert calls == [("shift-1", "branch-1", True)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("auth_user_id", "auth_user_role"),
    [
        ("user-1", "Cajero"),
        ("user-2", "Admin"),
        ("root", "Cajero"),
    ],
)
async def test_delete_standalone_movement_allows_creator_root_admin(
    monkeypatch: pytest.MonkeyPatch,
    auth_user_id: str,
    auth_user_role: str,
):
    _patch_delete_dependencies(
        monkeypatch,
        movement=_movement_document(shift_id=None),
    )
    monkeypatch.setattr(delete_module, "MongoService", _stop_at_persistence)

    with pytest.raises(_ReachedPersistence):
        await delete_module.delete_cash_movement(
            "movement-1",
            auth_user_id=auth_user_id,
            auth_user_role=auth_user_role,
        )


@pytest.mark.asyncio
async def test_delete_standalone_movement_rejects_non_creator(
    monkeypatch: pytest.MonkeyPatch,
):
    _patch_delete_dependencies(
        monkeypatch,
        movement=_movement_document(shift_id=None),
    )

    with pytest.raises(CashMovementDeletionForbidden):
        await delete_module.delete_cash_movement(
            "movement-1",
            auth_user_id="user-2",
            auth_user_role="Cajero",
        )


@pytest.mark.asyncio
async def test_delete_shift_movement_rejects_closed_shift(
    monkeypatch: pytest.MonkeyPatch,
):
    _patch_delete_dependencies(
        monkeypatch,
        movement=_movement_document(shift_id="shift-1"),
        shift={"id": "shift-1", "status": "closed"},
    )

    with pytest.raises(ShiftNotOpen):
        await delete_module.delete_cash_movement(
            "movement-1",
            auth_user_id="user-1",
            auth_user_role="Cajero",
        )
