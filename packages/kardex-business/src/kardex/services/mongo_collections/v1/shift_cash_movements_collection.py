from typing import Any

from pymongo import IndexModel, ReturnDocument

from kardex.services import BaseMongoCollection

OPENING_BALANCE_REASON = "saldo inicial"


def _opening_balance_expression() -> dict[str, Any]:
    """Expresión Mongo equivalente a `is_opening_balance_reason`.

    Normaliza `reason` con `$ifNull`, colapsa espacios internos con
    `$regexReplace`, recorta extremos con `$trim` y compara en minúsculas.
    """
    normalized_reason = {
        "$trim": {
            "input": {
                "$regexReplace": {
                    "input": {"$ifNull": ["$reason", ""]},
                    "regex": r"\s+",
                    "replacement": " ",
                }
            }
        }
    }

    return {
        "$and": [
            {"$eq": ["$type", "in"]},
            {"$eq": [{"$toLower": normalized_reason}, OPENING_BALANCE_REASON]},
        ]
    }


class ShiftCashMovementsCollection(BaseMongoCollection):
    collection_name = "ShiftCashMovements"

    async def create_shift_cash_movement(
        self, shift_cash_movement: dict, session: Any = None
    ) -> None:
        collection = self._collection
        await collection.insert_one(shift_cash_movement, session=session)

    async def fetch_all_shift_cash_movements(self, **kwargs) -> list[dict[str, Any]]:
        collection = self._collection

        query: dict[str, Any] = {"isDeleted": {"$ne": True}}

        shift_id = kwargs.get("shiftId")
        if shift_id:
            query["shiftId"] = shift_id

        branch_id = kwargs.get("branchId")
        if branch_id:
            query["branchId"] = branch_id

        movement_type = kwargs.get("type")
        if movement_type:
            query["type"] = movement_type

        created_by = kwargs.get("createdBy")
        if created_by:
            query["createdBy.id"] = created_by

        start_date = kwargs.get("startDate")
        end_date = kwargs.get("endDate")
        if start_date is not None or end_date is not None:
            date_filter: dict[str, Any] = {}
            if start_date is not None:
                date_filter["$gte"] = start_date
            if end_date is not None:
                date_filter["$lte"] = end_date
            query["createdAt"] = date_filter

        offset = int(kwargs.get("offset") or 0)
        raw_limit = kwargs.get("limit")
        limit = 50 if raw_limit is None else int(raw_limit)

        cursor = (
            collection.find(query)
            .sort("createdAt", -1)
            .skip(offset)
            .limit(limit)
        )

        result = await cursor.to_list(length=None)
        await cursor.close()

        return result

    async def get_type_totals_by_users_and_date(
        self,
        branch_id: str,
        user_ids: list[str],
        start_date: int,
        end_date: int,
    ) -> list[dict[str, Any]]:
        collection = self._collection

        pipeline = [
            {
                "$match": {
                    "branchId": branch_id,
                    "createdAt": {"$gte": start_date, "$lte": end_date},
                    "createdBy.id": {"$in": user_ids},
                    "isDeleted": {"$ne": True},
                }
            },
            {"$addFields": {"isOpeningBalance": _opening_balance_expression()}},
            {
                "$group": {
                    "_id": {
                        "userId": "$createdBy.id",
                        "type": "$type",
                        "isOpeningBalance": "$isOpeningBalance",
                    },
                    "total": {"$sum": "$amount"},
                    "count": {"$sum": 1},
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "userId": "$_id.userId",
                    "type": "$_id.type",
                    "isOpeningBalance": "$_id.isOpeningBalance",
                    "total": 1,
                    "count": 1,
                }
            },
        ]

        cursor = await collection.aggregate(pipeline)
        results = await cursor.to_list(length=None)
        await cursor.close()

        return results

    async def fetch_shift_cash_movement_by_id(
        self, movement_id: str, session: Any = None
    ) -> dict[str, Any] | None:
        collection = self._collection
        result = await collection.find_one(
            {"id": movement_id, "isDeleted": {"$ne": True}}, session=session
        )
        return result

    async def update_shift_cash_movement_by_id(
        self,
        movement_id: str,
        shift_cash_movement: dict,
        session: Any = None,
    ) -> dict[str, Any] | None:
        collection = self._collection

        result = await collection.find_one_and_update(
            {"id": movement_id, "isDeleted": {"$ne": True}},
            {"$set": shift_cash_movement},
            return_document=ReturnDocument.AFTER,
            session=session,
        )

        return result

    async def soft_delete_shift_cash_movement_by_id(
        self, movement_id: str, deleted_at: int, session: Any = None
    ) -> dict[str, Any] | None:
        collection = self._collection

        result = await collection.find_one_and_update(
            {"id": movement_id, "isDeleted": {"$ne": True}},
            {"$set": {"isDeleted": True, "deletedAt": deleted_at}},
            return_document=ReturnDocument.AFTER,
            session=session,
        )

        return result

    async def get_type_totals_by_shift(self, shift_id: str) -> list[dict[str, Any]]:
        collection = self._collection

        pipeline = [
            {"$match": {"shiftId": shift_id, "isDeleted": {"$ne": True}}},
            {"$addFields": {"isOpeningBalance": _opening_balance_expression()}},
            {
                "$group": {
                    "_id": {
                        "type": "$type",
                        "isOpeningBalance": "$isOpeningBalance",
                    },
                    "total": {"$sum": "$amount"},
                    "count": {"$sum": 1},
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "type": "$_id.type",
                    "isOpeningBalance": "$_id.isOpeningBalance",
                    "total": 1,
                    "count": 1,
                }
            },
        ]

        cursor = await collection.aggregate(pipeline)
        results = await cursor.to_list(length=None)
        await cursor.close()

        return results

    async def create_indexes(self):
        collection = self._collection
        await collection.create_indexes(
            [
                IndexModel([("id", 1)], unique=True),
                IndexModel([("docNumber", 1)], unique=True),
                IndexModel([("shiftId", 1)]),
                IndexModel([("branchId", 1), ("createdAt", -1)]),
                IndexModel([("branchId", 1), ("createdBy.id", 1), ("createdAt", -1)]),
            ]
        )
