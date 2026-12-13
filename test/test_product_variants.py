from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from pymongo.errors import BulkWriteError, DuplicateKeyError

from api.v1.exports.exports_controller import ExportsController
from api.v1.products.products_controller import products_controller
from api.v1.products.products_router import products_router
from kardex.core.inventory import ensure_inventory_products, fetch_product_types_map
from kardex.core.policies.app_settings import AppSettingsPolicy
from kardex.core.policies.products import (
    ProductVariantPolicy,
)
from kardex.core.product_register.process_create_product_with_variants import (
    _resolve_child_codes,
    process_add_variants_to_parent,
    process_bulk_update_variant_prices,
    process_create_product_with_variants,
)
from kardex.core.product_register.product_type_lifecycle import (
    update_product_with_type_transition,
)
from kardex.kardex_config import KardexConfig, KardexContext, kardexCtx
from kardex.repos.v1.adjustment_requests import (
    AdjustmentRequestsRepository,
    CreateAdjustmentRequest,
    CreateAdjustmentRequestItem,
)
from kardex.repos.v1.app_settings.models.app_setting_model import (
    AppSettingInDb,
    VariantAttributeDefinition,
)
from kardex.repos.v1.branches.models.branch_model import BranchInDb
from kardex.repos.v1.common.filter_params import ProductFilterParams
from kardex.repos.v1.common.models import UserInfo
from kardex.repos.v1.product_accounts import ProductAccountsRepository
from kardex.repos.v1.product_sale_profiles import (
    ProductSaleProfilesRepository,
    UpdateProductSaleProfile,
)
from kardex.repos.v1.products import (
    AddVariantsToParentRequest,
    BulkUpdateVariantPricesRequest,
    CreateProduct,
    CreateProductWithVariantsRequest,
    ProductInDb,
    ProductInDbInBranch,
    UpdateProduct,
    VariantChildInput,
)
from kardex.repos.v1.products.products_repository import ProductsRepository
from kardex.services.mongo_collections.v1.products_collection import ProductsCollection
from kardex.tools import BranchNotFound, InvalidOperation, ProductNotFound
from responses.v1 import ListResponse


def _fake_mongo_client():
    class _FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        @asynccontextmanager
        async def _tx(self):
            yield

        async def start_transaction(self):
            return self._tx()

    class _FakeClient:
        def start_session(self):
            return _FakeSession()

    return _FakeClient()


def _branch(branch_id: str, *, is_commerce: bool = True) -> BranchInDb:
    return BranchInDb(
        id=branch_id,
        name=f"Sucursal {branch_id}",
        address="",
        phone="",
        idCard="",
        isCommerce=is_commerce,
        createdAt=1700000000,
    )


def _account(product_id: str, branch_id: str = "b1", **overrides):
    data = {
        "productId": product_id,
        "branchId": branch_id,
        "currentStock": 0,
        "promiseStock": 0,
        "averageCost": 0,
        "lastCost": 0,
        "maximumCost": 0,
        "createdAt": 1700000000,
    }
    data.update(overrides)
    return data


def _sale_profile(product_id: str, branch_id: str = "b1", **overrides):
    data = {
        "branchId": branch_id,
        "productId": product_id,
        "salePrice": 0,
        "salePrice2": 0,
        "salePrice3": 0,
        "salePrice4": 0,
        "salePrice5": 0,
        "salePrice6": 0,
        "discounts": [],
        "updatedAt": 1700000000,
    }
    data.update(overrides)
    return data


def _variant_parent_doc() -> dict:
    return {
        "id": "parent-1",
        "name": "Camisa Polo",
        "unitName": "Unidad",
        "tags": [],
        "code": "POLO01",
        "productType": "item",
        "isActive": True,
        "isVariantParent": True,
        "parentId": None,
        "variantAxes": ["Talla"],
        "variantAttributes": {},
        "createdAt": 1700000000,
    }


def _variant_child_doc(child_id: str, value: str) -> dict:
    return {
        "id": child_id,
        "name": f"Camisa Polo - {value}",
        "unitName": "Unidad",
        "tags": [],
        "code": f"POLO01-{value}",
        "productType": "item",
        "isActive": True,
        "isVariantParent": False,
        "parentId": "parent-1",
        "variantAxes": [],
        "variantAttributes": {"Talla": value},
        "createdAt": 1700000000,
    }


def test_app_settings_variants_defaults_and_legacy_documents():
    legacy = AppSettingInDb(id="Default", createdAt=1700000000)

    assert legacy.useProductVariants is False
    assert legacy.variantAttributes == []

    policy = AppSettingsPolicy(None)
    assert policy.use_product_variants is False
    assert policy.variant_attributes == []

    enabled = AppSettingInDb(
        id="Default",
        createdAt=1700000000,
        useProductVariants=True,
        variantAttributes=[
            VariantAttributeDefinition(
                name=" Material ", values=[" Algodón ", "Lino"]
            )
        ],
    )
    assert enabled.useProductVariants is True
    assert enabled.variantAttributes[0].name == "Material"
    assert enabled.variantAttributes[0].values == ["Algodón", "Lino"]

    enabled_policy = AppSettingsPolicy(enabled)
    assert enabled_policy.use_product_variants is True
    assert enabled_policy.variant_attributes == enabled.variantAttributes


def test_variant_attribute_definition_rejects_duplicates_and_blank_values():
    with pytest.raises(ValidationError, match="duplicado"):
        VariantAttributeDefinition(name="Talla", values=["M", "m"])

    with pytest.raises(ValidationError, match="vacíos"):
        VariantAttributeDefinition(name="Talla", values=["M", " "])

    with pytest.raises(ValidationError, match="vacío"):
        VariantAttributeDefinition(name="   ", values=["M"])


def test_variant_attributes_reject_duplicate_names_case_insensitive():
    with pytest.raises(ValidationError, match="duplicado"):
        AppSettingInDb(
            id="Default",
            createdAt=1700000000,
            variantAttributes=[
                VariantAttributeDefinition(name="Talla", values=["M"]),
                VariantAttributeDefinition(name="talla", values=["L"]),
            ],
        )


def test_product_variant_fields_default_for_legacy_documents():
    product = ProductInDb(
        id="p1",
        name="Arroz",
        unitName="Libra",
        tags=[],
        createdAt=1700000000,
    )

    assert product.isVariantParent is False
    assert product.parentId is None
    assert product.variantAxes == []
    assert product.variantAttributes == {}


def test_variant_axes_accept_one_and_two_and_reject_invalid_values():
    assert ProductVariantPolicy.normalize_variant_axes([" Talla "]) == ["Talla"]
    assert ProductVariantPolicy.normalize_variant_axes(["Talla", "Color"]) == [
        "Talla",
        "Color",
    ]

    with pytest.raises(InvalidOperation):
        ProductVariantPolicy.normalize_variant_axes([])
    with pytest.raises(InvalidOperation):
        ProductVariantPolicy.normalize_variant_axes(["A", "B", "C"])
    with pytest.raises(InvalidOperation, match="duplicado"):
        ProductVariantPolicy.normalize_variant_axes(["Talla", "talla"])
    with pytest.raises(InvalidOperation, match="vacíos"):
        ProductVariantPolicy.normalize_variant_axes(["Talla", " "])


def test_validate_variant_parent_rejects_services_grandchildren_and_attributes():
    with pytest.raises(InvalidOperation, match="item"):
        ProductVariantPolicy.validate_variant_parent(
            CreateProduct(
                name="Consulta",
                unitName="Servicio",
                tags=[],
                productType="service",
                isVariantParent=True,
                variantAxes=["Talla"],
            )
        )

    with pytest.raises(InvalidOperation, match="item"):
        ProductVariantPolicy.validate_variant_parent(
            CreateProduct(
                name="Caramelo",
                unitName="Unidad",
                tags=[],
                productType="nonInventory",
                isVariantParent=True,
                variantAxes=["Talla"],
            )
        )

    with pytest.raises(InvalidOperation, match="nietos"):
        ProductVariantPolicy.validate_variant_parent(
            CreateProduct(
                name="Camisa",
                unitName="Unidad",
                tags=[],
                isVariantParent=True,
                parentId="parent-1",
                variantAxes=["Talla"],
            )
        )

    with pytest.raises(InvalidOperation, match="variantAttributes"):
        ProductVariantPolicy.validate_variant_parent(
            CreateProduct(
                name="Camisa",
                unitName="Unidad",
                tags=[],
                isVariantParent=True,
                variantAxes=["Talla"],
                variantAttributes={"Talla": "M"},
            )
        )

    axes = ProductVariantPolicy.validate_variant_parent(
        CreateProduct(
            name="Camisa",
            unitName="Unidad",
            tags=[],
            isVariantParent=True,
            variantAxes=[" Talla ", "Color"],
        )
    )
    assert axes == ["Talla", "Color"]


def test_validate_variant_child_requires_exact_axes_and_non_empty_values():
    with pytest.raises(InvalidOperation, match="Faltan"):
        ProductVariantPolicy.validate_variant_child(["Talla", "Color"], {"Talla": "M"})

    with pytest.raises(InvalidOperation, match="no coinciden"):
        ProductVariantPolicy.validate_variant_child(
            ["Talla"], {"Talla": "M", "Material": "Algodón"}
        )

    with pytest.raises(InvalidOperation, match="vacío"):
        ProductVariantPolicy.validate_variant_child(["Talla"], {"Talla": " "})

    normalized = ProductVariantPolicy.validate_variant_child(
        ["Talla", "Color"], {"Color": " Azul ", "Talla": " M "}
    )
    assert normalized == {"Talla": "M", "Color": "Azul"}


def test_validate_no_duplicate_combinations_is_case_insensitive():
    with pytest.raises(InvalidOperation, match="duplicada"):
        ProductVariantPolicy.validate_no_duplicate_combinations(
            [
                VariantChildInput(variantAttributes={"Talla": "M", "Color": "Azul"}),
                VariantChildInput(variantAttributes={"talla": "m", "color": "azul"}),
            ]
        )

    ProductVariantPolicy.validate_no_duplicate_combinations(
        [
            VariantChildInput(variantAttributes={"Talla": "M"}),
            VariantChildInput(variantAttributes={"Talla": "L"}),
        ]
    )


def test_build_variant_name_respects_axis_order():
    name = ProductVariantPolicy.build_variant_name(
        "Camisa Polo Clásica",
        ["Talla", "Color"],
        {"Color": "Azul", "Talla": "M"},
    )
    assert name == "Camisa Polo Clásica - M / Azul"

    assert (
        ProductVariantPolicy.build_variant_name("Proteína", ["Sabor"], {"Sabor": ""})
        == "Proteína"
    )


def test_build_variant_code_handles_accents_collisions_and_parent_name():
    assert (
        ProductVariantPolicy.build_variant_code(
            "POLO01", ["Talla", "Color"], {"Talla": "M", "Color": "Azul"}
        )
        == "POLO01-M-AZU"
    )
    assert (
        ProductVariantPolicy.build_variant_code(
            "PROD", ["Versión"], {"Versión": "Número"}
        )
        == "PROD-NUM"
    )
    assert (
        ProductVariantPolicy.build_variant_code(
            "POLO01",
            ["Talla"],
            {"Talla": "M"},
            existing_codes=["POLO01-M"],
        )
        == "POLO01-M-2"
    )
    assert (
        ProductVariantPolicy.build_variant_code(
            "",
            ["Sabor"],
            {"Sabor": "Vainilla"},
            parent_name="Proteína Whey",
        )
        == "PROTEINA-WHEY-VAI"
    )


def test_compute_parent_stock_and_price_range_ignore_inactive_children():
    children = [
        {
            "isActive": True,
            "isDeleted": False,
            "account": {"currentStock": 10, "promiseStock": 3},
            "saleProfile": {"salePrice": 1500},
        },
        {
            "isActive": True,
            "isDeleted": False,
            "account": {"availableStock": 4, "currentStock": 99, "promiseStock": 99},
            "saleProfile": {"salePrice": 2000},
        },
        {
            "isActive": False,
            "isDeleted": False,
            "account": {"currentStock": 50, "promiseStock": 0},
            "saleProfile": {"salePrice": 9999},
        },
        {
            "isActive": True,
            "isDeleted": True,
            "account": {"currentStock": 50, "promiseStock": 0},
            "saleProfile": {"salePrice": 9999},
        },
        {
            "isActive": True,
            "isDeleted": False,
            "account": {"currentStock": 0, "promiseStock": 0},
            "saleProfile": {"salePrice": 0},
        },
    ]

    assert ProductVariantPolicy.compute_parent_total_stock(children) == 11
    assert ProductVariantPolicy.compute_parent_price_range(children) == (1500, 2000)


@pytest.mark.asyncio
async def test_variant_parent_guard_blocks_product_type_and_inventory_helpers():
    products_col = MagicMock()
    products_col.fetch_product_by_ids = AsyncMock(
        return_value=[
            {
                "id": "parent-1",
                "name": "Camisa Polo",
                "productType": "item",
                "isVariantParent": True,
            }
        ]
    )

    with patch.object(ProductsCollection, "get_instance", return_value=products_col):
        with pytest.raises(InvalidOperation, match="producto padre"):
            await fetch_product_types_map(["parent-1"])

        with pytest.raises(InvalidOperation, match="producto padre"):
            await ensure_inventory_products(["parent-1"])


def test_products_collection_filters_for_variants():
    root_filter = ProductsCollection._build_product_filters(
        only_root_products=True
    )
    assert {"parentId": None} in root_filter["$and"]

    no_parents_filter = ProductsCollection._build_product_filters(
        exclude_variant_parents=True
    )
    assert {"isVariantParent": {"$ne": True}} in no_parents_filter["$and"]

    children_filter = ProductsCollection._build_product_filters(parent_id="parent-1")
    assert {"parentId": "parent-1"} in children_filter["$and"]

    with pytest.raises(ValueError):
        ProductsCollection._build_product_filters(
            only_root_products=True, parent_id="parent-1"
        )


def test_product_in_branch_supports_recursive_children():
    parent = ProductInDbInBranch(
        id="parent-1",
        name="Camisa Polo",
        unitName="Unidad",
        tags=[],
        createdAt=1700000000,
        isVariantParent=True,
        variantAxes=["Talla"],
        account=_account("parent-1"),
        saleProfile=_sale_profile("parent-1"),
        children=[
            ProductInDbInBranch(
                id="child-1",
                name="Camisa Polo - M",
                unitName="Unidad",
                tags=[],
                createdAt=1700000000,
                parentId="parent-1",
                variantAttributes={"Talla": "M"},
                account=_account("child-1"),
                saleProfile=_sale_profile("child-1"),
            )
        ],
    )

    assert parent.children[0].parentId == "parent-1"
    assert parent.children[0].children == []


@pytest.mark.asyncio
async def test_repository_normal_create_rejects_variant_parent_and_child():
    data_source = MagicMock()
    data_source.create_product = AsyncMock()
    repository = ProductsRepository(data_source)

    with pytest.raises(InvalidOperation, match="with-variants"):
        await repository.create_product(
            CreateProduct(
                name="Camisa Polo",
                unitName="Unidad",
                tags=[],
                isVariantParent=True,
                variantAxes=["Talla"],
            )
        )

    with pytest.raises(InvalidOperation, match="with-variants"):
        await repository.create_product(
            CreateProduct(
                name="Camisa Polo - M",
                unitName="Unidad",
                tags=[],
                parentId="parent-1",
                variantAttributes={"Talla": "M"},
            )
        )

    data_source.create_product.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_with_variants_is_blocked_when_feature_is_disabled():
    request = CreateProductWithVariantsRequest(
        parent=CreateProduct(
            name="Camisa Polo",
            unitName="Unidad",
            tags=[],
            code="POLO01",
            isVariantParent=True,
            variantAxes=["Talla"],
        ),
        variants=[VariantChildInput(variantAttributes={"Talla": "M"})],
        branchId="b1",
    )

    with patch(
        "kardex.core.product_register.process_create_product_with_variants.AppSettingsTool"
    ) as settings_tool:
        settings_tool.return_value.get_current_app_settings = AsyncMock(
            return_value=AppSettingInDb(
                id="Default",
                createdAt=1700000000,
                useProductVariants=False,
            )
        )

        with pytest.raises(InvalidOperation, match="no está habilitada"):
            await process_create_product_with_variants(request)


@pytest.mark.asyncio
async def test_create_with_variants_persists_parent_children_accounts_and_profiles():
    branches = [
        _branch("b1", is_commerce=True),
        _branch("b2", is_commerce=True),
    ]

    products_col = MagicMock()
    products_col.fetch_existing_product_codes = AsyncMock(return_value=set())
    products_col.create_many_products = AsyncMock()
    accounts_col = MagicMock()
    accounts_col.create_many_product_accounts = AsyncMock()
    profiles_col = MagicMock()
    profiles_col.bulk_create_product_sale_profiles = AsyncMock()
    stats_col = MagicMock()
    stats_col.bulk_create_product_stats_if_not_exist = AsyncMock()
    transactions_col = MagicMock()
    transactions_col.create_many_product_transactions_with_session = AsyncMock()

    request = CreateProductWithVariantsRequest(
        parent=CreateProduct(
            name="Camisa Polo",
            unitName="Unidad",
            tags=[],
            code="POLO01",
            productType="item",
            isVariantParent=True,
            variantAxes=["Talla"],
        ),
        variants=[
            VariantChildInput(variantAttributes={"Talla": "S"}),
            VariantChildInput(
                variantAttributes={"Talla": "M"},
                initialQuantity=3,
                initialCost=500,
            ),
        ],
        branchId="b1",
        defaultSalePrice1=1500,
    )

    with (
        patch(
            "kardex.core.product_register.process_create_product_with_variants.MongoService"
        ) as mongo_service,
        patch(
            "kardex.core.product_register.process_create_product_with_variants.BranchesRepository"
        ) as branches_repo,
        patch(
            "kardex.core.product_register.process_create_product_with_variants.AppSettingsTool"
        ) as settings_tool,
        patch(
            "kardex.core.product_register.process_create_product_with_variants.ProductsCollection.get_instance",
            return_value=products_col,
        ),
        patch(
            "kardex.core.product_register.process_create_product_with_variants.ProductAccountsCollection.get_instance",
            return_value=accounts_col,
        ),
        patch(
            "kardex.core.product_register.process_create_product_with_variants.ProductSaleProfilesCollection.get_instance",
            return_value=profiles_col,
        ),
        patch(
            "kardex.core.product_register.process_create_product_with_variants.ProductStatsCollection.get_instance",
            return_value=stats_col,
        ),
        patch(
            "kardex.core.product_register.process_create_product_with_variants.ProductTransactionsCollection.get_instance",
            return_value=transactions_col,
        ),
    ):
        mongo_service.return_value.client = _fake_mongo_client()
        branches_repo.return_value.get_all_branches = AsyncMock(
            return_value=branches
        )
        settings_tool.return_value.get_current_app_settings = AsyncMock(
            return_value=AppSettingInDb(
                id="Default",
                createdAt=1700000000,
                useProductVariants=True,
            )
        )

        result = await process_create_product_with_variants(request)

    assert result.isVariantParent is True
    assert result.parentId is None
    assert result.variantAxes == ["Talla"]
    assert result.account.currentStock == 0
    assert len(result.children) == 2

    children_by_value = {
        child.variantAttributes["Talla"]: child for child in result.children
    }
    assert children_by_value["S"].name == "Camisa Polo - S"
    assert children_by_value["M"].name == "Camisa Polo - M"
    assert children_by_value["S"].code == "POLO01-S"
    assert children_by_value["M"].code == "POLO01-M"
    assert all(child.parentId == result.id for child in result.children)
    assert all(child.isVariantParent is False for child in result.children)
    assert all(child.variantAxes == [] for child in result.children)
    assert children_by_value["M"].account.currentStock == 3
    assert children_by_value["M"].account.averageCost == 500
    assert children_by_value["M"].saleProfile.salePrice == 1500
    assert children_by_value["S"].saleProfile.salePrice == 1500

    inserted_products = products_col.create_many_products.call_args.args[0]
    assert len(inserted_products) == 3
    saved_parent = next(
        product for product in inserted_products if product["isVariantParent"]
    )
    assert saved_parent["variantAttributes"] == {}
    assert saved_parent["parentId"] is None

    saved_accounts = accounts_col.create_many_product_accounts.call_args.kwargs[
        "product_accounts"
    ]
    saved_profiles = profiles_col.bulk_create_product_sale_profiles.call_args.kwargs[
        "product_sale_profiles"
    ]
    assert len(saved_accounts) == 3 * len(branches)
    assert len(saved_profiles) == 3 * len(branches)

    saved_children = [
        product for product in inserted_products if product.get("parentId")
    ]
    for child in saved_children:
        non_target_account = next(
            account
            for account in saved_accounts
            if account["productId"] == child["id"]
            and account["branchId"] == "b2"
        )
        assert non_target_account["currentStock"] == 0
        assert non_target_account["averageCost"] == 0
        assert non_target_account["lastCost"] == 0
        assert non_target_account["maximumCost"] == 0

        non_target_profile = next(
            profile
            for profile in saved_profiles
            if profile["productId"] == child["id"]
            and profile["branchId"] == "b2"
        )
        assert non_target_profile["salePrice"] == 0
        assert non_target_profile["salePrice2"] == 0
        assert non_target_profile["salePrice3"] == 0
        assert non_target_profile["salePrice4"] == 0
        assert non_target_profile["salePrice5"] == 0
        assert non_target_profile["salePrice6"] == 0
        assert non_target_profile["discounts"] == []

    saved_transactions = (
        transactions_col.create_many_product_transactions_with_session.call_args.args[0]
    )
    assert len(saved_transactions) > 0
    assert all(tx["hasDocument"] is False for tx in saved_transactions)

    saved_stats = stats_col.bulk_create_product_stats_if_not_exist.call_args.args[0]
    assert len(saved_stats) == 2
    assert {stat["branchId"] for stat in saved_stats} == {"b1"}

    saved_transactions = (
        transactions_col.create_many_product_transactions_with_session.call_args.args[0]
    )
    assert len(saved_transactions) == 1
    assert saved_transactions[0]["quantity"] == 3


@pytest.mark.asyncio
async def test_add_variants_rejects_combination_of_inactive_child():
    parent_doc = _variant_parent_doc()
    existing_child = {
        "id": "child-1",
        "name": "Camisa Polo - M",
        "unitName": "Unidad",
        "tags": [],
        "code": "POLO01-M",
        "productType": "item",
        "isActive": False,
        "isVariantParent": False,
        "parentId": "parent-1",
        "variantAxes": [],
        "variantAttributes": {"Talla": "M"},
        "createdAt": 1700000000,
    }

    products_col = MagicMock()
    products_col.fetch_product_by_id = AsyncMock(return_value=parent_doc)
    products_col.fetch_variant_children_by_parent_ids = AsyncMock(
        return_value=[existing_child]
    )

    request = AddVariantsToParentRequest(
        variants=[VariantChildInput(variantAttributes={"Talla": "M"})],
        branchId="b1",
    )

    with (
        patch(
            "kardex.core.product_register.process_create_product_with_variants.AppSettingsTool"
        ) as settings_tool,
        patch(
            "kardex.core.product_register.process_create_product_with_variants.BranchesRepository"
        ) as branches_repo,
        patch(
            "kardex.core.product_register.process_create_product_with_variants.ProductsCollection.get_instance",
            return_value=products_col,
        ),
    ):
        settings_tool.return_value.get_current_app_settings = AsyncMock(
            return_value=AppSettingInDb(
                id="Default",
                createdAt=1700000000,
                useProductVariants=True,
            )
        )
        branches_repo.return_value.get_all_branches = AsyncMock(
            return_value=[_branch("b1")]
        )

        with pytest.raises(InvalidOperation, match="ya existe"):
            await process_add_variants_to_parent("parent-1", request)


@pytest.mark.asyncio
async def test_bulk_update_variant_prices_rejects_foreign_variant_ids():
    data_source = MagicMock()
    data_source.get_product_by_id = AsyncMock(
        return_value={"id": "parent-1", "isVariantParent": True}
    )
    data_source.get_product_variants = AsyncMock(
        return_value=[
            {
                "id": "child-1",
                "name": "Camisa Polo - M",
                "unitName": "Unidad",
                "tags": [],
                "createdAt": 1700000000,
                "parentId": "parent-1",
                "variantAttributes": {"Talla": "M"},
                "account": _account("child-1"),
                "saleProfile": _sale_profile("child-1"),
            }
        ]
    )
    repository = ProductsRepository(data_source)

    with (
        patch(
            "kardex.repos.v1.products.products_repository.BranchesTool"
        ) as branches_tool,
        pytest.raises(InvalidOperation, match="no pertenecen"),
    ):
        branches_tool.return_value.get_branch_by_id.return_value = _branch("b1")
        await repository.bulk_update_variant_prices(
            "parent-1",
            BulkUpdateVariantPricesRequest(
                branchId="b1",
                salePrice1=1000,
                onlyVariantIds=["child-2"],
            ),
        )


@pytest.mark.asyncio
async def test_parent_update_propagates_master_fields_and_cascades_deactivation():
    parent_doc = _variant_parent_doc()
    children = [
        _variant_child_doc("child-m", "M"),
        _variant_child_doc("child-l", "L"),
    ]

    products_col = MagicMock()
    products_col.fetch_product_by_id = AsyncMock(return_value=parent_doc)
    products_col.fetch_products_by_parent_id = AsyncMock(return_value=children)
    products_col.bulk_update_products_by_id = AsyncMock()
    products_col.update_product_by_id = AsyncMock(
        return_value={
            **parent_doc,
            "name": "Camisa Nueva",
            "isActive": False,
        }
    )

    with (
        patch(
            "kardex.core.product_register.product_type_lifecycle.MongoService"
        ) as mongo_service,
        patch(
            "kardex.core.product_register.product_type_lifecycle.ProductsCollection.get_instance",
            return_value=products_col,
        ),
    ):
        mongo_service.return_value.client = _fake_mongo_client()
        result = await update_product_with_type_transition(
            "parent-1",
            UpdateProduct(
                name="Camisa Nueva",
                brandName="Marca Nueva",
                isActive=False,
            ),
        )

    assert result is not None
    assert result.name == "Camisa Nueva"

    saved_child_updates = products_col.bulk_update_products_by_id.call_args.args[0]
    assert len(saved_child_updates) == 2
    for child_update in saved_child_updates:
        assert child_update["brandName"] == "Marca Nueva"
        assert child_update["isActive"] is False
        assert child_update["name"].startswith("Camisa Nueva - ")
    assert {child["name"] for child in saved_child_updates} == {
        "Camisa Nueva - M",
        "Camisa Nueva - L",
    }


@pytest.mark.asyncio
async def test_parent_update_blocks_variant_axes_change_with_children():
    parent_doc = _variant_parent_doc()
    products_col = MagicMock()
    products_col.fetch_product_by_id = AsyncMock(return_value=parent_doc)
    products_col.fetch_products_by_parent_id = AsyncMock(
        return_value=[_variant_child_doc("child-m", "M")]
    )

    with patch(
        "kardex.core.product_register.product_type_lifecycle.ProductsCollection.get_instance",
        return_value=products_col,
    ):
        with pytest.raises(InvalidOperation, match="inmutables"):
            await update_product_with_type_transition(
                "parent-1",
                UpdateProduct(variantAxes=["Talla", "Color"]),
            )


@pytest.mark.asyncio
async def test_child_update_rejects_duplicate_combination_with_sibling():
    parent_doc = _variant_parent_doc()
    child_m = _variant_child_doc("child-m", "M")
    child_l = _variant_child_doc("child-l", "L")

    products_col = MagicMock()
    products_col.fetch_product_by_id = AsyncMock(
        side_effect=[child_m, parent_doc]
    )
    products_col.fetch_products_by_parent_id = AsyncMock(
        return_value=[child_m, child_l]
    )

    with patch(
        "kardex.core.product_register.product_type_lifecycle.ProductsCollection.get_instance",
        return_value=products_col,
    ):
        with pytest.raises(InvalidOperation, match="ya existe"):
            await update_product_with_type_transition(
                "child-m",
                UpdateProduct(variantAttributes={"Talla": "L"}),
            )


@pytest.mark.asyncio
async def test_bulk_update_variant_prices_requires_at_least_one_price():
    data_source = MagicMock()
    data_source.get_product_by_id = AsyncMock(
        return_value={"id": "parent-1", "isVariantParent": True}
    )
    data_source.get_product_variants = AsyncMock(return_value=[])
    repository = ProductsRepository(data_source)

    with (
        patch(
            "kardex.repos.v1.products.products_repository.BranchesTool"
        ) as branches_tool,
        pytest.raises(InvalidOperation, match="al menos un nivel"),
    ):
        branches_tool.return_value.get_branch_by_id.return_value = _branch("b1")
        await repository.bulk_update_variant_prices(
            "parent-1",
            BulkUpdateVariantPricesRequest(branchId="b1"),
        )


def test_variant_inputs_reject_negative_values():
    for field in ("initialQuantity", "initialCost", "initialPrice"):
        with pytest.raises(ValidationError):
            VariantChildInput.model_validate(
                {
                    "variantAttributes": {"Talla": "M"},
                    field: -1,
                }
            )

    with pytest.raises(ValidationError):
        CreateProductWithVariantsRequest(
            parent=CreateProduct(
                name="Camisa",
                unitName="Unidad",
                tags=[],
                variantAxes=["Talla"],
            ),
            variants=[VariantChildInput(variantAttributes={"Talla": "M"})],
            defaultSalePrice1=-1,
        )

    for field in (
        "salePrice1",
        "salePrice2",
        "salePrice3",
        "salePrice4",
        "salePrice5",
        "salePrice6",
    ):
        with pytest.raises(ValidationError):
            BulkUpdateVariantPricesRequest.model_validate(
                {
                    "branchId": "b1",
                    field: -1,
                }
            )


@pytest.mark.asyncio
async def test_create_with_variants_rejects_parent_id_before_normalizing():
    request = CreateProductWithVariantsRequest(
        parent=CreateProduct(
            name="Nieta",
            unitName="Unidad",
            tags=[],
            variantAxes=["Talla"],
            parentId="parent-1",
        ),
        variants=[VariantChildInput(variantAttributes={"Talla": "M"})],
        branchId="b1",
    )

    with patch(
        "kardex.core.product_register.process_create_product_with_variants.AppSettingsTool"
    ) as settings_tool:
        settings_tool.return_value.get_current_app_settings = AsyncMock(
            return_value=AppSettingInDb(
                id="Default",
                createdAt=1,
                useProductVariants=True,
            )
        )

        with pytest.raises(InvalidOperation, match="nietos"):
            await process_create_product_with_variants(request)


@pytest.mark.asyncio
async def test_resolve_child_codes_allows_duplicate_alt_codes_and_rejects_duplicate_codes():
    axes = ["Talla"]
    duplicate_alt_children = [
        (
            VariantChildInput(
                variantAttributes={"Talla": "M"}, altCode="ABC"
            ),
            {"Talla": "M"},
        ),
        (
            VariantChildInput(
                variantAttributes={"Talla": "L"}, altCode="abc"
            ),
            {"Talla": "L"},
        ),
    ]
    products_col = MagicMock()
    products_col.fetch_existing_product_codes = AsyncMock(return_value=set())

    resolved = await _resolve_child_codes(
        products_col=products_col,
        parent_code="POLO01",
        parent_name="Camisa",
        axes=axes,
        children=duplicate_alt_children,
    )
    assert len(resolved) == 2

    duplicate_code_children = [
        (
            VariantChildInput(
                variantAttributes={"Talla": "M"}, code="DUP1"
            ),
            {"Talla": "M"},
        ),
        (
            VariantChildInput(
                variantAttributes={"Talla": "L"}, code="dup1"
            ),
            {"Talla": "L"},
        ),
    ]
    with pytest.raises(InvalidOperation, match="duplicado"):
        await _resolve_child_codes(
            products_col=products_col,
            parent_code="POLO01",
            parent_name="Camisa",
            axes=axes,
            children=duplicate_code_children,
        )

    with pytest.raises(InvalidOperation, match="código"):
        await _resolve_child_codes(
            products_col=products_col,
            parent_code="POLO01",
            parent_name="Camisa",
            axes=axes,
            children=[
                (
                    VariantChildInput(
                        variantAttributes={"Talla": "M"}, code="taken"
                    ),
                    {"Talla": "M"},
                )
            ],
            known_existing_codes={"TAKEN"},
        )


@pytest.mark.asyncio
async def test_parent_update_with_null_unit_name_keeps_children_readable():
    parent_doc = _variant_parent_doc()
    children = [_variant_child_doc("child-m", "M")]
    updated_parent = {
        **parent_doc,
        "brandName": "Marca Nueva",
    }

    products_col = MagicMock()
    products_col.fetch_product_by_id = AsyncMock(return_value=parent_doc)
    products_col.fetch_products_by_parent_id = AsyncMock(return_value=children)
    products_col.bulk_update_products_by_id = AsyncMock()
    products_col.update_product_by_id = AsyncMock(return_value=updated_parent)

    with (
        patch(
            "kardex.core.product_register.product_type_lifecycle.MongoService"
        ) as mongo_service,
        patch(
            "kardex.core.product_register.product_type_lifecycle.ProductsCollection.get_instance",
            return_value=products_col,
        ),
    ):
        mongo_service.return_value.client = _fake_mongo_client()
        result = await update_product_with_type_transition(
            "parent-1",
            UpdateProduct(unitName=None, brandName="Marca Nueva"),
        )

    assert result is not None
    parent_payload = products_col.update_product_by_id.call_args.args[1]
    assert "unitName" not in parent_payload
    child_updates = products_col.bulk_update_products_by_id.call_args.args[0]
    assert child_updates[0]["unitName"] == "Unidad"
    assert child_updates[0]["brandName"] == "Marca Nueva"


@pytest.mark.asyncio
async def test_repository_validates_branch_exists_and_include_children_limit():
    data_source = MagicMock()
    repository = ProductsRepository(data_source)

    with (
        patch(
            "kardex.repos.v1.products.products_repository.BranchesTool"
        ) as branches_tool,
        pytest.raises(BranchNotFound),
    ):
        branches_tool.return_value.get_branch_by_id.return_value = None
        await repository.get_product_in_branch_by_id("p1", "missing")

    with (
        patch(
            "kardex.repos.v1.products.products_repository.BranchesTool"
        ) as branches_tool,
        pytest.raises(InvalidOperation, match="includeChildren"),
    ):
        branches_tool.return_value.get_branch_by_id.return_value = _branch("b1")
        await repository.get_all_product_in_branch(
            ProductFilterParams(
                branchId="b1",
                includeChildren=True,
                limit=51,
            )
        )


@pytest.mark.asyncio
async def test_global_endpoints_reject_include_children():
    repository = ProductsRepository(MagicMock())

    with pytest.raises(InvalidOperation, match="paginado global"):
        await repository.get_paginated_products(
            0, 20, include_children=True
        )

    with pytest.raises(InvalidOperation, match="búsqueda global"):
        await repository.search_product_by_text(
            "camisa", include_children=True
        )


@pytest.mark.asyncio
async def test_variant_creation_requires_branch_for_initial_data():
    request = CreateProductWithVariantsRequest(
        parent=CreateProduct(
            name="Camisa Polo",
            unitName="Unidad",
            tags=[],
            code="POLO01",
            variantAxes=["Talla"],
        ),
        variants=[
            VariantChildInput(
                variantAttributes={"Talla": "M"},
                initialQuantity=5,
            )
        ],
    )
    token = kardexCtx.set(KardexContext(branchId=""))
    try:
        with (
            patch(
                "kardex.core.product_register.process_create_product_with_variants.AppSettingsTool"
            ) as settings_tool,
            patch(
                "kardex.core.product_register.process_create_product_with_variants.BranchesRepository"
            ) as branches_repo,
        ):
            settings_tool.return_value.get_current_app_settings = AsyncMock(
                return_value=AppSettingInDb(
                    id="Default", createdAt=1, useProductVariants=True
                )
            )
            branches_repo.return_value.get_all_branches = AsyncMock(
                return_value=[_branch("b1")]
            )

            with pytest.raises(InvalidOperation, match="sucursal"):
                await process_create_product_with_variants(request)
    finally:
        kardexCtx.reset(token)


@pytest.mark.asyncio
async def test_add_variants_requires_branch_when_copying_prices():
    parent_doc = _variant_parent_doc()
    products_col = MagicMock()
    products_col.fetch_product_by_id = AsyncMock(return_value=parent_doc)

    request = AddVariantsToParentRequest(
        variants=[VariantChildInput(variantAttributes={"Talla": "M"})],
        copyPricesFromSiblingId="child-1",
    )
    token = kardexCtx.set(KardexContext(branchId=""))
    try:
        with (
            patch(
                "kardex.core.product_register.process_create_product_with_variants.AppSettingsTool"
            ) as settings_tool,
            patch(
                "kardex.core.product_register.process_create_product_with_variants.BranchesRepository"
            ) as branches_repo,
            patch(
                "kardex.core.product_register.process_create_product_with_variants.ProductsCollection.get_instance",
                return_value=products_col,
            ),
        ):
            settings_tool.return_value.get_current_app_settings = AsyncMock(
                return_value=AppSettingInDb(
                    id="Default", createdAt=1, useProductVariants=True
                )
            )
            branches_repo.return_value.get_all_branches = AsyncMock(
                return_value=[_branch("b1")]
            )

            with pytest.raises(InvalidOperation, match="sucursal"):
                await process_add_variants_to_parent("parent-1", request)
    finally:
        kardexCtx.reset(token)


def test_variant_routes_do_not_shadow_search_variants():
    from app_middleware import auth_middleware

    app = FastAPI()
    app.dependency_overrides[auth_middleware] = lambda: None
    app.include_router(products_router, prefix="/products")
    client = TestClient(app)

    with (
        patch.object(
            products_controller,
            "search_product_by_text",
            new=AsyncMock(return_value=ListResponse(data=[], count=0)),
        ) as search_mock,
        patch.object(
            products_controller,
            "get_product_variants",
            new=AsyncMock(return_value=ListResponse(data=[], count=0)),
        ) as variants_mock,
    ):
        response = client.get("/products/search/variants")

    assert response.status_code == 200
    search_mock.assert_awaited_once()
    variants_mock.assert_not_awaited()


class _FakeCursor:
    def __init__(self, documents):
        self.documents = documents

    async def to_list(self, length=None):
        return self.documents

    async def close(self):
        return None


class _FakeAggregateCollection:
    def __init__(self, documents):
        self.documents = documents
        self.pipelines: list[list[dict]] = []

    async def aggregate(self, pipeline):
        self.pipelines.append(pipeline)
        return _FakeCursor(self.documents)


class _FakeSequentialAggregateCollection:
    def __init__(self, responses):
        self.responses = responses
        self.pipelines: list[list[dict]] = []

    async def aggregate(self, pipeline):
        self.pipelines.append(pipeline)
        index = min(len(self.pipelines) - 1, len(self.responses) - 1)
        return _FakeCursor(self.responses[index])


def _collection_with_fake(fake):
    collection = ProductsCollection.__new__(ProductsCollection)
    collection._collection = fake
    return collection


@pytest.mark.asyncio
async def test_exact_code_search_prefers_normalized_keys_then_legacy_fallback():
    fake = _FakeSequentialAggregateCollection(
        [[], [{"id": "child-1"}]]
    )
    collection = _collection_with_fake(fake)

    result = await collection.fetch_product_in_branch_by_exact_code(
        "b1", "polo01-m-azu"
    )

    assert result is not None
    assert len(fake.pipelines) == 2

    key_clauses = fake.pipelines[0][0]["$match"]["$and"]
    key_text = str(key_clauses)
    assert {"isActive": {"$ne": False}} in key_clauses
    assert "codeKey" in key_text
    assert "altCodeKey" in key_text
    assert "$regex" not in key_text
    assert "$eq" in str(fake.pipelines[0][1])

    legacy_clauses = fake.pipelines[1][0]["$match"]["$and"]
    legacy_text = str(legacy_clauses)
    assert "$regex" in legacy_text
    assert "$options" in legacy_text
    assert "$regexMatch" in str(fake.pipelines[1][1])


@pytest.mark.asyncio
async def test_exact_code_search_uses_key_hit_without_fallback():
    fake = _FakeSequentialAggregateCollection([[{"id": "child-1"}]])
    collection = _collection_with_fake(fake)

    result = await collection.fetch_product_in_branch_by_exact_code(
        "b1", "POLO01-M-AZU"
    )

    assert result is not None
    assert len(fake.pipelines) == 1
    assert "codeKey" in str(fake.pipelines[0][0]["$match"])


@pytest.mark.asyncio
async def test_branch_lookups_use_strict_unwind_without_zero_fallback():
    fake = _FakeAggregateCollection(
        [
            {
                "id": "p1",
                "name": "Producto",
                "unitName": "Unidad",
                "tags": [],
                "createdAt": 1,
                "account": _account("p1"),
                "saleProfile": _sale_profile("p1"),
            }
        ]
    )
    collection = _collection_with_fake(fake)

    await collection.get_product_in_branch_by_id("p1", "b1")

    pipeline = fake.pipelines[0]
    assert {"$unwind": "$account"} in pipeline
    assert {"$unwind": "$saleProfile"} in pipeline
    assert "preserveNullAndEmptyArrays" not in str(pipeline)


@pytest.mark.asyncio
async def test_branch_pipelines_lookup_before_pagination():
    fake = _FakeAggregateCollection([])
    collection = _collection_with_fake(fake)

    await collection.get_all_product_in_branch(
        branchId="b1", limit=10, offset=0
    )
    get_all_pipeline = fake.pipelines[0]
    get_all_text = [list(stage.keys())[0] for stage in get_all_pipeline]
    assert get_all_text.index("$lookup") < get_all_text.index("$skip")
    assert get_all_text.index("$skip") < get_all_text.index("$limit")

    await collection.searchProductInBranch("b1", "camisa")
    search_pipeline = fake.pipelines[1]
    search_text = [list(stage.keys())[0] for stage in search_pipeline]
    assert search_text.index("$lookup") < search_text.index("$limit")
    assert search_text.index("$limit") < search_text.index("$project")


@pytest.mark.asyncio
async def test_delete_product_cascades_in_transaction():
    parent_doc = _variant_parent_doc()
    deleted_doc = {**parent_doc, "isDeleted": True}
    fake = MagicMock()
    fake.find_one = AsyncMock(side_effect=[parent_doc, deleted_doc])
    fake.bulk_write = AsyncMock()
    collection = _collection_with_fake(fake)

    with patch(
        "kardex.services.mongo_collections.v1.products_collection.MongoService"
    ) as mongo_service:
        mongo_service.return_value.client = _fake_mongo_client()
        result = await collection.delete_product_by_id("parent-1")

    assert result == deleted_doc
    operations = fake.bulk_write.call_args.args[0]
    assert len(operations) == 2
    assert fake.bulk_write.call_args.kwargs["session"] is not None


@pytest.mark.asyncio
async def test_export_price_list_excludes_variant_parents():
    parent = ProductInDbInBranch(
        id="parent-1",
        name="Camisa Polo",
        unitName="Unidad",
        tags=[],
        createdAt=1,
        isVariantParent=True,
        variantAxes=["Talla"],
        account=_account("parent-1"),
        saleProfile=_sale_profile("parent-1"),
    )
    child = ProductInDbInBranch(
        id="child-1",
        name="Camisa Polo - M",
        unitName="Unidad",
        tags=[],
        createdAt=1,
        parentId="parent-1",
        account=_account("child-1"),
        saleProfile=_sale_profile("child-1", salePrice=1000),
    )
    captured = {}

    def stream(params):
        captured["params"] = params

        async def iterator():
            for product in (parent, child):
                if params.excludeVariantParents and product.isVariantParent:
                    continue
                yield product

        return iterator()

    repository = MagicMock()
    repository.get_all_product_in_branch_streamed = stream
    controller = ExportsController(repository)

    with (
        patch(
            "api.v1.exports.exports_controller.BranchesTool"
        ) as branches_tool,
        patch("api.v1.exports.exports_controller.PriceListSheet") as sheet_cls,
        patch.object(
            controller.price_list_service,
            "create_price_list_xslx",
            return_value="lista.xlsx",
        ),
    ):
        branches_tool.return_value.get_branch_by_id.return_value = _branch("b1")
        await controller.export_price_list("b1")

    assert captured["params"].excludeVariantParents is True
    assert captured["params"].branchId == "b1"
    exported_rows = sheet_cls.call_args.kwargs["rows"]
    assert len(exported_rows) == 1
    assert exported_rows[0].productName == "Camisa Polo - M"


def test_normalize_code_fields_and_product_extra_keys():
    normalized = ProductsCollection._normalize_code_fields(
        {"code": " caf-001 ", "altCode": " "}
    )
    assert normalized["codeKey"] == "CAF-001"
    assert "altCodeKey" not in normalized

    untouched = ProductsCollection._normalize_code_fields({"name": "Solo nombre"})
    assert "codeKey" not in untouched
    assert "altCodeKey" not in untouched

    product = ProductInDb.model_validate(
        {
            "id": "p1",
            "name": "Café",
            "unitName": "Unidad",
            "tags": [],
            "createdAt": 1,
            "code": "caf-001",
            "codeKey": "CAF-001",
            "altCodeKey": "750123",
        }
    )
    assert product.code == "caf-001"


@pytest.mark.asyncio
async def test_duplicate_key_error_maps_to_invalid_operation():
    fake = MagicMock()
    fake.insert_one = AsyncMock(
        side_effect=DuplicateKeyError(
            "duplicate",
            11000,
            {"keyValue": {"id": "p1"}},
        )
    )
    collection = _collection_with_fake(fake)

    with pytest.raises(InvalidOperation, match="identificador p1"):
        await collection.create_product(
            {"id": "p1", "name": "Café", "code": "caf-001"}
        )


@pytest.mark.asyncio
async def test_update_with_empty_codes_unsets_normalized_keys():
    fake = MagicMock()
    fake.find_one_and_update = AsyncMock(return_value={"id": "p1"})
    collection = _collection_with_fake(fake)

    await collection.update_product_by_id(
        "p1", {"code": "", "altCode": "   "}
    )

    update_document = fake.find_one_and_update.call_args.args[1]
    assert update_document["$unset"] == {
        "codeKey": "",
        "altCodeKey": "",
    }
    assert update_document["$set"]["code"] == ""
    assert update_document["$set"]["altCode"] == "   "


@pytest.mark.asyncio
async def test_bulk_update_with_empty_code_unsets_normalized_key():
    fake = MagicMock()
    fake.bulk_write = AsyncMock()
    collection = _collection_with_fake(fake)

    await collection.bulk_update_products_by_id(
        [{"id": "p1", "code": "", "name": "Producto"}]
    )

    operation = fake.bulk_write.call_args.args[0][0]
    assert operation._doc["$unset"] == {"codeKey": ""}
    assert operation._doc["$set"]["code"] == ""


@pytest.mark.asyncio
async def test_create_many_translates_duplicate_bulk_write_error():
    fake = MagicMock()
    fake.insert_many = AsyncMock(
        side_effect=BulkWriteError(
            {
                "writeErrors": [
                    {
                        "code": 11000,
                        "keyValue": {"codeKey": "CAF-001"},
                    }
                ]
            }
        )
    )
    collection = _collection_with_fake(fake)

    with pytest.raises(InvalidOperation, match="CAF-001"):
        await collection.create_many_products(
            [{"id": "p1", "code": "caf-001"}], session=None
        )


@pytest.mark.asyncio
async def test_non_duplicate_bulk_write_error_is_propagated():
    error = BulkWriteError(
        {"writeErrors": [{"code": 121, "errmsg": "validation"}]}
    )
    fake = MagicMock()
    fake.insert_many = AsyncMock(side_effect=error)
    collection = _collection_with_fake(fake)

    with pytest.raises(BulkWriteError):
        await collection.create_many_products(
            [{"id": "p1", "code": "caf-001"}], session=None
        )


@pytest.mark.asyncio
async def test_products_by_ids_filters_branch_and_variant_parents():
    fake = _FakeAggregateCollection([])
    collection = _collection_with_fake(fake)

    await collection.fetch_products_in_branch_by_ids("b1", ["p1", "p2"])

    clauses = fake.pipelines[0][0]["$match"]["$and"]
    assert {"isVariantParent": {"$ne": True}} in clauses
    assert {"id": {"$in": ["p1", "p2"]}} in clauses
    assert any("branchId" in str(clause) for clause in clauses)


@pytest.mark.asyncio
async def test_account_repository_blocks_variant_parent_mutations():
    parent = _variant_parent_doc()
    data_source = MagicMock()
    data_source.update_product_account_stock_and_cost = AsyncMock()
    data_source.add_product_account_stock = AsyncMock()
    data_source.substract_product_account_stock = AsyncMock()
    repository = ProductAccountsRepository(data_source)

    config = KardexConfig()
    previous_flag = config.followTransaction
    config.followTransaction = False
    try:
        with patch(
            "kardex.repos.v1.product_accounts.product_accounts_repository.ProductsCollection.get_instance"
        ) as products_collection:
            products_collection.return_value.fetch_product_by_id = AsyncMock(
                return_value=parent
            )
            with pytest.raises(InvalidOperation, match="producto padre"):
                await repository.update_product_account_stock_and_cost(
                    "parent-1", "b1", averageCost=100
                )
            with pytest.raises(InvalidOperation, match="producto padre"):
                await repository.add_product_account_stock(
                    "parent-1", "b1", currentStock=1
                )
            with pytest.raises(InvalidOperation, match="producto padre"):
                await repository.substract_product_account_stock(
                    "parent-1", "b1", currentStock=1
                )
    finally:
        config.followTransaction = previous_flag

    data_source.update_product_account_stock_and_cost.assert_not_awaited()
    data_source.add_product_account_stock.assert_not_awaited()
    data_source.substract_product_account_stock.assert_not_awaited()


@pytest.mark.asyncio
async def test_account_repository_allows_child_and_simple_products():
    config = KardexConfig()
    previous_flag = config.followTransaction
    config.followTransaction = False
    try:
        data_source = MagicMock()
        data_source.update_product_account_stock_and_cost = AsyncMock(
            return_value=_account("child-1", averageCost=100)
        )
        data_source.add_product_account_stock = AsyncMock(
            return_value=_account("child-1", currentStock=1)
        )
        data_source.substract_product_account_stock = AsyncMock(
            return_value=_account("child-1", currentStock=0)
        )
        repository = ProductAccountsRepository(data_source)

        with (
            patch(
                "kardex.repos.v1.product_accounts.product_accounts_repository.ProductsCollection.get_instance"
            ) as products_collection,
            patch(
                "kardex.repos.v1.product_accounts.product_accounts_repository.ProductTransactionsCollection.get_instance"
            ) as transactions_collection,
        ):
            products_collection.return_value.fetch_product_by_id = AsyncMock(
                return_value=_variant_child_doc("child-1", "M")
            )
            transactions_collection.return_value.create_product_transaction = AsyncMock()
            assert await repository.update_product_account_stock_and_cost(
                "child-1", "b1", averageCost=100
            )
            assert await repository.add_product_account_stock(
                "child-1", "b1", currentStock=1
            )
            assert await repository.substract_product_account_stock(
                "child-1", "b1", currentStock=1
            )

            assert transactions_collection.return_value.create_product_transaction.await_count == 2
            add_tx = transactions_collection.return_value.create_product_transaction.await_args_list[0].args[0]
            sub_tx = transactions_collection.return_value.create_product_transaction.await_args_list[1].args[0]
            assert add_tx["type"] == "entry"
            assert add_tx["subtype"] == "entry"
            assert add_tx["hasDocument"] is False
            assert add_tx["quantity"] == 1
            assert sub_tx["type"] == "exit"
            assert sub_tx["subtype"] == "exit"
            assert sub_tx["hasDocument"] is False
            assert sub_tx["quantity"] == 1
    finally:
        config.followTransaction = previous_flag


@pytest.mark.asyncio
async def test_update_product_account_stock_records_delta_entry_and_exit():
    config = KardexConfig()
    previous_flag = config.followTransaction
    config.followTransaction = False
    try:
        data_source = MagicMock()
        data_source.get_product_account_by_product_and_branch_id = AsyncMock(
            side_effect=[
                _account("child-1", currentStock=5, averageCost=200),
                _account("child-1", currentStock=8, averageCost=200),
                _account("child-1", currentStock=6, averageCost=200),
            ]
        )
        data_source.update_product_account_stock_and_cost = AsyncMock(
            side_effect=[
                _account("child-1", currentStock=8, averageCost=200),
                _account("child-1", currentStock=6, averageCost=200),
                _account("child-1", currentStock=6, averageCost=250),
            ]
        )
        repository = ProductAccountsRepository(data_source)

        with (
            patch(
                "kardex.repos.v1.product_accounts.product_accounts_repository.ProductsCollection.get_instance"
            ) as products_collection,
            patch(
                "kardex.repos.v1.product_accounts.product_accounts_repository.ProductTransactionsCollection.get_instance"
            ) as transactions_collection,
        ):
            products_collection.return_value.fetch_product_by_id = AsyncMock(
                return_value=_variant_child_doc("child-1", "M")
            )
            transactions_collection.return_value.create_product_transaction = AsyncMock()

            await repository.update_product_account_stock_and_cost(
                "child-1", "b1", currentStock=8
            )
            await repository.update_product_account_stock_and_cost(
                "child-1", "b1", currentStock=6
            )
            # Solo cambio de costo: no debe registrar movimiento
            await repository.update_product_account_stock_and_cost(
                "child-1", "b1", averageCost=250
            )

            assert transactions_collection.return_value.create_product_transaction.await_count == 2
            entry_tx = transactions_collection.return_value.create_product_transaction.await_args_list[0].args[0]
            exit_tx = transactions_collection.return_value.create_product_transaction.await_args_list[1].args[0]

            assert entry_tx["type"] == "entry"
            assert entry_tx["subtype"] == "entry"
            assert entry_tx["quantity"] == 3
            assert entry_tx["resultStock"] == 8
            assert entry_tx["hasDocument"] is False
            assert entry_tx["documentId"] == "0000"

            assert exit_tx["type"] == "exit"
            assert exit_tx["subtype"] == "exit"
            assert exit_tx["quantity"] == 2
            assert exit_tx["resultStock"] == 6
            assert exit_tx["hasDocument"] is False
            assert exit_tx["documentId"] == "0000"
    finally:
        config.followTransaction = previous_flag


@pytest.mark.asyncio
async def test_sale_profile_repository_blocks_parent_and_missing_product():
    data_source = MagicMock()
    data_source.update_product_sale_profile_by_id = AsyncMock()
    repository = ProductSaleProfilesRepository(data_source)

    with patch(
        "kardex.repos.v1.product_sale_profiles.product_sale_profiles_repository.ProductsCollection.get_instance"
    ) as products_collection:
        products_collection.return_value.fetch_product_by_id = AsyncMock(
            return_value=_variant_parent_doc()
        )
        with pytest.raises(InvalidOperation, match="producto padre"):
            await repository.update_product_sale_profile_by_id(
                "parent-1", "b1", UpdateProductSaleProfile(salePrice=100)
            )

        products_collection.return_value.fetch_product_by_id = AsyncMock(
            return_value=None
        )
        with pytest.raises(ProductNotFound, match="Product not found"):
            await repository.update_product_sale_profile_by_id(
                "missing", "b1", UpdateProductSaleProfile(salePrice=100)
            )

    data_source.update_product_sale_profile_by_id.assert_not_awaited()


@pytest.mark.asyncio
async def test_sale_profile_repository_allows_child():
    child = _variant_child_doc("child-1", "M")
    data_source = MagicMock()
    data_source.update_product_sale_profile_by_id = AsyncMock(
        return_value=_sale_profile("child-1", salePrice=100)
    )
    repository = ProductSaleProfilesRepository(data_source)

    with patch(
        "kardex.repos.v1.product_sale_profiles.product_sale_profiles_repository.ProductsCollection.get_instance"
    ) as products_collection:
        products_collection.return_value.fetch_product_by_id = AsyncMock(
            return_value=child
        )
        result = await repository.update_product_sale_profile_by_id(
            "child-1", "b1", UpdateProductSaleProfile(salePrice=100)
        )

    assert result is not None
    assert result.salePrice == 100


@pytest.mark.asyncio
async def test_child_patch_with_empty_variant_axes_is_noop():
    child = _variant_child_doc("child-1", "M")
    products_col = MagicMock()
    products_col.fetch_product_by_id = AsyncMock(return_value=child)
    products_col.update_product_by_id = AsyncMock(
        return_value={**child, "name": "Camisa Polo - M"}
    )
    with patch(
        "kardex.core.product_register.product_type_lifecycle.ProductsCollection.get_instance",
        return_value=products_col,
    ):
        result = await update_product_with_type_transition(
            "child-1", UpdateProduct(variantAxes=[])
        )

    assert result is not None
    payload = products_col.update_product_by_id.call_args.args[1]
    assert "variantAxes" not in payload


@pytest.mark.asyncio
async def test_simple_patch_with_empty_variant_axes_is_noop():
    simple = {
        "id": "simple-1",
        "name": "Arroz",
        "unitName": "Libra",
        "tags": [],
        "productType": "item",
        "createdAt": 1,
    }
    products_col = MagicMock()
    products_col.fetch_product_by_id = AsyncMock(return_value=simple)
    products_col.update_product_by_id = AsyncMock(
        return_value={**simple, "name": "Arroz"}
    )
    with patch(
        "kardex.core.product_register.product_type_lifecycle.ProductsCollection.get_instance",
        return_value=products_col,
    ):
        result = await update_product_with_type_transition(
            "simple-1", UpdateProduct(variantAxes=[])
        )

    assert result is not None
    payload = products_col.update_product_by_id.call_args.args[1]
    assert "variantAxes" not in payload


@pytest.mark.asyncio
async def test_child_patch_with_empty_attributes_has_clear_error():
    child = _variant_child_doc("child-1", "M")
    products_col = MagicMock()
    products_col.fetch_product_by_id = AsyncMock(return_value=child)
    with patch(
        "kardex.core.product_register.product_type_lifecycle.ProductsCollection.get_instance",
        return_value=products_col,
    ):
        with pytest.raises(InvalidOperation, match="no pueden quedar vacíos"):
            await update_product_with_type_transition(
                "child-1", UpdateProduct(variantAttributes={})
            )


@pytest.mark.asyncio
async def test_parent_patch_with_empty_axes_has_clear_error():
    parent = _variant_parent_doc()
    products_col = MagicMock()
    products_col.fetch_product_by_id = AsyncMock(return_value=parent)
    with patch(
        "kardex.core.product_register.product_type_lifecycle.ProductsCollection.get_instance",
        return_value=products_col,
    ):
        with pytest.raises(InvalidOperation, match="sin ejes"):
            await update_product_with_type_transition(
                "parent-1", UpdateProduct(variantAxes=[])
            )


@pytest.mark.asyncio
async def test_children_listing_above_limit_is_rejected():
    fake = MagicMock()
    fake.count_documents = AsyncMock(return_value=501)
    collection = _collection_with_fake(fake)

    with pytest.raises(InvalidOperation, match="variantes"):
        await collection._attach_children_to_parents(
            [{"id": "parent-1", "isVariantParent": True}],
            "b1",
        )


@pytest.mark.asyncio
async def test_parent_delete_is_blocked_by_stock_or_movements():
    data_source = MagicMock()
    data_source.get_product_by_id = AsyncMock(return_value=_variant_parent_doc())
    data_source.get_products_by_parent_id = AsyncMock(
        return_value=[_variant_child_doc("child-1", "M")]
    )
    data_source.delete_product_by_id = AsyncMock()
    repository = ProductsRepository(data_source)

    accounts_col = MagicMock()
    accounts_col.get_accounts_by_product_ids = AsyncMock(
        return_value=[
            {"productId": "child-1", "currentStock": 2, "promiseStock": 0}
        ]
    )
    with patch(
        "kardex.repos.v1.products.products_repository.ProductAccountsCollection.get_instance",
        return_value=accounts_col,
    ):
        with pytest.raises(InvalidOperation, match="stock"):
            await repository.delete_product_by_id("parent-1")

    data_source.delete_product_by_id.assert_not_awaited()


@pytest.mark.asyncio
async def test_parent_without_stock_is_deleted_in_cascade():
    parent = _variant_parent_doc()
    data_source = MagicMock()
    data_source.get_product_by_id = AsyncMock(return_value=parent)
    data_source.get_products_by_parent_id = AsyncMock(
        return_value=[_variant_child_doc("child-1", "M")]
    )
    data_source.delete_product_by_id = AsyncMock(
        return_value={**parent, "isDeleted": True}
    )
    repository = ProductsRepository(data_source)

    accounts_col = MagicMock()
    accounts_col.get_accounts_by_product_ids = AsyncMock(return_value=[])
    transactions_col = MagicMock()
    transactions_col.has_transactions_for_products = AsyncMock(return_value=False)
    with (
        patch(
            "kardex.repos.v1.products.products_repository.ProductAccountsCollection.get_instance",
            return_value=accounts_col,
        ),
        patch(
            "kardex.repos.v1.products.products_repository.ProductTransactionsCollection.get_instance",
            return_value=transactions_col,
        ),
    ):
        result = await repository.delete_product_by_id("parent-1")

    assert result is not None
    data_source.delete_product_by_id.assert_awaited_once_with("parent-1")


@pytest.mark.asyncio
async def test_adjustment_request_rejects_parent_and_allows_child():
    parent = ProductInDb.model_validate(_variant_parent_doc())
    child = ProductInDb.model_validate(_variant_child_doc("child-1", "M"))
    data_source = MagicMock()
    data_source.create_adjustment_request = AsyncMock()
    repository = AdjustmentRequestsRepository(data_source)
    request = CreateAdjustmentRequest(
        docNumber="R1",
        branchId="b1",
        description="Test",
        items=[
            CreateAdjustmentRequestItem(
                productId="child-1",
                productName="Producto",
                countedQuantity=5,
                cost=100,
            )
        ],
        createdBy=UserInfo(id="u1", name="User"),
    )

    with (
        patch(
            "kardex.repos.v1.adjustment_requests.adjustment_requests_repository.BranchesTool"
        ) as branches_tool,
        patch(
            "kardex.repos.v1.adjustment_requests.adjustment_requests_repository.ProductsRepository"
        ) as products_repo_cls,
    ):
        branches_tool.return_value.get_branch_by_id.return_value = _branch("b1")
        products_repo_cls.return_value.get_product_by_ids = AsyncMock(
            return_value=[parent]
        )
        with pytest.raises(InvalidOperation, match="producto padre"):
            await repository.create_adjustment_request(request)

        products_repo_cls.return_value.get_product_by_ids = AsyncMock(
            return_value=[child]
        )
        with patch(
            "kardex.repos.v1.adjustment_requests.adjustment_requests_repository.ProductAccountsCollection.get_instance"
        ) as accounts_collection:
            accounts_collection.return_value.get_accounts_by_branch_id = AsyncMock(
                return_value=[]
            )
            created = await repository.create_adjustment_request(request)

    assert created.items[0].difference == 5
    data_source.create_adjustment_request.assert_awaited_once()


@pytest.mark.asyncio
async def test_export_stream_rejects_include_children():
    repository = ProductsRepository(MagicMock())

    with pytest.raises(InvalidOperation, match="children"):
        async for _ in repository.get_all_product_in_branch_streamed(
            ProductFilterParams(branchId="b1", includeChildren=True)
        ):
            pass


@pytest.mark.asyncio
async def test_add_variants_success_persists_child():
    parent = _variant_parent_doc()
    products_col = MagicMock()
    products_col.fetch_product_by_id = AsyncMock(return_value=parent)
    products_col.fetch_variant_children_by_parent_ids = AsyncMock(return_value=[])
    products_col.fetch_existing_product_codes = AsyncMock(return_value=set())
    products_col.create_many_products = AsyncMock()
    products_col.get_product_in_branch_by_id = AsyncMock(
        return_value={
            **parent,
            "account": _account("parent-1"),
            "saleProfile": _sale_profile("parent-1"),
            "children": [],
        }
    )
    accounts_col = MagicMock()
    accounts_col.create_many_product_accounts = AsyncMock()
    profiles_col = MagicMock()
    profiles_col.bulk_create_product_sale_profiles = AsyncMock()
    stats_col = MagicMock()
    stats_col.bulk_create_product_stats_if_not_exist = AsyncMock()
    transactions_col = MagicMock()
    transactions_col.create_many_product_transactions_with_session = AsyncMock()

    request = AddVariantsToParentRequest(
        variants=[
            VariantChildInput(variantAttributes={"Talla": "XXL"})
        ],
        branchId="b1",
    )

    with (
        patch(
            "kardex.core.product_register.process_create_product_with_variants.AppSettingsTool"
        ) as settings_tool,
        patch(
            "kardex.core.product_register.process_create_product_with_variants.BranchesRepository"
        ) as branches_repo,
        patch(
            "kardex.core.product_register.process_create_product_with_variants.ProductsCollection.get_instance",
            return_value=products_col,
        ),
        patch(
            "kardex.core.product_register.process_create_product_with_variants.ProductAccountsCollection.get_instance",
            return_value=accounts_col,
        ),
        patch(
            "kardex.core.product_register.process_create_product_with_variants.ProductSaleProfilesCollection.get_instance",
            return_value=profiles_col,
        ),
        patch(
            "kardex.core.product_register.process_create_product_with_variants.ProductStatsCollection.get_instance",
            return_value=stats_col,
        ),
        patch(
            "kardex.core.product_register.process_create_product_with_variants.ProductTransactionsCollection.get_instance",
            return_value=transactions_col,
        ),
        patch(
            "kardex.core.product_register.process_create_product_with_variants.MongoService"
        ) as mongo_service,
    ):
        settings_tool.return_value.get_current_app_settings = AsyncMock(
            return_value=AppSettingInDb(
                id="Default", createdAt=1, useProductVariants=True
            )
        )
        branches_repo.return_value.get_all_branches = AsyncMock(
            return_value=[_branch("b1")]
        )
        mongo_service.return_value.client = _fake_mongo_client()
        result = await process_add_variants_to_parent("parent-1", request)

    assert result.id == "parent-1"
    saved_products = products_col.create_many_products.call_args.args[0]
    assert len(saved_products) == 1
    assert saved_products[0]["parentId"] == "parent-1"
    assert saved_products[0]["isVariantParent"] is False


@pytest.mark.asyncio
async def test_bulk_price_process_upserts_missing_and_preserves_existing_fields():
    profiles_col = MagicMock()
    profiles_col.fetch_product_sale_profiles_by_branch_products_with_session = AsyncMock(
        return_value=[
            {
                "productId": "child-1",
                "branchId": "b1",
                "salePrice": 100,
                "salePrice2": 200,
                "discounts": [],
                "updatedAt": 1,
            }
        ]
    )
    profiles_col.bulk_upsert_product_sale_profiles = AsyncMock()

    with (
        patch(
            "kardex.core.product_register.process_create_product_with_variants.MongoService"
        ) as mongo_service,
        patch(
            "kardex.core.product_register.process_create_product_with_variants.ProductSaleProfilesCollection.get_instance",
            return_value=profiles_col,
        ),
    ):
        mongo_service.return_value.client = _fake_mongo_client()
        await process_bulk_update_variant_prices(
            "b1", ["child-1", "child-2"], {"salePrice": 999}
        )

    saved_profiles = {
        profile["productId"]: profile
        for profile in profiles_col.bulk_upsert_product_sale_profiles.call_args.kwargs[
            "product_sale_profiles"
        ]
    }
    assert saved_profiles["child-1"]["salePrice"] == 999
    assert saved_profiles["child-1"]["salePrice2"] == 200
    assert saved_profiles["child-2"]["salePrice"] == 999
    assert saved_profiles["child-2"]["salePrice2"] == 0
    assert saved_profiles["child-1"]["updatedAt"] != 1
