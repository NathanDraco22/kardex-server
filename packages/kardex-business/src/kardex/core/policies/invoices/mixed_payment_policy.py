from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from kardex.repos.v1.common.models import MixedPaymentPart, PaymentType

ALLOWED_MIXED_METHODS = frozenset({"cash", "card", "transfer"})


@dataclass(frozen=True)
class MixedPaymentDecision:
    """Resultado de validar la distribución de un pago combinado."""

    allowed: bool
    reason: str | None = None
    change_amount: int = 0
    applied_amounts: list[int] = field(default_factory=list)


class MixedPaymentPolicy:
    """Valida las reglas puras de un pago combinado (efectivo, tarjeta, transferencia)."""

    @staticmethod
    def evaluate(
        *,
        payment_type: PaymentType,
        total: int,
        parts: Sequence[MixedPaymentPart],
    ) -> MixedPaymentDecision:
        if payment_type != "mixed":
            if parts:
                return MixedPaymentDecision(
                    allowed=False,
                    reason=(
                        "Solo las facturas con pago combinado pueden incluir "
                        "tramos en mixedPayments."
                    ),
                )
            return MixedPaymentDecision(allowed=True)

        if len(parts) < 2:
            return MixedPaymentDecision(
                allowed=False,
                reason="Un pago combinado requiere al menos 2 métodos de pago.",
            )

        seen_methods: set[str] = set()
        for part in parts:
            if part.method not in ALLOWED_MIXED_METHODS:
                return MixedPaymentDecision(
                    allowed=False,
                    reason=f"Método no permitido en pago combinado: {part.method}.",
                )
            if part.method in seen_methods:
                return MixedPaymentDecision(
                    allowed=False,
                    reason=f"Método duplicado en pago combinado: {part.method}.",
                )
            seen_methods.add(part.method)
            if part.amount <= 0:
                return MixedPaymentDecision(
                    allowed=False,
                    reason="Cada tramo del pago combinado debe ser mayor a cero.",
                )

        total_paid = sum(part.amount for part in parts)
        if total_paid < total:
            return MixedPaymentDecision(
                allowed=False,
                reason="La suma de los pagos combinados no cubre el total de la factura.",
            )

        excess = total_paid - total
        if excess > 0:
            cash_parts = [part for part in parts if part.method == "cash"]
            if not cash_parts:
                return MixedPaymentDecision(
                    allowed=False,
                    reason=(
                        "Solo el tramo en efectivo puede exceder el total "
                        "para generar cambio."
                    ),
                )
            if cash_parts[0].amount <= excess:
                return MixedPaymentDecision(
                    allowed=False,
                    reason=(
                        "El efectivo recibido debe cubrir su tramo sin generar "
                        "cambio mayor o igual al efectivo entregado."
                    ),
                )

        applied_amounts: list[int] = []
        for part in parts:
            if part.method == "cash" and excess > 0:
                applied_amounts.append(part.amount - excess)
            else:
                applied_amounts.append(part.amount)

        return MixedPaymentDecision(
            allowed=True,
            change_amount=excess,
            applied_amounts=applied_amounts,
        )
