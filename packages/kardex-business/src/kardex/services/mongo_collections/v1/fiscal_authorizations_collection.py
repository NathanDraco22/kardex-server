from typing import Any

from pymongo import ASCENDING, ReturnDocument

from kardex.services import BaseMongoCollection
from kardex.tools import TimeTools


class FiscalAuthorizationsCollection(BaseMongoCollection):
    collection_name = "FiscalAuthorizations"

    async def create(self, data: dict[str, Any]) -> None:
        await self._collection.insert_one(data)

    async def fetch_all(
        self,
        branch_id: str | None = None,
        document_type: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {}
        if branch_id is not None:
            query["branchId"] = branch_id
        if document_type is not None:
            query["documentType"] = document_type
        if status is not None:
            query["status"] = status

        cursor = self._collection.find(query).sort("createdAt", -1)
        result = await cursor.to_list(length=None)
        await cursor.close()
        return result

    async def fetch_by_id(self, authorization_id: str) -> dict[str, Any] | None:
        return await self._collection.find_one({"id": authorization_id})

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
        query: dict[str, Any] = {
            "branchId": branch_id,
            "establishmentCode": establishment_code,
            "emissionPointCode": emission_point_code,
            "documentType": document_type,
            "rangeStart": {"$lte": range_end},
            "rangeEnd": {"$gte": range_start},
        }
        if exclude_id is not None:
            query["id"] = {"$ne": exclude_id}
        return await self._collection.find_one(query)

    async def update_by_id(
        self,
        authorization_id: str,
        update_data: dict[str, Any],
        *,
        session: Any = None,
    ) -> dict[str, Any] | None:
        return await self._collection.find_one_and_update(
            {"id": authorization_id},
            {"$set": update_data},
            return_document=ReturnDocument.AFTER,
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
        query: dict[str, Any] = {
            "branchId": branch_id,
            "documentType": document_type,
            "status": "active",
        }
        if exclude_id is not None:
            query["id"] = {"$ne": exclude_id}
        update_fields: dict[str, Any] = {"status": "next"}
        if updated_at is not None:
            update_fields["updatedAt"] = updated_at
        await self._collection.update_many(query, {"$set": update_fields})

    async def delete_by_id(self, authorization_id: str) -> dict[str, Any] | None:
        return await self._collection.find_one_and_delete({"id": authorization_id})

    async def consume_next_sequence(
        self,
        branch_id: str,
        document_type: str,
        today_iso: str,
        *,
        session: Any = None,
    ) -> dict[str, Any] | None:
        now_ms = TimeTools.get_now_in_milliseconds()
        doc = await self._collection.find_one_and_update(
            {
                "branchId": branch_id,
                "documentType": document_type,
                "status": "active",
                "emissionDeadline": {"$gte": today_iso},
                "$expr": {"$lt": ["$currentSequence", "$rangeEnd"]},
            },
            {
                "$inc": {"currentSequence": 1},
                "$set": {"updatedAt": now_ms},
            },
            return_document=ReturnDocument.AFTER,
            session=session,
        )
        if doc is None:
            return None

        if doc["currentSequence"] >= doc["rangeEnd"]:
            await self._collection.update_one(
                {"id": doc["id"]},
                {"$set": {"status": "exhausted", "updatedAt": now_ms}},
                session=session,
            )
            doc["status"] = "exhausted"

            await self._collection.find_one_and_update(
                {
                    "branchId": branch_id,
                    "documentType": document_type,
                    "status": "next",
                    "emissionDeadline": {"$gte": today_iso},
                    "$expr": {"$lt": ["$currentSequence", "$rangeEnd"]},
                },
                {"$set": {"status": "active", "updatedAt": now_ms}},
                sort=[("rangeStart", ASCENDING), ("createdAt", ASCENDING)],
                session=session,
            )

        return doc
