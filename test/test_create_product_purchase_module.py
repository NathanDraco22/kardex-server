from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from kardex.kardex_config import KardexConfig
from kardex.repos.v1.app_settings.models.app_setting_model import (
    AppSettingInDb,
    PurchaseEntrySettings,
)
from kardex.repos.v1.products.models.product_model import CreateProduct, ProductInDb
from kardex.repos.v1.products.products_repository import ProductsRepository
from kardex.lite.core.product_register.process_create_product import (
    process_create_product,
)


def _fake_mongo_client():
    session = MagicMock()
    session.start_transaction = AsyncMock(return_value=MagicMock())
    session.start_transaction.return_value.__aenter__ = AsyncMock(return_value=None)
    session.start_transaction.return_value.__aexit__ = AsyncMock(return_value=None)

    session_ctx = MagicMock()
    session_ctx.__aenter__ = AsyncMock(return_value=session)
    session_ctx.__aexit__ = AsyncMock(return_value=None)

    client = MagicMock()
    client.start_session.return_value = session_ctx
    return client


def _sample_create_product() -> CreateProduct:
    return CreateProduct(
        name="Producto Prueba",
        code="PROD-001",
        unitName="Unidad",
        tags=[],
        productType="item",
    )


@pytest.mark.asyncio
async def test_create_product_delegates_to_process_when_purchase_entries_enabled():
    body = _sample_create_product()
    ds = MagicMock()
    ds.create_product = AsyncMock()
    repo = ProductsRepository(products_ds=ds)

    expected = ProductInDb(
        id="prod-1",
        createdAt=1700000000000,
        **body.model_dump(),
    )
    settings = AppSettingInDb(
        id="settings-1",
        createdAt=1700000000000,
        purchaseEntries=PurchaseEntrySettings(enabled=True),
    )

    prev_flag = KardexConfig().createFullProductProfile
    KardexConfig().createFullProductProfile = False
    try:
        with (
            patch(
                "kardex.repos.v1.products.products_repository.AppSettingsTool"
            ) as mock_settings_tool,
            patch(
                "kardex.repos.v1.products.products_repository.process_create_product",
                new=AsyncMock(return_value=expected),
            ) as mock_process,
        ):
            mock_settings_tool.return_value.get_current_app_settings = AsyncMock(
                return_value=settings
            )
            result = await repo.create_product(body)

        assert result == expected
        mock_process.assert_awaited_once_with(body)
        ds.create_product.assert_not_awaited()
    finally:
        KardexConfig().createFullProductProfile = prev_flag


@pytest.mark.asyncio
async def test_create_product_only_creates_product_when_purchase_entries_disabled():
    body = _sample_create_product()
    ds = MagicMock()
    ds.create_product = AsyncMock(side_effect=lambda data: data)
    repo = ProductsRepository(products_ds=ds)

    settings = AppSettingInDb(
        id="settings-1",
        createdAt=1700000000000,
        purchaseEntries=PurchaseEntrySettings(enabled=False),
    )

    prev_flag = KardexConfig().createFullProductProfile
    KardexConfig().createFullProductProfile = False
    try:
        with (
            patch(
                "kardex.repos.v1.products.products_repository.AppSettingsTool"
            ) as mock_settings_tool,
            patch(
                "kardex.repos.v1.products.products_repository.process_create_product",
                new=AsyncMock(),
            ) as mock_process,
        ):
            mock_settings_tool.return_value.get_current_app_settings = AsyncMock(
                return_value=settings
            )
            result = await repo.create_product(body)

        assert result.name == "Producto Prueba"
        assert result.code == "PROD-001"
        mock_process.assert_not_awaited()
        ds.create_product.assert_awaited_once()
    finally:
        KardexConfig().createFullProductProfile = prev_flag


@pytest.mark.asyncio
async def test_process_create_product_creates_default_accounts_and_profiles_for_all_branches():
    body = _sample_create_product()

    products_col = MagicMock()
    products_col.create_product_with_session = AsyncMock()
    accounts_col = MagicMock()
    accounts_col.create_many_product_accounts = AsyncMock()
    profiles_col = MagicMock()
    profiles_col.bulk_create_product_sale_profiles = AsyncMock()

    branches = [
        SimpleNamespace(id="branch-1"),
        SimpleNamespace(id="branch-2"),
    ]

    with (
        patch(
            "kardex.lite.core.product_register.process_create_product.MongoService"
        ) as mock_mongo,
        patch(
            "kardex.lite.core.product_register.process_create_product.ProductsCollection.get_instance",
            return_value=products_col,
        ),
        patch(
            "kardex.lite.core.product_register.process_create_product.ProductAccountsCollection.get_instance",
            return_value=accounts_col,
        ),
        patch(
            "kardex.lite.core.product_register.process_create_product.ProductSaleProfilesCollection.get_instance",
            return_value=profiles_col,
        ),
        patch(
            "kardex.lite.core.product_register.process_create_product.BranchesRepository"
        ) as mock_branches_repo,
    ):
        mock_mongo.return_value.client = _fake_mongo_client()
        mock_branches_repo.return_value.get_all_branches = AsyncMock(
            return_value=branches
        )

        result = await process_create_product(body)

    assert result.code == "PROD-001"
    products_col.create_product_with_session.assert_awaited_once()
    accounts_col.create_many_product_accounts.assert_awaited_once()
    profiles_col.bulk_create_product_sale_profiles.assert_awaited_once()

    saved_accounts = accounts_col.create_many_product_accounts.call_args.kwargs[
        "product_accounts"
    ]
    saved_profiles = profiles_col.bulk_create_product_sale_profiles.call_args.kwargs[
        "product_sale_profiles"
    ]

    assert [acc["branchId"] for acc in saved_accounts] == ["branch-1", "branch-2"]
    for acc in saved_accounts:
        assert acc["productId"] == result.id
        assert acc["currentStock"] == 0
        assert acc["promiseStock"] == 0
        assert acc["averageCost"] == 0
        assert acc["lastCost"] == 0
        assert acc["maximumCost"] == 0

    assert [prof["branchId"] for prof in saved_profiles] == ["branch-1", "branch-2"]
    for prof in saved_profiles:
        assert prof["productId"] == result.id
        assert prof["salePrice"] == 0
        assert prof["salePrice2"] == 0
        assert prof["salePrice3"] == 0
        assert prof["salePrice4"] == 0
        assert prof["salePrice5"] == 0
        assert prof["salePrice6"] == 0
        assert prof["discounts"] == []
        assert prof["updatedAt"] is not None
