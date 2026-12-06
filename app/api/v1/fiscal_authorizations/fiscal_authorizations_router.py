from fastapi import APIRouter, Depends

from app_middleware import require_settings_access
from kardex.repos.v1.fiscal_authorizations import (
    CreateFiscalAuthorization,
    FiscalAuthorizationInDb,
    ReconcileSequenceRequest,
    UnusedRangeReport,
)
from responses.v1 import ListResponse

from .fiscal_authorizations_controller import fiscal_authorizations_controller

fiscal_authorizations_router = APIRouter(
    tags=["fiscal_authorizationsV1"],
    dependencies=[Depends(require_settings_access)],
)


@fiscal_authorizations_router.get("")
async def get_all_authorizations(
    branchId: str | None = None,
    documentType: str | None = None,
    status: str | None = None,
) -> ListResponse[FiscalAuthorizationInDb]:
    return await fiscal_authorizations_controller.get_all_authorizations(
        branch_id=branchId,
        document_type=documentType,
        status=status,
    )


@fiscal_authorizations_router.post("")
async def create_authorization(
    body: CreateFiscalAuthorization,
) -> FiscalAuthorizationInDb:
    return await fiscal_authorizations_controller.create_authorization(body)


@fiscal_authorizations_router.patch("/{authorization_id}/activate")
async def activate_authorization(authorization_id: str) -> FiscalAuthorizationInDb:
    return await fiscal_authorizations_controller.activate_authorization(
        authorization_id
    )


@fiscal_authorizations_router.patch("/{authorization_id}/reconcile-sequence")
async def reconcile_sequence(
    authorization_id: str,
    body: ReconcileSequenceRequest,
) -> FiscalAuthorizationInDb:
    return await fiscal_authorizations_controller.reconcile_sequence(
        authorization_id, body
    )


@fiscal_authorizations_router.get("/{authorization_id}/unused-report")
async def get_unused_report(authorization_id: str) -> UnusedRangeReport:
    return await fiscal_authorizations_controller.get_unused_report(authorization_id)


@fiscal_authorizations_router.delete("/{authorization_id}")
async def delete_authorization(authorization_id: str) -> FiscalAuthorizationInDb:
    return await fiscal_authorizations_controller.delete_authorization(authorization_id)
