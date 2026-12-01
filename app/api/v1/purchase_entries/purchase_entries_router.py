from fastapi import APIRouter, BackgroundTasks, Depends, Request

from app_middleware import auth_middleware
from responses.v1 import ListResponse
from kardex.repos.v1.common.filter_params import PurchaseEntryFilterParams
from kardex.repos.v1.purchase_entries import (
    ApprovePurchaseEntry,
    CancelPurchaseEntry,
    CreatePurchaseEntry,
    PurchaseEntryInDb,
    PurchaseEntrySummaryInDb,
    UpdatePurchaseEntry,
)

from ..depends import get_branch_id
from .purchase_entries_controller import purchase_entries_controller


purchase_entries_router = APIRouter(
    tags=["purchase_entriesV1"],
    dependencies=[Depends(auth_middleware)],
)


@purchase_entries_router.post("")
async def create_purchase_entry(
    body: CreatePurchaseEntry,
    req: Request,
    branch_id: str = Depends(get_branch_id),
) -> PurchaseEntryInDb:
    return await purchase_entries_controller.create_purchase_entry(
        body,
        req,
        branch_id=branch_id,
    )


@purchase_entries_router.get("")
async def get_paginated_purchase_entries(
    req: Request,
    query_params: PurchaseEntryFilterParams = Depends(),
    branch_id: str = Depends(get_branch_id),
) -> ListResponse[PurchaseEntrySummaryInDb]:
    return await purchase_entries_controller.get_paginated_purchase_entries(
        query_params,
        req,
        branch_id=branch_id,
    )


@purchase_entries_router.get("/{purchase_entry_id}")
async def get_purchase_entry_by_id(
    purchase_entry_id: str,
    req: Request,
    branch_id: str = Depends(get_branch_id),
) -> PurchaseEntryInDb:
    return await purchase_entries_controller.get_purchase_entry_by_id(
        purchase_entry_id,
        req,
        branch_id=branch_id,
    )


@purchase_entries_router.patch("/{purchase_entry_id}")
async def update_purchase_entry(
    purchase_entry_id: str,
    body: UpdatePurchaseEntry,
    req: Request,
    branch_id: str = Depends(get_branch_id),
) -> PurchaseEntryInDb:
    return await purchase_entries_controller.update_purchase_entry(
        purchase_entry_id,
        body,
        req,
        branch_id=branch_id,
    )


@purchase_entries_router.delete("/{purchase_entry_id}")
async def delete_purchase_entry(
    purchase_entry_id: str,
    req: Request,
    branch_id: str = Depends(get_branch_id),
) -> PurchaseEntryInDb:
    return await purchase_entries_controller.delete_purchase_entry(
        purchase_entry_id,
        req,
        branch_id=branch_id,
    )


@purchase_entries_router.post("/{purchase_entry_id}/approve")
async def approve_purchase_entry(
    purchase_entry_id: str,
    body: ApprovePurchaseEntry,
    req: Request,
    bg_tasks: BackgroundTasks,
    branch_id: str = Depends(get_branch_id),
) -> PurchaseEntryInDb:
    return await purchase_entries_controller.approve_purchase_entry(
        purchase_entry_id,
        body,
        req,
        bg_tasks,
        branch_id=branch_id,
    )


@purchase_entries_router.post("/{purchase_entry_id}/cancel")
async def cancel_purchase_entry(
    purchase_entry_id: str,
    body: CancelPurchaseEntry,
    req: Request,
    branch_id: str = Depends(get_branch_id),
) -> PurchaseEntryInDb:
    return await purchase_entries_controller.cancel_purchase_entry(
        purchase_entry_id,
        body,
        req,
        branch_id=branch_id,
    )
