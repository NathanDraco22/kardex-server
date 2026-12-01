from fastapi import BackgroundTasks, HTTPException, Request, status

from responses.v1.list_response import ListResponse
from kardex.core.purchase_entry_register import PurchaseEntryManager
from kardex.kardex_config import kardexCtx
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
    UsersDataSource,
    UsersRepository,
)


class PurchaseEntriesController:
    def __init__(
        self,
        *,
        purchase_entries_repo: PurchaseEntriesRepository,
        purchase_entry_manager: PurchaseEntryManager,
        expiration_logs_repo: ExpirationLogsRepository,
        users_repo: UsersRepository,
    ) -> None:
        self.purchase_entries_repo = purchase_entries_repo
        self.purchase_entry_manager = purchase_entry_manager
        self.expiration_logs_repo = expiration_logs_repo
        self.users_repo = users_repo

    def _resolve_branch_id(self) -> str:
        branch_id = (kardexCtx.get().branchId or "").strip()
        if not branch_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Branch context is required",
            )
        return branch_id

    async def _resolve_actor(self, req: Request) -> UserInfo:
        user_id = getattr(req.state, "auth_user_id", None)
        if not user_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unauthorized",
            )

        user = await self.users_repo.get_user_by_id(user_id)
        name = (user.username if user is not None else "") or getattr(
            req.state, "auth_username", ""
        )
        name = (name or "").strip()
        if not name:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unauthorized",
            )
        return UserInfo(id=user_id, name=name)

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
    ) -> PurchaseEntryInDb:
        branch_id = self._resolve_branch_id()
        actor = await self._resolve_actor(req)
        return await self.purchase_entry_manager.create_purchase_entry(
            body,
            branch_id=branch_id,
            created_by=actor,
        )

    async def get_paginated_purchase_entries(
        self,
        params: PurchaseEntryFilterParams,
    ) -> ListResponse[PurchaseEntrySummaryInDb]:
        branch_id = self._resolve_branch_id()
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
    ) -> PurchaseEntryInDb:
        branch_id = self._resolve_branch_id()
        return await self._require_purchase_entry(purchase_entry_id, branch_id)

    async def update_purchase_entry(
        self,
        purchase_entry_id: str,
        body: UpdatePurchaseEntry,
    ) -> PurchaseEntryInDb:
        branch_id = self._resolve_branch_id()
        await self._require_purchase_entry(purchase_entry_id, branch_id)
        return await self.purchase_entry_manager.update_purchase_entry(
            purchase_entry_id,
            body,
            branch_id=branch_id,
        )

    async def delete_purchase_entry(
        self,
        purchase_entry_id: str,
    ) -> PurchaseEntryInDb:
        branch_id = self._resolve_branch_id()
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
    ) -> PurchaseEntryInDb:
        branch_id = self._resolve_branch_id()
        actor = await self._resolve_actor(req)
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
    ) -> PurchaseEntryInDb:
        branch_id = self._resolve_branch_id()
        actor = await self._resolve_actor(req)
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
