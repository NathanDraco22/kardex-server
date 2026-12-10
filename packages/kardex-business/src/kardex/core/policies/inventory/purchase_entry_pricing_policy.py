import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

PurchaseEntryDiscountType = Literal["none", "percentage", "amount"]

MAX_BASIS_POINTS = 10_000
COST_DECIMAL_PLACES = Decimal("0.000001")


def normalize_cost_decimal(value: float | None) -> float | None:
    """Normaliza un costo unitario decimal a 6 decimales (half-up), clamp >= 0."""

    if value is None:
        return None
    numeric = float(value)
    if not math.isfinite(numeric):
        return 0.0
    safe_value = max(numeric, 0.0)
    return float(
        Decimal(str(safe_value)).quantize(
            COST_DECIMAL_PLACES, rounding=ROUND_HALF_UP
        )
    )


def cost_decimal_to_cents(value: float) -> int:
    """Convierte un costo unitario decimal a centavos enteros (half-up)."""

    numeric = float(value)
    if not math.isfinite(numeric):
        return 0
    safe_value = max(numeric, 0.0)
    return int(
        (Decimal(str(safe_value)) * Decimal(100)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )


def div_round_half_up(numerator: int, denominator: int) -> int:
    """Divide enteros con redondeo half-up, igual que Dart (no banker's).

    Se usa para todo cálculo de dinero en centavos. `round()` de Python usa
    redondeo bancario y descuadra contra el frontend.
    """

    if denominator <= 0:
        raise ValueError("denominator must be positive")
    if numerator >= 0:
        return (numerator + denominator // 2) // denominator
    return -((-numerator + denominator // 2) // denominator)


def to_basis_points(percent: float) -> int:
    """Convierte un porcentaje (0..100) a basis points enteros (0..10000)."""

    basis_points = int(
        (Decimal(str(percent)) * 100).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )
    return max(0, min(basis_points, MAX_BASIS_POINTS))


@dataclass(frozen=True)
class PurchaseEntryLineCalculation:
    grossSubtotal: int
    discountAmount: int
    netLineTotal: int
    taxAmount: int
    finalLineTotal: int
    totalQuantity: int
    effectiveBaseUnitCost: int
    effectivePriceUnitCost: int


@dataclass(frozen=True)
class PurchaseEntryTotalsCalculation:
    itemsSubtotal: int
    invoiceDiscountAmount: int
    additionalDiscountAmount: int
    taxAmount: int
    total: int


class PurchaseEntryPricingPolicy:
    """Arimética pura de líneas y totales de una entrada por compra.

    Convenciones:
    - `cost` en centavos por unidad de precio.
    - `quantity` y `bonus_quantity` en unidades base.
    - `price_unit_factor` expresa cuántas unidades base tiene la unidad de
      precio (1, 12, 30, 100...).
    - Los descuentos globales se aplican como basis points en cascada.
    - `calculate_totals` usa `netLineTotal` (antes de descuentos globales);
      `finalLineTotal` es solo la base de los costos de inventario.
    """

    @staticmethod
    def calculate_line(
        cost: int,
        quantity: int,
        bonus_quantity: int = 0,
        price_unit_factor: int = 1,
        discount_type: PurchaseEntryDiscountType = "none",
        discount_value: int = 0,
        invoice_basis_points: int = 0,
        additional_basis_points: int = 0,
        tax_basis_points: int = 0,
        cost_decimal: float | None = None,
    ) -> PurchaseEntryLineCalculation:
        safe_factor = max(int(price_unit_factor or 1), 1)
        safe_quantity = max(int(quantity or 0), 0)
        safe_bonus = max(int(bonus_quantity or 0), 0)
        safe_cost = max(int(cost or 0), 0)

        if cost_decimal is not None:
            numeric_decimal = float(cost_decimal)
            safe_input = (
                max(numeric_decimal, 0.0)
                if math.isfinite(numeric_decimal)
                else 0.0
            )
            safe_dec = Decimal(str(safe_input)).quantize(
                COST_DECIMAL_PLACES, rounding=ROUND_HALF_UP
            )
            gross_subtotal = int(
                (
                    safe_dec
                    * Decimal(100)
                    * Decimal(safe_quantity)
                    / Decimal(safe_factor)
                ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            )
        else:
            gross_subtotal = div_round_half_up(
                safe_cost * safe_quantity,
                safe_factor,
            )

        if discount_type == "percentage":
            percent = max(0, min(int(discount_value or 0), 100))
            discount_amount = div_round_half_up(gross_subtotal * percent, 100)
        elif discount_type == "amount":
            discount_amount = min(
                max(int(discount_value or 0), 0),
                gross_subtotal,
            )
        else:
            discount_amount = 0

        net_line_total = max(0, gross_subtotal - discount_amount)

        safe_invoice_bp = max(
            0, min(int(invoice_basis_points or 0), MAX_BASIS_POINTS)
        )
        line_invoice_discount = div_round_half_up(
            net_line_total * safe_invoice_bp,
            MAX_BASIS_POINTS,
        )
        after_invoice = net_line_total - line_invoice_discount

        safe_additional_bp = max(
            0, min(int(additional_basis_points or 0), MAX_BASIS_POINTS)
        )
        line_additional_discount = div_round_half_up(
            after_invoice * safe_additional_bp,
            MAX_BASIS_POINTS,
        )
        after_discounts = max(0, after_invoice - line_additional_discount)

        safe_tax_bp = max(0, min(int(tax_basis_points or 0), MAX_BASIS_POINTS))
        tax_amount = div_round_half_up(
            after_discounts * safe_tax_bp,
            MAX_BASIS_POINTS,
        )
        final_line_total = after_discounts + tax_amount

        total_quantity = safe_quantity + safe_bonus

        if total_quantity > 0:
            effective_base_unit_cost = div_round_half_up(
                final_line_total,
                total_quantity,
            )
            effective_price_unit_cost = div_round_half_up(
                final_line_total * safe_factor,
                total_quantity,
            )
        else:
            effective_base_unit_cost = 0
            effective_price_unit_cost = 0

        return PurchaseEntryLineCalculation(
            grossSubtotal=gross_subtotal,
            discountAmount=discount_amount,
            netLineTotal=net_line_total,
            taxAmount=tax_amount,
            finalLineTotal=final_line_total,
            totalQuantity=total_quantity,
            effectiveBaseUnitCost=effective_base_unit_cost,
            effectivePriceUnitCost=effective_price_unit_cost,
        )

    @staticmethod
    def calculate_totals(
        net_line_totals: list[int],
        invoice_basis_points: int = 0,
        additional_basis_points: int = 0,
        apply_tax_flags: list[bool] | None = None,
        tax_basis_points: int = 0,
    ) -> PurchaseEntryTotalsCalculation:
        items_subtotal = sum(max(int(total or 0), 0) for total in net_line_totals)

        safe_invoice_bp = max(
            0, min(int(invoice_basis_points or 0), MAX_BASIS_POINTS)
        )
        invoice_discount_amount = div_round_half_up(
            items_subtotal * safe_invoice_bp,
            MAX_BASIS_POINTS,
        )
        after_invoice_discount = items_subtotal - invoice_discount_amount

        safe_additional_bp = max(
            0, min(int(additional_basis_points or 0), MAX_BASIS_POINTS)
        )
        additional_discount_amount = div_round_half_up(
            after_invoice_discount * safe_additional_bp,
            MAX_BASIS_POINTS,
        )
        after_additional_discount = max(
            0, after_invoice_discount - additional_discount_amount
        )

        safe_tax_bp = max(0, min(int(tax_basis_points or 0), MAX_BASIS_POINTS))
        tax_amount = 0
        if apply_tax_flags is not None and safe_tax_bp > 0:
            taxable_subtotal = sum(
                max(int(total or 0), 0)
                for total, apply_tax in zip(net_line_totals, apply_tax_flags)
                if apply_tax
            )
            taxable_invoice_disc = div_round_half_up(
                taxable_subtotal * safe_invoice_bp,
                MAX_BASIS_POINTS,
            )
            taxable_after_invoice = taxable_subtotal - taxable_invoice_disc
            taxable_additional_disc = div_round_half_up(
                taxable_after_invoice * safe_additional_bp,
                MAX_BASIS_POINTS,
            )
            taxable_net = max(0, taxable_after_invoice - taxable_additional_disc)
            tax_amount = div_round_half_up(
                taxable_net * safe_tax_bp,
                MAX_BASIS_POINTS,
            )

        total = after_additional_discount + tax_amount

        return PurchaseEntryTotalsCalculation(
            itemsSubtotal=items_subtotal,
            invoiceDiscountAmount=invoice_discount_amount,
            additionalDiscountAmount=additional_discount_amount,
            taxAmount=tax_amount,
            total=total,
        )
