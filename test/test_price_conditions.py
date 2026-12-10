import pytest
from pydantic import ValidationError

from kardex.repos.v1.app_settings.models.app_setting_model import (
    BaseAppSetting,
    UpdateAppSetting,
)
from kardex.repos.v1.products import PriceCondition
from kardex.repos.v1.products.models.product_model import (
    BaseProduct,
    CreateProduct,
    ProductInDb,
    UpdateProduct,
)


def test_app_settings_use_price_conditions_defaults_and_update() -> None:
    settings = BaseAppSetting()
    assert settings.usePriceConditions is False

    empty_update = UpdateAppSetting()
    assert empty_update.usePriceConditions is None

    update = UpdateAppSetting(usePriceConditions=True)
    assert update.usePriceConditions is True
    assert update.model_dump(exclude_unset=True) == {"usePriceConditions": True}


def test_product_price_conditions_defaults_and_backward_compatibility() -> None:
    base = BaseProduct(name="Prod", unitName="UND", tags=[])
    assert base.priceConditions == []

    create = CreateProduct(name="Prod", unitName="UND", tags=[])
    assert create.priceConditions == []

    update = UpdateProduct()
    assert update.priceConditions is None

    legacy_dict = {
        "id": "p1",
        "name": "Prod",
        "unitName": "UND",
        "tags": [],
        "createdAt": 1700000000,
    }
    in_db = ProductInDb.model_validate(legacy_dict)
    assert in_db.priceConditions == []


def test_product_price_conditions_sorted_ascending() -> None:
    raw_conditions = [
        {"minQuantity": 20.0, "priceLevel": 4},
        {"minQuantity": 5.0, "priceLevel": 2},
        {"minQuantity": 10.5, "priceLevel": 3},
    ]

    for model_cls in (BaseProduct, CreateProduct):
        prod = model_cls(
            name="Prod",
            unitName="UND",
            tags=[],
            priceConditions=[PriceCondition.model_validate(c) for c in raw_conditions],
        )
        assert [(c.minQuantity, c.priceLevel) for c in prod.priceConditions] == [
            (5.0, 2),
            (10.5, 3),
            (20.0, 4),
        ]

    in_db = ProductInDb.model_validate(
        {
            "id": "p1",
            "name": "Prod",
            "unitName": "UND",
            "tags": [],
            "createdAt": 1700000000,
            "priceConditions": raw_conditions,
        }
    )
    assert [(c.minQuantity, c.priceLevel) for c in in_db.priceConditions] == [
        (5.0, 2),
        (10.5, 3),
        (20.0, 4),
    ]

    update = UpdateProduct.model_validate({"priceConditions": raw_conditions})
    assert update.priceConditions is not None
    assert [(c.minQuantity, c.priceLevel) for c in update.priceConditions] == [
        (5.0, 2),
        (10.5, 3),
        (20.0, 4),
    ]


@pytest.mark.parametrize("min_qty", [0, -1, -0.5])
def test_price_condition_rejects_non_positive_min_quantity(min_qty: float) -> None:
    with pytest.raises(ValidationError):
        PriceCondition(minQuantity=min_qty, priceLevel=2)


@pytest.mark.parametrize("price_level", [0, -1, 7, 99])
def test_price_condition_rejects_out_of_range_price_level(price_level: int) -> None:
    with pytest.raises(ValidationError):
        PriceCondition(minQuantity=2.0, priceLevel=price_level)


@pytest.mark.parametrize("price_level", [5, 6])
def test_price_condition_accepts_extra_price_levels(price_level: int) -> None:
    condition = PriceCondition(minQuantity=2.0, priceLevel=price_level)

    assert condition.priceLevel == price_level


@pytest.mark.parametrize(
    "conditions",
    [
        [
            {"minQuantity": 5.0, "priceLevel": 2},
            {"minQuantity": 5.0, "priceLevel": 3},
        ],
        [
            {"minQuantity": 5.0, "priceLevel": 2},
            {"minQuantity": 5.0 + 5e-10, "priceLevel": 3},
        ],
    ],
)
def test_product_rejects_duplicate_min_quantity(
    conditions: list[dict[str, float | int]],
) -> None:
    with pytest.raises(
        ValidationError,
        match="No se permiten condiciones de precio con cantidades mínimas duplicadas",
    ):
        BaseProduct.model_validate(
            {
                "name": "Prod",
                "unitName": "UND",
                "tags": [],
                "priceConditions": conditions,
            }
        )

    with pytest.raises(
        ValidationError,
        match="No se permiten condiciones de precio con cantidades mínimas duplicadas",
    ):
        UpdateProduct.model_validate({"priceConditions": conditions})
