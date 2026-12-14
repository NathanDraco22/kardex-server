import asyncio
import logging
from datetime import datetime
from typing import Any
from kardex.tools import TimeTools
from kardex.repos.v1.daily_summaries import (
    DailySummariesRepository,
    DailySummariesDataSource,
)
from kardex.repos.v1.executive_summaries import (
    ExecutiveSummariesRepository,
    ExecutiveSummariesDataSource,
    ExecutiveSummaryInDb,
)
from kardex.repos.v1.receipts import ReceiptsRepository
from kardex.repos.v1.invoices import InvoicesRepository
from kardex.repos.v1.expenses import ExpensesRepository
from kardex.repos.v1.shift_cash_movements import ShiftCashMovementsRepository
from kardex.repos.v1.devolutions import DevolutionsRepository
from kardex.repos.v1.credit_notes import CreditNotesRepository
from kardex.repos.v1.common.models import (
    InventoryBranchDetail,
    CommercialBranchDetail,
)
from kardex.core.policies.fiscal import FiscalSalesReport
from kardex.core.report_manager.fiscal_sales_report import get_fiscal_sales_report
from kardex.core.report_manager.report_manager import ReportManager

from kardex.repos.v1.common.filter_params import (
    ReportFilterParams,
    TotalsFilterParams,
    InvoiceFilterParams,
    ReceiptFilterParams,
    ShiftCashMovementFilterParams,
)
from .responses import BranchTotalsSummary, TotalsResult


logger = logging.getLogger(__name__)


class ReportsController:
    def __init__(
        self,
        daily_summaries_repo: DailySummariesRepository,
        executive_summaries_repo: ExecutiveSummariesRepository,
    ):
        self.daily_summaries_repo = daily_summaries_repo
        self.executive_summaries_repo = executive_summaries_repo
        self.report_manager = ReportManager()
        self.receipts_repo = ReceiptsRepository.get_instance()
        self.invoices_repo = InvoicesRepository.get_instance()
        self.expenses_repo = ExpensesRepository.get_instance()
        self.shift_cash_movements_repo = ShiftCashMovementsRepository.get_instance()
        self.devolutions_repo = DevolutionsRepository.get_instance()
        self.credit_notes_repo = CreditNotesRepository.get_instance()

    async def get_general_report(
        self, params: ReportFilterParams
    ) -> ExecutiveSummaryInDb:
        # 1. Resumen de facturas y recibos en tiempo real
        invoice_summary = await self.report_manager.get_invoice_summary(
            startDate=params.startDate,
            endDate=params.endDate,
        )

        # 2. Resumen de gastos en tiempo real
        expenses_data = await self.report_manager.get_expenses_summary_in_range(
            params.startDate, params.endDate
        )
        expenses_by_branch = expenses_data.get("branches", {})

        # 3. Resumen de inventario actual de todas las sucursales
        inventory_result = await self.report_manager.get_total_inventory_all_branches()
        inventory_branches = [
            InventoryBranchDetail(
                branchId=branch.id,
                inventoryTotalCost=total,
            )
            for branch, total in inventory_result.results
        ]

        # 4. Resumen de cuentas por cobrar pendientes (CxC)
        pending_branches = (
            await self.report_manager.get_pending_invoice_totals_by_branch()
        )
        total_pending_invoices = sum(b.count for b in pending_branches)

        # 5. Construir lista consolidada de CommercialBranchDetail por sucursal
        all_branches = (
            await self.report_manager.branches_repo.get_all_commerce_branches()
        )

        invoices_dict = (
            {b_id: model for b_id, model in invoice_summary.results}
            if invoice_summary
            else {}
        )
        receipts_dict = (
            {b_id: model for b_id, model in invoice_summary.receiptResults}
            if invoice_summary
            else {}
        )

        commercial_branches = []
        for branch in all_branches:
            inv = invoices_dict.get(branch.id)
            rec = receipts_dict.get(branch.id)
            exp = expenses_by_branch.get(branch.id, {})

            commercial_branches.append(
                CommercialBranchDetail(
                    branchId=branch.id,
                    total=inv.totalSales if inv else 0,
                    totalCost=inv.totalCost if inv else 0,
                    totalPaid=inv.totalPaid if inv else 0,
                    totalOwed=inv.totalOwed if inv else 0,
                    creditSales=inv.creditSales if inv else 0,
                    cashSales=inv.cashSales if inv else 0,
                    totalInvoices=inv.totalInvoices if inv else 0,
                    totalReceiptCash=rec.totalReceipts if rec else 0,
                    totalReceiptDevolutions=rec.totalAppliedDevolutions if rec else 0,
                    totalReceipts=rec.totalReceipts if rec else 0,
                    receiptCount=rec.receiptCount if rec else 0,
                    expensesTotal=exp.get("expensesTotal", 0),
                    expensesPaid=exp.get("expensesPaid", 0),
                )
            )

        year = datetime.now().year
        month = datetime.now().month

        executive_summary = ExecutiveSummaryInDb(
            id="None",
            dateId="None",
            year=year,
            month=month,
            startDate=params.startDate,
            endDate=params.endDate,
            salesTotal=invoice_summary.totalSales if invoice_summary else 0,
            salesTotalCost=invoice_summary.totalCost if invoice_summary else 0,
            creditSales=invoice_summary.creditSales if invoice_summary else 0,
            cashSales=invoice_summary.cashSales if invoice_summary else 0,
            totalInvoices=invoice_summary.totalInvoices if invoice_summary else 0,
            totalPendingInvoices=total_pending_invoices,
            totalPendingBranches=pending_branches,
            totalReceiptCash=invoice_summary.totalReceiptCash if invoice_summary else 0,
            totalReceiptDevolutions=(
                invoice_summary.totalReceiptDevolutions if invoice_summary else 0
            ),
            totalReceipts=invoice_summary.totalReceipts if invoice_summary else 0,
            receiptCount=invoice_summary.receiptCount if invoice_summary else 0,
            commercialBranches=commercial_branches,
            inventoryTotalCost=inventory_result.total,
            inventoryBranches=inventory_branches,
            expensesTotal=expenses_data.get("expensesTotal", 0),
            expensesPaid=expenses_data.get("expensesPaid", 0),
            type="custom",
            createdAt=TimeTools.get_now_in_milliseconds(),
        )
        return executive_summary

    @staticmethod
    def _resolve_branch_target(
        params: TotalsFilterParams,
    ) -> tuple[str | None, list[str] | None]:
        if params.branchIds:
            parsed = list(
                dict.fromkeys(
                    b.strip() for b in params.branchIds.split(",") if b.strip()
                )
            )
            if parsed:
                if len(parsed) == 1:
                    return parsed[0], None
                return None, parsed
        return params.branchId, None

    async def get_total_results_by_date_range(
        self, params: TotalsFilterParams
    ) -> TotalsResult:
        single_branch_id, multi_branch_ids = self._resolve_branch_target(params)
        branch_target: str | list[str] | None = (
            multi_branch_ids if multi_branch_ids is not None else single_branch_id
        )

        invoices_totals = await self.invoices_repo.get_totals_invoices_by_payment_type(
            params
        )
        receipts = await self.receipts_repo.get_totals_from_receipts_by_payment_method(
            params
        )

        invoice_filter = InvoiceFilterParams(
            branchId=single_branch_id,
            branchIds=multi_branch_ids,
            startDate=params.startDate,
            endDate=params.endDate,
            createdBy=params.userId,
            excludeCancelled=True,
            limit=0,
        )
        receipt_filter = ReceiptFilterParams(
            branchId=single_branch_id,
            branchIds=multi_branch_ids,
            startDate=params.startDate,
            endDate=params.endDate,
            createdBy=params.userId,
            excludeDeleted=True,
            limit=0,
        )
        detail_invoices = await self.invoices_repo.get_all_invoices(invoice_filter)
        detail_receipts = await self.receipts_repo.get_all_receipts(receipt_filter)

        try:
            expenses = await self.expenses_repo.get_expenses_totals_in_range(
                start_date=params.startDate,
                end_date=params.endDate,
                branch_id=branch_target,
                user_id=params.userId,
            )
        except Exception:
            logger.exception("No se pudieron calcular los totales de gastos")
            expenses = None

        try:
            movement_filter = ShiftCashMovementFilterParams(
                branchId=single_branch_id,
                branchIds=multi_branch_ids,
                startDate=params.startDate,
                endDate=params.endDate,
                createdBy=params.userId,
                limit=0,
            )
            shift_cash_movements = (
                await self.shift_cash_movements_repo.get_all_shift_cash_movements(
                    movement_filter
                )
            )
        except Exception:
            logger.exception("No se pudieron consultar los movimientos de caja")
            shift_cash_movements = []

        devolutions_result, credit_notes_result = await asyncio.gather(
            self.devolutions_repo.get_confirmed_totals_by_user_and_date(
                branch_target,
                params.userId,
                params.startDate,
                params.endDate,
            ),
            self.credit_notes_repo.get_amount_totals_by_user_and_date(
                branch_target,
                params.userId,
                params.startDate,
                params.endDate,
            ),
            return_exceptions=True,
        )
        devolution_totals = self._safe_totals_result(
            devolutions_result, "devoluciones confirmadas"
        )
        credit_note_totals = self._safe_totals_result(
            credit_notes_result, "notas de crédito de monto"
        )

        branch_breakdown: list[BranchTotalsSummary] = []
        if params.includeBranchBreakdown:
            branch_breakdown = await self._build_branch_breakdown(
                params=params,
                single_branch_id=single_branch_id,
                multi_branch_ids=multi_branch_ids,
                detail_invoices=detail_invoices,
                detail_receipts=detail_receipts,
                shift_cash_movements=shift_cash_movements,
                single_expenses=expenses,
                single_devolution_total=devolution_totals["total"],
                single_credit_note_total=credit_note_totals["total"],
            )

        return TotalsResult(
            branchId=single_branch_id,
            invoices=invoices_totals,
            receipts=receipts,
            detailInvoices=detail_invoices,
            detailReceipts=detail_receipts,
            expenses=expenses,
            shiftCashMovements=shift_cash_movements,
            devolutionTotal=devolution_totals["total"],
            devolutionCount=devolution_totals["count"],
            creditNoteTotal=credit_note_totals["total"],
            creditNoteCount=credit_note_totals["count"],
            branchBreakdown=branch_breakdown,
        )

    async def _build_branch_breakdown(
        self,
        *,
        params: TotalsFilterParams,
        single_branch_id: str | None,
        multi_branch_ids: list[str] | None,
        detail_invoices: list[Any],
        detail_receipts: list[Any],
        shift_cash_movements: list[Any],
        single_expenses: Any,
        single_devolution_total: int,
        single_credit_note_total: int,
    ) -> list[BranchTotalsSummary]:
        all_branches = (
            await self.report_manager.branches_repo.get_all_commerce_branches()
        )
        branch_names = {b.id: b.name for b in all_branches}

        if multi_branch_ids is not None:
            target_ids = multi_branch_ids
        elif single_branch_id is not None:
            target_ids = [single_branch_id]
        else:
            target_ids = [b.id for b in all_branches]

        if not target_ids:
            return []

        async def _compute_for_branch(b_id: str) -> BranchTotalsSummary:
            b_invoices = [
                inv
                for inv in detail_invoices
                if inv.branchId == b_id and inv.status != "cancelled"
            ]
            b_receipts = [
                rec
                for rec in detail_receipts
                if rec.branchId == b_id and not getattr(rec, "isCancelled", False)
            ]
            regular_receipts = [
                rec
                for rec in b_receipts
                if not getattr(rec, "isMixedPayment", False)
            ]
            b_movements = [m for m in shift_cash_movements if m.branchId == b_id]

            cash_sales = sum(
                inv.total for inv in b_invoices if inv.paymentType != "credit"
            )
            credit_sales = sum(
                inv.total for inv in b_invoices if inv.paymentType == "credit"
            )
            sales_total = cash_sales + credit_sales
            sales_cost = sum(inv.totalCost for inv in b_invoices)
            receipt_total = sum(rec.total for rec in regular_receipts)
            cash_in = sum(m.amount for m in b_movements if m.type == "in")
            cash_out = sum(m.amount for m in b_movements if m.type == "out")

            if len(target_ids) == 1:
                exp_total = single_expenses.total if single_expenses else 0
                exp_paid = single_expenses.paid if single_expenses else 0
                dev_total = single_devolution_total
                cn_total = single_credit_note_total
            else:
                exp_res, dev_res, cn_res = await asyncio.gather(
                    self.expenses_repo.get_expenses_totals_in_range(
                        start_date=params.startDate,
                        end_date=params.endDate,
                        branch_id=b_id,
                        user_id=params.userId,
                    ),
                    self.devolutions_repo.get_confirmed_totals_by_user_and_date(
                        b_id,
                        params.userId,
                        params.startDate,
                        params.endDate,
                    ),
                    self.credit_notes_repo.get_amount_totals_by_user_and_date(
                        b_id,
                        params.userId,
                        params.startDate,
                        params.endDate,
                    ),
                    return_exceptions=True,
                )
                exp_total = (
                    0
                    if isinstance(exp_res, BaseException)
                    else getattr(exp_res, "total", 0)
                )
                exp_paid = (
                    0
                    if isinstance(exp_res, BaseException)
                    else getattr(exp_res, "paid", 0)
                )
                dev_total = self._safe_totals_result(
                    dev_res, f"devoluciones sucursal {b_id}"
                )["total"]
                cn_total = self._safe_totals_result(
                    cn_res, f"notas de crédito sucursal {b_id}"
                )["total"]

            net_cash_flow = (
                cash_sales + receipt_total + cash_in - cash_out - dev_total
            )
            return BranchTotalsSummary(
                branchId=b_id,
                branchName=branch_names.get(b_id, b_id),
                cashSalesTotal=cash_sales,
                creditSalesTotal=credit_sales,
                salesTotal=sales_total,
                salesCost=sales_cost,
                invoiceCount=len(b_invoices),
                receiptTotal=receipt_total,
                receiptCount=len(regular_receipts),
                expensesTotal=exp_total,
                expensesPaid=exp_paid,
                cashInTotal=cash_in,
                cashOutTotal=cash_out,
                devolutionTotal=dev_total,
                creditNoteTotal=cn_total,
                netCashFlow=net_cash_flow,
            )

        return list(await asyncio.gather(*(_compute_for_branch(b) for b in target_ids)))

    @staticmethod
    def _safe_totals_result(result: Any, label: str) -> dict[str, int]:
        if isinstance(result, BaseException):
            logger.error(
                "No se pudieron calcular los totales de %s: %s",
                label,
                result,
                exc_info=result,
            )
            return {"total": 0, "count": 0}

        if not isinstance(result, dict):
            logger.error("Formato inesperado en los totales de %s: %r", label, result)
            return {"total": 0, "count": 0}

        return {
            "total": int(result.get("total", 0)),
            "count": int(result.get("count", 0)),
        }

    async def get_fiscal_sales_report(
        self,
        *,
        start_date: int | None = None,
        end_date: int | None = None,
        branch_id: str | None = None,
        document_type: str | None = None,
        include_invalidated: bool = True,
    ) -> FiscalSalesReport:
        return await get_fiscal_sales_report(
            start_date=start_date,
            end_date=end_date,
            branch_id=branch_id,
            document_type=document_type,
            include_invalidated=include_invalidated,
        )


reports_controller = ReportsController(
    daily_summaries_repo=DailySummariesRepository(
        daily_summaries_ds=DailySummariesDataSource(),
    ),
    executive_summaries_repo=ExecutiveSummariesRepository(
        executive_summaries_ds=ExecutiveSummariesDataSource(),
    ),
)
