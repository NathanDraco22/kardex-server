from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from kardex.repos.v1.common.models.fiscal_models import (
    FiscalTaxBreakdown,
    FiscalTaxLine,
)
from kardex.repos.v1.common.models.sale_item import SaleItem


def round_half_up(numerator: int, denominator: int) -> int:
    """Redondeo entero half-up seguro para montos no negativos en centavos."""
    if denominator <= 0:
        raise ValueError("El denominador debe ser mayor que cero.")
    if numerator <= 0:
        return 0
    return (numerator * 2 + denominator) // (2 * denominator)


class HondurasSarTaxPolicy:
    """Política pura de cálculo de ISV y desglose fiscal para Honduras SAR."""

    def __init__(
        self,
        *,
        prices_include_tax: bool = True,
        default_tax_rate: float = 15.0,
    ) -> None:
        self._prices_include_tax = prices_include_tax
        self._default_tax_rate = default_tax_rate

    def _compute_line_tax(self, effective_net: int, rate_bps: int) -> int:
        if effective_net <= 0 or rate_bps <= 0:
            return 0
        if self._prices_include_tax:
            base = round_half_up(effective_net * 10000, 10000 + rate_bps)
            return effective_net - base
        return round_half_up(effective_net * rate_bps, 10000)

    def calculate_breakdown(
        self,
        items: Sequence[SaleItem],
        *,
        invoice_discount: int = 0,
        is_exonerated: bool = False,
    ) -> tuple[FiscalTaxBreakdown, list[int]]:
        """Calcula el desglose fiscal SAR y el ISV por línea."""
        if not items:
            return FiscalTaxBreakdown(), []

        line_nets = [max(0, item.subTotal - item.totalDiscount) for item in items]
        total_net = sum(line_nets)

        allocated = [0] * len(line_nets)
        if invoice_discount > 0 and total_net > 0:
            allocated = [(invoice_discount * ln) // total_net for ln in line_nets]
            residual = invoice_discount - sum(allocated)
            if residual > 0:
                max_idx = max(range(len(line_nets)), key=lambda idx: line_nets[idx])
                allocated[max_idx] += residual

        effective_nets = [
            max(0, ln - alloc) for ln, alloc in zip(line_nets, allocated)
        ]

        exempt_amount = 0
        exonerated_amount = 0
        non_subject_amount = 0
        zero_rate_amount = 0
        taxed_groups: dict[float, list[int]] = defaultdict(list)

        for idx, item in enumerate(items):
            effective_net = effective_nets[idx]
            category = item.taxCategory
            if is_exonerated and category == "taxed":
                category = "exonerated"

            if category == "taxed":
                rate = item.taxRate if item.taxRate > 0 else self._default_tax_rate
                taxed_groups[rate].append(idx)
            elif category == "exempt":
                exempt_amount += effective_net
            elif category == "exonerated":
                exonerated_amount += effective_net
            elif category == "nonSubject":
                non_subject_amount += effective_net
            elif category == "zeroRate":
                zero_rate_amount += effective_net

        line_ivas = [0] * len(items)
        tax_lines: list[FiscalTaxLine] = []
        total_tax = 0

        for rate in sorted(taxed_groups.keys()):
            group_indices = taxed_groups[rate]
            subtotal = sum(effective_nets[idx] for idx in group_indices)
            rate_bps = round(rate * 100)

            if self._prices_include_tax:
                base = round_half_up(subtotal * 10000, 10000 + rate_bps)
                isv = subtotal - base
            else:
                base = subtotal
                isv = round_half_up(subtotal * rate_bps, 10000)

            tax_lines.append(
                FiscalTaxLine(rate=rate, baseAmount=base, taxAmount=isv)
            )
            total_tax += isv

            group_line_tax_sum = 0
            for idx in group_indices:
                line_isv = self._compute_line_tax(effective_nets[idx], rate_bps)
                line_ivas[idx] = line_isv
                group_line_tax_sum += line_isv

            tax_residual = isv - group_line_tax_sum
            if tax_residual != 0 and group_indices:
                max_group_idx = max(
                    group_indices,
                    key=lambda idx: effective_nets[idx],
                )
                line_ivas[max_group_idx] += tax_residual

        breakdown = FiscalTaxBreakdown(
            taxLines=tax_lines,
            exemptAmount=exempt_amount,
            exoneratedAmount=exonerated_amount,
            nonSubjectAmount=non_subject_amount,
            zeroRateAmount=zero_rate_amount,
            totalTax=total_tax,
        )
        return breakdown, line_ivas
