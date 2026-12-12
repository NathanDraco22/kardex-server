from fastapi import HTTPException, status

from responses.v1 import ListResponse

from kardex.repos.v1.common.filter_params import ProductFilterParams
from kardex.repos.v1.products import (
    AddVariantsToParentRequest,
    BulkUpdateVariantPricesRequest,
    CreateProduct,
    CreateProductWithData,
    CreateProductWithVariantsRequest,
    UpdateProduct,
    ProductInDb,
    ProductInDbInBranch,
    ProductsRepository,
    ProductsDataSource,
)


class ProductsController:
    def __init__(self, products_repo: ProductsRepository) -> None:
        self.products_repo = products_repo

    async def create_product(self, body: CreateProduct) -> ProductInDb:
        if body.code is not None and body.code != "":
            body.code = body.code.upper()
            result = await self.products_repo.get_product_by_code(body.code)
            if result is not None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"{result.name} ya tiene el codigo {body.code}",
                )

        return await self.products_repo.create_product(body)

    async def create_product_with_data(
        self, body: CreateProductWithData
    ) -> ProductInDbInBranch:
        if body.createProduct.code is not None and body.createProduct.code != "":
            body.createProduct.code = body.createProduct.code.upper()
            result = await self.products_repo.get_product_by_code(
                body.createProduct.code
            )
            if result is not None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"{result.name} ya tiene el codigo {body.createProduct.code}",
                )

        return await self.products_repo.create_product_with_data(body)

    async def create_product_with_variants(
        self, body: CreateProductWithVariantsRequest
    ) -> ProductInDbInBranch:
        return await self.products_repo.create_product_with_variants(body)

    async def get_product_variants(
        self, parent_id: str, branch_id: str | None = None
    ) -> ListResponse[ProductInDbInBranch]:
        variants = await self.products_repo.get_product_variants(
            parent_id, branch_id
        )
        return ListResponse(data=variants, count=len(variants))

    async def add_variants_to_parent(
        self, parent_id: str, body: AddVariantsToParentRequest
    ) -> ProductInDbInBranch:
        return await self.products_repo.add_variants_to_parent(parent_id, body)

    async def bulk_update_variant_prices(
        self, parent_id: str, body: BulkUpdateVariantPricesRequest
    ) -> ListResponse[ProductInDbInBranch]:
        variants = await self.products_repo.bulk_update_variant_prices(
            parent_id, body
        )
        return ListResponse(data=variants, count=len(variants))

    async def get_product_in_branch_by_exact_code(
        self, branch_id: str, code: str
    ) -> ProductInDbInBranch:
        product = await self.products_repo.get_product_in_branch_by_exact_code(
            branch_id, code
        )
        if product is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found",
            )
        return product

    async def get_all_products(self) -> ListResponse[ProductInDb]:
        products = await self.products_repo.get_all_products()
        return ListResponse(
            data=products,
            count=len(products),
        )

    async def get_paginated_products(
        self,
        offset: int = 0,
        limit: int = 20,
        branchId: str | None = None,
        productType: str | None = None,
        onlyInventory: bool | None = None,
        onlyRootProducts: bool = False,
        excludeVariantParents: bool = False,
        parentId: str | None = None,
        includeChildren: bool = False,
        **_,
    ) -> ListResponse[ProductInDb]:
        products = await self.products_repo.get_paginated_products(
            offset,
            limit,
            branch_id=branchId,
            product_type=productType,
            only_inventory=onlyInventory,
            only_root_products=onlyRootProducts,
            exclude_variant_parents=excludeVariantParents,
            parent_id=parentId,
            include_children=includeChildren,
        )
        return ListResponse(
            data=products,
            count=len(products),
        )

    async def get_product_by_id(self, product_id: str) -> ProductInDb:
        product = await self.products_repo.get_product_by_id(product_id)
        if product is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found",
            )
        return product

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
    ) -> ListResponse[ProductInDb]:
        products = await self.products_repo.search_product_by_text(
            text_query,
            branch_id=branch_id,
            product_type=product_type,
            only_inventory=only_inventory,
            only_root_products=only_root_products,
            exclude_variant_parents=exclude_variant_parents,
            parent_id=parent_id,
            include_children=include_children,
        )
        return ListResponse(
            data=products,
            count=len(products),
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
    ) -> ListResponse[ProductInDbInBranch]:
        products = await self.products_repo.search_product_in_branch(
            branch_id,
            text_query,
            product_type=product_type,
            only_inventory=only_inventory,
            only_root_products=only_root_products,
            exclude_variant_parents=exclude_variant_parents,
            parent_id=parent_id,
            include_children=include_children,
        )
        return ListResponse(
            data=products,
            count=len(products),
        )

    async def get_products_in_branch_by_ids(
        self,
        branch_id: str,
        product_ids: list[str],
    ) -> ListResponse[ProductInDbInBranch]:
        products = await self.products_repo.get_products_in_branch_by_ids(
            branch_id, product_ids
        )
        return ListResponse(
            data=products,
            count=len(products),
        )

    async def get_all_product_in_branch(
        self, query: ProductFilterParams
    ) -> ListResponse[ProductInDbInBranch]:
        products = await self.products_repo.get_all_product_in_branch(query)
        return ListResponse(
            data=products,
            count=len(products),
        )

    async def get_product_in_branch_by_id(
        self,
        product_id: str,
        branch_id: str,
        include_children: bool = False,
    ) -> ProductInDbInBranch:
        res = await self.products_repo.get_product_in_branch_by_id(
            product_id, branch_id, include_children=include_children
        )

        if res is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found",
            )

        return res

    async def update_product_by_id(
        self, product_id: str, body: UpdateProduct
    ) -> ProductInDb:
        updated_product = await self.products_repo.update_product_by_id(
            product_id, body
        )
        if updated_product is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found",
            )
        return updated_product

    async def delete_product_by_id(self, product_id: str) -> ProductInDb:
        deleted_product = await self.products_repo.delete_product_by_id(product_id)
        if deleted_product is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found",
            )
        return deleted_product


products_controller = ProductsController(
    products_repo=ProductsRepository(
        products_ds=ProductsDataSource(),
    ),
)
