from kardex.repos.v1.fiscal_authorizations import (
    CreateFiscalAuthorization,
    FiscalAuthorizationInDb,
    FiscalAuthorizationsRepository,
    ReconcileSequenceRequest,
    UnusedRangeReport,
)
from responses.v1 import ListResponse


class FiscalAuthorizationsController:
    def __init__(
        self, fiscal_authorizations_repo: FiscalAuthorizationsRepository
    ) -> None:
        self.fiscal_authorizations_repo = fiscal_authorizations_repo

    async def get_all_authorizations(
        self,
        branch_id: str | None = None,
        document_type: str | None = None,
        status: str | None = None,
    ) -> ListResponse[FiscalAuthorizationInDb]:
        items = await self.fiscal_authorizations_repo.get_all_authorizations(
            branch_id=branch_id,
            document_type=document_type,
            status=status,
        )
        return ListResponse(count=len(items), data=items)

    async def create_authorization(
        self, body: CreateFiscalAuthorization
    ) -> FiscalAuthorizationInDb:
        return await self.fiscal_authorizations_repo.create_authorization(body)

    async def activate_authorization(
        self, authorization_id: str
    ) -> FiscalAuthorizationInDb:
        return await self.fiscal_authorizations_repo.activate_authorization(
            authorization_id
        )

    async def reconcile_sequence(
        self, authorization_id: str, body: ReconcileSequenceRequest
    ) -> FiscalAuthorizationInDb:
        return await self.fiscal_authorizations_repo.reconcile_sequence(
            authorization_id, body
        )

    async def get_unused_report(self, authorization_id: str) -> UnusedRangeReport:
        return await self.fiscal_authorizations_repo.get_unused_report(
            authorization_id
        )

    async def delete_authorization(
        self, authorization_id: str
    ) -> FiscalAuthorizationInDb:
        return await self.fiscal_authorizations_repo.delete_authorization(
            authorization_id
        )


fiscal_authorizations_controller = FiscalAuthorizationsController(
    fiscal_authorizations_repo=FiscalAuthorizationsRepository.get_instance(),
)
