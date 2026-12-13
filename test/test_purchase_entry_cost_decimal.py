import pytest
from pydantic import ValidationError

from kardex.core.policies.inventory import (
    PurchaseEntryPricingPolicy,
    cost_decimal_to_cents,
    normalize_cost_decimal,
)
from kardex.core.purchase_entry_register._shared import (
    build_purchase_items,
    recalculate_purchase_items,
)
from kardex.repos.v1.products import ProductInDb
from kardex.repos.v1.products.models.product_model import ExtraUnit
from kardex.repos.v1.purchase_entries import CreatePurchaseEntryItem


def _make_product(price_unit_factor: int = 1) -> ProductInDb:
    return ProductInDb(
        id="p1",
        name="Acetaminofén 500mg",
        code="ACE-1",
        brandName="Genérico",
        unitName="tableta",
        tags=[],
        priceUnitFactor=price_unit_factor,
        extraUnits=[ExtraUnit(name="Caja x30", conversionFactor=30)],
        defaultUnitIndex=1,
        createdAt=0,
    )


def test_normalize_and_convert_cost_decimal() -> None:
    assert normalize_cost_decimal(None) is None
    assert normalize_cost_decimal(-1.5) == 0.0
    assert normalize_cost_decimal(333.33334) == 333.3333
    assert normalize_cost_decimal(333.33335) == 333.3334
    assert normalize_cost_decimal(125.55) == 125.55
    assert cost_decimal_to_cents(333.3333) == 333
    assert cost_decimal_to_cents(333.5) == 334
    assert cost_decimal_to_cents(125.55) == 126
    assert cost_decimal_to_cents(-5.0) == 0


def test_calculate_line_box_30_with_cost_decimal() -> None:
    line = PurchaseEntryPricingPolicy.calculate_line(
        cost=333,
        cost_decimal=333.3333,
        quantity=30,
        price_unit_factor=1,
    )
    assert line.grossSubtotal == 10000
    assert line.finalLineTotal == 10000
    assert line.effectiveBaseUnitCost == 333
    assert line.effectivePriceUnitCost == 333


def test_calculate_line_10_boxes_30_with_cost_decimal() -> None:
    line = PurchaseEntryPricingPolicy.calculate_line(
        cost=333,
        cost_decimal=333.3333,
        quantity=300,
        price_unit_factor=1,
    )
    assert line.grossSubtotal == 100000
    assert line.finalLineTotal == 100000


def test_calculate_line_without_cost_decimal_uses_integer_cost() -> None:
    line = PurchaseEntryPricingPolicy.calculate_line(
        cost=333,
        cost_decimal=None,
        quantity=30,
        price_unit_factor=1,
    )
    assert line.grossSubtotal == 9990
    assert line.finalLineTotal == 9990


def test_calculate_line_with_price_unit_factor_discounts_and_tax() -> None:
    # price_unit_factor=12, cost_decimal=1000.0005 -> 1000.0005 * 12 / 12 = 1000.0005 -> 1000
    # Con quantity=24: 1000.0005 * 24 / 12 = 2000.001 -> 2000
    line = PurchaseEntryPricingPolicy.calculate_line(
        cost=1000,
        cost_decimal=1000.0005,
        quantity=24,
        price_unit_factor=12,
        discount_type="percentage",
        discount_value=10,
        invoice_basis_points=500,
        tax_basis_points=1500,
    )
    assert line.grossSubtotal == 2000
    assert line.discountAmount == 200
    assert line.netLineTotal == 1800
    # after invoice discount (5%): 1800 - 90 = 1710; tax 15%: 256.5 -> 257; final: 1967
    assert line.taxAmount == 257
    assert line.finalLineTotal == 1967


def test_build_and_recalculate_purchase_items_preserve_cost_decimal() -> None:
    product = _make_product(price_unit_factor=1)
    item = CreatePurchaseEntryItem(
        productId="p1",
        conversionFactor=30,
        quantity=30,
        cost=0,
        costDecimal=333.3333,
    )

    built, totals = build_purchase_items(
        [item],
        {"p1": product},
        invoice_basis_points=0,
        additional_basis_points=0,
        cost_invoice_basis_points=0,
        cost_additional_basis_points=0,
    )

    assert len(built) == 1
    assert built[0].cost == 333
    assert built[0].costDecimal == 333.3333
    assert built[0].grossSubtotal == 10000
    assert built[0].finalLineTotal == 10000
    assert totals.total == 10000

    rebuilt, rebuilt_totals = recalculate_purchase_items(
        built,
        invoice_basis_points=0,
        additional_basis_points=0,
        cost_invoice_basis_points=0,
        cost_additional_basis_points=0,
    )

    assert len(rebuilt) == 1
    assert rebuilt[0].cost == 333
    assert rebuilt[0].costDecimal == 333.3333
    assert rebuilt[0].grossSubtotal == 10000
    assert rebuilt[0].finalLineTotal == 10000
    assert rebuilt_totals.total == 10000


def test_cost_decimal_rejects_and_sanitizes_non_finite_values() -> None:
    for invalid in (float("inf"), float("-inf"), float("nan")):
        with pytest.raises(ValidationError):
            CreatePurchaseEntryItem(
                productId="p1",
                quantity=1,
                cost=0,
                costDecimal=invalid,
            )

        assert normalize_cost_decimal(invalid) == 0.0
        assert cost_decimal_to_cents(invalid) == 0
        line = PurchaseEntryPricingPolicy.calculate_line(
            cost=0,
            cost_decimal=invalid,
            quantity=5,
        )
        assert line.grossSubtotal == 0
        assert line.finalLineTotal == 0
