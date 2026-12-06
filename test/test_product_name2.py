import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from kardex.repos.v1.app_settings.models.app_setting_model import (
    AppSettingInDb,
    UpdateAppSetting,
)
from kardex.repos.v1.products.models.product_model import (
    BaseProduct,
    UpdateProduct,
)
from kardex.services.mongo_collections.v1.products_collection import (
    ProductsCollection,
)


def test_base_product_name2_defaults_to_empty_string():
    product = BaseProduct(name="Arroz", unitName="Libra", tags=[])

    assert product.name2 == ""


def test_base_product_accepts_name2():
    product = BaseProduct(
        name="Acetaminofén",
        name2="Paracetamol",
        unitName="Tableta",
        tags=[],
    )

    assert product.model_dump()["name2"] == "Paracetamol"


def test_update_product_name2_is_optional_and_partial():
    patch = UpdateProduct(name2="Nombre Químico")

    assert patch.model_dump(exclude_unset=True) == {"name2": "Nombre Químico"}


def test_app_setting_name2_defaults():
    settings = AppSettingInDb(id="Default", createdAt=0)

    assert settings.useProductName2 is False
    assert settings.productName2Label == "Nombre 2"


def test_update_app_setting_name2_partial_payload():
    patch = UpdateAppSetting(
        useProductName2=True,
        productName2Label="Nombre Genérico",
    )

    assert patch.model_dump(exclude_unset=True) == {
        "useProductName2": True,
        "productName2Label": "Nombre Genérico",
    }


def test_update_app_setting_name2_label_rejects_more_than_16_chars():
    with pytest.raises(ValidationError):
        UpdateAppSetting(productName2Label="X" * 17)


def test_products_text_index_includes_name2_with_weight_8():
    collection = ProductsCollection.__new__(ProductsCollection)
    fake = MagicMock()
    fake.index_information = AsyncMock(return_value={})
    fake.create_indexes = AsyncMock()
    setattr(collection, "_collection", fake)

    asyncio.run(collection.create_indexes())

    await_args = fake.create_indexes.await_args
    assert await_args is not None
    index_models = await_args.args[0]
    text_index = next(
        model
        for model in index_models
        if model.document.get("name") == "TextSearchIndex"
    )

    assert text_index.document["weights"]["name2"] == 8
    assert text_index.document["key"].get("name2") == "text"
