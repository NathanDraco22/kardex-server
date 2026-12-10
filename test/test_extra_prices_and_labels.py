import pytest
from pydantic import ValidationError

from kardex.core.purchase_entry_register._shared import SALE_PRICE_FIELDS
from kardex.repos.v1.app_settings import (
    AppSettingInDb,
    BaseAppSetting,
    UpdateAppSetting,
    UpdatePriceLabelsSettings,
)
from kardex.repos.v1.app_settings.app_settings_repository import (
    _flatten_update,
)
from kardex.repos.v1.common.models.transfer_item import TransferItem
from kardex.repos.v1.product_sale_profiles.models.product_sale_profile_model import (
    BaseProductSaleProfile,
    UpdateProductSaleProfile,
)
from kardex.repos.v1.products.models.product_model import PriceCondition
from kardex.repos.v1.purchase_entries.models.purchase_entry_model import (
    CreatePurchaseEntryItem,
    PurchaseEntryItem,
)


def test_app_settings_defaults_extra_prices_and_labels() -> None:
    settings = BaseAppSetting()

    assert settings.useExtraPrices is False
    assert settings.priceLabels.price1 == "Precio 1"
    assert settings.priceLabels.price2 == "Precio 2"
    assert settings.priceLabels.price3 == "Precio 3"
    assert settings.priceLabels.price4 == "Precio 4"
    assert settings.priceLabels.price5 == "Precio 5"
    assert settings.priceLabels.price6 == "Precio 6"


def test_legacy_app_setting_gets_extra_prices_and_labels_defaults() -> None:
    settings = AppSettingInDb.model_validate(
        {
            "id": "Default",
            "createdAt": 1,
            "useClientPreferredPrices": True,
        }
    )

    assert settings.useExtraPrices is False
    assert settings.priceLabels.price5 == "Precio 5"
    assert settings.priceLabels.price6 == "Precio 6"


def test_price_labels_are_visual_and_accept_long_values() -> None:
    """El límite de 8 caracteres es responsabilidad del frontend."""

    settings = AppSettingInDb.model_validate(
        {
            "id": "Default",
            "createdAt": 1,
            "priceLabels": {"price1": "Etiqueta larga"},
        }
    )

    assert settings.priceLabels.price1 == "Etiqueta larga"


def test_flatten_price_labels_partial_keeps_siblings_out_of_set() -> None:
    update = UpdateAppSetting(
        priceLabels=UpdatePriceLabelsSettings(
            price1="Público",
            price2=None,
        ),
    )

    flat = _flatten_update(update.model_dump(exclude_unset=True))

    assert flat == {"priceLabels.price1": "Público"}


def test_flatten_omits_null_price_labels_object() -> None:
    update = UpdateAppSetting.model_validate({"priceLabels": None})

    assert _flatten_update(update.model_dump(exclude_unset=True)) == {}


def test_price_condition_accepts_levels_five_and_six() -> None:
    for level in (5, 6):
        condition = PriceCondition(minQuantity=2.0, priceLevel=level)

        assert condition.priceLevel == level


@pytest.mark.parametrize("price_level", [0, -1, 7, 99])
def test_price_condition_rejects_levels_outside_one_to_six(
    price_level: int,
) -> None:
    with pytest.raises(ValidationError):
        PriceCondition(minQuantity=2.0, priceLevel=price_level)


def test_product_sale_profile_legacy_defaults_extra_prices_to_zero() -> None:
    profile = BaseProductSaleProfile.model_validate(
        {
            "branchId": "branch-1",
            "productId": "product-1",
            "salePrice": 1000,
        }
    )

    assert profile.salePrice5 == 0
    assert profile.salePrice6 == 0


def test_update_product_sale_profile_accepts_extra_prices() -> None:
    update = UpdateProductSaleProfile(
        salePrice5=5000,
        salePrice6=6000,
    )

    assert update.model_dump(exclude_unset=True) == {
        "salePrice5": 5000,
        "salePrice6": 6000,
    }


def test_sale_price_fields_include_extra_levels() -> None:
    assert SALE_PRICE_FIELDS[5] == "salePrice5"
    assert SALE_PRICE_FIELDS[6] == "salePrice6"


@pytest.mark.parametrize("price_level", [5, 6])
def test_purchase_entry_items_accept_extra_price_levels(
    price_level: int,
) -> None:
    create_item = CreatePurchaseEntryItem(
        productId="product-1",
        quantity=1,
        cost=1000,
        selectedPriceLevel=price_level,
    )
    item = PurchaseEntryItem(
        productId="product-1",
        productName="Producto",
        quantity=1,
        cost=1000,
        selectedPriceLevel=price_level,
    )

    assert create_item.selectedPriceLevel == price_level
    assert item.selectedPriceLevel == price_level


def test_purchase_entry_item_rejects_level_seven() -> None:
    with pytest.raises(ValidationError):
        CreatePurchaseEntryItem(
            productId="product-1",
            quantity=1,
            cost=1000,
            selectedPriceLevel=7,
        )


def test_transfer_item_carries_extra_prices() -> None:
    item = TransferItem(
        id="product-1",
        name="Producto",
        unitName="UND",
        brandName="",
        quantity=1,
        cost=1000,
        salePrice5=5000,
        salePrice6=6000,
    )

    assert item.salePrice5 == 5000
    assert item.salePrice6 == 6000
