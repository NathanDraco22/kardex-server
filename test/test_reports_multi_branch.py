from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.v1.reports.reports_controller import ReportsController
from kardex.repos.v1.common.filter_params import TotalsFilterParams
from kardex.repos.v1.expenses import ExpenseTotals


def _make_controller(branches: list[SimpleNamespace]) -> Any:
    controller: Any = ReportsController.__new__(ReportsController)
    controller.daily_summaries_repo = MagicMock()
    controller.executive_summaries_repo = MagicMock()
    controller.report_manager = SimpleNamespace(
        branches_repo=SimpleNamespace(
            get_all_commerce_branches=AsyncMock(return_value=branches)
        )
    )
    controller.invoices_repo = SimpleNamespace(
        get_totals_invoices_by_payment_type=AsyncMock(return_value=[]),
        get_all_invoices=AsyncMock(return_value=[]),
    )
    controller.receipts_repo = SimpleNamespace(
        get_totals_from_receipts_by_payment_method=AsyncMock(return_value=[]),
        get_all_receipts=AsyncMock(return_value=[]),
    )
    controller.expenses_repo = SimpleNamespace(
        get_expenses_totals_in_range=AsyncMock(
            return_value=ExpenseTotals(total=0, paid=0, pending=0, count=0, byType=[])
        )
    )
    controller.shift_cash_movements_repo = SimpleNamespace(
        get_all_shift_cash_movements=AsyncMock(return_value=[])
    )
    controller.devolutions_repo = SimpleNamespace(
        get_confirmed_totals_by_user_and_date=AsyncMock(
            return_value={"total": 0, "count": 0}
        )
    )
    controller.credit_notes_repo = SimpleNamespace(
        get_amount_totals_by_user_and_date=AsyncMock(
            return_value={"total": 0, "count": 0}
        )
    )
    return controller


@pytest.mark.asyncio
async def test_single_branch_backward_compatible():
    branches = [SimpleNamespace(id="b1", name="Principal")]
    controller = _make_controller(branches)

    params = TotalsFilterParams(branchId="b1", startDate=1000, endDate=2000)
    result = await controller.get_total_results_by_date_range(params)

    assert result.branchId == "b1"
    assert result.branchBreakdown == []
    inv_filter = controller.invoices_repo.get_all_invoices.call_args.args[0]
    assert inv_filter.branchId == "b1"
    assert inv_filter.branchIds is None


@pytest.mark.asyncio
async def test_multi_branch_with_breakdown():
    branches = [
        SimpleNamespace(id="b1", name="Sucursal Norte"),
        SimpleNamespace(id="b2", name="Sucursal Sur"),
    ]
    controller = _make_controller(branches)

    detail_invoices = [
        SimpleNamespace(
            id="inv1",
            branchId="b1",
            paymentType="cash",
            status="paid",
            total=10000,
            totalCost=6000,
            totalPaid=10000,
            totalOwed=0,
        ),
        SimpleNamespace(
            id="inv2",
            branchId="b2",
            paymentType="credit",
            status="open",
            total=5000,
            totalCost=3000,
            totalPaid=0,
            totalOwed=5000,
        ),
    ]
    detail_receipts = [
        SimpleNamespace(
            id="rec1",
            branchId="b2",
            paymentMethod="cash",
            total=2000,
        )
    ]
    shift_movements = [
        SimpleNamespace(
            id="m1",
            branchId="b1",
            type="in",
            amount=1000,
        ),
        SimpleNamespace(
            id="m2",
            branchId="b1",
            type="out",
            amount=500,
        ),
    ]

    async def _exp_side_effect(start_date, end_date, branch_id=None, user_id=None):
        if branch_id == "b1":
            return ExpenseTotals(
                total=1200, paid=1200, pending=0, count=1, byType=[]
            )
        if branch_id == "b2":
            return ExpenseTotals(
                total=800, paid=800, pending=0, count=1, byType=[]
            )
        return ExpenseTotals(total=2000, paid=2000, pending=0, count=2, byType=[])

    controller.expenses_repo.get_expenses_totals_in_range.side_effect = (
        _exp_side_effect
    )

    async def _dev_side_effect(branch_id, user_id, start_date, end_date):
        if branch_id == "b1":
            return {"total": 300, "count": 1}
        if branch_id == "b2":
            return {"total": 0, "count": 0}
        return {"total": 300, "count": 1}

    controller.devolutions_repo.get_confirmed_totals_by_user_and_date.side_effect = (
        _dev_side_effect
    )

    params = TotalsFilterParams(
        branchIds="b1,b2",
        startDate=1000,
        endDate=2000,
        includeBranchBreakdown=True,
    )
    single_id, multi_ids = controller._resolve_branch_target(params)
    assert single_id is None
    assert multi_ids == ["b1", "b2"]

    breakdown = await controller._build_branch_breakdown(
        params=params,
        single_branch_id=single_id,
        multi_branch_ids=multi_ids,
        detail_invoices=detail_invoices,
        detail_receipts=detail_receipts,
        shift_cash_movements=shift_movements,
        single_expenses=None,
        single_devolution_total=300,
        single_credit_note_total=0,
    )

    assert len(breakdown) == 2
    b1 = breakdown[0]
    assert b1.branchId == "b1"
    assert b1.branchName == "Sucursal Norte"
    assert b1.cashSalesTotal == 10000
    assert b1.creditSalesTotal == 0
    assert b1.expensesTotal == 1200
    assert b1.cashInTotal == 1000
    assert b1.cashOutTotal == 500
    assert b1.devolutionTotal == 300
    assert b1.netCashFlow == 10000 + 0 + 1000 - 500 - 300

    b2 = breakdown[1]
    assert b2.branchId == "b2"
    assert b2.branchName == "Sucursal Sur"
    assert b2.cashSalesTotal == 0
    assert b2.creditSalesTotal == 5000
    assert b2.receiptTotal == 2000
    assert b2.expensesTotal == 800
    assert b2.netCashFlow == 2000


@pytest.mark.asyncio
async def test_all_branches_when_no_branch_filter():
    branches = [
        SimpleNamespace(id="b1", name="Norte"),
        SimpleNamespace(id="b2", name="Sur"),
    ]
    controller = _make_controller(branches)

    params = TotalsFilterParams(
        startDate=1000,
        endDate=2000,
        includeBranchBreakdown=True,
    )
    result = await controller.get_total_results_by_date_range(params)

    assert result.branchId is None
    assert len(result.branchBreakdown) == 2
    assert [b.branchId for b in result.branchBreakdown] == ["b1", "b2"]


@pytest.mark.asyncio
async def test_mixed_payment_not_double_counted_in_breakdown():
    branches = [SimpleNamespace(id="b1", name="Principal")]
    controller = _make_controller(branches)

    detail_invoices = [
        SimpleNamespace(
            id="inv_mix",
            branchId="b1",
            paymentType="mixed",
            status="paid",
            total=1000,
            totalCost=600,
        ),
    ]
    detail_receipts = [
        SimpleNamespace(
            id="rec_mix_1",
            branchId="b1",
            paymentMethod="cash",
            total=600,
            isMixedPayment=True,
            isCancelled=False,
        ),
        SimpleNamespace(
            id="rec_mix_2",
            branchId="b1",
            paymentMethod="card",
            total=400,
            isMixedPayment=True,
            isCancelled=False,
        ),
        SimpleNamespace(
            id="rec_reg",
            branchId="b1",
            paymentMethod="cash",
            total=250,
            isMixedPayment=False,
            isCancelled=False,
        ),
    ]

    params = TotalsFilterParams(
        branchIds="b1",
        startDate=1000,
        endDate=2000,
        includeBranchBreakdown=True,
    )
    breakdown = await controller._build_branch_breakdown(
        params=params,
        single_branch_id="b1",
        multi_branch_ids=None,
        detail_invoices=detail_invoices,
        detail_receipts=detail_receipts,
        shift_cash_movements=[],
        single_expenses=None,
        single_devolution_total=0,
        single_credit_note_total=0,
    )

    assert len(breakdown) == 1
    b1 = breakdown[0]
    assert b1.cashSalesTotal == 1000
    assert b1.receiptTotal == 250
    assert b1.receiptCount == 1
    assert b1.netCashFlow == 1250
