from kardex.core.policies import (
    InvoiceLineInput,
    InvoiceTotalsInput,
    InvoiceTotalsPolicy,
    InvoiceTotalsResult,
)
from kardex.core.policies.invoices.invoice_totals_policy import InvoiceDiscountType


def _line(
    index: int,
    *,
    price: int = 0,
    quantity: int = 1,
    price_unit_factor: int = 1,
    discount_type: InvoiceDiscountType = "none",
    discount_value: int = 0,
) -> InvoiceLineInput:
    return InvoiceLineInput(
        index=index,
        price=price,
        quantity=quantity,
        price_unit_factor=price_unit_factor,
        discount_type=discount_type,
        discount_value=discount_value,
    )


def _calculate(
    lines: list[InvoiceLineInput],
    *,
    discount_type: InvoiceDiscountType | None = None,
    discount_value: int = 0,
    round_up: bool = False,
) -> InvoiceTotalsResult:
    return InvoiceTotalsPolicy.calculate(
        InvoiceTotalsInput(
            lines=tuple(lines),
            discount_type=discount_type,
            discount_value=discount_value,
            round_up=round_up,
        )
    )


def _assert_invariants(result: InvoiceTotalsResult) -> None:
    assert sum(line.sub_total for line in result.lines) == result.sub_total
    assert sum(line.total_discount for line in result.lines) == result.item_discounts
    assert sum(line.total for line in result.lines) == result.items_net_total
    assert result.total == result.items_net_total - result.invoice_discount
    assert result.sub_total >= 0
    assert result.item_discounts >= 0
    assert result.items_net_total >= 0
    assert result.invoice_discount >= 0
    assert result.total >= 0

    for line in result.lines:
        assert line.sub_total >= 0
        assert 0 <= line.total_discount <= line.sub_total
        assert line.total == line.sub_total - line.total_discount
        assert line.total >= 0


def test_three_lines_factor_three_distributes_cents_by_remainder() -> None:
    result = _calculate(
        [
            _line(0, price=100, quantity=1, price_unit_factor=3),
            _line(1, price=100, quantity=1, price_unit_factor=3),
            _line(2, price=100, quantity=1, price_unit_factor=3),
        ]
    )

    assert [line.sub_total for line in result.lines] == [34, 33, 33]
    assert [line.total_discount for line in result.lines] == [0, 0, 0]
    assert [line.total for line in result.lines] == [34, 33, 33]
    assert result.sub_total == 100
    assert result.item_discounts == 0
    assert result.items_net_total == 100
    assert result.invoice_discount == 0
    assert result.total == 100
    _assert_invariants(result)


def test_percentage_line_discount_rounds_once_and_distributes_cents() -> None:
    result = _calculate(
        [
            _line(
                0, price=1, quantity=1, discount_type="percentage", discount_value=50
            ),
            _line(
                1, price=1, quantity=1, discount_type="percentage", discount_value=50
            ),
            _line(
                2, price=1, quantity=1, discount_type="percentage", discount_value=50
            ),
        ]
    )

    assert [line.sub_total for line in result.lines] == [1, 1, 1]
    assert [line.total_discount for line in result.lines] == [1, 1, 0]
    assert [line.total for line in result.lines] == [0, 0, 1]
    assert result.sub_total == 3
    assert result.item_discounts == 2
    assert result.items_net_total == 1
    assert result.invoice_discount == 0
    assert result.total == 1
    _assert_invariants(result)


def test_invoice_amount_discount_does_not_create_item_discounts() -> None:
    result = _calculate(
        [
            _line(0, price=1),
            _line(1, price=1),
            _line(2, price=1),
        ],
        discount_type="amount",
        discount_value=1,
    )

    assert result.item_discounts == 0
    assert result.invoice_discount == 1
    assert result.items_net_total == 3
    assert result.total == 2
    _assert_invariants(result)


def test_invoice_percentage_discount_rounds_half_up() -> None:
    result = _calculate(
        [
            _line(0, price=1),
            _line(1, price=1),
            _line(2, price=1),
        ],
        discount_type="percentage",
        discount_value=50,
    )

    assert result.item_discounts == 0
    assert result.invoice_discount == 2
    assert result.items_net_total == 3
    assert result.total == 1
    _assert_invariants(result)


def test_line_amount_discount_is_clamped_to_gross() -> None:
    result = _calculate(
        [
            _line(
                0,
                price=100,
                quantity=1,
                discount_type="amount",
                discount_value=200,
            )
        ]
    )

    assert result.lines[0].sub_total == 100
    assert result.lines[0].total_discount == 100
    assert result.lines[0].total == 0
    assert result.item_discounts == 100
    assert result.items_net_total == 0
    assert result.total == 0
    _assert_invariants(result)


def test_zero_quantity_zero_factor_and_negative_values_are_safe() -> None:
    result = _calculate(
        [
            _line(0, price=100, quantity=0, price_unit_factor=3),
            _line(1, price=100, quantity=1, price_unit_factor=0),
            _line(2, price=-100, quantity=2),
            _line(3, price=100, quantity=-2),
        ]
    )

    assert [line.sub_total for line in result.lines] == [0, 100, 0, 0]
    assert result.sub_total == 100
    assert result.total == 100
    assert all(line.total >= 0 for line in result.lines)
    _assert_invariants(result)


def test_legacy_round_up_reproduces_whole_unit_behavior() -> None:
    result = _calculate(
        [_line(0, price=100, quantity=1, price_unit_factor=3)],
        round_up=True,
    )

    assert result.lines[0].sub_total == 100
    assert result.lines[0].total_discount == 0
    assert result.lines[0].total == 100
    assert result.sub_total == 100
    assert result.total == 100
    _assert_invariants(result)


def test_legacy_round_up_rounds_discounts_down() -> None:
    result = _calculate(
        [
            _line(
                0,
                price=1012,
                quantity=1,
                discount_type="percentage",
                discount_value=10,
            )
        ],
        discount_type="percentage",
        discount_value=10,
        round_up=True,
    )

    assert result.lines[0].sub_total == 1100
    assert result.lines[0].total_discount == 100
    assert result.lines[0].total == 1000
    assert result.item_discounts == 100
    assert result.items_net_total == 1000
    assert result.invoice_discount == 100
    assert result.total == 900
    _assert_invariants(result)


def test_mixed_discounts_keep_header_and_lines_consistent() -> None:
    result = _calculate(
        [
            _line(
                0,
                price=100,
                quantity=2,
                price_unit_factor=3,
                discount_type="percentage",
                discount_value=10,
            ),
            _line(
                1,
                price=33,
                quantity=1,
                discount_type="amount",
                discount_value=7,
            ),
            _line(2, price=199, quantity=1),
        ],
        discount_type="percentage",
        discount_value=5,
    )

    _assert_invariants(result)
    assert result.sub_total == 299
    assert result.item_discounts == 14
    assert result.items_net_total == 285
    assert result.invoice_discount == 14
    assert result.total == 271


def test_empty_invoice_returns_zero_totals() -> None:
    result = _calculate([], discount_type="percentage", discount_value=10)

    assert result.lines == ()
    assert result.sub_total == 0
    assert result.item_discounts == 0
    assert result.items_net_total == 0
    assert result.invoice_discount == 0
    assert result.total == 0
    _assert_invariants(result)
