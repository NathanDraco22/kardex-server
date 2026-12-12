import re
from typing import Any, AsyncIterable

from pymongo import ReturnDocument, IndexModel, UpdateMany, UpdateOne
from pymongo.errors import BulkWriteError, DuplicateKeyError

from kardex.services import BaseMongoCollection, MongoService
from kardex.tools import InvalidOperation, TimeTools

MAX_CHILDREN_IN_LISTING = 500


class ProductsCollection(BaseMongoCollection):
    collection_name = "Products"

    @staticmethod
    def _build_product_filters(
        branch_id: str | None = None,
        product_type: str | None = None,
        only_inventory: bool | None = None,
        extra_conditions: list[dict[str, Any]] | None = None,
        parent_id: str | None = None,
        only_root_products: bool = False,
        exclude_variant_parents: bool = False,
    ) -> dict[str, Any]:
        and_clauses: list[dict[str, Any]] = [{"isDeleted": False}]

        if only_root_products and parent_id:
            raise ValueError(
                "No se puede combinar onlyRootProducts con parentId."
            )

        if parent_id:
            and_clauses.append({"parentId": parent_id})
        elif only_root_products:
            # En Mongo `{parentId: None}` también matchea documentos legacy
            # que no tienen el campo, por lo que es seguro para datos previos.
            and_clauses.append({"parentId": None})

        if exclude_variant_parents:
            and_clauses.append({"isVariantParent": {"$ne": True}})

        if branch_id:
            and_clauses.append(
                {
                    "$or": [
                        {"productType": "item"},
                        {"productType": {"$exists": False}},
                        {"branchId": branch_id},
                        {"branchId": None},
                    ]
                }
            )

        if only_inventory:
            and_clauses.append(
                {
                    "$or": [
                        {"productType": "item"},
                        {"productType": {"$exists": False}},
                    ]
                }
            )
        elif product_type:
            if product_type == "item":
                and_clauses.append(
                    {
                        "$or": [
                            {"productType": "item"},
                            {"productType": {"$exists": False}},
                        ]
                    }
                )
            else:
                and_clauses.append({"productType": product_type})

        if extra_conditions:
            and_clauses.extend(extra_conditions)

        if len(and_clauses) == 1:
            return and_clauses[0]
        return {"$and": and_clauses}

    @staticmethod
    def _normalize_code_fields(product: dict[str, Any]) -> dict[str, Any]:
        """Calcula `codeKey`/`altCodeKey` solo cuando el campo viene en la escritura."""
        data = dict(product)
        for source_key, normalized_key in (
            ("code", "codeKey"),
            ("altCode", "altCodeKey"),
        ):
            if source_key not in data:
                continue
            raw_value = data[source_key]
            normalized = (
                str(raw_value).strip().upper()
                if isinstance(raw_value, str)
                else ""
            )
            if normalized:
                data[normalized_key] = normalized
            else:
                data.pop(normalized_key, None)
        return data

    @classmethod
    def _build_code_update(
        cls, product: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, str]]:
        """Separa `$set` y `$unset` de las claves normalizadas."""
        normalized = cls._normalize_code_fields(product)
        unset: dict[str, str] = {}
        for source_key, normalized_key in (
            ("code", "codeKey"),
            ("altCode", "altCodeKey"),
        ):
            if source_key in product:
                raw_value = product[source_key]
                if not isinstance(raw_value, str) or not raw_value.strip():
                    unset[normalized_key] = ""
        return normalized, unset

    @staticmethod
    def _duplicate_code_operation(error: Exception) -> InvalidOperation:
        details = getattr(error, "details", None) or {}
        key_value = details.get("keyValue") or {}
        if not key_value:
            write_errors = details.get("writeErrors") or []
            if write_errors and isinstance(write_errors[0], dict):
                key_value = write_errors[0].get("keyValue") or {}
        value = next(iter(key_value.values()), None)
        if value:
            return InvalidOperation(f"El código {value} ya está en uso.")
        return InvalidOperation("El código o altCode ya está en uso.")

    @staticmethod
    def _is_duplicate_bulk_error(error: BulkWriteError) -> bool:
        details = getattr(error, "details", None) or {}
        write_errors = details.get("writeErrors") or []
        return any(
            isinstance(item, dict) and int(item.get("code") or 0) == 11000
            for item in write_errors
        )

    @staticmethod
    def _branch_account_and_profile_stages(branch_id: str) -> list[dict[str, Any]]:
        """Lookups estrictos de cuenta y perfil de venta para una sucursal."""
        return [
            {
                "$lookup": {
                    "from": "ProductAccounts",
                    "localField": "id",
                    "foreignField": "productId",
                    "as": "account",
                    "pipeline": [{"$match": {"branchId": branch_id}}],
                }
            },
            {"$unwind": "$account"},
            {
                "$lookup": {
                    "from": "ProductSaleProfiles",
                    "localField": "id",
                    "foreignField": "productId",
                    "as": "saleProfile",
                    "pipeline": [{"$match": {"branchId": branch_id}}],
                }
            },
            {"$unwind": "$saleProfile"},
        ]

    async def _attach_children_to_parents(
        self,
        products: list[dict[str, Any]],
        branch_id: str,
        include_inactive: bool = False,
    ) -> None:
        parent_ids = [
            product["id"]
            for product in products
            if product.get("isVariantParent") and product.get("id")
        ]
        if not parent_ids:
            for product in products:
                product["children"] = []
            return

        count_filter: dict[str, Any] = {
            "parentId": {"$in": parent_ids},
            "isDeleted": False,
            "isVariantParent": {"$ne": True},
        }
        if not include_inactive:
            count_filter["isActive"] = True
        children_count = await self._collection.count_documents(count_filter)
        if children_count > MAX_CHILDREN_IN_LISTING:
            raise InvalidOperation(
                "La página contiene más de "
                f"{MAX_CHILDREN_IN_LISTING} variantes. "
                "Usa GET /products/{parent_id}/variants para el detalle completo."
            )

        children = await self.fetch_variant_children_by_parent_ids(
            parent_ids=parent_ids,
            branch_id=branch_id,
            include_inactive=include_inactive,
        )
        children_by_parent: dict[str, list[dict[str, Any]]] = {}
        for child in children:
            children_by_parent.setdefault(child.get("parentId", ""), []).append(
                child
            )

        for product in products:
            product["children"] = (
                children_by_parent.get(product.get("id", ""), [])
                if product.get("isVariantParent")
                else []
            )

    async def create_product(self, product: dict) -> None:
        collection = self._collection
        try:
            await collection.insert_one(self._normalize_code_fields(product))
        except DuplicateKeyError as error:
            raise self._duplicate_code_operation(error) from error

    async def create_product_with_session(self, product: dict, session: Any) -> None:
        collection = self._collection
        try:
            await collection.insert_one(
                self._normalize_code_fields(product), session=session
            )
        except DuplicateKeyError as error:
            raise self._duplicate_code_operation(error) from error

    async def create_many_products(self, products: list[dict], session: Any) -> None:
        collection = self._collection
        try:
            await collection.insert_many(
                [self._normalize_code_fields(product) for product in products],
                session=session,
            )
        except DuplicateKeyError as error:
            raise self._duplicate_code_operation(error) from error
        except BulkWriteError as error:
            if self._is_duplicate_bulk_error(error):
                raise self._duplicate_code_operation(error) from error
            raise

    async def fetch_all_products(self) -> list[dict[str, Any]]:
        collection = self._collection
        cursor = collection.find({"isDeleted": False})

        result = await cursor.to_list(length=None)
        await cursor.close()

        return result

    async def fetch_paginated_products(
        self,
        offset: int,
        limit: int,
        branch_id: str | None = None,
        product_type: str | None = None,
        only_inventory: bool | None = None,
        only_root_products: bool = False,
        exclude_variant_parents: bool = False,
        parent_id: str | None = None,
    ) -> list[dict[str, Any]]:
        collection = self._collection

        match_query = self._build_product_filters(
            branch_id=branch_id,
            product_type=product_type,
            only_inventory=only_inventory,
            only_root_products=only_root_products,
            exclude_variant_parents=exclude_variant_parents,
            parent_id=parent_id,
        )
        cursor = collection.find(match_query)
        cursor = cursor.sort([("name", 1), ("id", 1)]).skip(offset).limit(limit)

        result = await cursor.to_list(length=None)
        await cursor.close()

        return result

    async def fetch_product_by_id(self, product_id: str) -> dict[str, Any] | None:
        collection = self._collection
        result = await collection.find_one({"id": product_id, "isDeleted": False})
        return result

    async def fetch_product_by_code(self, product_code: str) -> dict[str, Any] | None:
        collection = self._collection
        result = await collection.find_one({"code": product_code, "isDeleted": False})
        return result

    async def fetch_product_by_ids(
        self, product_ids: list[str]
    ) -> list[dict[str, Any]]:
        collection = self._collection
        cursor = collection.find({"id": {"$in": product_ids}})

        result = await cursor.to_list(length=None)
        await cursor.close()

        return result

    async def search_product_by_text(
        self,
        text_query: str,
        branch_id: str | None = None,
        product_type: str | None = None,
        only_inventory: bool | None = None,
        only_root_products: bool = False,
        exclude_variant_parents: bool = False,
        parent_id: str | None = None,
    ) -> list[dict[str, Any]]:
        collection = self._collection
        safe_query = re.escape(text_query)

        text_or_clause = {
            "$or": [
                {
                    "$text": {
                        "$search": safe_query,
                        "$caseSensitive": False,
                        "$diacriticSensitive": False,
                    }
                },
                {
                    "code": {
                        "$regex": f"^{safe_query}",
                        "$options": "i",
                    }
                },
                {
                    "altCode": {
                        "$regex": f"^{safe_query}",
                        "$options": "i",
                    }
                },
            ]
        }

        match_query = self._build_product_filters(
            branch_id=branch_id,
            product_type=product_type,
            only_inventory=only_inventory,
            extra_conditions=[text_or_clause],
            only_root_products=only_root_products,
            exclude_variant_parents=exclude_variant_parents,
            parent_id=parent_id,
        )

        pipeline = [
            {"$match": match_query},
            {
                "$addFields": {
                    "baseScore": {"$meta": "textScore"},
                    "nameBoost": {
                        "$cond": [
                            {
                                "$regexMatch": {
                                    "input": "$name",
                                    "regex": f"^{safe_query}",
                                    "options": "i",
                                }
                            },
                            100,
                            0,
                        ]
                    },
                    "codeBoost": {
                        "$cond": [
                            {
                                "$regexMatch": {
                                    "input": "$code",
                                    "regex": f"^{safe_query}",
                                    "options": "i",
                                }
                            },
                            100,
                            0,
                        ]
                    },
                    "altCodeBoost": {
                        "$cond": [
                            {
                                "$regexMatch": {
                                    "input": "$altCode",
                                    "regex": f"^{safe_query}",
                                    "options": "i",
                                }
                            },
                            100,
                            0,
                        ]
                    },
                }
            },
            {"$addFields": {"finalScore": {"$add": [{"$ifNull": ["$baseScore", 0]}, "$nameBoost", "$codeBoost", "$altCodeBoost"]}}},
            {"$sort": {"finalScore": -1, "name": 1}},
            {"$limit": 20},
            {"$project": {"baseScore": 0, "nameBoost": 0, "codeBoost": 0, "altCodeBoost": 0, "finalScore": 0}},
        ]
        cursor = await collection.aggregate(pipeline)

        result = await cursor.to_list(length=None)
        await cursor.close()

        return result

    async def searchProductWithAccount(
        self,
        branch_id: str,
        text_query: str,
    ) -> list[dict[str, Any]]:
        collection = self._collection
        safe_query = re.escape(text_query)
        cursor = await collection.aggregate(
            [
                {
                    "$match": {
                        "isDeleted": False,
                        "$or": [
                            {
                                "$text": {
                                    "$search": safe_query,
                                    "$caseSensitive": False,
                                    "$diacriticSensitive": False,
                                }
                            },
                            {
                                "code": {
                                    "$regex": f"^{safe_query}",
                                    "$options": "i",
                                }
                            },
                            {
                                "altCode": {
                                    "$regex": f"^{safe_query}",
                                    "$options": "i",
                                }
                            },
                        ]
                    }
                },
                {
                    "$addFields": {
                        "baseScore": {"$meta": "textScore"},
                        "nameBoost": {
                            "$cond": [
                                {
                                    "$regexMatch": {
                                        "input": "$name",
                                        "regex": f"^{safe_query}",
                                        "options": "i",
                                    }
                                },
                                100,
                                0,
                            ]
                        },
                        "codeBoost": {
                            "$cond": [
                                {
                                    "$regexMatch": {
                                        "input": "$code",
                                        "regex": f"^{safe_query}",
                                        "options": "i",
                                    }
                                },
                                100,
                                0,
                            ]
                        },
                        "altCodeBoost": {
                            "$cond": [
                                {
                                    "$regexMatch": {
                                        "input": "$altCode",
                                        "regex": f"^{safe_query}",
                                        "options": "i",
                                    }
                                },
                                100,
                                0,
                            ]
                        },
                    }
                },
                {"$addFields": {"finalScore": {"$add": [{"$ifNull": ["$baseScore", 0]}, "$nameBoost", "$codeBoost", "$altCodeBoost"]}}},
                {
                    "$lookup": {
                        "from": "ProductAccounts",
                        "localField": "id",
                        "foreignField": "productId",
                        "as": "account",
                        "pipeline": [
                            {
                                "$match": {
                                    "branchId": branch_id,
                                }
                            }
                        ],
                    }
                },
                {
                    "$unwind": "$account",
                },
                {
                    "$sort": {"finalScore": -1, "name": 1},
                },
                {
                    "$limit": 20,
                },
                {"$project": {"baseScore": 0, "nameBoost": 0, "codeBoost": 0, "altCodeBoost": 0, "finalScore": 0}},
            ]
        )

        result = await cursor.to_list(length=None)

        return result

    async def searchProductInBranch(
        self,
        branch_id: str,
        text_query: str,
        product_type: str | None = None,
        only_inventory: bool | None = None,
        only_root_products: bool = False,
        exclude_variant_parents: bool = False,
        parent_id: str | None = None,
        include_children: bool = False,
    ) -> list[dict[str, Any]]:
        collection = self._collection
        safe_query = re.escape(text_query)
        text_or_clause = {
            "$or": [
                {
                    "$text": {
                        "$search": safe_query,
                        "$caseSensitive": False,
                        "$diacriticSensitive": False,
                    }
                },
                {
                    "code": {
                        "$regex": f"^{safe_query}",
                        "$options": "i",
                    }
                },
                {
                    "altCode": {
                        "$regex": f"^{safe_query}",
                        "$options": "i",
                    }
                },
            ]
        }
        match_query = self._build_product_filters(
            branch_id=branch_id,
            product_type=product_type,
            only_inventory=only_inventory,
            extra_conditions=[text_or_clause],
            only_root_products=only_root_products,
            exclude_variant_parents=exclude_variant_parents,
            parent_id=parent_id,
        )
        cursor = await collection.aggregate(
            [
                {"$match": match_query},
                {
                    "$addFields": {
                        "baseScore": {"$meta": "textScore"},
                        "nameBoost": {
                            "$cond": [
                                {
                                    "$regexMatch": {
                                        "input": "$name",
                                        "regex": f"^{safe_query}",
                                        "options": "i",
                                    }
                                },
                                100,
                                0,
                            ]
                        },
                        "codeBoost": {
                            "$cond": [
                                {
                                    "$regexMatch": {
                                        "input": "$code",
                                        "regex": f"^{safe_query}",
                                        "options": "i",
                                    }
                                },
                                100,
                                0,
                            ]
                        },
                        "altCodeBoost": {
                            "$cond": [
                                {
                                    "$regexMatch": {
                                        "input": "$altCode",
                                        "regex": f"^{safe_query}",
                                        "options": "i",
                                    }
                                },
                                100,
                                0,
                            ]
                        },
                    }
                },
                {"$addFields": {"finalScore": {"$add": [{"$ifNull": ["$baseScore", 0]}, "$nameBoost", "$codeBoost", "$altCodeBoost"]}}},
                {
                    "$sort": {"finalScore": -1, "name": 1},
                },
                *self._branch_account_and_profile_stages(branch_id),
                {
                    "$limit": 21,
                },
                {"$project": {"baseScore": 0, "nameBoost": 0, "codeBoost": 0, "altCodeBoost": 0, "finalScore": 0}},
            ]
        )

        result = await cursor.to_list(length=None)
        await cursor.close()

        if include_children:
            await self._attach_children_to_parents(result, branch_id)
        else:
            for product in result:
                product["children"] = []

        return result

    async def fetch_products_in_branch_by_ids(
        self,
        branch_id: str,
        product_ids: list[str],
    ) -> list[dict[str, Any]]:
        collection = self._collection
        match_query = self._build_product_filters(
            branch_id=branch_id,
            exclude_variant_parents=True,
            extra_conditions=[{"id": {"$in": product_ids}}],
        )
        cursor = await collection.aggregate(
            [
                {"$match": match_query},
                *self._branch_account_and_profile_stages(branch_id),
            ]
        )

        result = await cursor.to_list(length=None)
        await cursor.close()

        return result

    async def get_all_product_in_branch(self, **kwargs) -> list[dict[str, Any]]:

        collection = self._collection
        raw_branch_id = kwargs.get("branchId")
        if not raw_branch_id:
            return []
        branch_id = str(raw_branch_id)
        limit = kwargs.get("limit", 50)
        offset = kwargs.get("offset", 0)
        product_type = kwargs.get("productType")
        only_inventory = kwargs.get("onlyInventory")
        include_children = bool(kwargs.get("includeChildren"))

        match_query = self._build_product_filters(
            branch_id=branch_id,
            product_type=product_type,
            only_inventory=only_inventory,
            only_root_products=bool(kwargs.get("onlyRootProducts")),
            exclude_variant_parents=bool(kwargs.get("excludeVariantParents")),
            parent_id=kwargs.get("parentId"),
        )

        cursor = await collection.aggregate(
            [
                {"$match": match_query},
                *self._branch_account_and_profile_stages(branch_id),
                {
                    "$sort": {"name": 1},
                },
                {
                    "$skip": offset,
                },
                {
                    "$limit": limit,
                },
            ]
        )

        result = await cursor.to_list(length=None)
        await cursor.close()

        # Protege memoria/latencia: solo se adjuntan hijos en páginas pequeñas.
        should_include_children = (
            include_children and isinstance(limit, int) and 0 < limit <= 50
        )
        if should_include_children:
            await self._attach_children_to_parents(result, branch_id)
        else:
            for product in result:
                product["children"] = []

        return result

    async def get_all_product_in_branch_streamed(
        self, **kwargs
    ) -> AsyncIterable[dict[str, Any]]:
        collection = self._collection
        raw_branch_id = kwargs.get("branchId")
        if not raw_branch_id:
            return
        branch_id = str(raw_branch_id)
        product_type = kwargs.get("productType")
        only_inventory = kwargs.get("onlyInventory")

        match_query = self._build_product_filters(
            branch_id=branch_id,
            product_type=product_type,
            only_inventory=only_inventory,
            only_root_products=bool(kwargs.get("onlyRootProducts")),
            exclude_variant_parents=bool(kwargs.get("excludeVariantParents")),
            parent_id=kwargs.get("parentId"),
        )

        cursor = await collection.aggregate(
            [
                {"$match": match_query},
                *self._branch_account_and_profile_stages(branch_id),
                {
                    "$sort": {"name": 1},
                },
            ]
        )

        async for document in cursor:
            # El stream se usa para exportaciones masivas: no adjunta hijos.
            document["children"] = []
            yield document

    async def get_product_in_branch_by_id(
        self,
        product_id: str,
        branch_id: str,
        include_children: bool = False,
        include_inactive_children: bool = False,
    ) -> dict[str, Any] | None:
        collection = self._collection

        match_query = self._build_product_filters(
            branch_id=branch_id,
            extra_conditions=[{"id": product_id}],
        )

        cursor = await collection.aggregate(
            [
                {"$match": match_query},
                *self._branch_account_and_profile_stages(branch_id),
            ]
        )

        result = await cursor.to_list(length=1)
        await cursor.close()

        if not result:
            return None

        product = result[0]
        if include_children:
            await self._attach_children_to_parents(
                [product],
                branch_id,
                include_inactive=include_inactive_children,
            )
        else:
            product["children"] = []
        return product

    async def fetch_variant_children_by_parent_ids(
        self,
        parent_ids: list[str],
        branch_id: str,
        include_inactive: bool = False,
    ) -> list[dict[str, Any]]:
        """Carga en lote los hijos de varios padres con cuenta/perfil de sucursal."""
        unique_parent_ids = list(dict.fromkeys(pid for pid in parent_ids if pid))
        if not unique_parent_ids:
            return []

        collection = self._collection
        match: dict[str, Any] = {
            "parentId": {"$in": unique_parent_ids},
            "isDeleted": False,
            "isVariantParent": {"$ne": True},
        }
        if not include_inactive:
            match["isActive"] = True

        cursor = await collection.aggregate(
            [
                {"$match": match},
                *self._branch_account_and_profile_stages(branch_id),
                {"$sort": {"name": 1, "id": 1}},
            ]
        )
        result = await cursor.to_list(length=None)
        await cursor.close()

        for child in result:
            child["children"] = []
        return result

    async def fetch_products_by_parent_id(
        self,
        parent_id: str,
        include_deleted: bool = False,
    ) -> list[dict[str, Any]]:
        """Retorna los documentos hijos de un padre, sin lookups de sucursal."""
        collection = self._collection
        match: dict[str, Any] = {"parentId": parent_id}
        if not include_deleted:
            match["isDeleted"] = False

        cursor = collection.find(match).sort([("name", 1), ("id", 1)])
        result = await cursor.to_list(length=None)
        await cursor.close()
        return result

    async def _aggregate_exact_code_match(
        self,
        match_query: dict[str, Any],
        branch_id: str,
        code_match_expression: dict[str, Any],
    ) -> dict[str, Any] | None:
        cursor = await self._collection.aggregate(
            [
                {"$match": match_query},
                {
                    "$addFields": {
                        "_codeExactMatch": code_match_expression,
                    }
                },
                *self._branch_account_and_profile_stages(branch_id),
                {"$sort": {"_codeExactMatch": -1, "name": 1, "id": 1}},
                {"$limit": 1},
                {"$project": {"_codeExactMatch": 0}},
            ]
        )
        result = await cursor.to_list(length=1)
        await cursor.close()

        if not result:
            return None
        product = result[0]
        product["children"] = []
        return product

    async def fetch_product_in_branch_by_exact_code(
        self,
        branch_id: str,
        code: str,
    ) -> dict[str, Any] | None:
        """Busca un producto real por `code`/`altCode`, primero por claves."""
        normalized_code = code.strip()
        if not normalized_code:
            return None

        normalized_key = normalized_code.upper()
        key_match = self._build_product_filters(
            branch_id=branch_id,
            exclude_variant_parents=True,
            extra_conditions=[
                {"isActive": {"$ne": False}},
                {
                    "$or": [
                        {"codeKey": normalized_key},
                        {"altCodeKey": normalized_key},
                    ]
                },
            ],
        )
        product = await self._aggregate_exact_code_match(
            key_match,
            branch_id,
            {"$eq": ["$codeKey", normalized_key]},
        )
        if product is not None:
            return product

        # Fallback para documentos legacy que todavía no tienen codeKey.
        exact_pattern = f"^{re.escape(normalized_code)}$"
        legacy_match = self._build_product_filters(
            branch_id=branch_id,
            exclude_variant_parents=True,
            extra_conditions=[
                {"isActive": {"$ne": False}},
                {
                    "$or": [
                        {
                            "code": {
                                "$regex": exact_pattern,
                                "$options": "i",
                            }
                        },
                        {
                            "altCode": {
                                "$regex": exact_pattern,
                                "$options": "i",
                            }
                        },
                    ]
                },
            ],
        )
        return await self._aggregate_exact_code_match(
            legacy_match,
            branch_id,
            {
                "$regexMatch": {
                    "input": {"$ifNull": ["$code", ""]},
                    "regex": exact_pattern,
                    "options": "i",
                }
            },
        )

    async def fetch_existing_product_codes(
        self,
        codes: list[str] | None = None,
        code_prefixes: list[str] | None = None,
        session: Any = None,
        include_alt_codes: bool = False,
    ) -> set[str]:
        """Retorna identificadores usados, incluyendo claves normalizadas y legacy."""
        legacy_fields = ("code", "altCode") if include_alt_codes else ("code",)
        key_fields = (
            ("codeKey", "altCodeKey")
            if include_alt_codes
            else ("codeKey",)
        )

        unique_codes = list(
            dict.fromkeys(
                code.strip().upper()
                for code in (codes or [])
                if code and code.strip()
            )
        )
        unique_prefixes = list(
            dict.fromkeys(
                prefix.strip().upper()
                for prefix in (code_prefixes or [])
                if prefix and prefix.strip()
            )
        )
        if not unique_codes and not unique_prefixes:
            return set()

        or_conditions: list[dict[str, Any]] = []
        if unique_codes:
            or_conditions.extend(
                {key_field: {"$in": unique_codes}} for key_field in key_fields
            )
            exact_pattern = "|".join(
                re.escape(code) for code in unique_codes
            )
            or_conditions.extend(
                {
                    field: {
                        "$regex": f"^(?:{exact_pattern})$",
                        "$options": "i",
                    }
                }
                for field in legacy_fields
            )
        if unique_prefixes:
            prefix_pattern = "|".join(
                re.escape(prefix) for prefix in unique_prefixes
            )
            or_conditions.extend(
                {
                    key_field: {
                        "$regex": f"^(?:{prefix_pattern})",
                        "$options": "i",
                    }
                }
                for key_field in key_fields
            )
            or_conditions.extend(
                {
                    field: {
                        "$regex": f"^(?:{prefix_pattern})",
                        "$options": "i",
                    }
                }
                for field in legacy_fields
            )

        collection = self._collection
        cursor = collection.find(
            {
                "isDeleted": False,
                "$or": or_conditions,
            },
            {
                "code": 1,
                "altCode": 1,
                "codeKey": 1,
                "altCodeKey": 1,
            },
            session=session,
        )
        result = await cursor.to_list(length=None)
        await cursor.close()

        existing: set[str] = set()
        for document in result:
            for field in (*legacy_fields, *key_fields):
                raw_value = document.get(field)
                if raw_value is None:
                    continue
                value = str(raw_value).strip()
                if value:
                    existing.add(value)
        return existing

    async def bulk_update_products_by_id(
        self,
        products: list[dict[str, Any]],
        session: Any = None,
    ) -> None:
        """Actualiza en lote productos por `id` (un roundtrip por lote)."""
        operations: list[UpdateOne] = []
        for product in products:
            data, unset_keys = self._build_code_update(product)
            product_id = data.pop("id", None)
            if not product_id:
                continue
            update_document: dict[str, Any] = {}
            if data:
                update_document["$set"] = data
            if unset_keys:
                update_document["$unset"] = unset_keys
            if not update_document:
                continue
            operations.append(UpdateOne({"id": product_id}, update_document))

        if not operations:
            return
        try:
            await self._collection.bulk_write(operations, session=session)
        except DuplicateKeyError as error:
            raise self._duplicate_code_operation(error) from error
        except BulkWriteError as error:
            if self._is_duplicate_bulk_error(error):
                raise self._duplicate_code_operation(error) from error
            raise

    async def fetch_all_products_with_accounts(
        self, branch_id: str, page: int, limit: int
    ):
        collection = self._collection

        cursor = await collection.aggregate(
            [
                {
                    "$match": {"isDeleted": False},
                },
                {
                    "$lookup": {
                        "from": "ProductAccounts",
                        "localField": "id",
                        "foreignField": "productId",
                        "as": "account",
                    }
                },
                {
                    "$unwind": "$account",
                },
                {
                    "$match": {"account.branchId": branch_id},
                },
                {
                    "$sort": {"name": 1},
                },
                {
                    "$skip": (page - 1) * limit,
                },
                {
                    "$limit": limit,
                },
            ]
        )

        result = await cursor.to_list(length=None)

        return result

    async def update_product_by_id(
        self,
        product_id: str,
        product: dict,
        session: Any = None,
    ) -> dict[str, Any] | None:
        collection = self._collection
        normalized, unset_keys = self._build_code_update(product)
        update_document: dict[str, Any] = {}
        if normalized:
            update_document["$set"] = normalized
        if unset_keys:
            update_document["$unset"] = unset_keys

        try:
            result = await collection.find_one_and_update(
                {"id": product_id},
                update_document,
                session=session,
                return_document=ReturnDocument.AFTER,
            )
        except DuplicateKeyError as error:
            raise self._duplicate_code_operation(error) from error

        return result

    async def delete_product_by_id(self, product_id: str) -> dict[str, Any] | None:
        collection = self._collection
        existing = await collection.find_one({"id": product_id})
        if existing is None:
            return None

        deleted_at = TimeTools.get_now_in_milliseconds()
        delete_update: dict[str, Any] = {
            "$set": {"isDeleted": True, "updatedAt": deleted_at},
            "$unset": {"codeKey": "", "altCodeKey": ""},
        }
        operations: list[UpdateOne | UpdateMany] = [
            UpdateOne(
                {"id": product_id},
                delete_update,
            )
        ]
        if existing.get("isVariantParent"):
            operations.append(
                UpdateMany(
                    {"parentId": product_id},
                    delete_update,
                )
            )

        mongo_client = MongoService().client
        async with mongo_client.start_session() as session:
            async with await session.start_transaction():
                await collection.bulk_write(operations, session=session)

        return await collection.find_one({"id": product_id})

    async def create_indexes(self):
        collection = self._collection
        text_index_name = "TextSearchIndex"
        desired_text_weights = {
            "name": 7,
            "name2": 8,
            "code": 3,
            "altCode": 3,
            "brandName": 10,
            "unitName": 5,
            "categoryName": 3,
            "searchPrefixes": 5,
            "tags": 7,
        }

        # Inspeccionar índices existentes para eliminar cualquier índice de texto previo
        # que sea autogenerado o que difiera del nombre/pesos actuales.
        existing_indexes = await collection.index_information()
        for idx_name, idx_info in existing_indexes.items():
            is_text_index = "weights" in idx_info or any(
                k[1] == "text" for k in idx_info.get("key", [])
            )
            if is_text_index:
                current_weights = idx_info.get("weights", {})
                if idx_name != text_index_name or current_weights != desired_text_weights:
                    await collection.drop_index(idx_name)

        await collection.create_indexes(
            [
                IndexModel([("id", 1)], unique=True),
                IndexModel([("name", 1)]),
                IndexModel([("code", 1)]),
                IndexModel([("altCode", 1)]),
                IndexModel(
                    [("codeKey", 1)],
                    partialFilterExpression={
                        "codeKey": {"$type": "string"},
                        "isDeleted": False,
                    },
                    name="CodeKeyIndex",
                ),
                IndexModel(
                    [("altCodeKey", 1)],
                    partialFilterExpression={
                        "altCodeKey": {"$type": "string"},
                        "isDeleted": False,
                    },
                    name="AltCodeKeyIndex",
                ),
                IndexModel(
                    [
                        ("parentId", 1),
                        ("isDeleted", 1),
                        ("isActive", 1),
                    ]
                ),
                IndexModel(
                    [
                        ("name", "text"),
                        ("name2", "text"),
                        ("code", "text"),
                        ("altCode", "text"),
                        ("brandName", "text"),
                        ("unitName", "text"),
                        ("categoryName", "text"),
                        ("tags", "text"),
                        ("searchPrefixes", "text"),
                    ],
                    weights=desired_text_weights,
                    name=text_index_name,
                ),
            ]
        )
