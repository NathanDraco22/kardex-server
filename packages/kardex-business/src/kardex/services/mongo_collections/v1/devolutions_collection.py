from typing import Any

from pymongo import ReturnDocument, IndexModel
from kardex.services import BaseMongoCollection
from kardex.tools import TimeTools


class DevolutionsCollection(BaseMongoCollection):
    collection_name = "Devolutions"

    async def create_devolution(self, devolution: dict) -> None:
        collection = self._collection
        await collection.insert_one(devolution)

    async def fetch_all_devolutions(self, **kwargs) -> list[dict[str, Any]]:
        collection = self._collection

        query = {}

        query = {key: value for key, value in kwargs.items() if value is not None}

        cursor = collection.find(query).sort("createdAt", -1)

        result = await cursor.to_list(length=None)

        return result

    async def fetch_all_active_devolutions(self, **kwargs) -> list[dict[str, Any]]:
        collection = self._collection

        query = {}

        query = {key: value for key, value in kwargs.items() if value is not None}

        query["status"] = {"$in": ["confirmed", "open"]}

        cursor = collection.find(query).sort("createdAt", -1)

        result = await cursor.to_list(length=None)

        return result

    async def fetch_devolutions_by_invoice_id(
        self, invoice_id: str, client_id: str | None, session: Any = None
    ) -> list[dict[str, Any]]:
        collection = self._collection
        query = {"originalInvoiceId": invoice_id}

        if client_id is not None:
            query["clientId"] = client_id

        cursor = collection.find(query, session=session)
        result = await cursor.to_list(length=None)
        return result

    async def fetch_devolution_by_id(
        self, devolution_id: str, session: Any = None
    ) -> dict[str, Any] | None:
        collection = self._collection
        result = await collection.find_one({"id": devolution_id}, session=session)
        return result

    async def fetch_devolution_by_doc_number(
        self, doc_number: str
    ) -> dict[str, Any] | None:
        collection = self._collection
        result = await collection.find_one({"docNumber": doc_number})
        return result

    async def update_devolution_by_id(
        self,
        devolution_id: str,
        devolution: dict,
    ) -> dict[str, Any] | None:
        collection = self._collection

        result = await collection.find_one_and_update(
            {"id": devolution_id},
            {"$set": devolution},
            return_document=ReturnDocument.AFTER,
        )

        return result

    async def delete_devolution_by_id(
        self, devolution_id: str
    ) -> dict[str, Any] | None:
        collection = self._collection
        result = await collection.find_one_and_delete({"id": devolution_id})
        return result

    async def get_totals_by_status_by_shift(
        self, shift_id: str
    ) -> list[dict[str, Any]]:
        collection = self._collection

        pipeline = [
            {
                "$match": {
                    "shiftId": shift_id,
                    "originalInvoicePaymentType": {"$ne": "credit"},
                }
            },
            {
                "$group": {
                    "_id": "$status",
                    "total": {"$sum": "$total"},
                    "count": {"$sum": 1},
                }
            },
        ]

        cursor = await collection.aggregate(pipeline)
        results = await cursor.to_list(length=None)
        await cursor.close()

        return results

    async def fetch_documents_by_shift(
        self, shift_id: str, limit: int
    ) -> list[dict[str, Any]]:
        collection = self._collection

        pipeline = [
            {"$match": {"shiftId": shift_id}},
            {"$sort": {"createdAt": 1}},
            {"$limit": limit + 1},
            {
                "$project": {
                    "_id": 0,
                    "id": 1,
                    "docNumber": 1,
                    "total": 1,
                    "status": 1,
                    "clientInfo.name": 1,
                    "originalInvoiceDocNumber": 1,
                    "originalInvoicePaymentType": 1,
                    "createdAt": 1,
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
                IndexModel([("docNumber", 1)]),
                IndexModel([("clientId", 1)]),
                IndexModel([("branchId", 1), ("createdAt", -1)]),
                IndexModel([("createdBy.id", 1)]),
                IndexModel([("shiftId", 1)]),
            ]
        )

    async def create_devolution_with_session(
        self, devolution: dict, session: Any
    ) -> dict[str, Any]:
        collection = self._collection
        await collection.insert_one(devolution, session=session)

        return devolution

    async def update_devolution_status_by_id(
        self,
        devolution_id: str,
        status: str,
        session: Any,
        original_invoice_payment_type: str | None = None,
    ) -> dict[str, Any] | None:
        collection = self._collection
        update_fields: dict[str, Any] = {
            "status": status,
            "updatedAt": TimeTools.get_now_in_milliseconds(),
        }
        if original_invoice_payment_type is not None:
            update_fields["originalInvoicePaymentType"] = original_invoice_payment_type

        result = await collection.find_one_and_update(
            {"id": devolution_id},
            {"$set": update_fields},
            return_document=ReturnDocument.AFTER,
            session=session,
        )

        return result

    async def fetch_history_devolutions(self, **kwargs) -> list[dict[str, Any]]:
        collection = self._collection

        query = {}

        query = {key: value for key, value in kwargs.items() if value is not None}

        if kwargs.get("endDate") is not None:
            query["createdAt"] = {
                "$lte": kwargs.get("endDate"),
            }
            del query["endDate"]

        offset = query.pop("offset", 0)
        limit = query.pop("limit", 50)

        cursor = collection.find(query).sort("createdAt", -1).skip(offset).limit(limit)

        result = await cursor.to_list(length=None)

        return result

    async def get_confirmed_totals_by_users_and_date(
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
                    "status": "confirmed",
                    "originalInvoicePaymentType": {"$ne": "credit"},
                }
            },
            {
                "$group": {
                    "_id": "$createdBy.id",
                    "total": {"$sum": "$total"},
                    "count": {"$sum": 1},
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "userId": "$_id",
                    "total": 1,
                    "count": 1,
                }
            },
        ]

        cursor = await collection.aggregate(pipeline)
        results = await cursor.to_list(length=None)
        await cursor.close()

        return results

    async def get_confirmed_totals_by_user_and_date(
        self,
        branch_id: str | list[str] | None,
        user_id: str | None,
        start_date: int,
        end_date: int,
    ) -> dict[str, int]:
        collection = self._collection

        match_query: dict[str, Any] = {
            "status": "confirmed",
            "originalInvoicePaymentType": {"$ne": "credit"},
            "createdAt": {"$gte": start_date, "$lte": end_date},
        }
        if isinstance(branch_id, list):
            if branch_id:
                match_query["branchId"] = {"$in": branch_id}
        elif branch_id is not None:
            match_query["branchId"] = branch_id
        if user_id is not None:
            match_query["createdBy.id"] = user_id

        pipeline = [
            {"$match": match_query},
            {
                "$group": {
                    "_id": None,
                    "total": {"$sum": "$total"},
                    "count": {"$sum": 1},
                }
            },
        ]

        cursor = await collection.aggregate(pipeline)
        results = await cursor.to_list(length=1)
        await cursor.close()

        if not results:
            return {"total": 0, "count": 0}

        return {
            "total": int(results[0].get("total", 0)),
            "count": int(results[0].get("count", 0)),
        }

    async def fetch_confirmed_devolutions_total(
        self, start_date: int, end_date: int
    ) -> int:
        collection = self._collection
        pipeline = [
            {
                "$match": {
                    "status": "confirmed",
                    "originalInvoicePaymentType": {"$ne": "credit"},
                    "createdAt": {"$gte": start_date, "$lte": end_date},
                }
            },
            {
                "$group": {
                    "_id": None,
                    "total": {"$sum": "$total"},
                }
            },
        ]
        cursor = await collection.aggregate(pipeline)
        results = await cursor.to_list(length=1)
        if not results:
            return 0
        return int(results[0].get("total", 0))
