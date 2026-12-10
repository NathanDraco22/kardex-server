from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException, Request

from app.api.v1.reports.reports_controller import ReportsController
from app.api.v1.reports.reports_router import reports_router
from app_middleware.depends.auth_middleware import auth_middleware
from kardex.repos.v1.common.filter_params import TotalsFilterParams


def _build_controller() -> ReportsController:
    controller = ReportsController(
        daily_summaries_repo=MagicMock(),
        executive_summaries_repo=MagicMock(),
    )
    controller.invoices_repo = MagicMock()
    controller.invoices_repo.get_totals_invoices_by_payment_type = AsyncMock(
        return_value=[]
    )
    controller.invoices_repo.get_all_invoices = AsyncMock(return_value=[])
    controller.receipts_repo = MagicMock()
    controller.receipts_repo.get_totals_from_receipts_by_payment_method = AsyncMock(
        return_value=[]
    )
    controller.receipts_repo.get_all_receipts = AsyncMock(return_value=[])
    controller.expenses_repo = MagicMock()
    controller.expenses_repo.get_expenses_totals_in_range = AsyncMock(return_value=None)
    controller.shift_cash_movements_repo = MagicMock()
    controller.shift_cash_movements_repo.get_all_shift_cash_movements = AsyncMock(
        return_value=[]
    )
    controller.devolutions_repo = MagicMock()
    controller.credit_notes_repo = MagicMock()
    return controller


def _devolutions_repo(controller: ReportsController) -> Any:
    return cast(Any, controller.devolutions_repo)


def _credit_notes_repo(controller: ReportsController) -> Any:
    return cast(Any, controller.credit_notes_repo)


def _params(user_id: str | None) -> TotalsFilterParams:
    return TotalsFilterParams(
        branchId="branch-1",
        startDate=1_700_000_000_000,
        endDate=1_700_086_400_000,
        userId=user_id,
    )


@pytest.mark.asyncio
async def test_report_includes_devolution_and_credit_note_totals_for_user() -> None:
    controller = _build_controller()
    devolutions_repo = _devolutions_repo(controller)
    credit_notes_repo = _credit_notes_repo(controller)
    devolutions_repo.get_confirmed_totals_by_user_and_date = AsyncMock(
        return_value={"total": 12_500, "count": 3}
    )
    credit_notes_repo.get_amount_totals_by_user_and_date = AsyncMock(
        return_value={"total": 4_200, "count": 2}
    )

    result = await controller.get_total_results_by_date_range(_params("user-1"))

    assert result.devolutionTotal == 12_500
    assert result.devolutionCount == 3
    assert result.creditNoteTotal == 4_200
    assert result.creditNoteCount == 2

    devolutions_repo.get_confirmed_totals_by_user_and_date.assert_awaited_once_with(
        "branch-1", "user-1", 1_700_000_000_000, 1_700_086_400_000
    )
    credit_notes_repo.get_amount_totals_by_user_and_date.assert_awaited_once_with(
        "branch-1", "user-1", 1_700_000_000_000, 1_700_086_400_000
    )


@pytest.mark.asyncio
async def test_report_includes_devolution_and_credit_note_totals_without_user_id() -> None:
    controller = _build_controller()
    devolutions_repo = _devolutions_repo(controller)
    credit_notes_repo = _credit_notes_repo(controller)
    devolutions_repo.get_confirmed_totals_by_user_and_date = AsyncMock(
        return_value={"total": 8_300, "count": 2}
    )
    credit_notes_repo.get_amount_totals_by_user_and_date = AsyncMock(
        return_value={"total": 1_500, "count": 1}
    )

    result = await controller.get_total_results_by_date_range(_params(None))

    assert result.devolutionTotal == 8_300
    assert result.devolutionCount == 2
    assert result.creditNoteTotal == 1_500
    assert result.creditNoteCount == 1
    devolutions_repo.get_confirmed_totals_by_user_and_date.assert_awaited_once_with(
        "branch-1", None, 1_700_000_000_000, 1_700_086_400_000
    )
    credit_notes_repo.get_amount_totals_by_user_and_date.assert_awaited_once_with(
        "branch-1", None, 1_700_000_000_000, 1_700_086_400_000
    )


@pytest.mark.asyncio
async def test_report_requests_unbounded_non_cancelled_detail_lists() -> None:
    controller = _build_controller()
    devolutions_repo = _devolutions_repo(controller)
    credit_notes_repo = _credit_notes_repo(controller)
    devolutions_repo.get_confirmed_totals_by_user_and_date = AsyncMock(
        return_value={"total": 0, "count": 0}
    )
    credit_notes_repo.get_amount_totals_by_user_and_date = AsyncMock(
        return_value={"total": 0, "count": 0}
    )

    await controller.get_total_results_by_date_range(_params("user-1"))

    invoice_filter = cast(Any, controller.invoices_repo).get_all_invoices.await_args.args[0]
    receipt_filter = cast(Any, controller.receipts_repo).get_all_receipts.await_args.args[0]
    movement_filter = cast(
        Any, controller.shift_cash_movements_repo
    ).get_all_shift_cash_movements.await_args.args[0]

    assert invoice_filter.limit == 0
    assert invoice_filter.excludeCancelled is True
    assert receipt_filter.limit == 0
    assert receipt_filter.excludeDeleted is True
    assert movement_filter.limit == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failing_repo", "expected_devolution", "expected_credit_note"),
    [
        ("devolutions", (0, 0), (7_500, 1)),
        ("credit_notes", (9_900, 4), (0, 0)),
    ],
)
async def test_report_survives_independent_aggregation_failures(
    failing_repo: str,
    expected_devolution: tuple[int, int],
    expected_credit_note: tuple[int, int],
) -> None:
    controller = _build_controller()
    devolutions_repo = _devolutions_repo(controller)
    credit_notes_repo = _credit_notes_repo(controller)
    devolutions_repo.get_confirmed_totals_by_user_and_date = AsyncMock(
        return_value={"total": 9_900, "count": 4}
    )
    credit_notes_repo.get_amount_totals_by_user_and_date = AsyncMock(
        return_value={"total": 7_500, "count": 1}
    )

    if failing_repo == "devolutions":
        devolutions_repo.get_confirmed_totals_by_user_and_date = AsyncMock(
            side_effect=RuntimeError("devolutions down")
        )
    else:
        credit_notes_repo.get_amount_totals_by_user_and_date = AsyncMock(
            side_effect=RuntimeError("credit notes down")
        )

    result = await controller.get_total_results_by_date_range(_params("user-1"))

    assert (result.devolutionTotal, result.devolutionCount) == expected_devolution
    assert (result.creditNoteTotal, result.creditNoteCount) == expected_credit_note


def test_reports_router_requires_authentication() -> None:
    dependencies = [
        getattr(dependency, "dependency", None)
        for dependency in reports_router.dependencies
    ]

    assert auth_middleware in dependencies


def test_reports_auth_middleware_rejects_missing_token() -> None:
    request = cast(Request, SimpleNamespace(headers={}))

    with pytest.raises(HTTPException) as exc:
        auth_middleware(request)

    assert exc.value.status_code == 401
