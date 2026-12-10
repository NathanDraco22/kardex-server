from __future__ import annotations

import re

from kardex.core.policies.decisions.policy_decision import PolicyDecision

from .honduras_sar_models import HondurasBuyerType

FINAL_CONSUMER_ID_THRESHOLD_CENTS = 1_000_000
_ALLOWED_FINAL_CONSUMER_ID_TYPES = frozenset(
    {"DNI", "PASAPORTE", "CARNET_RESIDENTE", "RTN"}
)


class HondurasSarValidationPolicy:
    """Política pura de validación de comprador para facturación Honduras SAR."""

    @staticmethod
    def validate_buyer(
        *,
        buyer_type: HondurasBuyerType,
        total_cents: int,
        buyer_name: str,
        buyer_id_type: str = "",
        buyer_id_number: str = "",
        exempt_purchase_order: str = "",
        exonerated_registry: str = "",
        sag_registry: str = "",
    ) -> PolicyDecision:
        """Valida datos fiscales del comprador según tipo y umbral SAR."""
        name = buyer_name.strip()
        is_generic_name = not name or name.upper() == "CONSUMIDOR FINAL"
        id_type = buyer_id_type.strip()
        id_number = buyer_id_number.strip()

        if buyer_type == "finalConsumer":
            if total_cents > FINAL_CONSUMER_ID_THRESHOLD_CENTS:
                if is_generic_name:
                    return PolicyDecision(
                        allowed=False,
                        reason=(
                            "Para consumidor final con monto mayor a L 10,000.00 "
                            "se requiere el nombre real del comprador."
                        ),
                    )
                if id_type not in _ALLOWED_FINAL_CONSUMER_ID_TYPES:
                    return PolicyDecision(
                        allowed=False,
                        reason=(
                            "Para consumidor final con monto mayor a L 10,000.00 "
                            "se requiere un tipo de identificación válido "
                            "(DNI, PASAPORTE, CARNET_RESIDENTE o RTN)."
                        ),
                    )
                if not id_number:
                    return PolicyDecision(
                        allowed=False,
                        reason=(
                            "Para consumidor final con monto mayor a L 10,000.00 "
                            "se requiere el número de identificación."
                        ),
                    )
            return PolicyDecision(allowed=True)

        if buyer_type == "taxpayer":
            if is_generic_name:
                return PolicyDecision(
                    allowed=False,
                    reason=(
                        "Para contribuyente (con RTN) se requiere la razón social "
                        "o nombre real del comprador."
                    ),
                )
            if not re.fullmatch(r"\d{14}", id_number):
                return PolicyDecision(
                    allowed=False,
                    reason=(
                        "El RTN del contribuyente debe contener exactamente "
                        "14 dígitos numéricos."
                    ),
                )
            return PolicyDecision(allowed=True)

        if buyer_type == "exonerated":
            is_exonerated_generic = is_generic_name or name.upper() == "SIN CLIENTE"
            if is_exonerated_generic:
                return PolicyDecision(
                    allowed=False,
                    reason=(
                        "Para comprador exonerado se requiere el nombre o razón "
                        "social real del adquirente."
                    ),
                )
            if not id_number:
                return PolicyDecision(
                    allowed=False,
                    reason=(
                        "Para comprador exonerado se requiere el RTN o documento "
                        "de identificación del adquirente."
                    ),
                )
            has_exonerated_doc = any(
                val.strip()
                for val in (
                    exempt_purchase_order,
                    exonerated_registry,
                    sag_registry,
                )
            )
            if not has_exonerated_doc:
                return PolicyDecision(
                    allowed=False,
                    reason=(
                        "Para comprador exonerado se requiere al menos uno de: "
                        "orden de compra exenta, registro de exonerado o "
                        "registro SAG."
                    ),
                )
            return PolicyDecision(allowed=True)

        return PolicyDecision(
            allowed=False,
            reason=f"Tipo de comprador SAR no válido: {buyer_type}",
        )
