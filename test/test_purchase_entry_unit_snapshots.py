import pytest

from kardex.core.purchase_entry_register._shared import (
    build_purchase_items,
    resolve_unit_metadata,
)
from kardex.repos.v1.products import ProductInDb
from kardex.repos.v1.products.models.product_model import ExtraUnit
from kardex.repos.v1.purchase_entries import CreatePurchaseEntryItem
from kardex.tools import InvalidOperation


def _product(
    *,
    unit_name: str = "Tableta",
    extra_units: list[ExtraUnit] | None = None,
    default_unit_index: int = 0,
    price_unit_factor: int = 1,
) -> ProductInDb:
    return ProductInDb(
        id="p1",
        name="Acetaminofén 500mg",
        unitName=unit_name,
        tags=[],
        extraUnits=extra_units or [],
        defaultUnitIndex=default_unit_index,
        priceUnitFactor=price_unit_factor,
        createdAt=0,
    )


def _pharmacy_product(*, price_unit_factor: int = 30) -> ProductInDb:
    return _product(
        extra_units=[
            ExtraUnit(name="Blister x10", conversionFactor=10),
            ExtraUnit(name="Caja x30", conversionFactor=30),
        ],
        default_unit_index=1,
        price_unit_factor=price_unit_factor,
    )


def test_unit_name_comes_from_conversion_factor():
    product = _pharmacy_product()

    base = resolve_unit_metadata(product, 1)
    blister = resolve_unit_metadata(product, 10)
    box = resolve_unit_metadata(product, 30)

    assert base.unitName == "Tableta"
    assert blister.unitName == "Blister x10"
    assert box.unitName == "Caja x30"


def test_price_unit_name_uses_product_factor_not_default_unit():
    product = _pharmacy_product(price_unit_factor=30)

    metadata = resolve_unit_metadata(product, 10)

    assert metadata.unitName == "Blister x10"
    assert metadata.priceUnitName == "Caja x30"
    # El contrato existente conserva la unidad por defecto del producto.
    assert metadata.standardUnitName == "Blister x10"
    assert metadata.standardUnitFactor == 10


def test_price_unit_name_falls_back_to_base_unit_when_factor_is_one():
    product = _pharmacy_product(price_unit_factor=1)

    metadata = resolve_unit_metadata(product, 30)

    assert metadata.unitName == "Caja x30"
    assert metadata.priceUnitName == "Tableta"


def test_price_unit_name_falls_back_when_factor_has_no_extra_unit():
    product = _pharmacy_product(price_unit_factor=7)

    metadata = resolve_unit_metadata(product, 30)

    assert metadata.unitName == "Caja x30"
    assert metadata.priceUnitName == "Tableta"


def test_conversion_factor_outside_product_units_is_rejected():
    product = _pharmacy_product()

    with pytest.raises(InvalidOperation, match="INVALID_CONVERSION_FACTOR"):
        resolve_unit_metadata(product, 15)


@pytest.mark.parametrize(
    ("conversion_factor", "client_unit_name", "expected_unit_name"),
    [
        (1, "Caja x30", "Tableta"),
        (30, "Blister x10", "Caja x30"),
    ],
)
def test_build_items_ignores_conflicting_client_unit_name(
    conversion_factor: int,
    client_unit_name: str,
    expected_unit_name: str,
):
    product = _pharmacy_product(price_unit_factor=30)
    item = CreatePurchaseEntryItem(
        productId="p1",
        unitName=client_unit_name,
        conversionFactor=conversion_factor,
        quantity=10,
        cost=1000,
    )

    built, _ = build_purchase_items(
        [item],
        {"p1": product},
        invoice_basis_points=0,
        additional_basis_points=0,
        cost_invoice_basis_points=0,
        cost_additional_basis_points=0,
    )

    assert built[0].unitName == expected_unit_name
    assert built[0].priceUnitName == "Caja x30"
    assert built[0].conversionFactor == conversion_factor
    assert built[0].priceUnitFactor == 30
