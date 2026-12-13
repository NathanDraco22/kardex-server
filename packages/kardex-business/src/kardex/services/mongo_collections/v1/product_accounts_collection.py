from typing import AsyncGenerator
from typing import Any


from pymongo import ReturnDocument, IndexModel, UpdateOne
from pymongo.errors import OperationFailure

from kardex.services import BaseMongoCollection

from kardex.tools import TimeTools, MongoMigrationException


class ProductAccountsCollection(BaseMongoCollection):
    collection_name = "ProductAccounts"

    async def create_product_account(self, product_account: dict) -> None:
        collection = self._collection
        await collection.insert_one(product_account)

    async def create_many_product_accounts(
        self, product_accounts: list[dict], session: Any
    ) -> None:
        collection = self._collection
        await collection.insert_many(product_accounts, session=session)

    async def get_product_account_by_product_and_branch_id(
        self, product_id: str, branch_id: str
    ) -> dict[str, Any] | None:
        collection = self._collection
        result = await collection.find_one(
            {"productId": product_id, "branchId": branch_id}
        )
        return result

    async def update_product_account_stock_and_cost(
        self, product_id: str, branch_id: str, **kwargs
    ) -> dict[str, Any] | None:
        collection = self._collection

        if not kwargs:
            return await self.get_product_account_by_product_and_branch_id(
                product_id, branch_id
            )

        kwargs["updatedAt"] = TimeTools.get_now_in_milliseconds()

        result = await collection.find_one_and_update(
            {"productId": product_id, "branchId": branch_id},
            {"$set": kwargs},
            return_document=ReturnDocument.AFTER,
        )
        return result

    async def add_product_account_stock(
        self, product_id: str, branch_id: str, session: Any = None, **kwargs
    ) -> dict[str, Any] | None:
        collection = self._collection

        if not kwargs:
            return await self.get_product_account_by_product_and_branch_id(
                product_id, branch_id
            )

        inc_set = {}
        if "currentStock" in kwargs:
            inc_set["currentStock"] = kwargs.pop("currentStock")

        kwargs["updatedAt"] = TimeTools.get_now_in_milliseconds()

        update_query = {"$set": kwargs}
        if inc_set:
            update_query["$inc"] = inc_set

        result = await collection.find_one_and_update(
            {"productId": product_id, "branchId": branch_id},
            update_query,
            session=session,
            return_document=ReturnDocument.AFTER,
        )
        return result

    async def substract_product_account_stock(
        self, product_id: str, branch_id: str, **kwargs
    ) -> dict[str, Any] | None:
        collection = self._collection

        if not kwargs:
            return await self.get_product_account_by_product_and_branch_id(
                product_id, branch_id
            )

        inc_set = {}
        if "currentStock" in kwargs:
            inc_set["currentStock"] = -abs(kwargs.pop("currentStock"))

        kwargs["updatedAt"] = TimeTools.get_now_in_milliseconds()

        update_query = {"$set": kwargs}
        if inc_set:
            update_query["$inc"] = inc_set

        result = await collection.find_one_and_update(
            {"productId": product_id, "branchId": branch_id},
            update_query,
            return_document=ReturnDocument.AFTER,
        )
        return result

    async def get_accounts_by_branch_id(
        self, branch_id: str, product_ids: list[str], session: Any = None
    ) -> list[dict[str, Any]]:
        if not product_ids:
            return []

        collection = self._collection

        cursor = collection.find(
            {
                "branchId": branch_id,
                "productId": {"$in": product_ids},
            },
            session=session,
        )

        res = await cursor.to_list(length=None)

        return res

    async def get_accounts_by_product_ids(
        self,
        product_ids: list[str],
        session: Any = None,
    ) -> list[dict[str, Any]]:
        """Retorna las cuentas de todos los productos en todas las sucursales."""
        unique_ids = list(dict.fromkeys(pid for pid in product_ids if pid))
        if not unique_ids:
            return []

        cursor = self._collection.find(
            {"productId": {"$in": unique_ids}},
            session=session,
        )
        return await cursor.to_list(length=None)

    async def bulk_upsert_product_accounts(
        self, product_accounts: list[dict], session: Any
    ) -> None:
        if not product_accounts:
            return

        collection = self._collection
        update_operations = [
            UpdateOne(
                {
                    "branchId": account["branchId"],
                    "productId": account["productId"],
                },
                {"$set": account},
                upsert=True,
            )
            for account in product_accounts
        ]
        await collection.bulk_write(update_operations, session=session)

    async def bulk_create_product_accounts_if_not_exist(
        self, product_accounts: list[dict], session: Any
    ) -> None:
        if not product_accounts:
            return

        collection = self._collection
        update_operations = [
            UpdateOne(
                {
                    "branchId": account["branchId"],
                    "productId": account["productId"],
                },
                {"$setOnInsert": account},
                upsert=True,
            )
            for account in product_accounts
        ]
        await collection.bulk_write(update_operations, session=session)

    async def get_product_accounts_by_product(
        self,
        product_id: str,
        session: Any = None,
    ) -> list[dict[str, Any]]:
        collection = self._collection
        cursor = collection.find(
            {
                "productId": product_id,
            },
            session=session,
        )

        return await cursor.to_list(length=None)

    async def create_product_account_if_not_exist_with_session(
        self,
        branch_id: str,
        product_id: str,
        product_account: dict,
        session: Any,
    ) -> None:
        collection = self._collection
        await collection.find_one_and_update(
            {
                "branchId": branch_id,
                "productId": product_id,
            },
            {"$setOnInsert": product_account},
            return_document=ReturnDocument.AFTER,
            session=session,
            upsert=True,
        )

    async def reset_product_accounts_stock_and_cost_with_session(
        self,
        product_id: str,
        session: Any,
    ) -> None:
        collection = self._collection
        await collection.update_many(
            {"productId": product_id},
            {
                "$set": {
                    "currentStock": 0,
                    "averageCost": 0,
                    "lastCost": 0,
                    "maximumCost": 0,
                    "updatedAt": TimeTools.get_now_in_milliseconds(),
                }
            },
            session=session,
        )

    async def get_product_account_with_product_data(
        self, product_id: str, branch_id: str
    ) -> dict[str, Any] | None:
        collection = self._collection

        cursor = await collection.aggregate(
            [
                {
                    "$match": {
                        "productId": product_id,
                        "branchId": branch_id,
                    }
                },
                {
                    "$lookup": {
                        "from": "Products",
                        "localField": "productId",
                        "foreignField": "id",
                        "as": "product",
                    }
                },
                {"$unwind": "$product"},
            ]
        )

        result = await cursor.to_list(length=None)

        if result:
            result = result[0]
            return result

        return None

    async def create_new_product_account_with_session(
        self, product_account: dict, session: Any
    ) -> None:
        collection = self._collection
        await collection.insert_one(product_account, session=session)

    async def substract_product_account_data(
        self,
        product_id: str,
        branch_id: str,
        substract_to_current_stock: int,
        session: Any,
        allow_negative: bool = False,
    ) -> dict[str, Any] | None:
        collection = self._collection
        updated_at = TimeTools.get_now_in_milliseconds()

        filter_dict: dict[str, Any] = {
            "productId": product_id,
            "branchId": branch_id,
        }
        if not allow_negative:
            filter_dict["currentStock"] = {"$gte": abs(substract_to_current_stock)}

        result = await collection.find_one_and_update(
            filter_dict,
            {
                "$inc": {
                    "currentStock": -abs(substract_to_current_stock),
                },
                "$set": {
                    "updatedAt": updated_at,
                },
            },
            session=session,
            return_document=ReturnDocument.AFTER,
        )

        return result


    async def bulk_update_product_account_balance_with_average_cost(
        self,
        branch_id: str,
        bulk_data: list[dict[str, Any]],
        session: Any,
    ) -> bool:
        collection = self._collection
        updated_at = TimeTools.get_now_in_milliseconds()

        operations: list[UpdateOne] = []

        for item in bulk_data:
            update_op = UpdateOne(
                {
                    "productId": item["product_id"],
                    "branchId": branch_id,
                },
                {
                    "$inc": {"currentStock": item["qty"]},
                    "$set": {
                        "lastCost": item["last_cost"],
                        "averageCost": item["avg_cost"],
                        "maximumCost": item["max_cost"],
                        "updatedAt": updated_at,
                    },
                    "$setOnInsert": {
                        "createdAt": updated_at,
                        "promiseStock": 0,
                    },
                },
                upsert=True,
            )
            operations.append(update_op)

        result = await collection.bulk_write(
            operations,
            ordered=True,
            session=session,
        )

        total_processed = result.matched_count + result.upserted_count

        if total_processed < len(operations):
            raise OperationFailure(
                f"No se pudieron procesar todas las entradas de inventario. "
                f"(Procesados: {total_processed}/{len(operations)})"
            )

        return True

    async def bulk_add_product_accounts_direct(
        self,
        branch_id: str,
        items: list[dict[str, Any]],
        session: Any,
    ) -> bool:
        if not items:
            return True

        collection = self._collection
        updated_at = TimeTools.get_now_in_milliseconds()

        operations: list[UpdateOne] = []

        for item in items:
            update_op = UpdateOne(
                {
                    "productId": item["productId"],
                    "branchId": branch_id,
                },
                {
                    "$inc": {"currentStock": item["quantity"]},
                    "$set": {
                        "averageCost": item["cost"],
                        "lastCost": item["cost"],
                        "updatedAt": updated_at,
                    },
                    "$setOnInsert": {
                        "createdAt": updated_at,
                        "promiseStock": 0,
                        "maximumCost": 0,
                    },
                },
                upsert=True,
            )
            operations.append(update_op)

        result = await collection.bulk_write(
            operations,
            ordered=True,
            session=session,
        )

        total_processed = result.matched_count + result.upserted_count
        if total_processed < len(operations):
            raise OperationFailure(
                f"No se pudieron procesar todas las cuentas de producto en la entrada directa. "
                f"(Procesados: {total_processed}/{len(operations)})"
            )

        return True

    async def bulk_substract_product_accounts_direct(
        self,
        branch_id: str,
        items: list[dict[str, Any]],
        session: Any,
        allow_negative: bool = False,
    ) -> bool:
        if not items:
            return True

        collection = self._collection
        updated_at = TimeTools.get_now_in_milliseconds()

        operations: list[UpdateOne] = []

        for item in items:
            qty = abs(item["quantity"])
            filter_dict: dict[str, Any] = {
                "productId": item["productId"],
                "branchId": branch_id,
            }
            if not allow_negative:
                filter_dict["$expr"] = {
                    "$gte": [
                        {
                            "$subtract": [
                                {"$ifNull": ["$currentStock", 0]},
                                {"$ifNull": ["$promiseStock", 0]},
                            ]
                        },
                        qty,
                    ]
                }

            update_op = UpdateOne(
                filter_dict,
                {
                    "$inc": {"currentStock": -qty},
                    "$set": {
                        "updatedAt": updated_at,
                    },
                },
            )
            operations.append(update_op)

        result = await collection.bulk_write(
            operations,
            ordered=True,
            session=session,
        )

        if result.matched_count < len(operations):
            raise OperationFailure(
                f"No se pudieron actualizar todas las cuentas de producto en la salida directa. "
                f"(Match: {result.matched_count}/{len(operations)}). "
                f"Es posible que el stock disponible sea insuficiente o no exista la cuenta."
            )

        return True

    async def bulk_substract_product_account_data(
        self,
        branch_id: str,
        bulk_to_substrack: list[tuple[str, int]],
        session: Any,
        allow_negative: bool = False,
    ) -> bool:
        collection = self._collection
        updated_at = TimeTools.get_now_in_milliseconds()

        operations: list[UpdateOne] = []
        for update_element in bulk_to_substrack:
            product_id, substract_to_current_stock = update_element

            qty = abs(substract_to_current_stock)

            filter_dict: dict[str, Any] = {
                "productId": product_id,
                "branchId": branch_id,
            }
            if not allow_negative:
                filter_dict["$expr"] = {
                    "$gte": [
                        {
                            "$subtract": [
                                {"$ifNull": ["$currentStock", 0]},
                                {"$ifNull": ["$promiseStock", 0]},
                            ]
                        },
                        qty,
                    ]
                }

            update_op = UpdateOne(
                filter_dict,
                {
                    "$inc": {
                        "currentStock": -qty,
                    },
                    "$set": {
                        "updatedAt": updated_at,
                    },
                },
            )
            operations.append(update_op)

        result = await collection.bulk_write(
            operations,
            ordered=True,
            session=session,
        )

        if result.matched_count < len(operations):
            raise OperationFailure(
                f"No se pudieron actualizar todos los productos. "
                f"(Match: {result.matched_count}/{len(operations)}). "
                "Es posible que el stock disponible (Físico - Prometido) sea insuficiente."
            )

        return True

    async def add_to_promise_stock(
        self, product_id: str, branch_id: str, quantity: int, session: Any
    ) -> dict[str, Any] | None:
        collection = self._collection
        updated_at = TimeTools.get_now_in_milliseconds()
        result = await collection.find_one_and_update(
            {
                "productId": product_id,
                "branchId": branch_id,
                "$expr": {
                    "$gte": [
                        {
                            "$subtract": [
                                "$currentStock",
                                "$promiseStock",
                            ],
                        },
                        quantity,
                    ]
                },
            },
            {
                "$inc": {
                    "promiseStock": quantity,
                },
                "$set": {
                    "updatedAt": updated_at,
                },
            },
            session=session,
            return_document=ReturnDocument.AFTER,
        )

        return result

    async def bulk_add_to_promise_stock(
        self,
        branch_id: str,
        bulk_data: list[tuple[str, int]],
        session: Any,
    ) -> bool:
        """
        Incrementa masivamente el stock prometido (Reserva).
        Valida que: (Current - Promise) >= Cantidad a reservar.
        """
        collection = self._collection
        updated_at = TimeTools.get_now_in_milliseconds()

        operations: list[UpdateOne] = []

        for product_id, quantity in bulk_data:
            qty_to_reserve = abs(quantity)

            op = UpdateOne(
                {
                    "productId": product_id,
                    "branchId": branch_id,
                    "$expr": {
                        "$gte": [
                            {
                                "$subtract": [
                                    {"$ifNull": ["$currentStock", 0]},
                                    {"$ifNull": ["$promiseStock", 0]},
                                ]
                            },
                            qty_to_reserve,
                        ]
                    },
                },
                {
                    "$inc": {
                        "promiseStock": qty_to_reserve,
                    },
                    "$set": {
                        "updatedAt": updated_at,
                    },
                },
            )
            operations.append(op)

        if not operations:
            return True

        result = await collection.bulk_write(
            operations,
            ordered=True,
            session=session,
        )

        if result.matched_count < len(operations):
            raise Exception(
                f"No se pudo reservar el stock para todos los productos. "
                f"(Match: {result.matched_count}/{len(operations)}). "
                "Stock disponible insuficiente (Físico - Prometido) para realizar la reserva."
            )

        return True

    async def substract_from_promise_stock(
        self, product_id: str, branch_id: str, quantity: int, session: Any
    ) -> dict[str, Any] | None:
        collection = self._collection
        updated_at = TimeTools.get_now_in_milliseconds()
        result = await collection.find_one_and_update(
            {
                "productId": product_id,
                "branchId": branch_id,
                "promiseStock": {"$gte": quantity},
            },
            {
                "$inc": {
                    "promiseStock": -abs(quantity),
                },
                "$set": {
                    "updatedAt": updated_at,
                },
            },
            session=session,
            return_document=ReturnDocument.AFTER,
        )

        return result

    async def bulk_substract_from_promise_stock(
        self,
        branch_id: str,
        bulk_data: list[tuple[str, int]],
        session: Any,
    ) -> bool:
        """
        Libera masivamente stock prometido (Ej: Cancelación de Pedido).
        Resta del promiseStock, pero NO toca el currentStock.
        """
        collection = self._collection
        updated_at = TimeTools.get_now_in_milliseconds()

        operations: list[UpdateOne] = []

        for product_id, quantity in bulk_data:
            qty_to_release = abs(quantity)

            op = UpdateOne(
                {
                    "productId": product_id,
                    "branchId": branch_id,
                    "promiseStock": {"$gte": qty_to_release},
                },
                {
                    "$inc": {
                        "promiseStock": -qty_to_release,
                    },
                    "$set": {
                        "updatedAt": updated_at,
                    },
                },
            )
            operations.append(op)

        if not operations:
            return True

        result = await collection.bulk_write(
            operations,
            ordered=True,
            session=session,
        )

        if result.matched_count < len(operations):
            raise Exception(
                f"No se pudo liberar el stock prometido. "
                f"(Match: {result.matched_count}/{len(operations)}). "
                "Inconsistencia detectada: El stock prometido en BD es menor al que intentas liberar."
            )

        return True

    async def adjust_product_stock_only(
        self,
        product_id: str,
        branch_id: str,
        quantity_delta: int,
        session: Any,
    ) -> dict[str, Any]:
        collection = self._collection
        update_at = TimeTools.get_now_in_milliseconds()

        result = await collection.find_one_and_update(
            {
                "productId": product_id,
                "branchId": branch_id,
            },
            [
                {
                    "$set": {
                        "currentStock": {
                            "$add": [{"$ifNull": ["$currentStock", 0]}, quantity_delta]
                        },
                        "updatedAt": update_at,
                        "createdAt": {"$ifNull": ["$createdAt", update_at]},
                    }
                },
            ],
            upsert=True,
            session=session,
            return_document=ReturnDocument.AFTER,
        )

        if result is None:
            raise MongoMigrationException("Failed to adjust product stock: result is None")

        return result

    async def update_product_account_balance_with_average_cost(
        self,
        product_id: str,
        branch_id: str,
        add_to_current_stock: int,
        last_cost: int,
        average_cost: int,
        session: Any,
    ) -> dict[str, Any]:
        collection = self._collection
        update_at = TimeTools.get_now_in_milliseconds()

        result = await collection.find_one_and_update(
            {
                "productId": product_id,
                "branchId": branch_id,
            },
            [
                {
                    "$set": {
                        "currentStock": {
                            "$add": [
                                {"$ifNull": ["$currentStock", 0]},
                                add_to_current_stock,
                            ]
                        },
                        "lastCost": last_cost,
                        "averageCost": average_cost,
                        "updatedAt": update_at,
                        "createdAt": {"$ifNull": ["$createdAt", update_at]},
                        "promiseStock": {"$ifNull": ["$promiseStock", 0]},
                    }
                },
            ],
            upsert=True,
            session=session,
            return_document=ReturnDocument.AFTER,
        )

        if result is None:
            raise MongoMigrationException("Failed to update product account balance with average cost: result is None")

        return result

    async def update_product_account_balance_data(
        self,
        product_id: str,
        branch_id: str,
        add_to_current_stock: int,
        last_cost: int,
        session: Any,
    ) -> dict[str, Any]:
        collection = self._collection
        update_at = TimeTools.get_now_in_milliseconds()

        result = await collection.find_one_and_update(
            {
                "productId": product_id,
                "branchId": branch_id,
            },
            [
                {
                    "$set": {
                        "currentStock": {
                            "$add": [
                                {"$ifNull": ["$currentStock", 0]},
                                add_to_current_stock,
                            ]
                        },
                        "lastCost": last_cost,
                        "averageCost": {
                            "$cond": {
                                "if": {
                                    "$gt": [
                                        {
                                            "$add": [
                                                {"$ifNull": ["$currentStock", 0]},
                                                add_to_current_stock,
                                            ]
                                        },
                                        0,
                                    ]
                                },
                                "then": {
                                    "$convert": {
                                        "input": {
                                            "$round": [
                                                {
                                                    "$divide": [
                                                        {
                                                            "$add": [
                                                                {
                                                                    "$multiply": [
                                                                        {
                                                                            "$ifNull": [
                                                                                "$currentStock",
                                                                                0,
                                                                            ]
                                                                        },
                                                                        {
                                                                            "$ifNull": [
                                                                                "$averageCost",
                                                                                0,
                                                                            ]
                                                                        },
                                                                    ]
                                                                },
                                                                {
                                                                    "$multiply": [
                                                                        add_to_current_stock,
                                                                        last_cost,
                                                                    ]
                                                                },
                                                            ]
                                                        },
                                                        {
                                                            "$add": [
                                                                {
                                                                    "$ifNull": [
                                                                        "$currentStock",
                                                                        0,
                                                                    ]
                                                                },
                                                                add_to_current_stock,
                                                            ]
                                                        },
                                                    ]
                                                },
                                                0,
                                            ]
                                        },
                                        "to": "long",
                                    }
                                },
                                "else": {"$ifNull": ["$averageCost", 0]},
                            }
                        },
                        "updatedAt": update_at,
                        "createdAt": {"$ifNull": ["$createdAt", update_at]},
                        "promiseStock": {"$ifNull": ["$promiseStock", 0]},
                    }
                },
            ],
            upsert=True,
            session=session,
            return_document=ReturnDocument.AFTER,
        )

        if result is None:
            raise MongoMigrationException("Failed to update product account balance data: result is None")

        return result

    async def create_indexes(self):
        collection = self._collection
        await collection.create_indexes(
            [
                IndexModel(
                    [
                        ("branchId", 1),
                    ]
                ),
                IndexModel(
                    [
                        ("productId", 1),
                    ]
                ),
                IndexModel(
                    [
                        ("branchId", 1),
                        ("productId", 1),
                    ]
                ),
                IndexModel(
                    [
                        ("productId", 1),
                        ("branchId", 1),
                    ]
                ),
            ]
        )

    async def get_all_product_accounts_with_product(
        self, branch_id: str
    ) -> AsyncGenerator[dict[str, Any], None]:
        collection = self._collection
        cursor = await collection.aggregate(
            [
                {
                    "$match": {
                        "branchId": branch_id,
                        "currentStock": {"$ne": 0},
                    }
                },
                {
                    "$lookup": {
                        "from": "Products",
                        "localField": "productId",
                        "foreignField": "id",
                        "pipeline": [
                            {
                                "$match": {
                                    "isDeleted": False,
                                    "$or": [
                                        {"productType": "item"},
                                        {"productType": {"$exists": False}},
                                    ],
                                }
                            }
                        ],
                        "as": "product",
                    }
                },
                {"$unwind": "$product"},
                {"$sort": {"product.name": 1}},
            ]
        )

        async for product_account in cursor:
            yield product_account

    async def get_total_current_stock(self, branch_id: str) -> int:
        collection = self._collection
        cursor = await collection.aggregate(
            [
                {
                    "$match": {
                        "branchId": branch_id,
                    }
                },
                {
                    "$lookup": {
                        "from": "Products",
                        "localField": "productId",
                        "foreignField": "id",
                        "pipeline": [
                            {
                                "$match": {
                                    "isDeleted": False,
                                    "$or": [
                                        {"productType": "item"},
                                        {"productType": {"$exists": False}},
                                    ],
                                }
                            }
                        ],
                        "as": "product",
                    }
                },
                {"$unwind": "$product"},
                {
                    "$group": {
                        "_id": branch_id,
                        "total": {
                            "$sum": {
                                "$floor": {
                                    "$add": [
                                        {
                                            "$divide": [
                                                {
                                                    "$multiply": [
                                                        "$currentStock",
                                                        "$averageCost",
                                                    ],
                                                },
                                                {
                                                    "$max": [
                                                        {
                                                            "$ifNull": [
                                                                "$product.priceUnitFactor",
                                                                1,
                                                            ]
                                                        },
                                                        1,
                                                    ]
                                                },
                                            ]
                                        },
                                        0.5,
                                    ]
                                }
                            },
                        },
                        "count": {"$sum": 1},
                    }
                },
            ]
        )

        result = await cursor.to_list(length=None)
        await cursor.close()

        if result:
            return int(round(result[0]["total"]))

        return 0

    async def dispatch_promise_stock(
        self,
        product_id: str,
        branch_id: str,
        quantity_dispatched: int,
        session: Any,
    ) -> dict[str, Any] | None:
        collection = self._collection
        return await collection.find_one_and_update(
            {
                "productId": product_id,
                "branchId": branch_id,
                "promiseStock": {"$gte": quantity_dispatched},
            },
            {
                "$inc": {
                    "promiseStock": -quantity_dispatched,
                    "currentStock": -quantity_dispatched,
                },
                "$set": {
                    "updatedAt": TimeTools.get_now_in_milliseconds(),
                },
            },
            session=session,
            return_document=ReturnDocument.AFTER,
        )

    async def bulk_dispatch_promise_stock(
        self,
        branch_id: str,
        bulk_data: list[tuple[str, int]],
        session: Any,
    ) -> bool:
        """
        Versión masiva de dispatch_promise_stock.
        Resta Current y Promise al mismo tiempo.
        """
        collection = self._collection
        updated_at = TimeTools.get_now_in_milliseconds()

        operations = []
        for p_id, qty in bulk_data:
            op = UpdateOne(
                {
                    "productId": p_id,
                    "branchId": branch_id,
                    "promiseStock": {"$gte": qty},
                },
                {
                    "$inc": {
                        "promiseStock": -qty,
                        "currentStock": -qty,
                    },
                    "$set": {"updatedAt": updated_at},
                },
            )
            operations.append(op)

        if not operations:
            return True

        result = await collection.bulk_write(operations, session=session)

        if result.matched_count < len(operations):
            raise OperationFailure(
                f"No se pudo despachar el stock prometido para todos los items. "
                f"(Match: {result.matched_count}/{len(operations)}). "
                "Posible inconsistencia en promiseStock."
            )

        return True

    async def dispatch_direct_stock(
        self, product_id: str, branch_id: str, quantity_to_dispatch: int, session: Any
    ) -> dict[str, Any] | None:
        collection = self._collection
        return await collection.find_one_and_update(
            {
                "productId": product_id,
                "branchId": branch_id,
                "$expr": {
                    "$gte": [
                        {
                            "$subtract": [
                                "$currentStock",
                                "$promiseStock",
                            ],
                        },
                        quantity_to_dispatch,
                    ]
                },
            },
            {
                "$inc": {"currentStock": -quantity_to_dispatch},
                "$set": {
                    "updatedAt": TimeTools.get_now_in_milliseconds(),
                },
            },
            session=session,
            return_document=ReturnDocument.AFTER,
        )
