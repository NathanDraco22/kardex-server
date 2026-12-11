from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

InvoiceDiscountType = Literal["none", "percentage", "amount"]

MICROS_PER_CENT = 1_000_000
CENTS_PER_WHOLE_UNIT = 100


def div_round_half_up(numerator: int, denominator: int) -> int:
    """Divide enteros no negativos con redondeo half-up (no bancario)."""

    if denominator <= 0:
        raise ValueError("denominator must be positive")
    return (numerator * 2 + denominator) // (2 * denominator)


def round_up_whole_unit(cents: int) -> int:
    """Redondea centavos hacia arriba a la siguiente unidad entera de moneda."""

    if cents <= 0:
        return 0
    return ((cents + CENTS_PER_WHOLE_UNIT - 1) // CENTS_PER_WHOLE_UNIT) * (
        CENTS_PER_WHOLE_UNIT
    )


def round_down_whole_unit(cents: int) -> int:
    """Redondea centavos hacia abajo a la unidad entera anterior de moneda."""

    if cents <= 0:
        return 0
    return (cents // CENTS_PER_WHOLE_UNIT) * CENTS_PER_WHOLE_UNIT


def round_micros_to_cents(micros: int) -> int:
    """Convierte micro-centavos a centavos con redondeo half-up."""

    return div_round_half_up(micros, MICROS_PER_CENT)


@dataclass(frozen=True)
class InvoiceLineInput:
    index: int
    price: int
    quantity: int
    price_unit_factor: int = 1
    discount_type: InvoiceDiscountType = "none"
    discount_value: int = 0


@dataclass(frozen=True)
class InvoiceTotalsInput:
    lines: Sequence[InvoiceLineInput]
    discount_type: InvoiceDiscountType | None = None
    discount_value: int = 0
    round_up: bool = False


@dataclass(frozen=True)
class InvoiceLineResult:
    index: int
    sub_total: int
    total_discount: int
    total: int


@dataclass(frozen=True)
class InvoiceTotalsResult:
    lines: tuple[InvoiceLineResult, ...]
    sub_total: int
    item_discounts: int
    items_net_total: int
    invoice_discount: int
    total: int


def _clamp_percentage(value: int) -> int:
    return max(0, min(int(value or 0), 100))


def _distribute_residual(
    bases: list[int],
    remainders: list[int],
    target: int,
    indices: list[int],
    capacities: list[int] | None = None,
) -> list[int]:
    """Reparte centavos residuales por mayor remainder y menor índice."""

    allocated = list(bases)
    residual = target - sum(allocated)
    if residual <= 0:
        return allocated

    order = sorted(
        range(len(bases)),
        key=lambda position: (-remainders[position], indices[position]),
    )

    while residual > 0:
        progressed = False
        for position in order:
            if residual <= 0:
                break
            if capacities is not None and allocated[position] >= capacities[position]:
                continue
            allocated[position] += 1
            residual -= 1
            progressed = True
        if not progressed:
            break

    return allocated


class InvoiceTotalsPolicy:
    """Aritmética pura de líneas y totales de factura, previa a impuestos.

    El modo normal trabaja en micro-centavos (1 centavo = 1_000_000 micros)
    para no perder fracciones al redondear cada línea por separado. El
    subtotal, los descuentos de línea y el descuento global se redondean una
    sola vez a nivel de totales y luego se reparten entre las líneas.

    El modo legado (`round_up=True`) reproduce el comportamiento histórico de
    `roundUpInvoiceTotals`: subtotales hacia arriba y descuentos hacia abajo a
    unidades enteras de la moneda.
    """

    @staticmethod
    def calculate(data: InvoiceTotalsInput) -> InvoiceTotalsResult:
        if data.round_up:
            return InvoiceTotalsPolicy._calculate_legacy(data)
        return InvoiceTotalsPolicy._calculate_micros(data)

    @staticmethod
    def _calculate_micros(data: InvoiceTotalsInput) -> InvoiceTotalsResult:
        indices: list[int] = []
        gross_micros_values: list[int] = []
        discount_micros_values: list[int] = []

        for line in data.lines:
            factor = max(int(line.price_unit_factor or 1), 1)
            quantity = max(int(line.quantity or 0), 0)
            price = max(int(line.price or 0), 0)

            gross_micros = div_round_half_up(
                price * quantity * MICROS_PER_CENT,
                factor,
            )

            if line.discount_type == "percentage":
                percentage = _clamp_percentage(line.discount_value)
                discount_micros = div_round_half_up(
                    gross_micros * percentage,
                    100,
                )
            elif line.discount_type == "amount":
                discount_micros = min(
                    max(int(line.discount_value or 0), 0) * MICROS_PER_CENT,
                    gross_micros,
                )
            else:
                discount_micros = 0

            indices.append(int(line.index))
            gross_micros_values.append(gross_micros)
            discount_micros_values.append(discount_micros)

        gross_sum = sum(gross_micros_values)
        discount_sum = sum(discount_micros_values)
        net_sum = gross_sum - discount_sum

        sub_total_target = round_micros_to_cents(gross_sum)
        item_discounts_target = max(
            0,
            min(round_micros_to_cents(discount_sum), sub_total_target),
        )
        items_net_target = sub_total_target - item_discounts_target

        if data.discount_type == "percentage":
            invoice_discount_micros = div_round_half_up(
                net_sum * _clamp_percentage(data.discount_value),
                100,
            )
        elif data.discount_type == "amount":
            invoice_discount_micros = min(
                max(int(data.discount_value or 0), 0) * MICROS_PER_CENT,
                net_sum,
            )
        else:
            invoice_discount_micros = 0

        invoice_discount_target = max(
            0,
            min(
                round_micros_to_cents(invoice_discount_micros),
                items_net_target,
            ),
        )

        sub_totals = _distribute_residual(
            [micros // MICROS_PER_CENT for micros in gross_micros_values],
            [micros % MICROS_PER_CENT for micros in gross_micros_values],
            sub_total_target,
            indices,
        )
        discounts = _distribute_residual(
            [micros // MICROS_PER_CENT for micros in discount_micros_values],
            [micros % MICROS_PER_CENT for micros in discount_micros_values],
            item_discounts_target,
            indices,
            capacities=sub_totals,
        )

        line_results = tuple(
            InvoiceLineResult(
                index=index,
                sub_total=sub_total,
                total_discount=discount,
                total=sub_total - discount,
            )
            for index, sub_total, discount in zip(indices, sub_totals, discounts)
        )

        items_net_total = sum(line.total for line in line_results)
        total = max(0, items_net_total - invoice_discount_target)

        return InvoiceTotalsResult(
            lines=line_results,
            sub_total=sum(line.sub_total for line in line_results),
            item_discounts=sum(line.total_discount for line in line_results),
            items_net_total=items_net_total,
            invoice_discount=invoice_discount_target,
            total=total,
        )

    @staticmethod
    def _calculate_legacy(data: InvoiceTotalsInput) -> InvoiceTotalsResult:
        line_results: list[InvoiceLineResult] = []

        for line in data.lines:
            factor = max(int(line.price_unit_factor or 1), 1)
            quantity = max(int(line.quantity or 0), 0)
            price = max(int(line.price or 0), 0)

            gross_cents = div_round_half_up(price * quantity, factor)
            sub_total = round_up_whole_unit(gross_cents)

            if line.discount_type == "percentage":
                discount_cents = div_round_half_up(
                    sub_total * _clamp_percentage(line.discount_value),
                    100,
                )
            elif line.discount_type == "amount":
                discount_cents = min(
                    max(int(line.discount_value or 0), 0),
                    sub_total,
                )
            else:
                discount_cents = 0

            total_discount = min(
                round_down_whole_unit(discount_cents),
                sub_total,
            )

            line_results.append(
                InvoiceLineResult(
                    index=int(line.index),
                    sub_total=sub_total,
                    total_discount=total_discount,
                    total=sub_total - total_discount,
                )
            )

        items_net_total = sum(line.total for line in line_results)
        item_discounts = sum(line.total_discount for line in line_results)

        if data.discount_type == "percentage":
            invoice_discount = round_down_whole_unit(
                div_round_half_up(
                    items_net_total * _clamp_percentage(data.discount_value),
                    100,
                )
            )
        elif data.discount_type == "amount":
            invoice_discount = round_down_whole_unit(
                min(
                    max(int(data.discount_value or 0), 0),
                    items_net_total,
                )
            )
        else:
            invoice_discount = 0

        total = max(0, items_net_total - invoice_discount)

        return InvoiceTotalsResult(
            lines=tuple(line_results),
            sub_total=sum(line.sub_total for line in line_results),
            item_discounts=item_discounts,
            items_net_total=items_net_total,
            invoice_discount=invoice_discount,
            total=total,
        )
