from kardex.repos.v1.app_settings.models.app_setting_model import (
    AppSettingInDb,
    CreateAppSetting,
    UpdateAppSetting,
)


def test_terminal_auto_add_by_code_defaults_true():
    settings = CreateAppSetting()
    assert settings.autoAddProductByCodeInTerminal is True


def test_legacy_app_setting_without_terminal_auto_add_defaults_true():
    legacy_doc = {
        "id": "Default",
        "createdAt": 1700000000000,
        "currency": "NIO",
    }
    settings = AppSettingInDb.model_validate(legacy_doc)
    assert settings.autoAddProductByCodeInTerminal is True


def test_update_terminal_auto_add_is_partial():
    patch = UpdateAppSetting(autoAddProductByCodeInTerminal=False)
    assert patch.model_dump(exclude_unset=True) == {
        "autoAddProductByCodeInTerminal": False,
    }


def test_terminal_auto_add_serializes_in_settings():
    settings = AppSettingInDb(
        id="Default",
        createdAt=1700000000000,
        autoAddProductByCodeInTerminal=True,
    )
    payload = settings.model_dump()
    assert payload["autoAddProductByCodeInTerminal"] is True
