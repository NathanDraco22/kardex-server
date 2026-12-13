from typing import AsyncIterable
from .data.products_datasource import ProductsDataSource
from .models.product_model import (
    AddVariantsToParentRequest,
    BulkUpdateVariantPricesRequest,
    CreateProduct,
    CreateProductWithVariantsRequest,
    UpdateProduct,
    ProductInDb,
    ProductInDbWithAccounts,
    ProductInDbInBranch,
    CreateProductWithData,
)
from kardex.core.counter_manager.counter_manager import CounterManager
from kardex.core.policies.app_settings import AppSettingsPolicy
from kardex.repos.v1.product_sale_profiles.models.product_sale_profile_model import (
    PROFILE_PRICE_KEYS,
)
from kardex.core.product_register.process_create_product_with_variants import (
    process_add_variants_to_parent,
    process_bulk_update_variant_prices,
    process_create_product_with_variants,
)
from kardex.kardex_config import KardexConfig, kardexCtx
from kardex.tools import (
    BranchNotFound,
    BranchesTool,
    InvalidOperation,
    ProductNotFound,
    UuidTool,
    TimeTools,
    generate_prefixes,
)
from kardex.tools.app_settings_tool import AppSettingsTool
from kardex.lite.core.product_register.process_create_product import process_create_product
from kardex.core.product_register.process_create_product_with_data import (
    process_create_product_with_data,
)
from kardex.core.product_register.product_type_lifecycle import (
    create_branch_scoped_product,
    update_product_with_type_transition,
)


from kardex.repos.v1.common.filter_params import ProductFilterParams
from kardex.services.mongo_collections.v1 import (
    ProductAccountsCollection,
    ProductTransactionsCollection,
)


class ProductsRepository:
    _instance: "ProductsRepository | None" = None

    def __init__(self, products_ds: ProductsDataSource):
        self.products_ds = products_ds

    @classmethod
    def get_instance(cls):
        if cls._instance is None:
            cls._instance = ProductsRepository(
                products_ds=ProductsDataSource()
            )
        return cls._instance

    @staticmethod
    def _ensure_not_variant_creation(create_product: CreateProduct) -> None:
        if create_product.isVariantParent or create_product.parentId is not None:
            raise InvalidOperation(
                "Los productos padre o hijos de variantes deben crearse con "
                "POST /products/with-variants."
            )
        if create_product.variantAxes or create_product.variantAttributes:
            raise InvalidOperation(
                "Los ejes y atributos de variantes solo se gestionan mediante "
                "los endpoints de variantes."
            )

    @staticmethod
    def _validate_filter_combination(params: ProductFilterParams) -> None:
        if params.onlyRootProducts and params.parentId:
            raise InvalidOperation(
                "No se puede combinar onlyRootProducts con parentId."
            )

    @staticmethod
    def _resolve_branch_id(branch_id: str | None) -> str:
        resolved = (branch_id or kardexCtx.get().branchId or "").strip()
        if not resolved:
            raise InvalidOperation(
                "BRANCH_ID_REQUIRED: debes indicar la sucursal."
            )
        branch = BranchesTool().get_branch_by_id(resolved)
        if branch is None:
            raise BranchNotFound("BRANCH_NOT_FOUND", branch_id=resolved)
        return resolved

    @staticmethod
    def _validate_include_children(include_children: bool, limit: int) -> None:
        if include_children and (limit <= 0 or limit > 50):
            raise InvalidOperation(
                "includeChildren requiere 0 < limit <= 50. "
                "Usa una página más pequeña o el endpoint por sucursal."
            )

    async def create_product(self, create_product: CreateProduct) -> ProductInDb:
        self._ensure_not_variant_creation(create_product)
        if create_product.productType != "item":
            return await create_branch_scoped_product(create_product)

        create_product.branchId = None
        if KardexConfig().createFullProductProfile:
            return await process_create_product(create_product)

        app_settings = await AppSettingsTool().get_current_app_settings()
        if AppSettingsPolicy(app_settings).use_purchase_entries:
            return await process_create_product(create_product)

        if not create_product.code:
            create_product.code = await CounterManager().next_product_number()

        new_product = ProductInDb(
            id=UuidTool.generate_uuid(),
            createdAt=TimeTools.get_now_in_milliseconds(),
            **create_product.model_dump(),
        )

        new_product_data = new_product.model_dump()
        new_product_data["searchPrefixes"] = generate_prefixes(new_product_data["name"])

        result = await self.products_ds.create_product(new_product_data)

        return ProductInDb.model_validate(result)

    async def create_product_with_data(
        self, body: CreateProductWithData
    ) -> ProductInDbInBranch:
        self._ensure_not_variant_creation(body.createProduct)
        return await process_create_product_with_data(body)

    async def create_product_with_variants(
        self, body: CreateProductWithVariantsRequest
    ) -> ProductInDbInBranch:
        return await process_create_product_with_variants(body)

    async def add_variants_to_parent(
        self,
        parent_id: str,
        body: AddVariantsToParentRequest,
    ) -> ProductInDbInBranch:
        return await process_add_variants_to_parent(parent_id, body)

    async def get_product_variants(
        self,
        parent_id: str,
        branch_id: str | None = None,
    ) -> list[ProductInDbInBranch]:
        parent = await self.products_ds.get_product_by_id(parent_id)
        if parent is None:
            raise ProductNotFound(
                "Producto padre no encontrado", product_id=parent_id
            )
        if not parent.get("isVariantParent"):
            raise InvalidOperation(
                "El producto indicado no es un producto padre de variantes."
            )

        resolved_branch_id = self._resolve_branch_id(branch_id)
        results = await self.products_ds.get_product_variants(
            parent_id=parent_id,
            branch_id=resolved_branch_id,
            include_inactive=True,
        )
        return [
            ProductInDbInBranch.model_validate(result) for result in results
        ]

    async def bulk_update_variant_prices(
        self,
        parent_id: str,
        body: BulkUpdateVariantPricesRequest,
    ) -> list[ProductInDbInBranch]:
        parent = await self.products_ds.get_product_by_id(parent_id)
        if parent is None:
            raise ProductNotFound(
                "Producto padre no encontrado", product_id=parent_id
            )
        if not parent.get("isVariantParent"):
            raise InvalidOperation(
                "El producto indicado no es un producto padre de variantes."
            )

        branch_id = self._resolve_branch_id(body.branchId)
        children = await self.products_ds.get_product_variants(
            parent_id=parent_id,
            branch_id=branch_id,
            include_inactive=True,
        )
        children_by_id = {child["id"]: child for child in children}

        if body.onlyVariantIds is not None:
            target_ids = list(dict.fromkeys(body.onlyVariantIds))
            unknown_ids = [
                variant_id
                for variant_id in target_ids
                if variant_id not in children_by_id
            ]
            if unknown_ids:
                raise InvalidOperation(
                    "Las siguientes variantes no pertenecen al producto padre: "
                    + ", ".join(unknown_ids)
                )
        else:
            target_ids = [child["id"] for child in children]

        price_updates: dict[str, int] = {}
        price_inputs = {
            "salePrice": body.salePrice1,
            "salePrice2": body.salePrice2,
            "salePrice3": body.salePrice3,
            "salePrice4": body.salePrice4,
            "salePrice5": body.salePrice5,
            "salePrice6": body.salePrice6,
        }
        for key in PROFILE_PRICE_KEYS:
            value = price_inputs[key]
            if value is not None:
                price_updates[key] = value

        if not price_updates:
            raise InvalidOperation(
                "Debes indicar al menos un nivel de precio para actualizar."
            )

        await process_bulk_update_variant_prices(
            branch_id=branch_id,
            variant_ids=target_ids,
            price_updates=price_updates,
        )

        updated_children = await self.products_ds.get_product_variants(
            parent_id=parent_id,
            branch_id=branch_id,
            include_inactive=True,
        )
        target_id_set = set(target_ids)
        return [
            ProductInDbInBranch.model_validate(child)
            for child in updated_children
            if child["id"] in target_id_set
        ]

    async def get_product_in_branch_by_exact_code(
        self,
        branch_id: str,
        code: str,
    ) -> ProductInDbInBranch | None:
        resolved_branch_id = self._resolve_branch_id(branch_id)
        normalized_code = code.strip()
        if not normalized_code:
            return None
        result = await self.products_ds.get_product_in_branch_by_exact_code(
            resolved_branch_id, normalized_code
        )
        if result is None:
            return None
        return ProductInDbInBranch.model_validate(result)

    async def get_all_products(self) -> list[ProductInDb]:
        results = await self.products_ds.get_all_products()
        models = [ProductInDb.model_validate(result) for result in results]
        return models

    async def get_all_products_with_accounts(
        self, branch_id: str, page: int, limit: int
    ) -> list[ProductInDbWithAccounts]:
        results = await self.products_ds.get_all_products_with_accounts(
            branch_id,
            page,
            limit,
        )
        models = [ProductInDbWithAccounts.model_validate(result) for result in results]
        return models

    async def get_paginated_products(
        self,
        offset: int,
        limit: int,
        branch_id: str | None = None,
        product_type: str | None = None,
        only_inventory: bool | None = None,
        only_root_products: bool = False,
        exclude_variant_parents: bool = False,
        parent_id: str | None = None,
        include_children: bool = False,
    ) -> list[ProductInDb]:
        if only_root_products and parent_id:
            raise InvalidOperation(
                "No se puede combinar onlyRootProducts con parentId."
            )
        if include_children:
            raise InvalidOperation(
                "includeChildren no está disponible en el paginado global; "
                "usa GET /products/branch/{branch_id}."
            )
        if branch_id:
            branch_id = self._resolve_branch_id(branch_id)
        results = await self.products_ds.get_paginated_products(
            offset,
            limit,
            branch_id=branch_id,
            product_type=product_type,
            only_inventory=only_inventory,
            only_root_products=only_root_products,
            exclude_variant_parents=exclude_variant_parents,
            parent_id=parent_id,
        )
        models = [ProductInDb.model_validate(result) for result in results]
        return models

    async def get_product_by_id(self, product_id: str) -> ProductInDb | None:
        result = await self.products_ds.get_product_by_id(product_id)

        if result is None:
            return None

        return ProductInDb.model_validate(result)

    async def get_product_by_code(self, product_code: str) -> ProductInDb | None:
        result = await self.products_ds.get_product_by_code(product_code)

        if result is None:
            return None

        return ProductInDb.model_validate(result)

    async def search_product_by_text(
        self,
        text_query: str,
        branch_id: str | None = None,
        product_type: str | None = None,
        only_inventory: bool | None = None,
        only_root_products: bool = False,
        exclude_variant_parents: bool = False,
        parent_id: str | None = None,
        include_children: bool = False,
    ) -> list[ProductInDb]:
        if only_root_products and parent_id:
            raise InvalidOperation(
                "No se puede combinar onlyRootProducts con parentId."
            )
        if include_children:
            raise InvalidOperation(
                "includeChildren no está disponible en la búsqueda global; "
                "usa GET /products/branch/{branch_id}/search/{texto}."
            )
        if branch_id:
            branch_id = self._resolve_branch_id(branch_id)
        results = await self.products_ds.search_product_by_text(
            text_query,
            branch_id=branch_id,
            product_type=product_type,
            only_inventory=only_inventory,
            only_root_products=only_root_products,
            exclude_variant_parents=exclude_variant_parents,
            parent_id=parent_id,
        )
        models = [ProductInDb.model_validate(result) for result in results]
        return models

    async def get_product_by_ids(self, product_ids: list[str]) -> list[ProductInDb]:
        result = await self.products_ds.get_product_by_ids(product_ids)

        return [ProductInDb.model_validate(product) for product in result]

    async def search_product_in_branch(
        self,
        branch_id: str,
        text_query: str,
        product_type: str | None = None,
        only_inventory: bool | None = None,
        only_root_products: bool = False,
        exclude_variant_parents: bool = False,
        parent_id: str | None = None,
        include_children: bool = False,
    ) -> list[ProductInDbInBranch]:
        if only_root_products and parent_id:
            raise InvalidOperation(
                "No se puede combinar onlyRootProducts con parentId."
            )
        self._validate_include_children(include_children, 21)
        branch_id = self._resolve_branch_id(branch_id)
        results = await self.products_ds.search_product_in_branch(
            branch_id,
            text_query,
            product_type=product_type,
            only_inventory=only_inventory,
            only_root_products=only_root_products,
            exclude_variant_parents=exclude_variant_parents,
            parent_id=parent_id,
            include_children=include_children,
        )
        models = [ProductInDbInBranch.model_validate(result) for result in results]
        return models

    async def get_products_in_branch_by_ids(
        self,
        branch_id: str,
        product_ids: list[str],
    ) -> list[ProductInDbInBranch]:
        branch_id = self._resolve_branch_id(branch_id)
        results = await self.products_ds.get_products_in_branch_by_ids(branch_id, product_ids)
        models = [ProductInDbInBranch.model_validate(result) for result in results]
        return models

    async def get_all_product_in_branch(self, params: ProductFilterParams) -> list[ProductInDbInBranch]:
        self._validate_filter_combination(params)
        self._validate_include_children(params.includeChildren, params.limit)
        resolved_branch_id = self._resolve_branch_id(params.branchId)
        filter_data = params.model_dump(exclude_unset=True)
        filter_data["branchId"] = resolved_branch_id
        results = await self.products_ds.get_all_product_in_branch(**filter_data)
        models = [ProductInDbInBranch.model_validate(result) for result in results]
        return models

    async def get_all_product_in_branch_streamed(
        self, params: ProductFilterParams
    ) -> AsyncIterable[ProductInDbInBranch]:
        self._validate_filter_combination(params)
        if params.includeChildren:
            raise InvalidOperation(
                "El stream de exportación no adjunta children. Usa "
                "GET /products/branch/{branch_id} con includeChildren."
            )
        self._validate_include_children(params.includeChildren, params.limit)
        resolved_branch_id = self._resolve_branch_id(params.branchId)
        filter_data = params.model_dump(exclude_unset=True)
        filter_data["branchId"] = resolved_branch_id
        async for result in await self.products_ds.get_all_product_in_branch_streamed(
            **filter_data
        ):
            yield ProductInDbInBranch.model_validate(result)

    async def get_product_in_branch_by_id(
        self,
        product_id: str,
        branch_id: str,
        include_children: bool = False,
    ) -> ProductInDbInBranch | None:
        branch_id = self._resolve_branch_id(branch_id)
        result = await self.products_ds.get_product_in_branch_by_id(
            product_id, branch_id, include_children=include_children
        )

        if result is None:
            return None

        return ProductInDbInBranch.model_validate(result)

    async def update_product_by_id(
        self, product_id: str, product: UpdateProduct
    ) -> ProductInDb | None:
        return await update_product_with_type_transition(product_id, product)

    async def delete_product_by_id(self, product_id: str) -> ProductInDb | None:
        product = await self.products_ds.get_product_by_id(product_id)
        if product is not None and product.get("isVariantParent"):
            children = await self.products_ds.get_products_by_parent_id(
                product_id
            )
            child_ids = [child["id"] for child in children if child.get("id")]
            if child_ids:
                accounts = (
                    await ProductAccountsCollection.get_instance().get_accounts_by_product_ids(
                        child_ids
                    )
                )
                if any(
                    int(account.get("currentStock") or 0) != 0
                    or int(account.get("promiseStock") or 0) > 0
                    for account in accounts
                ):
                    raise InvalidOperation(
                        "No se puede borrar el producto padre porque sus variantes "
                        "tienen stock o stock comprometido. Ajusta o traslada el "
                        "inventario antes de continuar."
                    )
                transactions_col = (
                    ProductTransactionsCollection.get_instance()
                )
                if await transactions_col.has_transactions_for_products(
                    child_ids
                ):
                    raise InvalidOperation(
                        "No se puede borrar el producto padre porque sus variantes "
                        "ya tienen movimientos de kárdex."
                    )

        result = await self.products_ds.delete_product_by_id(product_id)

        if result is None:
            return None

        return ProductInDb.model_validate(result)
