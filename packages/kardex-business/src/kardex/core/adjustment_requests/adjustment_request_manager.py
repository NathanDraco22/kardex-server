import asyncio

from pymongo.errors import OperationFailure

from kardex.repos.v1.adjustment_requests import (
    AdjustmentRequestInDb,
    AdjustmentRequestsDataSource,
    AdjustmentRequestsRepository,
)
from kardex.repos.v1.common.models import UserInfo
from kardex.repos.v1.users import UsersRepository
from kardex.tools import (
    InsufficientBalanceError,
    InvalidOperation,
    KardexException,
)
from kardex.tools.tenant_locks import acquire_tenant_lock

from .process_adjustment_request import process_adjustment_request


class AdjustmentRequestManager:
    def __init__(self, users_repo: UsersRepository | None = None) -> None:
        self.adjustment_requests_repo = AdjustmentRequestsRepository(
            adjustment_requests_ds=AdjustmentRequestsDataSource()
        )
        self.users_repo = users_repo or UsersRepository.get_instance()

    async def approve(
        self,
        request_id: str,
        approved_by: UserInfo,
    ) -> AdjustmentRequestInDb:
        adjustment_request = (
            await self.adjustment_requests_repo.get_adjustment_request_by_id(
                request_id
            )
        )

        if adjustment_request is None or adjustment_request.isDeleted:
            raise InvalidOperation("ADJUSTMENT_REQUEST_NOT_FOUND")

        if adjustment_request.status != "pending":
            raise InvalidOperation("ONLY_PENDING_REQUESTS_CAN_BE_APPROVED")

        approver = await self.users_repo.get_user_by_id(approved_by.id)

        if approver is None or not approver.isActive:
            raise InvalidOperation("APPROVER_NOT_FOUND")

        if approver.role not in ("Admin", "Supervisor"):
            raise InvalidOperation("APPROVAL_REQUIRES_SUPERVISOR_OR_ADMIN")

        if (
            approved_by.id == adjustment_request.createdBy.id
            and approver.role != "Admin"
        ):
            raise InvalidOperation("SELF_APPROVAL_NOT_ALLOWED")

        if not any(item.difference != 0 for item in adjustment_request.items):
            raise InvalidOperation("ADJUSTMENT_REQUEST_WITHOUT_DIFFERENCES")

        async with acquire_tenant_lock("adjust"):
            max_retries = 3

            for _ in range(max_retries):
                try:
                    return await process_adjustment_request(
                        adjustment_request,
                        approved_by,
                        approver.role,
                    )

                except InsufficientBalanceError as error:
                    raise InsufficientBalanceError(
                        "INSUFFICIENT_STOCK_FOR_ADJUSTMENT",
                        product_id=error.product_id,
                        product_name=error.product_name,
                    )

                except OperationFailure as error:
                    if error.code == 112:
                        await asyncio.sleep(0.3)
                        continue

                    raise InvalidOperation(
                        "Error processing adjustment request \n" + str(error)
                    )

                except KardexException:
                    raise

                except Exception as error:
                    raise InvalidOperation(
                        "Error processing adjustment request \n" + str(error)
                    )

            raise InvalidOperation("Server is too busy, try again later")

    async def cancel(
        self,
        request_id: str,
        cancelled_by: UserInfo,
        reason: str | None = None,
    ) -> AdjustmentRequestInDb:
        return await self.adjustment_requests_repo.cancel_adjustment_request(
            request_id,
            cancelled_by,
            reason,
        )
