import asyncio
from typing import Any

from kardex.core.constants import get_bank_by_code
from kardex.core.policies import AppSettingsPolicy
from kardex.core.shift_register.shift_arqueo import build_shift_arqueo
from kardex.repos.v1.common.filter_params import DevolutionFilterParams
from kardex.repos.v1.credit_notes import CreditNotesDataSource, CreditNotesRepository
from kardex.repos.v1.devolutions import DevolutionsDataSource, DevolutionsRepository
from kardex.repos.v1.invoices import InvoicesDataSource, InvoicesRepository
from kardex.repos.v1.receipts import ReceiptsDataSource, ReceiptsRepository
from kardex.repos.v1.shift_cash_movements import (
    ShiftCashMovementsDataSource,
    ShiftCashMovementsRepository,
)
from kardex.repos.v1.shifts import ShiftArqueoResponse
from kardex.tools.app_settings_tool import AppSettingsTool

from .composite_models import (
    BankBreakdownItem,
    ClientPendingInvoicesCompositeResponse,
    PendingCheckoutSummary,
    UserCashArqueoSummaryResponse,
    UsersCashArqueoCompositeResponse,
)


def _row_user_id(row: dict[str, Any]) -> str | None:
    user_id = row.get("userId")
    if user_id is None:
        identifier = row.get("_id")
        user_id = identifier.get("userId") if isinstance(identifier, dict) else identifier
    return user_id if isinstance(user_id, str) else None


def _row_total(row: dict[str, Any]) -> int:
    return int(row.get("total", 0))


def _row_count(row: dict[str, Any]) -> int:
    return int(row.get("count", 0))


def _row_type(row: dict[str, Any]) -> str | None:
    movement_type = row.get("type")
    if movement_type is None and isinstance(row.get("_id"), dict):
        movement_type = row["_id"].get("type")
    return movement_type if isinstance(movement_type, str) else None


def _row_payment_type(row: dict[str, Any]) -> str | None:
    payment_type = row.get("paymentType")
    if payment_type is None and isinstance(row.get("_id"), dict):
        payment_type = row["_id"].get("paymentType")
    return payment_type if isinstance(payment_type, str) else None


def _row_is_opening_balance(row: dict[str, Any]) -> bool:
    flag = row.get("isOpeningBalance")
    if flag is None and isinstance(row.get("_id"), dict):
        flag = row["_id"].get("isOpeningBalance")
    return flag is True


def _extract_bank_label_from_reference(bank_reference: str | None) -> str:
    raw = (bank_reference or "").strip()
    if not raw or raw.isdigit():
        return "Sin especificar"
    for sep in (" — ", " - "):
        if sep in raw:
            prefix = raw.split(sep, 1)[0].strip()
            if not prefix or prefix.isdigit():
                return "Sin especificar"
            return prefix.upper()
    return raw.upper()


def _resolve_bank_breakdown_entry(
    row: dict[str, Any],
    *,
    use_bank_accounts: bool,
) -> tuple[str, str | None, str | None, str]:
    bank_account_id = (row.get("bankAccountId") or "").strip() or None
    bank_code = (row.get("bankCode") or "").strip() or None
    bank_name = (row.get("bankName") or "").strip()
    account_name = (row.get("accountName") or "").strip()

    has_snapshot_info = bool(bank_account_id and (bank_name or account_name))
    if use_bank_accounts and has_snapshot_info:
        catalog_entry = (
            get_bank_by_code(bank_code)
            if bank_code and bank_code.upper() != "OTHER"
            else None
        )
        display_bank = (
            catalog_entry.shortName if catalog_entry is not None else bank_name
        ) or bank_name

        if account_name and display_bank:
            if account_name.lower() == display_bank.lower():
                label = account_name
            else:
                label = f"{display_bank} — {account_name}"
        else:
            label = account_name or display_bank or "Sin especificar"

        return f"acc:{bank_account_id}", bank_account_id, bank_code, label

    label = _extract_bank_label_from_reference(row.get("bankReference"))
    return f"ref:{label}", None, None, label


class CompositeController:
    def __init__(
        self,
        invoices_repo: InvoicesRepository,
        devolutions_repo: DevolutionsRepository,
        credit_notes_repo: CreditNotesRepository,
        receipts_repo: ReceiptsRepository | None = None,
        shift_cash_movements_repo: ShiftCashMovementsRepository | None = None,
        app_settings_tool: AppSettingsTool | None = None,
    ) -> None:
        self.invoices_repo = invoices_repo
        self.devolutions_repo = devolutions_repo
        self.credit_notes_repo = credit_notes_repo
        self.receipts_repo = receipts_repo or ReceiptsRepository.get_instance()
        self.shift_cash_movements_repo = (
            shift_cash_movements_repo or ShiftCashMovementsRepository.get_instance()
        )
        self.app_settings_tool = app_settings_tool or AppSettingsTool()

    async def get_client_pending_invoices(
        self, client_id: str, branch_id: str
    ) -> ClientPendingInvoicesCompositeResponse:
        dev_params = DevolutionFilterParams(clientId=client_id)

        invoices_task = self.invoices_repo.get_pending_to_paid_invoices(client_id)
        devolutions_task = self.devolutions_repo.get_all_active_devolutions(dev_params)
        credit_notes_task = self.credit_notes_repo.get_credit_notes_by_client_id(
            client_id=client_id
        )

        invoices, raw_devolutions, raw_credit_notes = await asyncio.gather(
            invoices_task, devolutions_task, credit_notes_task
        )

        pending_invoice_ids = {inv.id for inv in invoices}
        devolutions = [
            dev for dev in raw_devolutions if dev.originalInvoiceId in pending_invoice_ids
        ]

        credit_notes = [
            cn for cn in raw_credit_notes if cn.status in ("approved", "confirmed")
        ]

        total_invoices = sum(max(0, inv.total - inv.amountPaid) for inv in invoices)
        total_devolutions = sum(
            dev.total for dev in devolutions if dev.status == "confirmed"
        )
        total_credit_notes = sum(cn.amount for cn in credit_notes)
        net_total = max(0, total_invoices - total_devolutions - total_credit_notes)

        return ClientPendingInvoicesCompositeResponse(
            invoices=invoices,
            devolutions=devolutions,
            creditNotes=credit_notes,
            summary=PendingCheckoutSummary(
                totalInvoices=total_invoices,
                totalDevolutions=total_devolutions,
                totalCreditNotes=total_credit_notes,
                netTotalPayable=net_total,
            ),
        )

    async def get_users_cash_arqueo(
        self,
        branch_id: str,
        start_date: int,
        end_date: int,
        user_ids: list[str],
    ) -> UsersCashArqueoCompositeResponse:
        unique_user_ids = list(dict.fromkeys(user_ids))
        summaries = {
            user_id: UserCashArqueoSummaryResponse(userId=user_id)
            for user_id in unique_user_ids
        }

        (
            invoice_rows,
            receipt_rows,
            mixed_receipt_rows,
            movement_rows,
            devolution_rows,
            credit_note_rows,
            invoice_bank_rows,
            receipt_bank_rows,
        ) = await asyncio.gather(
            self.invoices_repo.get_payment_totals_by_users_and_date(
                branch_id, unique_user_ids, start_date, end_date
            ),
            self.receipts_repo.get_cash_totals_by_users_and_date(
                branch_id, unique_user_ids, start_date, end_date
            ),
            self.receipts_repo.get_mixed_card_transfer_totals_by_users_and_date(
                branch_id, unique_user_ids, start_date, end_date
            ),
            self.shift_cash_movements_repo.get_type_totals_by_users_and_date(
                branch_id, unique_user_ids, start_date, end_date
            ),
            self.devolutions_repo.get_confirmed_totals_by_users_and_date(
                branch_id, unique_user_ids, start_date, end_date
            ),
            self.credit_notes_repo.get_amount_totals_by_users_and_date(
                branch_id, unique_user_ids, start_date, end_date
            ),
            self.invoices_repo.get_card_transfer_bank_breakdown_by_users_and_date(
                branch_id, unique_user_ids, start_date, end_date
            ),
            self.receipts_repo.get_card_transfer_bank_breakdown_by_users_and_date(
                branch_id, unique_user_ids, start_date, end_date
            ),
        )
        settings = await self.app_settings_tool.get_current_app_settings()

        for row in invoice_rows:
            summary = summaries.get(_row_user_id(row) or "")
            if summary is None:
                continue
            payment_type = _row_payment_type(row)
            if payment_type == "cash":
                summary.cashInvoicesTotal += _row_total(row)
                summary.cashInvoicesCount += _row_count(row)
            elif payment_type == "card":
                summary.cardInvoicesTotal += _row_total(row)
                summary.cardInvoicesCount += _row_count(row)
            elif payment_type == "transfer":
                summary.transferInvoicesTotal += _row_total(row)
                summary.transferInvoicesCount += _row_count(row)
            elif payment_type == "credit":
                summary.creditInvoicesTotal += _row_total(row)
                summary.creditInvoicesCount += _row_count(row)

        for row in receipt_rows:
            summary = summaries.get(_row_user_id(row) or "")
            if summary is None:
                continue
            summary.cashReceiptsTotal += _row_total(row)
            summary.cashReceiptsCount += _row_count(row)

        for row in mixed_receipt_rows:
            summary = summaries.get(_row_user_id(row) or "")
            if summary is None:
                continue
            method = row.get("paymentMethod")
            if method == "card":
                summary.cardInvoicesTotal += _row_total(row)
                summary.cardInvoicesCount += _row_count(row)
            elif method == "transfer":
                summary.transferInvoicesTotal += _row_total(row)
                summary.transferInvoicesCount += _row_count(row)

        for row in movement_rows:
            summary = summaries.get(_row_user_id(row) or "")
            if summary is None:
                continue
            if _row_is_opening_balance(row):
                summary.initialBalanceTotal += _row_total(row)
                summary.initialBalanceCount += _row_count(row)
            if _row_type(row) == "in":
                summary.cashInMovementsTotal += _row_total(row)
                summary.cashInMovementsCount += _row_count(row)
            elif _row_type(row) == "out":
                summary.cashOutMovementsTotal += _row_total(row)
                summary.cashOutMovementsCount += _row_count(row)

        for row in devolution_rows:
            summary = summaries.get(_row_user_id(row) or "")
            if summary is None:
                continue
            summary.devolutionTotal += _row_total(row)
            summary.devolutionCount += _row_count(row)

        for row in credit_note_rows:
            summary = summaries.get(_row_user_id(row) or "")
            if summary is None:
                continue
            summary.creditNoteTotal += _row_total(row)
            summary.creditNoteCount += _row_count(row)

        use_bank_accounts = AppSettingsPolicy(settings).use_bank_accounts
        card_groups: dict[str, dict[str, BankBreakdownItem]] = {
            user_id: {} for user_id in unique_user_ids
        }
        transfer_groups: dict[str, dict[str, BankBreakdownItem]] = {
            user_id: {} for user_id in unique_user_ids
        }

        for row in [*invoice_bank_rows, *receipt_bank_rows]:
            user_id = _row_user_id(row)
            if user_id is None or user_id not in summaries:
                continue
            method = row.get("method")
            if method == "card":
                target_map = card_groups[user_id]
            elif method == "transfer":
                target_map = transfer_groups[user_id]
            else:
                continue

            group_key, bank_account_id, bank_code, label = (
                _resolve_bank_breakdown_entry(
                    row, use_bank_accounts=use_bank_accounts
                )
            )
            existing_item = target_map.get(group_key)
            if existing_item is None:
                target_map[group_key] = BankBreakdownItem(
                    bankAccountId=bank_account_id,
                    bankCode=bank_code,
                    label=label,
                    count=_row_count(row),
                    total=_row_total(row),
                )
            else:
                existing_item.count += _row_count(row)
                existing_item.total += _row_total(row)

        for user_id, summary in summaries.items():
            summary.cardByBank = sorted(
                card_groups[user_id].values(),
                key=lambda item: (
                    item.label == "Sin especificar",
                    -item.total,
                    item.label.lower(),
                ),
            )
            summary.transferByBank = sorted(
                transfer_groups[user_id].values(),
                key=lambda item: (
                    item.label == "Sin especificar",
                    -item.total,
                    item.label.lower(),
                ),
            )

        return UsersCashArqueoCompositeResponse(
            branchId=branch_id,
            startDate=start_date,
            endDate=end_date,
            users=[summaries[user_id] for user_id in unique_user_ids],
        )

    async def get_shift_arqueo(
        self,
        shift_id: str,
        include_documents: bool = True,
        documents_limit: int = 500,
    ) -> ShiftArqueoResponse:
        return await build_shift_arqueo(
            shift_id=shift_id,
            include_documents=include_documents,
            limit=documents_limit,
        )


composite_controller = CompositeController(
    invoices_repo=InvoicesRepository(InvoicesDataSource()),
    devolutions_repo=DevolutionsRepository(DevolutionsDataSource()),
    credit_notes_repo=CreditNotesRepository(CreditNotesDataSource()),
    receipts_repo=ReceiptsRepository(ReceiptsDataSource()),
    shift_cash_movements_repo=ShiftCashMovementsRepository(
        ShiftCashMovementsDataSource()
    ),
)
