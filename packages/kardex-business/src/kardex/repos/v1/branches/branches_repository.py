from kardex.core.policies.branches.branch_policy import BranchPolicy
from kardex.tools import (
    BranchOperationForbidden,
    TimeTools,
    UuidTool,
    EtagTool,
)

from .data.branches_datasource import BranchesDataSource
from .models.branch_model import CreateBranch, UpdateBranch, BranchInDb

class BranchesRepository:
    _instance: "BranchesRepository | None" = None

    def __init__(self, branches_ds: BranchesDataSource):
        self.branches_ds = branches_ds

    @classmethod
    def get_instance(cls):
        if cls._instance is None:
            cls._instance = BranchesRepository(
                branches_ds=BranchesDataSource()
            )
        return cls._instance

    async def create_branch(
        self, create_branch: CreateBranch, *, auth_user_id: str | None = None
    ) -> BranchInDb:
        decision = BranchPolicy().creation_decision(auth_user_id=auth_user_id)
        if not decision.allowed:
            raise BranchOperationForbidden(
                decision.reason or "Branch creation is forbidden."
            )

        new_branch = BranchInDb(
            id=UuidTool.generate_uuid(),
            createdAt=TimeTools.get_now_in_milliseconds(),
            **create_branch.model_dump(),
        )

        result = await self.branches_ds.create_branch(new_branch.model_dump())

        await EtagTool().update_branches_etags()

        branch = BranchInDb.model_validate(result)

        EtagTool().set_tag(branch.id, str(branch.createdAt))

        return branch

    async def get_all_branches(self) -> list[BranchInDb]:
        results = await self.branches_ds.get_all_branches()
        models = [BranchInDb.model_validate(result) for result in results]
        return models

    async def get_all_commerce_branches(self) -> list[BranchInDb]:
        results = await self.branches_ds.get_all_commerce_branches()
        models = [BranchInDb.model_validate(result) for result in results]
        return models

    async def get_branch_by_id(self, branch_id: str) -> BranchInDb | None:
        result = await self.branches_ds.get_branch_by_id(branch_id)

        if result is None:
            return None

        branch = BranchInDb.model_validate(result)

        EtagTool().set_tag(branch.id, str(branch.updatedAt))

        return branch

    async def update_branch_by_id(
        self,
        branch_id: str,
        branch: UpdateBranch,
        *,
        auth_user_id: str | None = None,
    ) -> BranchInDb | None:
        update_branch_data = branch.model_dump(exclude_unset=True)

        requested_is_commerce = update_branch_data.get("isCommerce")
        if isinstance(requested_is_commerce, bool):
            current_branch = await self.branches_ds.get_branch_by_id(branch_id)
            if current_branch is None:
                return None

            decision = BranchPolicy().commerce_change_decision(
                auth_user_id=auth_user_id,
                current_is_commerce=bool(current_branch.get("isCommerce", True)),
                requested_is_commerce=requested_is_commerce,
            )
            if not decision.allowed:
                raise BranchOperationForbidden(
                    decision.reason or "Branch commerce change is forbidden.",
                    branch_id=branch_id,
                )

        update_branch_data["updatedAt"] = TimeTools.get_now_in_milliseconds()

        result = await self.branches_ds.update_branch_by_id(
            branch_id, update_branch_data
        )

        if result is None:
            return None

        updated_branch = BranchInDb.model_validate(result)

        EtagTool().set_tag(updated_branch.id, str(updated_branch.updatedAt))
        EtagTool().set_last_update_branch_etag(str(updated_branch.updatedAt))

        return updated_branch

    async def delete_branch_by_id(self, branch_id: str) -> BranchInDb | None:
        result = await self.branches_ds.delete_branch_by_id(branch_id)

        if result is None:
            return None

        return BranchInDb.model_validate(result)
