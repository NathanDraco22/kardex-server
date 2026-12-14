from fastapi import HTTPException, status
from core.runtime_flags import sync_negative_stock_flag
from kardex.core.policies.fiscal import FiscalPolicy
from kardex.repos.v1.app_settings import (
    CreateAppSetting,
    UpdateAppSetting,
    AppSettingInDb,
    AppSettingsRepository,
    AppSettingsDataSource,
)
from kardex.tools import InvalidOperation
from kardex.tools.app_settings_tool import AppSettingsTool
from responses.v1 import ListResponse


class AppSettingsController:
    def __init__(self, app_settings_repo: AppSettingsRepository) -> None:
        self.app_settings_repo = app_settings_repo

    async def create_app_setting(self, body: CreateAppSetting) -> AppSettingInDb:
        created = await self.app_settings_repo.create_app_setting(body)
        settings = await AppSettingsTool().refresh_current_app_settings()
        sync_negative_stock_flag(settings)
        return created

    async def get_all_app_settings(self) -> ListResponse[AppSettingInDb]:
        app_settings = await self.app_settings_repo.get_all_app_settings()
        return ListResponse(
            count=len(app_settings),
            data=app_settings,
        )

    async def get_current_app_settings(self) -> AppSettingInDb:
        return await AppSettingsTool().get_current_app_settings()

    async def get_app_setting_by_id(self, app_setting_id: str) -> AppSettingInDb:
        app_setting = await self.app_settings_repo.get_app_setting_by_id(app_setting_id)
        if app_setting is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="AppSetting not found",
            )
        return app_setting

    async def update_app_setting_by_id(
        self, app_setting_id: str, body: UpdateAppSetting
    ) -> AppSettingInDb:
        existing = await self.app_settings_repo.get_app_setting_by_id(app_setting_id)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="AppSetting not found",
            )

        effective_fiscal = (
            existing.fiscal.model_copy(
                update=body.fiscal.model_dump(exclude_none=True)
            )
            if body.fiscal is not None
            else existing.fiscal
        )
        locked_currency = FiscalPolicy(effective_fiscal).locked_currency_code
        if locked_currency is not None:
            if body.currency is not None and body.currency != locked_currency:
                raise InvalidOperation(
                    f"En Honduras SAR la moneda principal debe ser Lempiras ({locked_currency})."
                )
            if (
                body.currency is None
                and existing.currency != locked_currency
                and locked_currency == "HNL"
            ):
                body = body.model_copy(update={"currency": "HNL"})

        updated = await self.app_settings_repo.update_app_setting_by_id(
            app_setting_id, body
        )
        if updated is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="AppSetting not found",
            )

        settings = await AppSettingsTool().refresh_current_app_settings()
        sync_negative_stock_flag(settings)
        return updated

    async def delete_app_setting_by_id(self, app_setting_id: str) -> AppSettingInDb:
        deleted = await self.app_settings_repo.delete_app_setting_by_id(app_setting_id)
        if deleted is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="AppSetting not found",
            )
        settings = await AppSettingsTool().refresh_current_app_settings()
        sync_negative_stock_flag(settings)
        return deleted


app_settings_controller = AppSettingsController(
    app_settings_repo=AppSettingsRepository(
        app_settings_ds=AppSettingsDataSource(),
    ),
)
