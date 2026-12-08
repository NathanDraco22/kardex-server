from __future__ import annotations

from kardex.core.policies import AppSettingsPolicy, BankAccountPolicy
from kardex.repos.v1.bank_accounts import (
    BankAccountInDb,
    BankAccountSnapshot,
    BankAccountsRepository,
)
from kardex.repos.v1.invoices import CreateInvoice
from kardex.repos.v1.receipts import CreateReceipt
from kardex.tools.app_settings_tool import AppSettingsTool
from kardex.tools.kardex_exceptions import InvalidOperation


def build_bank_account_snapshot(account: BankAccountInDb) -> BankAccountSnapshot:
    """Construye el snapshot inmutable de cuenta bancaria desde el registro en BD."""
    return BankAccountSnapshot(
        id=account.id,
        bankCode=account.bankCode,
        bankName=account.bankName,
        accountName=account.accountName,
        holderName=account.holderName,
        accountNumber=account.accountNumber,
    )


async def resolve_use_bank_accounts_flag(
    use_bank_accounts: bool | None,
) -> bool:
    """Resuelve el flag `useBankAccounts` desde parámetro o desde AppSettings."""
    if use_bank_accounts is not None:
        return use_bank_accounts
    settings = await AppSettingsTool().get_current_app_settings()
    return AppSettingsPolicy(settings).use_bank_accounts


async def _fetch_active_bank_account(
    bank_account_id: str,
    repo: BankAccountsRepository,
    cache: dict[str, BankAccountInDb],
) -> BankAccountInDb:
    if bank_account_id in cache:
        return cache[bank_account_id]

    account = await repo.get_bank_account_by_id(bank_account_id)
    if account is None or account.isDeleted or not account.isActive:
        raise InvalidOperation(
            f"La cuenta bancaria '{bank_account_id}' no existe o está inactiva"
        )
    cache[bank_account_id] = account
    return account


async def resolve_invoice_bank_accounts(
    create_invoice: CreateInvoice,
    *,
    use_bank_accounts: bool,
    bank_accounts_repo: BankAccountsRepository | None = None,
) -> None:
    """Valida `bankAccountId` y construye `bankAccountSnapshot` en el servidor.

    - Si `use_bank_accounts` es False: limpia `bankAccountId` y
      `bankAccountSnapshot` en la factura y en `mixedPayments`.
    - Si `use_bank_accounts` es True:
      - Para `transfer`/`card`: exige `bankAccountId`, valida que exista y esté
        activa, y asigna el snapshot construido en servidor.
      - Para `cash`/`credit`: limpia `bankAccountId` y `bankAccountSnapshot`.
      - Para `mixed`: limpia nivel raíz y valida/resuelve cada tramo en
        `mixedPayments`.
    """
    if not use_bank_accounts:
        create_invoice.bankAccountId = None
        create_invoice.bankAccountSnapshot = None
        if create_invoice.mixedPayments:
            create_invoice.mixedPayments = [
                part.model_copy(
                    update={"bankAccountId": None, "bankAccountSnapshot": None}
                )
                for part in create_invoice.mixedPayments
            ]
        return

    repo = bank_accounts_repo or BankAccountsRepository.get_instance()
    cache: dict[str, BankAccountInDb] = {}

    if create_invoice.paymentType == "mixed":
        create_invoice.bankAccountId = None
        create_invoice.bankAccountSnapshot = None
        validated_parts = BankAccountPolicy.validate_mixed_payment_bank_accounts(
            True, create_invoice.mixedPayments
        )
        resolved_parts = []
        for part in validated_parts:
            if BankAccountPolicy.requires_bank_account(True, part.method):
                assert part.bankAccountId is not None
                account = await _fetch_active_bank_account(
                    part.bankAccountId, repo, cache
                )
                resolved_parts.append(
                    part.model_copy(
                        update={
                            "bankAccountId": account.id,
                            "bankAccountSnapshot": build_bank_account_snapshot(
                                account
                            ),
                        }
                    )
                )
            else:
                resolved_parts.append(
                    part.model_copy(
                        update={"bankAccountId": None, "bankAccountSnapshot": None}
                    )
                )
        create_invoice.mixedPayments = resolved_parts
        return

    validated_id = BankAccountPolicy.validate_payment_bank_account(
        True,
        create_invoice.paymentType,
        create_invoice.bankAccountId,
    )
    if validated_id is None:
        create_invoice.bankAccountId = None
        create_invoice.bankAccountSnapshot = None
        return

    account = await _fetch_active_bank_account(validated_id, repo, cache)
    create_invoice.bankAccountId = account.id
    create_invoice.bankAccountSnapshot = build_bank_account_snapshot(account)


async def resolve_receipt_bank_account(
    create_receipt: CreateReceipt,
    *,
    use_bank_accounts: bool | None = None,
    bank_accounts_repo: BankAccountsRepository | None = None,
) -> None:
    """Valida `bankAccountId` y construye `bankAccountSnapshot` para recibos directos.

    - Si `BankAccountPolicy.requires_bank_account(enabled, paymentMethod)` es True:
      exige `bankAccountId`, valida que exista y esté activa en `BankAccountsRepository`,
      y construye `bankAccountSnapshot` en servidor (ignorando cualquier snapshot del cliente).
    - En caso contrario (`useBankAccounts=False` o `paymentMethod` en cash/check/other):
      limpia `bankAccountId = None` y `bankAccountSnapshot = None`.
    """
    enabled = await resolve_use_bank_accounts_flag(use_bank_accounts)
    if not BankAccountPolicy.requires_bank_account(
        enabled, create_receipt.paymentMethod
    ):
        create_receipt.bankAccountId = None
        create_receipt.bankAccountSnapshot = None
        return

    validated_id = BankAccountPolicy.validate_payment_bank_account(
        enabled,
        create_receipt.paymentMethod,
        create_receipt.bankAccountId,
    )
    assert validated_id is not None

    repo = bank_accounts_repo or BankAccountsRepository.get_instance()
    account = await _fetch_active_bank_account(validated_id, repo, {})
    create_receipt.bankAccountId = account.id
    create_receipt.bankAccountSnapshot = build_bank_account_snapshot(account)
