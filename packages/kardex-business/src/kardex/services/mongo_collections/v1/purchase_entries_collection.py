from typing import Any

from pymongo import IndexModel, ReturnDocument

from kardex.services import BaseMongoCollection
from kardex.tools import TimeTools


class PurchaseEntriesCollection(BaseMongoCollection):
    collection_name = "PurchaseEntries"

    async def create_purchase_entry_with_session(
        self,
        purchase_entry: dict[str, Any],
        session: Any,
    ) -> dict[str, Any]:
        collection = self._collection
        await collection.insert_one(purchase_entry, session=session)
        return purchase_entry

    async def fetch_all_purchase_entries(self) -> list[dict[str, Any]]:
        collection = self._collection
        cursor = collection.find()
        result = await cursor.to_list(length=None)
        await cursor.close()
        return result

    async def fetch_purchase_entry_by_id(
        self,
        purchase_entry_id: str,
        branch_id: str,
        session: Any = None,
    ) -> dict[str, Any] | None:
        collection = self._collection
        return await collection.find_one(
            {
                "id": purchase_entry_id,
                "branchId": branch_id,
                "isDeleted": False,
            },
            session=session,
        )

    async def fetch_by_supplier_doc_number(
        self,
        supplier_id: str,
        supplier_doc_number: str,
        exclude_id: str | None = None,
        session: Any = None,
    ) -> dict[str, Any] | None:
        if not supplier_doc_number:
            return None

        query: dict[str, Any] = {
            "supplierId": supplier_id,
            "supplierDocNumber": supplier_doc_number,
            "isDeleted": False,
            "status": {"$ne": "cancelled"},
        }
        if exclude_id:
            query["id"] = {"$ne": exclude_id}

        collection = self._collection
        return await collection.find_one(query, session=session)

    async def fetch_paginated_purchase_entries(
        self,
        branch_id: str,
        supplier_id: str | None,
        doc_number: str | None,
        supplier_doc_number: str | None,
        payment_type: str | None,
        status: str | None,
        start_date: int | None,
        end_date: int | None,
        offset: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        collection = self._collection

        match: dict[str, Any] = {
            "isDeleted": False,
            "branchId": branch_id,
        }
        if supplier_id:
            match["supplierId"] = supplier_id
        if doc_number:
            match["docNumber"] = doc_number
        if supplier_doc_number:
            match["supplierDocNumber"] = supplier_doc_number
        if payment_type:
            match["paymentType"] = payment_type
        if status:
            match["status"] = status
        if start_date is not None or end_date is not None:
            date_filter: dict[str, int] = {}
            if start_date is not None:
                date_filter["$gte"] = start_date
            if end_date is not None:
                date_filter["$lte"] = end_date
            match["docDate"] = date_filter

        pipeline: list[dict[str, Any]] = [
            {"$match": match},
            {"$sort": {"docDate": -1, "createdAt": -1}},
            {"$skip": offset},
            {"$limit": limit},
            {"$addFields": {"itemsCount": {"$size": "$items"}}},
            {"$project": {"items": 0}},
        ]

        cursor = await collection.aggregate(pipeline)
        return await cursor.to_list(length=None)

    async def update_purchase_entry_by_id(
        self,
        purchase_entry_id: str,
        branch_id: str,
        data: dict[str, Any],
    ) -> dict[str, Any] | None:
        collection = self._collection
        update_data = dict(data)
        update_data["updatedAt"] = TimeTools.get_now_in_milliseconds()

        return await collection.find_one_and_update(
            {
                "id": purchase_entry_id,
                "branchId": branch_id,
                "status": "pending",
                "isDeleted": False,
            },
            {"$set": update_data},
            return_document=ReturnDocument.AFTER,
        )

    async def soft_delete_purchase_entry_by_id(
        self,
        purchase_entry_id: str,
        branch_id: str,
        deleted_at: int,
    ) -> dict[str, Any] | None:
        collection = self._collection
        return await collection.find_one_and_update(
            {
                "id": purchase_entry_id,
                "branchId": branch_id,
                "status": "pending",
                "isDeleted": False,
            },
            {
                "$set": {
                    "isDeleted": True,
                    "deletedAt": deleted_at,
                    "updatedAt": deleted_at,
                }
            },
            return_document=ReturnDocument.AFTER,
        )

    async def cancel_purchase_entry_by_id(
        self,
        purchase_entry_id: str,
        branch_id: str,
        cancelled_by: dict[str, Any],
        cancelled_at: int,
        reason: str,
    ) -> dict[str, Any] | None:
        collection = self._collection
        return await collection.find_one_and_update(
            {
                "id": purchase_entry_id,
                "branchId": branch_id,
                "status": "pending",
                "isDeleted": False,
            },
            {
                "$set": {
                    "status": "cancelled",
                    "cancelledBy": cancelled_by,
                    "cancelledAt": cancelled_at,
                    "cancelReason": reason,
                    "updatedAt": cancelled_at,
                }
            },
            return_document=ReturnDocument.AFTER,
        )

    async def mark_approved_with_session(
        self,
        purchase_entry_id: str,
        branch_id: str,
        update_fields: dict[str, Any],
        session: Any,
    ) -> bool:
        collection = self._collection
        update_data = dict(update_fields)
        update_data["status"] = "approved"
        update_data["updatedAt"] = TimeTools.get_now_in_milliseconds()

        result = await collection.update_one(
            {
                "id": purchase_entry_id,
                "branchId": branch_id,
                "status": "pending",
                "isDeleted": False,
            },
            {"$set": update_data},
            session=session,
        )
        return result.modified_count == 1

    async def fetch_approved_purchase_entries_by_product_id(
        self,
        product_id: str,
    ) -> list[dict[str, Any]]:
        collection = self._collection
        cursor = collection.find(
            {
                "items.productId": product_id,
                "status": "approved",
                "isDeleted": False,
            }
        ).sort("createdAt", -1).limit(50)

        result = await cursor.to_list(length=None)
        await cursor.close()
        return result

    async def create_index(self) -> None:
        collection = self._collection
        await collection.create_indexes(
            [
                IndexModel([("id", 1)], unique=True),
                IndexModel([("docNumber", 1)], unique=True),
                IndexModel([("branchId", 1), ("docDate", -1)]),
                IndexModel([("branchId", 1), ("status", 1), ("docDate", -1)]),
                IndexModel([("branchId", 1), ("supplierId", 1), ("docDate", -1)]),
                IndexModel([("branchId", 1), ("paymentType", 1), ("docDate", -1)]),
                IndexModel(
                    [("supplierId", 1), ("supplierDocNumber", 1)],
                    unique=True,
                    # `$in` no está soportado en partialFilterExpression;
                    # se usa `$or` de igualdades para excluir `cancelled`
                    # y liberar el número al cancelar.
                    partialFilterExpression={
                        "supplierDocNumber": {"$gt": ""},
                        "isDeleted": False,
                        "$or": [
                            {"status": "pending"},
                            {"status": "approved"},
                        ],
                    },
                ),
                IndexModel([("items.productId", 1)]),
            ]
        )
