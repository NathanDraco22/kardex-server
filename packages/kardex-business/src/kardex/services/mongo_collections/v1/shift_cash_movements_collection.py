from typing import Any

from pymongo import IndexModel, ReturnDocument

from kardex.core.shift_register.shift_totals import is_opening_balance_reason
from kardex.services import BaseMongoCollection


def _is_opening_balance_row(movement_type: Any, reason: Any) -> bool:
    return (
        movement_type == "in"
        and isinstance(reason, str)
        and is_opening_balance_reason(reason)
    )


def _regroup_movement_totals(
    raw_rows: list[dict[str, Any]], *, include_user_id: bool
) -> list[dict[str, Any]]:
    """Reagrupa totales por `(type, isOpeningBalance)` en Python.

    Evita depender de operadores de agregación recientes (como `$regexReplace`)
    y tolera valores nulos o no-string en `reason`.
    """
    grouped: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in raw_rows:
        movement_type = row.get("type")
        is_opening = _is_opening_balance_row(movement_type, row.get("reason"))
        if include_user_id:
            user_id = row.get("userId")
            key: tuple[Any, ...] = (user_id, movement_type, is_opening)
            template: dict[str, Any] = {
                "userId": user_id,
                "type": movement_type,
                "isOpeningBalance": is_opening,
                "total": 0,
                "count": 0,
            }
        else:
            key = (movement_type, is_opening)
            template = {
                "type": movement_type,
                "isOpeningBalance": is_opening,
                "total": 0,
                "count": 0,
            }

        bucket = grouped.setdefault(key, template)
        bucket["total"] += int(row.get("total") or 0)
        bucket["count"] += int(row.get("count") or 0)

    return list(grouped.values())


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
        branch_ids = kwargs.get("branchIds")
        if branch_id:
            query["branchId"] = branch_id
        elif isinstance(branch_ids, list) and branch_ids:
            query["branchId"] = {"$in": branch_ids}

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
            {
                "$group": {
                    "_id": {
                        "userId": "$createdBy.id",
                        "type": "$type",
                        "reason": "$reason",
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
                    "reason": "$_id.reason",
                    "total": 1,
                    "count": 1,
                }
            },
        ]

        cursor = await collection.aggregate(pipeline)
        results = await cursor.to_list(length=None)
        await cursor.close()

        return _regroup_movement_totals(results, include_user_id=True)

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
            {
                "$group": {
                    "_id": {
                        "type": "$type",
                        "reason": "$reason",
                    },
                    "total": {"$sum": "$amount"},
                    "count": {"$sum": 1},
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "type": "$_id.type",
                    "reason": "$_id.reason",
                    "total": 1,
                    "count": 1,
                }
            },
        ]

        cursor = await collection.aggregate(pipeline)
        results = await cursor.to_list(length=None)
        await cursor.close()

        return _regroup_movement_totals(results, include_user_id=False)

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
