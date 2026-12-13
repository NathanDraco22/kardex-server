from typing import Any, AsyncIterable
from kardex.services.mongo_collections.v1 import ProductsCollection


class ProductsDataSource:
    async def create_product(self, product: dict[str, Any]) -> dict[str, Any]:
        collection = ProductsCollection.get_instance()
        await collection.create_product(product)
        return product

    async def get_all_products(self) -> list[dict[str, Any]]:
        collection = ProductsCollection.get_instance()
        return await collection.fetch_all_products()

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
    ) -> list[dict[str, Any]]:
        collection = ProductsCollection.get_instance()
        return await collection.fetch_paginated_products(
            offset,
            limit,
            branch_id=branch_id,
            product_type=product_type,
            only_inventory=only_inventory,
            only_root_products=only_root_products,
            exclude_variant_parents=exclude_variant_parents,
            parent_id=parent_id,
        )

    async def get_all_products_with_accounts(
        self,
        branch_id: str,
        page: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        collection = ProductsCollection.get_instance()
        return await collection.fetch_all_products_with_accounts(branch_id, page, limit)

    async def get_product_by_id(self, product_id: str) -> dict[str, Any] | None:
        collection = ProductsCollection.get_instance()
        return await collection.fetch_product_by_id(product_id)

    async def get_product_by_code(self, product_code: str) -> dict[str, Any] | None:
        collection = ProductsCollection.get_instance()
        return await collection.fetch_product_by_code(product_code)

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
        collection = ProductsCollection.get_instance()
        return await collection.search_product_by_text(
            text_query,
            branch_id=branch_id,
            product_type=product_type,
            only_inventory=only_inventory,
            only_root_products=only_root_products,
            exclude_variant_parents=exclude_variant_parents,
            parent_id=parent_id,
        )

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
    ) -> list[dict[str, Any]]:
        collection = ProductsCollection.get_instance()
        return await collection.searchProductInBranch(
            branch_id,
            text_query,
            product_type=product_type,
            only_inventory=only_inventory,
            only_root_products=only_root_products,
            exclude_variant_parents=exclude_variant_parents,
            parent_id=parent_id,
            include_children=include_children,
        )

    async def get_products_in_branch_by_ids(
        self,
        branch_id: str,
        product_ids: list[str],
    ) -> list[dict[str, Any]]:
        collection = ProductsCollection.get_instance()
        return await collection.fetch_products_in_branch_by_ids(branch_id, product_ids)

    async def get_all_product_in_branch(self, **kwargs) -> list[dict[str, Any]]:
        collection = ProductsCollection.get_instance()
        return await collection.get_all_product_in_branch(**kwargs)

    async def get_all_product_in_branch_streamed(
        self, **kwargs
    ) -> AsyncIterable[dict[str, Any]]:
        collection = ProductsCollection.get_instance()
        return collection.get_all_product_in_branch_streamed(**kwargs)

    async def get_product_in_branch_by_id(
        self,
        product_id: str,
        branch_id: str,
        include_children: bool = False,
        include_inactive_children: bool = False,
    ) -> dict[str, Any] | None:
        collection = ProductsCollection.get_instance()
        return await collection.get_product_in_branch_by_id(
            product_id,
            branch_id,
            include_children=include_children,
            include_inactive_children=include_inactive_children,
        )

    async def get_product_in_branch_by_exact_code(
        self,
        branch_id: str,
        code: str,
    ) -> dict[str, Any] | None:
        collection = ProductsCollection.get_instance()
        return await collection.fetch_product_in_branch_by_exact_code(branch_id, code)

    async def get_product_variants(
        self,
        parent_id: str,
        branch_id: str,
        include_inactive: bool = True,
    ) -> list[dict[str, Any]]:
        collection = ProductsCollection.get_instance()
        return await collection.fetch_variant_children_by_parent_ids(
            parent_ids=[parent_id],
            branch_id=branch_id,
            include_inactive=include_inactive,
        )

    async def get_products_by_parent_id(
        self,
        parent_id: str,
        include_deleted: bool = False,
    ) -> list[dict[str, Any]]:
        collection = ProductsCollection.get_instance()
        return await collection.fetch_products_by_parent_id(
            parent_id, include_deleted=include_deleted
        )

    async def get_product_by_ids(self, product_ids: list[str]) -> list[dict[str, Any]]:
        collection = ProductsCollection.get_instance()
        return await collection.fetch_product_by_ids(product_ids)

    async def update_product_by_id(
        self, product_id: str, product: dict[str, Any]
    ) -> dict[str, Any] | None:
        collection = ProductsCollection.get_instance()
        return await collection.update_product_by_id(product_id, product)

    async def delete_product_by_id(self, product_id: str) -> dict[str, Any] | None:
        collection = ProductsCollection.get_instance()
        return await collection.delete_product_by_id(product_id)
