from kardex.repos.v1.app_settings.models.app_setting_model import (
    AppSettingInDb,
    CreateAppSetting,
    UpdateAppSetting,
)
from kardex.repos.v1.clients.models.client_model import (
    BaseClient,
    ClientInDb,
    CreateClient,
    UpdateClient,
)


def test_client_preferred_prices_defaults_true():
    settings = CreateAppSetting()
    assert settings.useClientPreferredPrices is True


def test_legacy_app_setting_without_client_preferred_prices_defaults_true():
    legacy_doc = {
        "id": "Default",
        "createdAt": 1700000000000,
        "currency": "NIO",
    }
    settings = AppSettingInDb.model_validate(legacy_doc)
    assert settings.useClientPreferredPrices is True


def test_update_client_preferred_prices_is_partial():
    patch = UpdateAppSetting(useClientPreferredPrices=False)
    assert patch.model_dump(exclude_unset=True) == {
        "useClientPreferredPrices": False,
    }


def test_client_preferred_prices_serializes_in_settings():
    settings = AppSettingInDb(
        id="Default",
        createdAt=1700000000000,
        useClientPreferredPrices=False,
    )
    payload = settings.model_dump()
    assert payload["useClientPreferredPrices"] is False


def test_base_client_defaults_to_preferred_price_true():
    client = BaseClient(name="Cliente")
    assert client.usePreferredPrice is True
    assert client.defaultPriceLevel == 1


def test_legacy_client_document_without_flag_defaults_to_true():
    client = ClientInDb.model_validate(
        {
            "id": "legacy",
            "name": "Cliente legacy",
            "createdAt": 1700000000000,
        }
    )
    assert client.usePreferredPrice is True
    assert client.defaultPriceLevel == 1


def test_update_client_preferred_price_false_serializes_false():
    patch = UpdateClient(usePreferredPrice=False, defaultPriceLevel=1)
    assert patch.model_dump(exclude_unset=True) == {
        "usePreferredPrice": False,
        "defaultPriceLevel": 1,
    }


def test_create_client_defaults_to_price_level_one_and_preference_true():
    client = CreateClient(name="Cliente")
    assert client.usePreferredPrice is True
    assert client.defaultPriceLevel == 1
