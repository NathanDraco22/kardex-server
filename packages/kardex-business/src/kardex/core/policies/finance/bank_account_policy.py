from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from kardex.tools.kardex_exceptions import InvalidOperation

BANK_ACCOUNT_REQUIRED_PAYMENT_TYPES = ("transfer", "card")
NON_BANK_PAYMENT_TYPES = ("cash", "credit")
MAX_ACCOUNT_NAME_LENGTH = 24
MAX_HOLDER_NAME_LENGTH = 64
MAX_ACCOUNT_NUMBER_LENGTH = 32


class BankAccountPolicy:
    """Reglas de negocio puras para cuentas bancarias en pagos y catálogos."""

    @staticmethod
    def requires_bank_account(use_bank_accounts: bool, payment_type: str) -> bool:
        """Retorna True solo si las cuentas bancarias están activas y el pago es transfer o card."""
        return (
            bool(use_bank_accounts)
            and payment_type in BANK_ACCOUNT_REQUIRED_PAYMENT_TYPES
        )

    @staticmethod
    def validate_payment_bank_account(
        use_bank_accounts: bool,
        payment_type: str,
        bank_account_id: str | None,
    ) -> str | None:
        """Valida o normaliza el `bankAccountId` según la configuración y tipo de pago.

        - Si `requires_bank_account` es True y `bank_account_id` está vacío/None,
          lanza `InvalidOperation`.
        - Si `payment_type` es `cash` o `credit`, limpia/ignora `bankAccountId` (`None`).
        """
        if payment_type in NON_BANK_PAYMENT_TYPES:
            return None

        cleaned_id = bank_account_id.strip() if bank_account_id else ""
        if BankAccountPolicy.requires_bank_account(use_bank_accounts, payment_type):
            if not cleaned_id:
                raise InvalidOperation(
                    "Debe seleccionar una cuenta bancaria para pagos por transferencia o tarjeta"
                )
            return cleaned_id

        return cleaned_id or None

    @staticmethod
    def validate_mixed_payment_bank_accounts(
        use_bank_accounts: bool,
        parts: Sequence[Any],
    ) -> list[Any]:
        """Valida cada parte de un pago combinado con `validate_payment_bank_account`."""
        validated_parts: list[Any] = []
        for part in parts:
            if isinstance(part, dict):
                payment_type = str(
                    part.get("method") or part.get("paymentType") or ""
                )
                bank_account_id = part.get("bankAccountId")
                validated_id = BankAccountPolicy.validate_payment_bank_account(
                    use_bank_accounts, payment_type, bank_account_id
                )
                validated_parts.append({**part, "bankAccountId": validated_id})
            else:
                payment_type = str(
                    getattr(part, "method", None)
                    or getattr(part, "paymentType", "")
                )
                bank_account_id = getattr(part, "bankAccountId", None)
                validated_id = BankAccountPolicy.validate_payment_bank_account(
                    use_bank_accounts, payment_type, bank_account_id
                )
                if hasattr(part, "model_copy"):
                    validated_parts.append(
                        part.model_copy(update={"bankAccountId": validated_id})
                    )
                else:
                    setattr(part, "bankAccountId", validated_id)
                    validated_parts.append(part)
        return validated_parts

    @staticmethod
    def validate_bank_account_fields(
        bank_code: str,
        bank_name: str,
        account_name: str,
        holder_name: str = "",
        account_number: str = "",
    ) -> tuple[str, str, str, str]:
        """Valida y normaliza los campos de una cuenta bancaria.

        `bankCode` se normaliza a mayúsculas y `holderName` / `accountNumber`
        son opcionales.
        """
        required_fields = (
            ("bankCode", bank_code),
            ("bankName", bank_name),
            ("accountName", account_name),
        )
        cleaned: list[str] = []
        for field_name, value in required_fields:
            trimmed = value.strip() if isinstance(value, str) else ""
            if not trimmed:
                raise InvalidOperation(
                    f"El campo '{field_name}' es obligatorio y no puede estar vacío"
                )
            if field_name == "bankCode":
                trimmed = trimmed.upper()
            cleaned.append(trimmed)

        clean_account_name = cleaned[2]
        if len(clean_account_name) > MAX_ACCOUNT_NAME_LENGTH:
            raise InvalidOperation(
                f"El alias de la cuenta no puede exceder {MAX_ACCOUNT_NAME_LENGTH} caracteres"
            )

        clean_holder = holder_name.strip() if isinstance(holder_name, str) else ""
        if len(clean_holder) > MAX_HOLDER_NAME_LENGTH:
            raise InvalidOperation(
                f"El nombre del titular no puede exceder {MAX_HOLDER_NAME_LENGTH} caracteres"
            )

        clean_number = account_number.strip() if isinstance(account_number, str) else ""
        if len(clean_number) > MAX_ACCOUNT_NUMBER_LENGTH:
            raise InvalidOperation(
                f"El número de cuenta no puede exceder {MAX_ACCOUNT_NUMBER_LENGTH} caracteres"
            )

        return cleaned[0], cleaned[1], clean_account_name, clean_holder
