from kardex.repos.v1.app_settings.models.app_setting_model import (
    AppSettingInDb,
    CreateAppSetting,
    UpdateAppSetting,
)


def test_confirm_payment_on_order_conversion_defaults_true():
    settings = CreateAppSetting()
    assert settings.confirmPaymentOnOrderConversion is True


def test_legacy_app_setting_without_confirm_payment_defaults_true():
    legacy_doc = {
        "id": "Default",
        "createdAt": 1700000000000,
        "currency": "NIO",
    }
    settings = AppSettingInDb.model_validate(legacy_doc)
    assert settings.confirmPaymentOnOrderConversion is True


def test_update_confirm_payment_on_order_conversion_is_partial():
    patch = UpdateAppSetting(confirmPaymentOnOrderConversion=False)
    assert patch.model_dump(exclude_unset=True) == {
        "confirmPaymentOnOrderConversion": False,
    }


def test_confirm_payment_on_order_conversion_serializes_in_settings():
    settings = AppSettingInDb(
        id="Default",
        createdAt=1700000000000,
        confirmPaymentOnOrderConversion=False,
    )
    payload = settings.model_dump()
    assert payload["confirmPaymentOnOrderConversion"] is False
