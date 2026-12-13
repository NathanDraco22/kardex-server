import io
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException, UploadFile

from api.v1.imports.imports_controller import ImportsController
from kardex.core.imports.init_inventory.model.branch_product_import import (
    BranchProductImport,
)
from kardex.core.imports.init_inventory.process_init_import import (
    process_branch_inventory_import,
)
from kardex.kardex_config import KardexConfig
from kardex.repos.v1.branches import BranchInDb
from kardex.repos.v1.products import ProductInDb
from kardex.tools import InvalidOperation


def _fake_mongo_service():
    @asynccontextmanager
    async def _start_transaction():
        yield

    fake_session = MagicMock()
    fake_session.start_transaction = AsyncMock(side_effect=lambda: _start_transaction())

    @asynccontextmanager
    async def _start_session():
        yield fake_session

    fake_client = MagicMock()
    fake_client.start_session = MagicMock(side_effect=_start_session)

    fake_service = MagicMock()
    fake_service.client = fake_client
    return fake_service


def _sample_existing_product(
    *,
    product_id: str = "prod-1",
    name: str = "Café Molido",
    code: str = "CAF-001",
    brand_name: str = "Marca A",
) -> ProductInDb:
    return ProductInDb(
        id=product_id,
        name=name,
        code=code,
        brandName=brand_name,
        unitName="Unidad",
        tags=[],
        createdAt=1_700_000_000_000,
    )


def _sample_branches() -> list[BranchInDb]:
    return [
        BranchInDb(id="branch-1", name="Principal", createdAt=1_700_000_000_000),
        BranchInDb(id="branch-2", name="Sucursal Norte", createdAt=1_700_000_000_000),
        BranchInDb(id="branch-3", name="Sucursal Sur", createdAt=1_700_000_000_000),
    ]


def _csv_upload(content: str, filename: str = "sucursal.csv") -> UploadFile:
    return UploadFile(filename=filename, file=io.BytesIO(content.encode("utf-8")))


@pytest.mark.asyncio
async def test_process_branch_inventory_import_standard_does_not_create_products():
    mock_adjust_col = MagicMock()
    mock_adjust_col.create_adjust_entry_with_session = AsyncMock()
    mock_accounts_col = MagicMock()
    mock_accounts_col.get_accounts_by_branch_id = AsyncMock(return_value=[])
    mock_accounts_col.bulk_upsert_product_accounts = AsyncMock()
    mock_accounts_col.bulk_create_product_accounts_if_not_exist = AsyncMock()
    mock_profiles_col = MagicMock()
    mock_profiles_col.bulk_upsert_product_sale_profiles = AsyncMock()
    mock_profiles_col.bulk_create_product_sale_profiles = AsyncMock()
    mock_stats_col = MagicMock()
    mock_stats_col.bulk_create_product_stats_if_not_exist = AsyncMock()
    mock_tx_col = MagicMock()
    mock_tx_col.create_many_product_transactions_with_session = AsyncMock()

    config = KardexConfig()
    previous_flag = config.createFullProductProfile
    config.createFullProductProfile = False
    try:
        with (
            patch(
                "kardex.core.imports.init_inventory.process_init_import.MongoService",
                return_value=_fake_mongo_service(),
            ),
            patch(
                "kardex.core.imports.init_inventory.process_init_import.AdjustEntriesCollection.get_instance",
                return_value=mock_adjust_col,
            ),
            patch(
                "kardex.core.imports.init_inventory.process_init_import.ProductAccountsCollection.get_instance",
                return_value=mock_accounts_col,
            ),
            patch(
                "kardex.core.imports.init_inventory.process_init_import.ProductSaleProfilesCollection.get_instance",
                return_value=mock_profiles_col,
            ),
            patch(
                "kardex.core.imports.init_inventory.process_init_import.ProductStatsCollection.get_instance",
                return_value=mock_stats_col,
            ),
            patch(
                "kardex.core.imports.init_inventory.process_init_import.ProductTransactionsCollection.get_instance",
                return_value=mock_tx_col,
            ),
        ):
            item = BranchProductImport(
                product=_sample_existing_product(),
                quantity=20,
                cost=400,
                price=800,
                price2=750,
            )
            await process_branch_inventory_import("branch-2", [item])
    finally:
        config.createFullProductProfile = previous_flag

    mock_adjust_col.create_adjust_entry_with_session.assert_awaited_once()
    mock_accounts_col.bulk_upsert_product_accounts.assert_awaited_once()
    upserted_accounts = mock_accounts_col.bulk_upsert_product_accounts.call_args.args[0]
    assert len(upserted_accounts) == 1
    assert upserted_accounts[0]["branchId"] == "branch-2"
    assert upserted_accounts[0]["productId"] == "prod-1"
    assert upserted_accounts[0]["currentStock"] == 20
    assert upserted_accounts[0]["averageCost"] == 400

    mock_profiles_col.bulk_upsert_product_sale_profiles.assert_awaited_once()
    upserted_profiles = mock_profiles_col.bulk_upsert_product_sale_profiles.call_args.args[0]
    assert len(upserted_profiles) == 1
    assert upserted_profiles[0]["branchId"] == "branch-2"
    assert upserted_profiles[0]["salePrice"] == 800
    assert upserted_profiles[0]["salePrice2"] == 750

    mock_accounts_col.bulk_create_product_accounts_if_not_exist.assert_not_awaited()
    mock_profiles_col.bulk_create_product_sale_profiles.assert_not_awaited()
    mock_stats_col.bulk_create_product_stats_if_not_exist.assert_awaited_once()
    mock_tx_col.create_many_product_transactions_with_session.assert_awaited_once()


@pytest.mark.asyncio
async def test_process_branch_inventory_import_lite_ensures_other_branches_without_overwriting():
    mock_adjust_col = MagicMock()
    mock_adjust_col.create_adjust_entry_with_session = AsyncMock()
    mock_accounts_col = MagicMock()
    mock_accounts_col.get_accounts_by_branch_id = AsyncMock(
        return_value=[{"productId": "prod-1", "branchId": "branch-2", "currentStock": 0, "promiseStock": 0}]
    )
    mock_accounts_col.bulk_upsert_product_accounts = AsyncMock()
    mock_accounts_col.bulk_create_product_accounts_if_not_exist = AsyncMock()
    mock_profiles_col = MagicMock()
    mock_profiles_col.bulk_upsert_product_sale_profiles = AsyncMock()
    mock_profiles_col.bulk_create_product_sale_profiles = AsyncMock()
    mock_stats_col = MagicMock()
    mock_stats_col.bulk_create_product_stats_if_not_exist = AsyncMock()
    mock_tx_col = MagicMock()
    mock_tx_col.create_many_product_transactions_with_session = AsyncMock()

    config = KardexConfig()
    previous_flag = config.createFullProductProfile
    config.createFullProductProfile = True
    try:
        with (
            patch(
                "kardex.core.imports.init_inventory.process_init_import.MongoService",
                return_value=_fake_mongo_service(),
            ),
            patch(
                "kardex.core.imports.init_inventory.process_init_import.BranchesRepository.get_all_branches",
                new=AsyncMock(return_value=_sample_branches()),
            ),
            patch(
                "kardex.core.imports.init_inventory.process_init_import.AdjustEntriesCollection.get_instance",
                return_value=mock_adjust_col,
            ),
            patch(
                "kardex.core.imports.init_inventory.process_init_import.ProductAccountsCollection.get_instance",
                return_value=mock_accounts_col,
            ),
            patch(
                "kardex.core.imports.init_inventory.process_init_import.ProductSaleProfilesCollection.get_instance",
                return_value=mock_profiles_col,
            ),
            patch(
                "kardex.core.imports.init_inventory.process_init_import.ProductStatsCollection.get_instance",
                return_value=mock_stats_col,
            ),
            patch(
                "kardex.core.imports.init_inventory.process_init_import.ProductTransactionsCollection.get_instance",
                return_value=mock_tx_col,
            ),
        ):
            item = BranchProductImport(
                product=_sample_existing_product(),
                quantity=10,
                cost=300,
                price=600,
            )
            await process_branch_inventory_import("branch-2", [item])
    finally:
        config.createFullProductProfile = previous_flag

    mock_accounts_col.bulk_create_product_accounts_if_not_exist.assert_awaited_once()
    other_accounts = mock_accounts_col.bulk_create_product_accounts_if_not_exist.call_args.args[0]
    assert {acc["branchId"] for acc in other_accounts} == {"branch-1", "branch-3"}
    assert all(acc["currentStock"] == 0 for acc in other_accounts)

    mock_profiles_col.bulk_create_product_sale_profiles.assert_awaited_once()
    other_profiles = mock_profiles_col.bulk_create_product_sale_profiles.call_args.args[0]
    assert {prof["branchId"] for prof in other_profiles} == {"branch-1", "branch-3"}


@pytest.mark.asyncio
async def test_process_branch_inventory_import_rejects_nonzero_stock_in_transaction():
    mock_accounts_col = MagicMock()
    mock_accounts_col.get_accounts_by_branch_id = AsyncMock(
        return_value=[{"productId": "prod-1", "branchId": "branch-2", "currentStock": 5, "promiseStock": 0}]
    )

    with (
        patch(
            "kardex.core.imports.init_inventory.process_init_import.MongoService",
            return_value=_fake_mongo_service(),
        ),
        patch(
            "kardex.core.imports.init_inventory.process_init_import.AdjustEntriesCollection.get_instance",
            return_value=MagicMock(),
        ),
        patch(
            "kardex.core.imports.init_inventory.process_init_import.ProductAccountsCollection.get_instance",
            return_value=mock_accounts_col,
        ),
        patch(
            "kardex.core.imports.init_inventory.process_init_import.ProductSaleProfilesCollection.get_instance",
            return_value=MagicMock(),
        ),
        patch(
            "kardex.core.imports.init_inventory.process_init_import.ProductStatsCollection.get_instance",
            return_value=MagicMock(),
        ),
        patch(
            "kardex.core.imports.init_inventory.process_init_import.ProductTransactionsCollection.get_instance",
            return_value=MagicMock(),
        ),
    ):
        item = BranchProductImport(
            product=_sample_existing_product(),
            quantity=10,
            cost=300,
            price=600,
        )
        with pytest.raises(ValueError, match="ya tiene existencias"):
            await process_branch_inventory_import("branch-2", [item])


@pytest.mark.asyncio
async def test_preview_branch_inventory_matches_code_and_name_brand_and_reports_errors():
    prod1 = _sample_existing_product(
        product_id="prod-1", name="Café Molido", code="CAF-001", brand_name="Marca A"
    ).model_dump()
    prod2 = _sample_existing_product(
        product_id="prod-2", name="Azúcar Morena", code="", brand_name="Dulce"
    ).model_dump()

    mock_products_col = MagicMock()
    mock_products_col.fetch_all_products = AsyncMock(return_value=[prod1, prod2])

    mock_accounts_col = MagicMock()
    mock_accounts_col.get_accounts_by_branch_id = AsyncMock(
        return_value=[
            {"productId": "prod-1", "branchId": "branch-2", "currentStock": 0, "promiseStock": 0},
        ]
    )

    controller = ImportsController()
    csv_ok = (
        "code,name,brandName,quantity,cost,price\n"
        "caf-001,,,10,5.00,10.00\n"
        ",Azúcar Morena,Dulce,5,2.00,4.00\n"
    )

    with (
        patch.object(controller, "_validate_branch"),
        patch(
            "api.v1.imports.imports_controller.ProductsCollection.get_instance",
            return_value=mock_products_col,
        ),
        patch(
            "api.v1.imports.imports_controller.ProductAccountsCollection.get_instance",
            return_value=mock_accounts_col,
        ),
    ):
        preview = await controller.preview_import(
            "branchInventory", "branch-2", _csv_upload(csv_ok)
        )

    assert preview.isValid is True
    assert preview.importType == "branchInventory"
    assert preview.totalRows == 2
    assert preview.totalQuantity == 15
    assert preview.totalCost == 6000
    assert preview.totalPrice == 12000
    assert preview.errors == []

    # Caso con producto inexistente, duplicado y producto con stock previo
    mock_accounts_col.get_accounts_by_branch_id = AsyncMock(
        return_value=[
            {"productId": "prod-1", "branchId": "branch-2", "currentStock": 3, "promiseStock": 0},
        ]
    )
    csv_err = (
        "code,name,brandName,quantity,cost,price\n"
        "CAF-001,,,10,5.00,10.00\n"
        "NO-EXISTE,,,5,2.00,4.00\n"
        "caf-001,,,2,5.00,10.00\n"
    )

    with (
        patch.object(controller, "_validate_branch"),
        patch(
            "api.v1.imports.imports_controller.ProductsCollection.get_instance",
            return_value=mock_products_col,
        ),
        patch(
            "api.v1.imports.imports_controller.ProductAccountsCollection.get_instance",
            return_value=mock_accounts_col,
        ),
    ):
        preview_err = await controller.preview_import(
            "branchInventory", "branch-2", _csv_upload(csv_err)
        )

    assert preview_err.isValid is False
    messages = [e.message for e in preview_err.errors]
    assert any("NO-EXISTE" in m for m in messages)
    assert any("duplicado" in m for m in messages)
    assert any("ya tiene existencias" in m for m in messages)


@pytest.mark.asyncio
async def test_create_branch_inventory_import_blocks_missing_product():
    prod1 = _sample_existing_product(
        product_id="prod-1", name="Café Molido", code="CAF-001", brand_name="Marca A"
    ).model_dump()
    mock_products_col = MagicMock()
    mock_products_col.fetch_all_products = AsyncMock(return_value=[prod1])
    mock_accounts_col = MagicMock()
    mock_accounts_col.get_accounts_by_branch_id = AsyncMock(return_value=[])

    controller = ImportsController()
    csv_missing = "code,quantity,cost,price\nDESCONOCIDO,5,2.00,4.00\n"

    with (
        patch.object(controller, "_validate_branch"),
        patch(
            "api.v1.imports.imports_controller.ProductsCollection.get_instance",
            return_value=mock_products_col,
        ),
        patch(
            "api.v1.imports.imports_controller.ProductAccountsCollection.get_instance",
            return_value=mock_accounts_col,
        ),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await controller.create_branch_inventory_import(
                "branch-2", _csv_upload(csv_missing)
            )
        assert exc_info.value.status_code == 400
        assert "DESCONOCIDO" in str(exc_info.value.detail)


def _variant_parent_product() -> ProductInDb:
    return ProductInDb(
        id="parent-1",
        name="Camisa Polo",
        code="POLO01",
        brandName="Marca A",
        unitName="Unidad",
        tags=[],
        createdAt=1_700_000_000_000,
        productType="item",
        isVariantParent=True,
        variantAxes=["Talla"],
    )


@pytest.mark.asyncio
async def test_branch_import_lookup_excludes_variant_parents():
    parent = _variant_parent_product().model_dump()
    simple = _sample_existing_product().model_dump()
    mock_products_col = MagicMock()
    mock_products_col.fetch_all_products = AsyncMock(
        return_value=[parent, simple]
    )

    controller = ImportsController()
    with patch(
        "api.v1.imports.imports_controller.ProductsCollection.get_instance",
        return_value=mock_products_col,
    ):
        by_code, by_name_brand = await controller._load_existing_products_lookup()

    assert "POLO01" not in {code.upper() for code in by_code}
    assert ("café molido", "marca a") in by_name_brand


@pytest.mark.asyncio
async def test_branch_import_rows_reject_variant_parent_by_defense():
    controller = ImportsController()
    parent = _variant_parent_product()
    rows = [{"__row_number__": "2", "code": "POLO01", "quantity": "5", "cost": "1", "price": "2"}]

    items, errors = await controller._resolve_branch_inventory_rows(
        branch_id="branch-2",
        rows=rows,
        scales_lookup={},
        by_code={"polo01": parent},
        by_name_brand={},
        max_errors=10,
    )

    assert items == []
    assert errors
    assert "padre de variantes" in errors[0].message


@pytest.mark.asyncio
async def test_process_branch_inventory_import_blocks_variant_parent():
    parent = _variant_parent_product()
    item = BranchProductImport(
        product=parent,
        quantity=1,
        cost=100,
        price=200,
    )

    with (
        patch(
            "kardex.core.imports.init_inventory.process_init_import.AdjustEntriesCollection.get_instance",
            return_value=MagicMock(),
        ),
        patch(
            "kardex.core.imports.init_inventory.process_init_import.ProductAccountsCollection.get_instance",
            return_value=MagicMock(),
        ),
        patch(
            "kardex.core.imports.init_inventory.process_init_import.ProductSaleProfilesCollection.get_instance",
            return_value=MagicMock(),
        ),
        patch(
            "kardex.core.imports.init_inventory.process_init_import.ProductStatsCollection.get_instance",
            return_value=MagicMock(),
        ),
        patch(
            "kardex.core.imports.init_inventory.process_init_import.ProductTransactionsCollection.get_instance",
            return_value=MagicMock(),
        ),
        pytest.raises(InvalidOperation, match="producto padre"),
    ):
        await process_branch_inventory_import("branch-2", [item])
