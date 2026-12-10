import pytest
from pydantic import ValidationError

from kardex.repos.v1.app_settings.models.app_setting_model import (
    BaseAppSetting,
    UpdateAppSetting,
)
from kardex.repos.v1.common.models.sale_item import (
    ProductItem,
    SaleItem,
    validate_sale_item_tracking,
)
from kardex.repos.v1.products.models.product_model import BaseProduct, UpdateProduct


def test_app_settings_product_feature_scope_defaults() -> None:
    settings = BaseAppSetting()
    assert settings.invoiceExpirationAndBatchMode == "none"
    assert settings.saleUniqueIdMode == "none"
    assert settings.saleUniqueIdLabel == "UID"


def test_app_settings_rejects_invalid_scope_or_empty_label() -> None:
    with pytest.raises(ValidationError):
        BaseAppSetting.model_validate({"invoiceExpirationAndBatchMode": "invalid"})

    with pytest.raises(ValidationError):
        BaseAppSetting(saleUniqueIdLabel="")

    update = UpdateAppSetting(
        invoiceExpirationAndBatchMode="some",
        saleUniqueIdMode="all",
        saleUniqueIdLabel="IMEI",
    )
    assert update.model_dump(exclude_unset=True) == {
        "invoiceExpirationAndBatchMode": "some",
        "saleUniqueIdMode": "all",
        "saleUniqueIdLabel": "IMEI",
    }


def test_product_tracking_flags_default_to_false() -> None:
    product = BaseProduct(name="Prod", unitName="UND", tags=[])
    assert product.trackExpirationAndBatchInInvoice is False
    assert product.trackUniqueIdInSale is False

    update = UpdateProduct(trackUniqueIdInSale=True)
    assert update.model_dump(exclude_unset=True) == {"trackUniqueIdInSale": True}


def test_sale_item_expiration_batch_uid_defaults_and_values() -> None:
    item = SaleItem(
        product=ProductItem(id="p1", name="Prod", unitName="UND"),
        quantity=1,
        cost=100,
        price=200,
        subTotal=200,
        total=200,
    )
    assert item.expirationDate == ""
    assert item.batchCode == ""
    assert item.uniqueId == ""

    item_with_data = SaleItem(
        product=ProductItem(id="p1", name="Prod", unitName="UND"),
        quantity=1,
        cost=100,
        price=200,
        subTotal=200,
        total=200,
        expirationDate="12/27",
        batchCode="L-01",
        uniqueId="IMEI-999",
    )
    assert item_with_data.expirationDate == "12/27"
    assert item_with_data.batchCode == "L-01"
    assert item_with_data.uniqueId == "IMEI-999"


def _sale_item(
    unique_id: str = "",
    quantity: int = 1,
    bon_quantity: int = 0,
    conversion_factor: int = 1,
) -> SaleItem:
    return SaleItem(
        product=ProductItem(id="p1", name="Prod", unitName="UND"),
        quantity=quantity,
        bonQuantity=bon_quantity,
        conversionFactor=conversion_factor,
        cost=100,
        price=200,
        subTotal=200,
        total=200,
        uniqueId=unique_id,
    )


def test_sale_item_uid_requires_one_base_unit_without_bonus() -> None:
    assert _sale_item(unique_id="IMEI-1").uniqueId == "IMEI-1"

    for kwargs in [
        {"quantity": 2},
        {"bon_quantity": 1},
        {"quantity": 0, "bon_quantity": 1},
        {"quantity": 2, "bon_quantity": -1},
        {"conversion_factor": 6},
    ]:
        with pytest.raises(ValueError):
            validate_sale_item_tracking(
                [_sale_item(unique_id="IMEI-invalid", **kwargs)]
            )


def test_sale_item_tracking_lengths_and_expiration_format() -> None:
    invalid_expiration = SaleItem(
        product=ProductItem(id="p1", name="Prod", unitName="UND"),
        quantity=1,
        cost=100,
        price=200,
        subTotal=200,
        total=200,
        expirationDate="13/27",
    )
    # Los modelos de lectura deben tolerar datos históricos; la validación
    # estricta se aplica al escribir mediante el helper.
    assert invalid_expiration.expirationDate == "13/27"

    with pytest.raises(ValueError):
        validate_sale_item_tracking([invalid_expiration])

    with pytest.raises(ValueError):
        validate_sale_item_tracking([_sale_item(unique_id="X" * 65)])


def test_validate_sale_item_tracking_rejects_duplicates_only_in_document() -> None:
    validate_sale_item_tracking([_sale_item("IMEI-1"), _sale_item("IMEI-2")])

    with pytest.raises(ValueError):
        validate_sale_item_tracking([_sale_item("IMEI-1"), _sale_item("IMEI-1")])


def test_read_models_tolerate_legacy_tracking_data() -> None:
    # Un documento creado con la versión anterior no debe romper el listado.
    legacy = _sale_item(
        unique_id="IMEI-legacy",
        quantity=2,
        bon_quantity=1,
        conversion_factor=6,
    )
    assert legacy.uniqueId == "IMEI-legacy"
