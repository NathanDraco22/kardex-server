from typing import Any

from kardex.services.mongo_collections.v1 import FiscalAuthorizationsCollection


class FiscalAuthorizationsDataSource:
    @property
    def _collection(self) -> FiscalAuthorizationsCollection:
        return FiscalAuthorizationsCollection.get_instance()

    async def create(self, data: dict[str, Any]) -> dict[str, Any]:
        await self._collection.create(data)
        return data

    async def fetch_all(
        self,
        branch_id: str | None = None,
        document_type: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        return await self._collection.fetch_all(
            branch_id=branch_id,
            document_type=document_type,
            status=status,
        )

    async def fetch_by_id(self, authorization_id: str) -> dict[str, Any] | None:
        return await self._collection.fetch_by_id(authorization_id)

    async def find_overlapping(
        self,
        *,
        branch_id: str,
        establishment_code: str,
        emission_point_code: str,
        document_type: str,
        range_start: int,
        range_end: int,
        exclude_id: str | None = None,
    ) -> dict[str, Any] | None:
        return await self._collection.find_overlapping(
            branch_id=branch_id,
            establishment_code=establishment_code,
            emission_point_code=emission_point_code,
            document_type=document_type,
            range_start=range_start,
            range_end=range_end,
            exclude_id=exclude_id,
        )

    async def update_by_id(
        self,
        authorization_id: str,
        update_data: dict[str, Any],
        *,
        session: Any = None,
    ) -> dict[str, Any] | None:
        return await self._collection.update_by_id(
            authorization_id,
            update_data,
            session=session,
        )

    async def deactivate_active_for_branch_and_type(
        self,
        branch_id: str,
        document_type: str,
        *,
        exclude_id: str | None = None,
        updated_at: int | None = None,
    ) -> None:
        await self._collection.deactivate_active_for_branch_and_type(
            branch_id,
            document_type,
            exclude_id=exclude_id,
            updated_at=updated_at,
        )

    async def delete_by_id(self, authorization_id: str) -> dict[str, Any] | None:
        return await self._collection.delete_by_id(authorization_id)

    async def consume_next_sequence(
        self,
        branch_id: str,
        document_type: str,
        today_iso: str,
        *,
        session: Any = None,
    ) -> dict[str, Any] | None:
        return await self._collection.consume_next_sequence(
            branch_id,
            document_type,
            today_iso,
            session=session,
        )
