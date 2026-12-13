from fastapi import APIRouter, Depends
from kardex.repos.v1.products import (
    AddVariantsToParentRequest,
    BulkUpdateVariantPricesRequest,
    CreateProduct,
    CreateProductWithData,
    CreateProductWithVariantsRequest,
    UpdateProduct,
    ProductInDb,
    ProductInDbInBranch,
    GetProductsInBranchRequest,
)

from responses.v1 import ListResponse

from kardex.repos.v1.common.filter_params import ProductFilterParams

from app_middleware import auth_middleware

from .products_controller import products_controller


products_router = APIRouter(
    tags=["productsV1"],
    dependencies=[Depends(auth_middleware)],
)


@products_router.post("")
async def create_product(body: CreateProduct) -> ProductInDb:
    return await products_controller.create_product(body)


@products_router.post("/create-product-with-data")
async def create_producto_with_data(
    body: CreateProductWithData,
) -> ProductInDbInBranch:
    return await products_controller.create_product_with_data(body)


@products_router.post("/with-variants")
async def create_product_with_variants(
    body: CreateProductWithVariantsRequest,
) -> ProductInDbInBranch:
    return await products_controller.create_product_with_variants(body)


@products_router.get("")
async def get_all_products() -> ListResponse[ProductInDb]:
    return await products_controller.get_all_products()


@products_router.get("/paginated")
async def get_paginated_products(
    query_params: ProductFilterParams = Depends(),
) -> ListResponse[ProductInDb]:
    return await products_controller.get_paginated_products(
        **query_params.model_dump(exclude_none=True)
    )


@products_router.get("/{product_id}")
async def get_product_by_id(product_id: str) -> ProductInDb:
    return await products_controller.get_product_by_id(product_id)


@products_router.get("/search/{text_query}")
async def search_product_by_text(
    text_query: str,
    query_params: ProductFilterParams = Depends(),
) -> ListResponse[ProductInDb]:
    return await products_controller.search_product_by_text(
        text_query,
        branch_id=query_params.branchId,
        product_type=query_params.productType,
        only_inventory=query_params.onlyInventory,
        only_root_products=query_params.onlyRootProducts,
        exclude_variant_parents=query_params.excludeVariantParents,
        parent_id=query_params.parentId,
        include_children=query_params.includeChildren,
    )


@products_router.get("/branch/{branch_id}/search/{text_query}")
async def search_product_in_branch(
    branch_id: str,
    text_query: str,
    query_params: ProductFilterParams = Depends(),
) -> ListResponse[ProductInDbInBranch]:
    return await products_controller.search_product_in_branch(
        branch_id,
        text_query,
        product_type=query_params.productType,
        only_inventory=query_params.onlyInventory,
        only_root_products=query_params.onlyRootProducts,
        exclude_variant_parents=query_params.excludeVariantParents,
        parent_id=query_params.parentId,
        include_children=query_params.includeChildren,
    )


@products_router.get("/branch/{branch_id}/by-code/{code}")
async def get_product_in_branch_by_exact_code(
    branch_id: str,
    code: str,
) -> ProductInDbInBranch:
    return await products_controller.get_product_in_branch_by_exact_code(
        branch_id, code
    )


@products_router.post("/branch/{branch_id}/by-ids")
async def get_products_in_branch_by_ids(
    branch_id: str,
    body: GetProductsInBranchRequest,
) -> ListResponse[ProductInDbInBranch]:
    return await products_controller.get_products_in_branch_by_ids(
        branch_id, body.productIds
    )


@products_router.get("/branch/{branch_id}")
async def get_all_products_in_branch(
    branch_id: str,
    query: ProductFilterParams = Depends(),
) -> ListResponse[ProductInDbInBranch]:
    query.branchId = branch_id
    return await products_controller.get_all_product_in_branch(query)


@products_router.get("/{product_id}/branch/{branch_id}")
async def get_product_in_branch_by_id(
    product_id: str,
    branch_id: str,
    includeChildren: bool = False,
) -> ProductInDbInBranch:
    return await products_controller.get_product_in_branch_by_id(
        product_id, branch_id, includeChildren
    )


# Las rutas de variantes se declaran después de las rutas estáticas para que
# `GET /products/search/variants` no sea capturado como `/{parent_id}/variants`.
@products_router.get("/{parent_id}/variants")
async def get_product_variants(
    parent_id: str,
    branchId: str | None = None,
) -> ListResponse[ProductInDbInBranch]:
    return await products_controller.get_product_variants(parent_id, branchId)


@products_router.post("/{parent_id}/variants")
async def add_variants_to_parent(
    parent_id: str,
    body: AddVariantsToParentRequest,
) -> ProductInDbInBranch:
    return await products_controller.add_variants_to_parent(parent_id, body)


@products_router.patch("/{parent_id}/variants/bulk-prices")
async def bulk_update_variant_prices(
    parent_id: str,
    body: BulkUpdateVariantPricesRequest,
) -> ListResponse[ProductInDbInBranch]:
    return await products_controller.bulk_update_variant_prices(parent_id, body)


@products_router.patch("/{product_id}")
async def update_product_by_id(product_id: str, body: UpdateProduct) -> ProductInDb:
    return await products_controller.update_product_by_id(product_id, body)


@products_router.delete("/{product_id}")
async def delete_product_by_id(product_id: str) -> ProductInDb:
    return await products_controller.delete_product_by_id(product_id)
