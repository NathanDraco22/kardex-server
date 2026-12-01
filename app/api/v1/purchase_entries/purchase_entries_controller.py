from fastapi import BackgroundTasks, HTTPException, Request, status

from responses.v1.list_response import ListResponse
from kardex.core.policies import PurchaseEntryBranchAccessPolicy
from kardex.core.purchase_entry_register import PurchaseEntryManager
from kardex.repos.v1.common.filter_params import PurchaseEntryFilterParams
from kardex.repos.v1.common.models import UserInfo
from kardex.repos.v1.expiration_logs import (
    CreateExpirationLog,
    ExpirationLogsDataSource,
    ExpirationLogsRepository,
    ProductInfo,
)
from kardex.repos.v1.purchase_entries import (
    ApprovePurchaseEntry,
    CancelPurchaseEntry,
    CreatePurchaseEntry,
    PurchaseEntriesDataSource,
    PurchaseEntriesRepository,
    PurchaseEntryInDb,
    PurchaseEntrySummaryInDb,
    UpdatePurchaseEntry,
)
from kardex.repos.v1.users import (
    UserInDbWithRole,
    UsersDataSource,
    UsersRepository,
)
from kardex.tools import BranchesTool


class PurchaseEntriesController:
    def __init__(
        self,
        *,
        purchase_entries_repo: PurchaseEntriesRepository,
        purchase_entry_manager: PurchaseEntryManager,
        expiration_logs_repo: ExpirationLogsRepository,
        users_repo: UsersRepository,
        branches_tool: BranchesTool | None = None,
    ) -> None:
        self.purchase_entries_repo = purchase_entries_repo
        self.purchase_entry_manager = purchase_entry_manager
        self.expiration_logs_repo = expiration_logs_repo
        self.users_repo = users_repo
        self.branches_tool = branches_tool or BranchesTool()
        self.branch_access_policy = PurchaseEntryBranchAccessPolicy()

    async def _resolve_user(self, req: Request) -> UserInDbWithRole:
        user_id = getattr(req.state, "auth_user_id", None)
        if not user_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unauthorized",
            )

        user = await self.users_repo.get_user_by_id(user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unauthorized",
            )
        return user

    def _validate_branch(self, user: UserInDbWithRole, branch_id: str) -> None:
        if self.branches_tool.get_branch_by_id(branch_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Branch not found",
            )

        decision = self.branch_access_policy.evaluate(
            branch_id=branch_id,
            user_branches=user.branches,
            role_name=user.userRole.name,
            username=user.username,
        )
        if not decision.allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=decision.reason or "Branch not allowed",
            )

    async def _authorize_branch(
        self,
        req: Request,
        branch_id: str,
    ) -> UserInDbWithRole:
        user = await self._resolve_user(req)
        self._validate_branch(user, branch_id)
        return user

    async def _resolve_actor(
        self,
        req: Request,
        branch_id: str,
    ) -> UserInfo:
        user = await self._authorize_branch(req, branch_id)
        name = (user.username or getattr(req.state, "auth_username", "")).strip()
        if not name:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unauthorized",
            )
        return UserInfo(id=user.id, name=name)

    async def _require_purchase_entry(
        self,
        purchase_entry_id: str,
        branch_id: str,
    ) -> PurchaseEntryInDb:
        purchase = await self.purchase_entries_repo.get_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
        )
        if purchase is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="PurchaseEntry not found",
            )
        return purchase

    async def _create_expiration_logs(
        self,
        purchase: PurchaseEntryInDb,
    ) -> None:
        try:
            creation_logs: list[CreateExpirationLog] = []
            for item in purchase.items:
                if item.expirationDate is None:
                    continue
                creation_logs.append(
                    CreateExpirationLog(
                        product=ProductInfo(
                            id=item.productId,
                            name=item.productName,
                            code=item.code,
                            brandName=item.brandName,
                            unitName=item.unitName,
                        ),
                        branchId=purchase.branchId,
                        expirationDate=item.expirationDate,
                        supplierId=purchase.supplierId,
                        supplierName=purchase.supplierName,
                    )
                )

            await self.expiration_logs_repo.create_many_expiration_logs(
                creation_logs
            )
        except Exception as error:  # pragma: no cover - background best effort
            print(error)

    async def create_purchase_entry(
        self,
        body: CreatePurchaseEntry,
        req: Request,
        *,
        branch_id: str,
    ) -> PurchaseEntryInDb:
        actor = await self._resolve_actor(req, branch_id)
        return await self.purchase_entry_manager.create_purchase_entry(
            body,
            branch_id=branch_id,
            created_by=actor,
        )

    async def get_paginated_purchase_entries(
        self,
        params: PurchaseEntryFilterParams,
        req: Request,
        *,
        branch_id: str,
    ) -> ListResponse[PurchaseEntrySummaryInDb]:
        await self._authorize_branch(req, branch_id)
        params.branchId = branch_id
        purchase_entries = (
            await self.purchase_entries_repo.get_paginated_purchase_entries(params)
        )
        return ListResponse(
            count=len(purchase_entries),
            data=purchase_entries,
        )

    async def get_purchase_entry_by_id(
        self,
        purchase_entry_id: str,
        req: Request,
        *,
        branch_id: str,
    ) -> PurchaseEntryInDb:
        await self._authorize_branch(req, branch_id)
        return await self._require_purchase_entry(purchase_entry_id, branch_id)

    async def update_purchase_entry(
        self,
        purchase_entry_id: str,
        body: UpdatePurchaseEntry,
        req: Request,
        *,
        branch_id: str,
    ) -> PurchaseEntryInDb:
        await self._authorize_branch(req, branch_id)
        await self._require_purchase_entry(purchase_entry_id, branch_id)
        return await self.purchase_entry_manager.update_purchase_entry(
            purchase_entry_id,
            body,
            branch_id=branch_id,
        )

    async def delete_purchase_entry(
        self,
        purchase_entry_id: str,
        req: Request,
        *,
        branch_id: str,
    ) -> PurchaseEntryInDb:
        await self._authorize_branch(req, branch_id)
        await self._require_purchase_entry(purchase_entry_id, branch_id)
        return await self.purchase_entry_manager.delete_purchase_entry(
            purchase_entry_id,
            branch_id=branch_id,
        )

    async def approve_purchase_entry(
        self,
        purchase_entry_id: str,
        body: ApprovePurchaseEntry,
        req: Request,
        bg_tasks: BackgroundTasks,
        *,
        branch_id: str,
    ) -> PurchaseEntryInDb:
        actor = await self._resolve_actor(req, branch_id)
        await self._require_purchase_entry(purchase_entry_id, branch_id)
        purchase = await self.purchase_entry_manager.approve_purchase_entry(
            purchase_entry_id,
            body,
            branch_id=branch_id,
            approved_by=actor,
        )
        bg_tasks.add_task(self._create_expiration_logs, purchase)
        return purchase

    async def cancel_purchase_entry(
        self,
        purchase_entry_id: str,
        body: CancelPurchaseEntry,
        req: Request,
        *,
        branch_id: str,
    ) -> PurchaseEntryInDb:
        actor = await self._resolve_actor(req, branch_id)
        await self._require_purchase_entry(purchase_entry_id, branch_id)
        return await self.purchase_entry_manager.cancel_purchase_entry(
            purchase_entry_id,
            body,
            branch_id=branch_id,
            cancelled_by=actor,
        )


purchase_entries_controller = PurchaseEntriesController(
    purchase_entries_repo=PurchaseEntriesRepository(PurchaseEntriesDataSource()),
    purchase_entry_manager=PurchaseEntryManager(),
    expiration_logs_repo=ExpirationLogsRepository(
        expiration_logs_ds=ExpirationLogsDataSource(),
    ),
    users_repo=UsersRepository(UsersDataSource()),
)
