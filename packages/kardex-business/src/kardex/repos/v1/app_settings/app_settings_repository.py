from typing import Any

from kardex.tools import TimeTools
from .data.app_settings_datasource import AppSettingsDataSource
from .models.app_setting_model import (
    CreateAppSetting,
    UpdateAppSetting,
    AppSettingInDb,
)


PURCHASE_ENTRIES_SETTINGS_KEY = "purchaseEntries"
PRICE_LABELS_SETTINGS_KEY = "priceLabels"
VARIANT_ATTRIBUTES_SETTINGS_KEY = "variantAttributes"
FISCAL_SETTINGS_KEY = "fiscal"
FISCAL_PROPS_PATH = f"{FISCAL_SETTINGS_KEY}.props"

# Objetos anidados que nunca son nullable en `AppSettingInDb`. Un `None`
# explícito no debe llegar a `$set` porque rompería la lectura del documento.
_NON_NULLABLE_NESTED_KEYS = (
    PURCHASE_ENTRIES_SETTINGS_KEY,
    PRICE_LABELS_SETTINGS_KEY,
    VARIANT_ATTRIBUTES_SETTINGS_KEY,
)

_FISCAL_PROTECTED_PATHS = frozenset(
    {
        FISCAL_SETTINGS_KEY,
        f"{FISCAL_SETTINGS_KEY}.enabled",
        f"{FISCAL_SETTINGS_KEY}.country",
        f"{FISCAL_SETTINGS_KEY}.regime",
        f"{FISCAL_SETTINGS_KEY}.pricesIncludeTax",
        FISCAL_PROPS_PATH,
    }
)


def _is_protected_nested_path(path: str) -> bool:
    if path in _FISCAL_PROTECTED_PATHS:
        return True
    return any(
        path == key or path.startswith(f"{key}.")
        for key in _NON_NULLABLE_NESTED_KEYS
    )


def _flatten_update(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Aplana diccionarios anidados a claves con punto para `$set` parcial.

    Evita que actualizar `purchaseEntries.useBonus` o `priceLabels.price1`
    reemplace todo el objeto y borre las claves hermanas.

    Los `None` de los objetos anidados no nullable se omiten. En `fiscal`, solo
    se protegen el objeto raíz y sus claves tipadas de primer nivel; las
    sub-claves dentro de `fiscal.props` aceptan `None` y `fiscal.props == {}`
    se emite explícitamente para permitir limpiar propiedades vía `PATCH`.
    El resto de settings conserva el comportamiento actual: un `None` explícito
    se escribe (por ejemplo `companyLogoUrl`).
    """

    flat: dict[str, Any] = {}
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else key
        if value is None and _is_protected_nested_path(path):
            continue
        if isinstance(value, dict):
            if value:
                flat.update(_flatten_update(value, path))
            elif path == FISCAL_PROPS_PATH:
                flat[path] = {}
        else:
            flat[path] = value
    return flat


class AppSettingsRepository:
    _instance: "AppSettingsRepository | None" = None

    def __init__(self, app_settings_ds: AppSettingsDataSource):
        self.app_settings_ds = app_settings_ds

    @classmethod
    def get_instance(cls):
        if cls._instance is None:
            cls._instance = AppSettingsRepository(
                app_settings_ds=AppSettingsDataSource()
            )
        return cls._instance

    async def create_app_setting(
        self, create_app_setting: CreateAppSetting
    ) -> AppSettingInDb:
        new_app_setting = AppSettingInDb(
            **create_app_setting.model_dump(),
            createdAt=TimeTools.get_now_in_milliseconds(),
        )

        await self.app_settings_ds.create_app_setting(new_app_setting.model_dump())
        return new_app_setting

    async def create_app_setting_if_absent(
        self, create_app_setting: CreateAppSetting
    ) -> AppSettingInDb:
        new_app_setting = AppSettingInDb(
            **create_app_setting.model_dump(),
            createdAt=TimeTools.get_now_in_milliseconds(),
        )

        await self.app_settings_ds.create_app_setting_if_absent(
            new_app_setting.model_dump()
        )

        return new_app_setting

    async def get_all_app_settings(self) -> list[AppSettingInDb]:
        results = await self.app_settings_ds.get_all_app_settings()
        return [AppSettingInDb.model_validate(result) for result in results]

    async def get_app_setting_by_id(
        self, app_setting_id: str
    ) -> AppSettingInDb | None:
        result = await self.app_settings_ds.get_app_setting_by_id(app_setting_id)
        if result is None:
            return None
        return AppSettingInDb.model_validate(result)

    async def get_current_app_settings(self) -> AppSettingInDb:
        setting = await self.get_app_setting_by_id("Default")
        if setting is not None:
            return setting

        all_settings = await self.get_all_app_settings()
        if len(all_settings) > 0:
            return all_settings[0]

        return await self.create_app_setting_if_absent(CreateAppSetting())

    async def update_app_setting_by_id(
        self, app_setting_id: str, app_setting: UpdateAppSetting
    ) -> AppSettingInDb | None:
        update_data = _flatten_update(
            app_setting.model_dump(exclude_unset=True)
        )
        if not update_data:
            return await self.get_app_setting_by_id(app_setting_id)

        update_data["updatedAt"] = TimeTools.get_now_in_milliseconds()

        result = await self.app_settings_ds.update_app_setting_by_id(
            app_setting_id, update_data
        )

        if result is None:
            return None

        return AppSettingInDb.model_validate(result)

    async def delete_app_setting_by_id(
        self, app_setting_id: str
    ) -> AppSettingInDb | None:
        result = await self.app_settings_ds.delete_app_setting_by_id(app_setting_id)
        if result is None:
            return None
        return AppSettingInDb.model_validate(result)
