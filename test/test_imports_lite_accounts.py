from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from kardex.core.imports.init_inventory.model.product_import import ProductImport
from kardex.core.imports.init_inventory.process_init_import import (
    process_init_import,
    process_inventory_import,
)
from kardex.kardex_config import KardexConfig
from kardex.repos.v1.branches import BranchInDb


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


def _sample_product(name: str = "Café Molido") -> ProductImport:
    return ProductImport(
        name=name,
        code="CAF-001",
        brandName="Marca A",
        unitName="Unidad",
        quantity=15,
        cost=500,
        price=1000,
        price2=900,
        price3=850,
        price4=800,
    )


def _sample_branches() -> list[BranchInDb]:
    return [
        BranchInDb(id="branch-1", name="Principal", createdAt=1_700_000_000_000),
        BranchInDb(id="branch-2", name="Sucursal Norte", createdAt=1_700_000_000_000),
        BranchInDb(id="branch-3", name="Sucursal Sur", createdAt=1_700_000_000_000),
    ]


@pytest.mark.asyncio
async def test_init_import_lite_creates_zero_accounts_and_profiles_for_other_branches():
    mock_products_col = MagicMock()
    mock_products_col.create_many_products = AsyncMock()
    mock_adjust_col = MagicMock()
    mock_adjust_col.create_adjust_entry_with_session = AsyncMock()
    mock_accounts_col = MagicMock()
    mock_accounts_col.create_many_product_accounts = AsyncMock()
    mock_profiles_col = MagicMock()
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
                "kardex.core.imports.init_inventory.process_init_import.ProductsCollection.get_instance",
                return_value=mock_products_col,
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
            patch(
                "kardex.core.imports.init_inventory.process_init_import.BranchesRepository.get_all_branches",
                new=AsyncMock(return_value=_sample_branches()),
            ),
        ):
            await process_init_import("branch-1", [_sample_product()])
    finally:
        config.createFullProductProfile = previous_flag

    accounts = mock_accounts_col.create_many_product_accounts.call_args.args[0]
    assert len(accounts) == 3
    by_branch_acc = {acc["branchId"]: acc for acc in accounts}
    assert by_branch_acc["branch-1"]["currentStock"] == 15
    assert by_branch_acc["branch-1"]["averageCost"] == 500
    assert by_branch_acc["branch-1"]["lastCost"] == 500
    assert by_branch_acc["branch-1"]["maximumCost"] == 500

    for other in ("branch-2", "branch-3"):
        assert by_branch_acc[other]["currentStock"] == 0
        assert by_branch_acc[other]["promiseStock"] == 0
        assert by_branch_acc[other]["averageCost"] == 0
        assert by_branch_acc[other]["lastCost"] == 0
        assert by_branch_acc[other]["maximumCost"] == 0

    profiles = mock_profiles_col.bulk_create_product_sale_profiles.call_args.args[0]
    assert len(profiles) == 3
    by_branch_prof = {prof["branchId"]: prof for prof in profiles}
    assert by_branch_prof["branch-1"]["salePrice"] == 1000
    assert by_branch_prof["branch-1"]["salePrice2"] == 900
    for other in ("branch-2", "branch-3"):
        assert by_branch_prof[other]["salePrice"] == 0
        assert by_branch_prof[other]["salePrice2"] == 0
        assert by_branch_prof[other]["salePrice3"] == 0
        assert by_branch_prof[other]["salePrice4"] == 0
        assert by_branch_prof[other]["discounts"] == []

    stats = mock_stats_col.bulk_create_product_stats_if_not_exist.call_args.args[0]
    assert [s["branchId"] for s in stats] == ["branch-1"]

    txs = mock_tx_col.create_many_product_transactions_with_session.call_args.args[0]
    assert [t["branchId"] for t in txs] == ["branch-1"]

    entry_doc = mock_adjust_col.create_adjust_entry_with_session.call_args.args[0]
    assert entry_doc["branchId"] == "branch-1"
    assert entry_doc["docNumber"] == "0000"


@pytest.mark.asyncio
async def test_inventory_import_lite_creates_zero_accounts_for_other_branches():
    mock_products_col = MagicMock()
    mock_products_col.create_many_products = AsyncMock()
    mock_adjust_col = MagicMock()
    mock_adjust_col.create_adjust_entry_with_session = AsyncMock()
    mock_accounts_col = MagicMock()
    mock_accounts_col.create_many_product_accounts = AsyncMock()
    mock_profiles_col = MagicMock()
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
                "kardex.core.imports.init_inventory.process_init_import.ProductsCollection.get_instance",
                return_value=mock_products_col,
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
            patch(
                "kardex.core.imports.init_inventory.process_init_import.BranchesRepository.get_all_branches",
                new=AsyncMock(return_value=_sample_branches()[:2]),
            ),
        ):
            await process_inventory_import("branch-2", [_sample_product()])
    finally:
        config.createFullProductProfile = previous_flag

    accounts = mock_accounts_col.create_many_product_accounts.call_args.args[0]
    by_branch_acc = {acc["branchId"]: acc for acc in accounts}
    assert set(by_branch_acc.keys()) == {"branch-1", "branch-2"}
    assert by_branch_acc["branch-2"]["currentStock"] == 15
    assert by_branch_acc["branch-1"]["currentStock"] == 0

    profiles = mock_profiles_col.bulk_create_product_sale_profiles.call_args.args[0]
    by_branch_prof = {prof["branchId"]: prof for prof in profiles}
    assert by_branch_prof["branch-2"]["salePrice"] == 1000
    assert by_branch_prof["branch-1"]["salePrice"] == 0


@pytest.mark.asyncio
async def test_init_import_standard_creates_only_target_branch_account():
    mock_products_col = MagicMock()
    mock_products_col.create_many_products = AsyncMock()
    mock_adjust_col = MagicMock()
    mock_adjust_col.create_adjust_entry_with_session = AsyncMock()
    mock_accounts_col = MagicMock()
    mock_accounts_col.create_many_product_accounts = AsyncMock()
    mock_profiles_col = MagicMock()
    mock_profiles_col.bulk_create_product_sale_profiles = AsyncMock()
    mock_stats_col = MagicMock()
    mock_stats_col.bulk_create_product_stats_if_not_exist = AsyncMock()
    mock_tx_col = MagicMock()
    mock_tx_col.create_many_product_transactions_with_session = AsyncMock()

    branches_spy = AsyncMock(return_value=_sample_branches())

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
                "kardex.core.imports.init_inventory.process_init_import.ProductsCollection.get_instance",
                return_value=mock_products_col,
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
            patch(
                "kardex.core.imports.init_inventory.process_init_import.BranchesRepository.get_all_branches",
                new=branches_spy,
            ),
        ):
            await process_init_import("branch-1", [_sample_product()])
    finally:
        config.createFullProductProfile = previous_flag

    branches_spy.assert_not_awaited()
    accounts = mock_accounts_col.create_many_product_accounts.call_args.args[0]
    assert [acc["branchId"] for acc in accounts] == ["branch-1"]
    profiles = mock_profiles_col.bulk_create_product_sale_profiles.call_args.args[0]
    assert [prof["branchId"] for prof in profiles] == ["branch-1"]
