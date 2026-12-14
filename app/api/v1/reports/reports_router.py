from fastapi import APIRouter, Depends, Query

from app_middleware import auth_middleware
from .reports_controller import reports_controller
from kardex.core.policies.fiscal import FiscalSalesReport
from kardex.repos.v1.common.filter_params import ReportFilterParams, TotalsFilterParams
from kardex.repos.v1.executive_summaries import ExecutiveSummaryInDb
from .responses import TotalsResult

reports_router = APIRouter(
    tags=["reportsV1"], dependencies=[Depends(auth_middleware)]
)


@reports_router.get("/general-report")
async def get_general_report(
    query_params: ReportFilterParams = Depends(),
) -> ExecutiveSummaryInDb:
    return await reports_controller.get_general_report(query_params)


@reports_router.get("/total-results-by-date-range")
async def get_total_results_by_date_range(
    query_params: TotalsFilterParams = Depends(),
) -> TotalsResult:
    return await reports_controller.get_total_results_by_date_range(query_params)


@reports_router.get("/fiscal-sales-report")
async def get_fiscal_sales_report_endpoint(
    startDate: int | None = Query(default=None),
    endDate: int | None = Query(default=None),
    branchId: str | None = Query(default=None),
    documentType: str | None = Query(default=None),
    includeInvalidated: bool = Query(default=True),
) -> FiscalSalesReport:
    return await reports_controller.get_fiscal_sales_report(
        start_date=startDate,
        end_date=endDate,
        branch_id=branchId,
        document_type=documentType,
        include_invalidated=includeInvalidated,
    )
