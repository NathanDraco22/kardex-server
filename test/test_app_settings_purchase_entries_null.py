import asyncio
from copy import deepcopy
from typing import Any, cast

import pytest

from kardex.repos.v1.app_settings import (
    AppSettingInDb,
    AppSettingsDataSource,
    AppSettingsRepository,
    UpdateAppSetting,
)
from kardex.repos.v1.app_settings.app_settings_repository import (
    _flatten_update,
)


def _settings_document() -> dict[str, Any]:
    return {
        "id": "Default",
        "createdAt": 1,
        "updatedAt": 2,
        "purchaseEntries": {
            "enabled": True,
            "useBonus": True,
            "useInvoiceDiscount": True,
            "useAdditionalDiscount": True,
            "useSalePriceUpdate": True,
            "applyGlobalDiscountsToCost": True,
        },
    }


def _apply_set(document: dict[str, Any], updates: dict[str, Any]) -> None:
    for path, value in updates.items():
        target = document
        parts = path.split(".")
        for part in parts[:-1]:
            target = target[part]
        target[parts[-1]] = value


class _FakeSettingsDataSource:
    def __init__(self, document: dict[str, Any]) -> None:
        self.document = deepcopy(document)
        self.updates: list[dict[str, Any]] = []

    async def get_app_setting_by_id(self, app_setting_id: str) -> dict[str, Any]:
        return deepcopy(self.document)

    async def update_app_setting_by_id(
        self,
        app_setting_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        self.updates.append(deepcopy(data))
        _apply_set(self.document, data)
        return deepcopy(self.document)


def _flatten(payload: dict[str, Any]) -> dict[str, Any]:
    update = UpdateAppSetting.model_validate(payload)
    return _flatten_update(update.model_dump(exclude_unset=True))


def test_flatten_omits_null_purchase_entries_object():
    assert _flatten({"purchaseEntries": None}) == {}


def test_flatten_omits_null_flags_and_keeps_sibling_flags():
    flat = _flatten(
        {
            "purchaseEntries": {
                "enabled": None,
                "useBonus": False,
            }
        }
    )

    assert flat == {"purchaseEntries.useBonus": False}


def test_flatten_keeps_null_for_other_nullable_settings():
    assert _flatten({"companyLogoUrl": None}) == {"companyLogoUrl": None}


@pytest.mark.parametrize(
    "payload",
    [
        {"purchaseEntries": None},
        {"purchaseEntries": {"enabled": None}},
        {"purchaseEntries": {"enabled": None, "useBonus": None}},
    ],
)
def test_repository_does_not_write_null_purchase_entries(payload):
    data_source = _FakeSettingsDataSource(_settings_document())
    repository = AppSettingsRepository(
        app_settings_ds=cast(AppSettingsDataSource, data_source),
    )

    result = asyncio.run(
        repository.update_app_setting_by_id(
            "Default",
            UpdateAppSetting.model_validate(payload),
        )
    )

    assert data_source.updates == []
    assert result is not None
    assert isinstance(result, AppSettingInDb)
    assert result.purchaseEntries.enabled is True
    assert result.purchaseEntries.useBonus is True
    assert result.purchaseEntries.useInvoiceDiscount is True


def test_repository_writes_only_sibling_flags_on_mixed_patch():
    data_source = _FakeSettingsDataSource(_settings_document())
    repository = AppSettingsRepository(
        app_settings_ds=cast(AppSettingsDataSource, data_source),
    )

    result = asyncio.run(
        repository.update_app_setting_by_id(
            "Default",
            UpdateAppSetting.model_validate(
                {
                    "purchaseEntries": {
                        "enabled": None,
                        "useBonus": False,
                    }
                }
            ),
        )
    )

    assert len(data_source.updates) == 1
    update = data_source.updates[0]
    assert update["purchaseEntries.useBonus"] is False
    assert "purchaseEntries" not in update
    assert "purchaseEntries.enabled" not in update

    assert result is not None
    AppSettingInDb.model_validate(data_source.document)
    assert result.purchaseEntries.enabled is True
    assert result.purchaseEntries.useBonus is False
    assert result.purchaseEntries.useInvoiceDiscount is True
