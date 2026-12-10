from fastapi import APIRouter, Depends, HTTPException, Query, status

from app_middleware import auth_middleware
from kardex.repos.v1.shifts import ShiftArqueoResponse
from .composite_controller import composite_controller
from .composite_models import (
    ClientPendingInvoicesCompositeResponse,
    UsersCashArqueoCompositeResponse,
)

composite_router = APIRouter(
    tags=["compositeV1"], dependencies=[Depends(auth_middleware)]
)


def parse_user_ids(raw_user_ids: str) -> list[str]:
    return list(
        dict.fromkeys(
            user_id.strip()
            for user_id in raw_user_ids.split(",")
            if user_id.strip()
        )
    )


@composite_router.get("/users-cash-arqueo")
async def get_users_cash_arqueo(
    branch_id: str = Query(..., alias="branchId"),
    start_date: int = Query(..., alias="startDate"),
    end_date: int = Query(..., alias="endDate"),
    user_ids: str = Query(..., alias="userIds"),
) -> UsersCashArqueoCompositeResponse:
    parsed_user_ids = parse_user_ids(user_ids)
    if not parsed_user_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="userIds no puede estar vacío",
        )

    return await composite_controller.get_users_cash_arqueo(
        branch_id=branch_id,
        start_date=start_date,
        end_date=end_date,
        user_ids=parsed_user_ids,
    )


@composite_router.get("/client-pending-invoices")
async def get_client_pending_invoices(
    client_id: str = Query(..., alias="clientId"),
    branch_id: str = Query(..., alias="branchId"),
) -> ClientPendingInvoicesCompositeResponse:
    return await composite_controller.get_client_pending_invoices(
        client_id=client_id,
        branch_id=branch_id,
    )


@composite_router.get("/shift-arqueo/{shift_id}")
async def get_shift_arqueo(
    shift_id: str,
    include_documents: bool = Query(True, alias="includeDocuments"),
    documents_limit: int = Query(
        500, alias="documentsLimit", ge=1, le=1000
    ),
) -> ShiftArqueoResponse:
    return await composite_controller.get_shift_arqueo(
        shift_id=shift_id,
        include_documents=include_documents,
        documents_limit=documents_limit,
    )
