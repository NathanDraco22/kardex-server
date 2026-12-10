from typing import Any

from pymongo import ReturnDocument, IndexModel
from kardex.services import BaseMongoCollection


class ReceiptsCollection(BaseMongoCollection):
    collection_name = "Receipts"

    async def create_receipt(self, receipt: dict) -> None:
        collection = self._collection
        await collection.insert_one(receipt)

    async def fetch_all_receipts(self, **kwargs) -> list[dict[str, Any]]:
        collection = self._collection

        query = {key: value for key, value in kwargs.items() if value is not None}
        query.pop("includeBranchBreakdown", None)
        branch_ids = query.pop("branchIds", None)
        if isinstance(branch_ids, list) and branch_ids:
            query["branchId"] = (
                branch_ids[0] if len(branch_ids) == 1 else {"$in": branch_ids}
            )
        elif isinstance(branch_ids, str) and branch_ids:
            parsed_ids = [b.strip() for b in branch_ids.split(",") if b.strip()]
            if parsed_ids:
                query["branchId"] = (
                    parsed_ids[0] if len(parsed_ids) == 1 else {"$in": parsed_ids}
                )

        offset = query.pop("offset", 0)
        limit = query.pop("limit", 50)
        if query.pop("excludeDeleted", False):
            query.setdefault("isDeleted", {"$ne": True})

        if kwargs.get("startDate") and kwargs.get("endDate"):
            query["createdAt"] = {
                "$gte": kwargs.get("startDate"),
                "$lte": kwargs.get("endDate"),
            }

            del query["startDate"]
            del query["endDate"]

        if kwargs.get("startDate") and not kwargs.get("endDate"):
            query["createdAt"] = {"$gte": kwargs.get("startDate")}

            del query["startDate"]

        if kwargs.get("createdBy"):
            query["createdBy.id"] = kwargs.get("createdBy")
            del query["createdBy"]

        cursor = collection.find(query).skip(offset).limit(limit).sort("createdAt", -1)

        result = await cursor.to_list(length=None)
        await cursor.close()

        return result

    async def fetch_receipts_by_invoice_id(
        self, invoice_id: str
    ) -> list[dict[str, Any]]:
        collection = self._collection
        cursor = collection.find({"appliedInvoices.invoiceId": invoice_id})

        result = await cursor.to_list(length=None)
        await cursor.close()

        return result

    async def get_totals_from_receipts(self, **kwargs) -> dict[str, Any]:
        collection = self._collection

        query = {key: value for key, value in kwargs.items() if value is not None}
        query.pop("includeBranchBreakdown", None)
        branch_ids = query.pop("branchIds", None)
        if isinstance(branch_ids, list) and branch_ids:
            query["branchId"] = (
                branch_ids[0] if len(branch_ids) == 1 else {"$in": branch_ids}
            )
        elif isinstance(branch_ids, str) and branch_ids:
            parsed_ids = [b.strip() for b in branch_ids.split(",") if b.strip()]
            if parsed_ids:
                query["branchId"] = (
                    parsed_ids[0] if len(parsed_ids) == 1 else {"$in": parsed_ids}
                )

        if kwargs.get("startDate") and kwargs.get("endDate"):
            query["createdAt"] = {
                "$gte": kwargs.get("startDate"),
                "$lte": kwargs.get("endDate"),
            }

            del query["startDate"]
            del query["endDate"]

        query.setdefault("isDeleted", {"$ne": True})

        cursor = await collection.aggregate(
            [
                {"$match": query},
                {
                    "$group": {
                        "_id": None,
                        "total": {"$sum": "$total"},
                        "count": {"$sum": 1},
                    }
                },
            ]
        )

        result = await cursor.to_list(length=None)

        await cursor.close()

        if result:
            data = result[0]
            return data

        return {"total": 0}

    async def get_cash_totals_by_users_and_date(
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
                    "paymentMethod": "cash",
                    "isDeleted": {"$ne": True},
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

    async def get_mixed_card_transfer_totals_by_users_and_date(
        self,
        branch_id: str,
        user_ids: list[str],
        start_date: int,
        end_date: int,
    ) -> list[dict[str, Any]]:
        """Agrupa recibos de pagos combinados por tarjeta o transferencia por usuario."""
        collection = self._collection

        pipeline = [
            {
                "$match": {
                    "branchId": branch_id,
                    "createdAt": {"$gte": start_date, "$lte": end_date},
                    "createdBy.id": {"$in": user_ids},
                    "isMixedPayment": True,
                    "paymentMethod": {"$in": ["card", "transfer"]},
                    "isDeleted": {"$ne": True},
                    "cancelledAt": None,
                }
            },
            {
                "$group": {
                    "_id": {
                        "userId": "$createdBy.id",
                        "paymentMethod": "$paymentMethod",
                    },
                    "total": {"$sum": "$total"},
                    "count": {"$sum": 1},
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "userId": "$_id.userId",
                    "paymentMethod": "$_id.paymentMethod",
                    "total": 1,
                    "count": 1,
                }
            },
        ]

        cursor = await collection.aggregate(pipeline)
        results = await cursor.to_list(length=None)
        await cursor.close()

        return results

    async def get_card_transfer_bank_breakdown_by_users_and_date(
        self,
        branch_id: str,
        user_ids: list[str],
        start_date: int,
        end_date: int,
    ) -> list[dict[str, Any]]:
        """Agrupa recibos (directos y mixtos) de tarjeta o transferencia por usuario, método y banco."""
        collection = self._collection

        pipeline = [
            {
                "$match": {
                    "branchId": branch_id,
                    "createdAt": {"$gte": start_date, "$lte": end_date},
                    "createdBy.id": {"$in": user_ids},
                    "isMixedPayment": True,
                    "paymentMethod": {"$in": ["card", "transfer"]},
                    "isDeleted": {"$ne": True},
                    "cancelledAt": None,
                }
            },
            {
                "$group": {
                    "_id": {
                        "userId": "$createdBy.id",
                        "method": "$paymentMethod",
                        "bankAccountId": {
                            "$ifNull": ["$bankAccountSnapshot.id", "$bankAccountId"]
                        },
                        "bankCode": "$bankAccountSnapshot.bankCode",
                        "bankName": "$bankAccountSnapshot.bankName",
                        "accountName": "$bankAccountSnapshot.accountName",
                        "bankReference": "$bankReference",
                    },
                    "total": {"$sum": "$total"},
                    "count": {"$sum": 1},
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "userId": "$_id.userId",
                    "method": "$_id.method",
                    "bankAccountId": "$_id.bankAccountId",
                    "bankCode": "$_id.bankCode",
                    "bankName": "$_id.bankName",
                    "accountName": "$_id.accountName",
                    "bankReference": "$_id.bankReference",
                    "total": 1,
                    "count": 1,
                }
            },
        ]

        cursor = await collection.aggregate(pipeline)
        results = await cursor.to_list(length=None)
        await cursor.close()

        return results

    async def get_totals_from_receipts_by_payment_method(
        self, **kwargs
    ) -> list[dict[str, Any]]:
        collection = self._collection

        query = {key: value for key, value in kwargs.items() if value is not None}
        query.pop("includeBranchBreakdown", None)
        branch_ids = query.pop("branchIds", None)
        if isinstance(branch_ids, list) and branch_ids:
            query["branchId"] = (
                branch_ids[0] if len(branch_ids) == 1 else {"$in": branch_ids}
            )
        elif isinstance(branch_ids, str) and branch_ids:
            parsed_ids = [b.strip() for b in branch_ids.split(",") if b.strip()]
            if parsed_ids:
                query["branchId"] = (
                    parsed_ids[0] if len(parsed_ids) == 1 else {"$in": parsed_ids}
                )

        if kwargs.get("paymentMethod"):
            query["paymentMethod"] = kwargs.get("paymentMethod")

        if kwargs.get("nePaymentMethod"):
            query["paymentMethod"] = {"$ne": kwargs.get("nePaymentMethod")}

        if kwargs.get("startDate") and kwargs.get("endDate"):
            query["createdAt"] = {
                "$gte": kwargs.get("startDate"),
                "$lte": kwargs.get("endDate"),
            }

            del query["startDate"]
            del query["endDate"]

        user_id = query.pop("userId", None) or query.pop("createdBy", None)
        if user_id:
            query["createdBy.id"] = user_id

        query.setdefault("isDeleted", {"$ne": True})

        cursor = await collection.aggregate(
            [
                {"$match": query},
                {
                    "$group": {
                        "_id": "$paymentMethod",
                        "total": {"$sum": "$total"},
                        "count": {"$sum": 1},
                        "mixedTotal": {
                            "$sum": {
                                "$cond": [
                                    {"$eq": ["$isMixedPayment", True]},
                                    "$total",
                                    0,
                                ]
                            }
                        },
                        "mixedCount": {
                            "$sum": {
                                "$cond": [
                                    {"$eq": ["$isMixedPayment", True]},
                                    1,
                                    0,
                                ]
                            }
                        },
                    }
                },
                {
                    "$project": {
                        "_id": 0,
                        "paymentMethod": "$_id",
                        "total": 1,
                        "count": 1,
                        "mixedTotal": 1,
                        "mixedCount": 1,
                    }
                },
            ]
        )

        result = await cursor.to_list(length=None)

        await cursor.close()

        if result:
            return result

        return []

    async def get_applied_amounts_by_branch(self, **kwargs) -> list[dict[str, Any]]:
        collection = self._collection

        # 1. Extracción de variables seguras
        start_date = kwargs.pop("startDate", None)
        end_date = kwargs.pop("endDate", None)

        if not start_date or not end_date:
            return []

        query = kwargs
        query["createdAt"] = {"$gte": start_date, "$lte": end_date}
        query.setdefault("isDeleted", {"$ne": True})

        pipeline = [
            {"$match": query},
            {
                "$addFields": {
                    "docTotalInvoices": {"$sum": "$appliedInvoices.amountApplied"},
                    "docTotalDevolutions": {
                        "$sum": "$appliedDevolutions.amountApplied"
                    },
                }
            },
            {
                "$group": {
                    "_id": "$branchId",
                    "totalAppliedInvoices": {
                        "$sum": {
                            "$cond": [
                                {"$ne": ["$isMixedPayment", True]},
                                "$docTotalInvoices",
                                0,
                            ]
                        }
                    },
                    "totalAppliedDevolutions": {
                        "$sum": {
                            "$cond": [
                                {"$ne": ["$isMixedPayment", True]},
                                "$docTotalDevolutions",
                                0,
                            ]
                        }
                    },
                    "totalReceipts": {
                        "$sum": {
                            "$cond": [
                                {"$ne": ["$isMixedPayment", True]},
                                "$total",
                                0,
                            ]
                        }
                    },
                    "totalMixedReceipts": {
                        "$sum": {
                            "$cond": [
                                {"$eq": ["$isMixedPayment", True]},
                                "$total",
                                0,
                            ]
                        }
                    },
                    "receiptCount": {
                        "$sum": {
                            "$cond": [
                                {"$ne": ["$isMixedPayment", True]},
                                1,
                                0,
                            ]
                        }
                    },
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "branchId": "$_id",
                    "totalAppliedInvoices": 1,
                    "totalAppliedDevolutions": 1,
                    "totalReceipts": 1,
                    "totalMixedReceipts": 1,
                    "receiptCount": 1,
                }
            },
            # 5. Ordenamos por método de pago alfabéticamente
            {"$sort": {"branchId": 1}},
        ]

        cursor = await collection.aggregate(pipeline)
        result = await cursor.to_list(length=None)

        return result

    async def fetch_receipt_by_id(self, receipt_id: str) -> dict[str, Any] | None:
        collection = self._collection
        result = await collection.find_one({"id": receipt_id})
        return result

    async def fetch_receipt_by_doc_number(
        self, docNumber: str
    ) -> dict[str, Any] | None:
        collection = self._collection
        result = await collection.find_one({"docNumber": docNumber})
        return result

    async def update_receipt_by_id(
        self,
        receipt_id: str,
        receipt: dict,
    ) -> dict[str, Any] | None:
        collection = self._collection

        result = await collection.find_one_and_update(
            {"id": receipt_id},
            {"$set": receipt},
            return_document=ReturnDocument.AFTER,
        )

        return result

    async def delete_receipt_by_id(self, receipt_id: str) -> dict[str, Any] | None:
        collection = self._collection
        result = await collection.find_one_and_delete({"id": receipt_id})
        return result

    async def delete_receipt_by_id_with_session(
        self, receipt_id: str, deleted_at: int, session: Any
    ) -> dict[str, Any] | None:
        collection = self._collection
        result = await collection.find_one_and_update(
            {"id": receipt_id},
            {
                "$set": {
                    "isDeleted": True,
                    "deletedAt": deleted_at,
                }
            },
            return_document=ReturnDocument.AFTER,
            session=session,
        )
        return result

    async def cancel_mixed_receipts_by_invoice_id(
        self,
        *,
        invoice_id: str,
        cancelled_by: dict[str, Any],
        cancellation_reason: str,
        cancellation_request_id: str,
        timestamp: int,
        session: Any,
    ) -> int:
        collection = self._collection
        result = await collection.update_many(
            {
                "appliedInvoices.invoiceId": invoice_id,
                "isMixedPayment": True,
                "isDeleted": {"$ne": True},
            },
            {
                "$set": {
                    "isDeleted": True,
                    "cancelledAt": timestamp,
                    "cancelledBy": cancelled_by,
                    "cancellationReason": cancellation_reason,
                    "cancellationRequestId": cancellation_request_id,
                    "updatedAt": timestamp,
                }
            },
            session=session,
        )
        return int(result.modified_count)

    async def create_receipt_with_session(
        self,
        receipt: dict,
        session: Any,
    ) -> dict[str, Any]:
        collection = self._collection
        await collection.insert_one(receipt, session=session)
        return receipt

    async def fetch_receipt_by_id_with_session(
        self,
        receipt: dict,
        session: Any,
    ) -> dict[str, Any]:
        collection = self._collection
        await collection.insert_one(receipt, session=session)
        return receipt

    async def get_receipt_by_id_with_session(
        self,
        receipt_id: str,
        session: Any,
    ) -> dict[str, Any] | None:
        collection = self._collection
        return await collection.find_one({"id": receipt_id}, session=session)

    async def mark_receipt_cancelled_with_session(
        self,
        receipt_id: str,
        update_data: dict[str, Any],
        session: Any,
    ) -> dict[str, Any] | None:
        collection = self._collection
        return await collection.find_one_and_update(
            {"id": receipt_id},
            {"$set": update_data},
            return_document=ReturnDocument.AFTER,
            session=session,
        )

    async def get_cancelled_totals_by_shift(
        self, shift_id: str
    ) -> dict[str, int]:
        collection = self._collection
        pipeline = [
            {"$match": {"shiftId": shift_id, "isDeleted": True}},
            {
                "$group": {
                    "_id": None,
                    "total": {"$sum": "$total"},
                    "count": {"$sum": 1},
                }
            },
        ]
        cursor = await collection.aggregate(pipeline)
        results = await cursor.to_list(length=None)
        await cursor.close()
        if not results:
            return {"total": 0, "count": 0}
        return {
            "total": int(results[0].get("total") or 0),
            "count": int(results[0].get("count") or 0),
        }

    async def fetch_receipt_history(self, **kwargs) -> list[dict[str, Any]]:
        collection = self._collection

        query = {key: value for key, value in kwargs.items() if value is not None}
        query.pop("includeBranchBreakdown", None)
        branch_ids = query.pop("branchIds", None)
        if isinstance(branch_ids, list) and branch_ids:
            query["branchId"] = (
                branch_ids[0] if len(branch_ids) == 1 else {"$in": branch_ids}
            )
        elif isinstance(branch_ids, str) and branch_ids:
            parsed_ids = [b.strip() for b in branch_ids.split(",") if b.strip()]
            if parsed_ids:
                query["branchId"] = (
                    parsed_ids[0] if len(parsed_ids) == 1 else {"$in": parsed_ids}
                )

        offset = query.pop("offset", 0)
        limit = query.pop("limit", 50)
        if query.pop("excludeDeleted", False):
            query.setdefault("isDeleted", {"$ne": True})

        cursor = collection.find(query).sort("createdAt", -1).skip(offset).limit(limit)

        result = await cursor.to_list(length=None)
        await cursor.close()

        return result

    async def get_payment_method_totals_by_shift(
        self, shift_id: str
    ) -> list[dict[str, Any]]:
        collection = self._collection

        pipeline = [
            {"$match": {"shiftId": shift_id, "isDeleted": {"$ne": True}}},
            {
                "$group": {
                    "_id": "$paymentMethod",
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
                    "paymentMethod": 1,
                    "bankReference": 1,
                    "clientInfo.name": 1,
                    "createdAt": 1,
                    "isDeleted": 1,
                    "cancellationReason": 1,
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
                IndexModel([("clientId", 1), ("createdAt", -1)]),
                IndexModel([("branchId", 1), ("createdAt", -1)]),
                IndexModel([("appliedInvoices.invoiceId", 1)]),
                IndexModel([("createdBy.id", 1)]),
                IndexModel([("paymentMethod", 1)]),
                IndexModel([("shiftId", 1)]),
            ]
        )
