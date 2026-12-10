"""Tests de sincronización de `allowNegativeStock` con `KardexConfig`.

Cubren:
- `sync_negative_stock_flag` escribe la bandera de facturación.
- El controller de app-settings vuelve a sincronizar tras POST/PATCH/DELETE.
- La facturación sigue leyendo `KardexConfig` y la bandera solo aplica a
  salidas de subtipo `invoice` (no a traslados, ajustes, devoluciones, etc.).
"""

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from api.v1.app_settings.app_settings_controller import AppSettingsController
from core.runtime_flags import sync_negative_stock_flag
from kardex.core.inventory.inventory_batch_transformer import (
    InventoryBatchTransformer,
    InventoryExitBatchItem,
)
from kardex.kardex_config import KardexConfig
from kardex.repos.v1.app_settings import (
    AppSettingInDb,
    AppSettingsRepository,
    CreateAppSetting,
    UpdateAppSetting,
)
from kardex.repos.v1.product_accounts import ProductAccountInDb
from kardex.repos.v1.product_transactions import TransactionSubType
from kardex.tools import InsufficientBalanceError
from kardex.tools import app_settings_tool as app_settings_tool_module
from kardex.tools.app_settings_tool import AppSettingsTool


def _settings(**overrides: object) -> AppSettingInDb:
    data: dict[str, object] = {"id": "Default", "createdAt": 0}
    data.update(overrides)
    return AppSettingInDb.model_validate(data)


@pytest.fixture(autouse=True)
def _restore_invoice_negative_flag() -> Iterator[None]:
    original = KardexConfig().letInvoiceWithNegative
    try:
        yield
    finally:
        KardexConfig().letInvoiceWithNegative = original


def _controller(repo: SimpleNamespace) -> AppSettingsController:
    return AppSettingsController(cast(AppSettingsRepository, repo))


def _tool(settings: AppSettingInDb) -> SimpleNamespace:
    return SimpleNamespace(
        refresh_current_app_settings=AsyncMock(return_value=settings)
    )


# ---------------------------------------------------------------------------
# sync_negative_stock_flag
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("allow_negative", [True, False])
def test_sync_writes_flag_into_kardex_config(allow_negative: bool) -> None:
    KardexConfig().letInvoiceWithNegative = not allow_negative

    sync_negative_stock_flag(_settings(allowNegativeStock=allow_negative))

    assert KardexConfig().letInvoiceWithNegative is allow_negative


def test_sync_with_missing_settings_is_conservative() -> None:
    KardexConfig().letInvoiceWithNegative = True

    sync_negative_stock_flag(cast(AppSettingInDb, None))

    assert KardexConfig().letInvoiceWithNegative is False


@pytest.mark.asyncio
async def test_refresh_returns_and_caches_the_reloaded_settings() -> None:
    from kardex.kardex_config import KardexContext, kardexCtx

    settings = _settings(allowNegativeStock=True)
    fake_repo = SimpleNamespace(
        get_current_app_settings=AsyncMock(return_value=settings)
    )

    token = kardexCtx.set(KardexContext(businessNickname="tenant-test"))
    try:
        with patch.object(
            app_settings_tool_module,
            "AppSettingsRepository",
            return_value=fake_repo,
        ):
            tool = AppSettingsTool()
            refreshed = await tool.refresh_current_app_settings()
            cached = await tool.get_current_app_settings()
    finally:
        kardexCtx.reset(token)

    assert refreshed is settings
    assert cached is settings


# ---------------------------------------------------------------------------
# Controller: POST / PATCH / DELETE
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_patch_allow_negative_stock_true_syncs_kardex_config() -> None:
    updated = _settings(allowNegativeStock=True)
    repo = SimpleNamespace(
        update_app_setting_by_id=AsyncMock(return_value=updated)
    )

    with patch(
        "api.v1.app_settings.app_settings_controller.AppSettingsTool",
        return_value=_tool(updated),
    ):
        result = await _controller(repo).update_app_setting_by_id(
            "Default", UpdateAppSetting(allowNegativeStock=True)
        )

    assert result is updated
    assert KardexConfig().letInvoiceWithNegative is True


@pytest.mark.asyncio
async def test_patch_allow_negative_stock_false_syncs_kardex_config() -> None:
    updated = _settings(allowNegativeStock=False)
    repo = SimpleNamespace(
        update_app_setting_by_id=AsyncMock(return_value=updated)
    )
    KardexConfig().letInvoiceWithNegative = True

    with patch(
        "api.v1.app_settings.app_settings_controller.AppSettingsTool",
        return_value=_tool(updated),
    ):
        await _controller(repo).update_app_setting_by_id(
            "Default", UpdateAppSetting(allowNegativeStock=False)
        )

    assert KardexConfig().letInvoiceWithNegative is False


@pytest.mark.asyncio
async def test_patch_non_default_record_uses_refreshed_current_settings() -> None:
    """La bandera runtime sale del registro vigente, no del body actualizado."""
    updated = _settings(id="Other", allowNegativeStock=True)
    refreshed = _settings(allowNegativeStock=False)
    repo = SimpleNamespace(
        update_app_setting_by_id=AsyncMock(return_value=updated)
    )
    KardexConfig().letInvoiceWithNegative = True

    with patch(
        "api.v1.app_settings.app_settings_controller.AppSettingsTool",
        return_value=_tool(refreshed),
    ):
        await _controller(repo).update_app_setting_by_id(
            "Other", UpdateAppSetting(allowNegativeStock=True)
        )

    assert KardexConfig().letInvoiceWithNegative is False


@pytest.mark.asyncio
async def test_patch_not_found_does_not_touch_kardex_config() -> None:
    repo = SimpleNamespace(
        update_app_setting_by_id=AsyncMock(return_value=None)
    )
    tool = SimpleNamespace(refresh_current_app_settings=AsyncMock())
    KardexConfig().letInvoiceWithNegative = True

    with patch(
        "api.v1.app_settings.app_settings_controller.AppSettingsTool",
        return_value=tool,
    ):
        with pytest.raises(HTTPException) as exc:
            await _controller(repo).update_app_setting_by_id(
                "Missing", UpdateAppSetting(allowNegativeStock=False)
            )

    assert exc.value.status_code == 404
    tool.refresh_current_app_settings.assert_not_awaited()
    assert KardexConfig().letInvoiceWithNegative is True


@pytest.mark.asyncio
async def test_create_refreshes_and_returns_created_record() -> None:
    created = _settings(id="Other", allowNegativeStock=True)
    refreshed = _settings(allowNegativeStock=True)
    repo = SimpleNamespace(create_app_setting=AsyncMock(return_value=created))

    with patch(
        "api.v1.app_settings.app_settings_controller.AppSettingsTool",
        return_value=_tool(refreshed),
    ):
        result = await _controller(repo).create_app_setting(CreateAppSetting())

    assert result is created
    assert KardexConfig().letInvoiceWithNegative is True


@pytest.mark.asyncio
async def test_delete_syncs_with_refreshed_settings_not_deleted_record() -> None:
    deleted = _settings(id="Other", allowNegativeStock=True)
    refreshed = _settings(allowNegativeStock=False)
    repo = SimpleNamespace(
        delete_app_setting_by_id=AsyncMock(return_value=deleted)
    )
    KardexConfig().letInvoiceWithNegative = True

    with patch(
        "api.v1.app_settings.app_settings_controller.AppSettingsTool",
        return_value=_tool(refreshed),
    ):
        result = await _controller(repo).delete_app_setting_by_id("Other")

    assert result is deleted
    assert KardexConfig().letInvoiceWithNegative is False


# ---------------------------------------------------------------------------
# Alcance: la bandera solo aplica a facturas
# ---------------------------------------------------------------------------


def _account(*, current_stock: int = 0) -> ProductAccountInDb:
    return ProductAccountInDb(
        productId="p-1",
        branchId="b-1",
        currentStock=current_stock,
        promiseStock=0,
        averageCost=100,
        lastCost=100,
        maximumCost=100,
        createdAt=0,
    )


def _item() -> InventoryExitBatchItem:
    return InventoryExitBatchItem(
        product_id="p-1", product_name="Producto", quantity=1
    )


def _prepare_exit(subtype: TransactionSubType):
    return InventoryBatchTransformer.prepare_exit(
        branch_id="b-1",
        items=[_item()],
        existing_accounts_dict={"p-1": _account()},
        document_id="doc-1",
        doc_number="D-1",
        tx_type="exit",
        tx_subtype=subtype,
    )


def test_invoice_allows_negative_stock_when_flag_is_on() -> None:
    KardexConfig().letInvoiceWithNegative = True

    result = _prepare_exit("invoice")

    assert result.transactions[0].resultStock == -1


def test_invoice_blocks_negative_stock_when_flag_is_off() -> None:
    KardexConfig().letInvoiceWithNegative = False

    with pytest.raises(InsufficientBalanceError):
        _prepare_exit("invoice")


@pytest.mark.parametrize(
    "subtype", ["transfer", "adjustment", "devolution", "credit_note", "loss"]
)
def test_non_invoice_exits_ignore_the_flag(
    subtype: TransactionSubType,
) -> None:
    KardexConfig().letInvoiceWithNegative = True

    with pytest.raises(InsufficientBalanceError):
        _prepare_exit(subtype)


def test_flag_is_only_read_by_the_invoice_paths() -> None:
    """Regresión: otros flujos no deben consultar `letInvoiceWithNegative`."""
    package_root = (
        Path(__file__).resolve().parents[1]
        / "packages"
        / "kardex-business"
        / "src"
        / "kardex"
    )
    files = {
        path.name
        for path in package_root.rglob("*.py")
        if "letInvoiceWithNegative" in path.read_text(encoding="utf-8")
    }

    assert files == {
        "kardex_config.py",
        "process_invoice.py",
        "inventory_batch_transformer.py",
    }
