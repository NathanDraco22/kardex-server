from contextlib import asynccontextmanager
from io import BytesIO
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import UploadFile

from api.v1.exports.exports_controller import exports_controller
from api.v1.imports.imports_controller import imports_controller
from kardex.core.imports import (
    JsonInventoryDocument,
    build_json_inventory_export_document,
    process_json_inventory_import,
)
from kardex.repos.v1.branches.models.branch_model import BranchInDb
from kardex.repos.v1.product_accounts import ProductAccountInDb
from kardex.repos.v1.product_sale_profiles import ProductSaleProfileInDb
from kardex.repos.v1.products import ProductInDbInBranch
from kardex.repos.v1.products.models.product_model import ExtraUnit


def _create_upload_file(content: str, filename: str = "inventory.json") -> UploadFile:
    return UploadFile(filename=filename, file=BytesIO(content.encode("utf-8")))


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


def _valid_payload() -> dict:
    return {
        "schemaVersion": 1,
        "exportedAt": 1700000000000,
        "branchId": "b1",
        "products": [
            {
                "name": "Aceite Sintético 1L",
                "name2": "Motor 5W30",
                "code": "ACE-001",
                "brandName": "Mobil",
                "categoryName": "Lubricantes",
                "unitName": "Litro",
                "productType": "item",
                "image": "https://cdn.example.com/aceite.png",
                "tags": ["motor", "sintetico"],
                "hasIva": True,
                "extraUnits": [{"name": "Caja 12", "conversionFactor": 12}],
                "defaultUnitIndex": 0,
                "wholesaleUnitIndex": 1,
                "priceUnitFactor": 1,
                "showBasicUnit": True,
                "isVariantParent": False,
                "variantAxes": [],
                "variants": [],
                "stock": 24,
                "cost": 500,
                "prices": {
                    "salePrice": 850,
                    "salePrice2": 800,
                    "salePrice3": 750,
                    "salePrice4": 700,
                    "salePrice5": 650,
                    "salePrice6": 600,
                },
            },
            {
                "name": "Camisa Polo",
                "code": "CAM-001",
                "brandName": "KardexWear",
                "categoryName": "Ropa",
                "unitName": "Unidad",
                "productType": "item",
                "image": "https://cdn.example.com/camisa.png",
                "extraUnits": [{"name": "Docena", "conversionFactor": 12}],
                "isVariantParent": True,
                "variantAxes": ["Talla", "Color"],
                "variants": [
                    {
                        "code": "CAM-001-M-ROJ",
                        "variantAttributes": {"Talla": "M", "Color": "Rojo"},
                        "image": "",
                        "isActive": True,
                        "stock": 10,
                        "cost": 1200,
                        "prices": {
                            "salePrice": 2000,
                            "salePrice2": 1900,
                            "salePrice3": 1800,
                            "salePrice4": 1700,
                            "salePrice5": 1600,
                            "salePrice6": 1500,
                        },
                    },
                    {
                        "code": "",
                        "variantAttributes": {"Talla": "L", "Color": "Azul"},
                        "image": "https://cdn.example.com/camisa-azul.png",
                        "isActive": True,
                        "stock": 5,
                        "cost": 1300,
                        "prices": {
                            "salePrice": 2200,
                            "salePrice2": 2100,
                            "salePrice3": 2000,
                            "salePrice4": 1900,
                            "salePrice5": 1800,
                            "salePrice6": 1700,
                        },
                    },
                ],
            },
        ],
    }


@pytest.mark.asyncio
async def test_preview_json_inventory_valid():
    payload = _valid_payload()
    upload = _create_upload_file(json.dumps(payload), filename="inventario.json")

    with patch(
        "api.v1.imports.imports_controller.BranchesTool"
    ) as mock_branches_tool:
        mock_branches_tool.return_value.get_branch_by_id.return_value = _branch("b1")
        result = await imports_controller.preview_import(
            import_type="jsonInventory",
            branch_id="b1",
            file=upload,
        )

    assert result.isValid is True
    assert result.status == "success"
    assert result.importType == "jsonInventory"
    assert result.totalRows == 2
    assert result.totalQuantity == 39  # 24 + 10 + 5
    # 24*500 + 10*1200 + 5*1300 = 12000 + 12000 + 6500 = 30500
    assert result.totalCost == 30500
    # 24*850 + 10*2000 + 5*2200 = 20400 + 20000 + 11000 = 51400
    assert result.totalPrice == 51400
    assert result.errors == []


@pytest.mark.asyncio
async def test_preview_json_inventory_invalid_variants_and_malformed_json():
    # 1. JSON malformado
    bad_upload = _create_upload_file("{not-valid-json", filename="bad.json")
    bad_result = await imports_controller.preview_import(
        import_type="jsonInventory",
        branch_id=None,
        file=bad_upload,
    )
    assert bad_result.isValid is False
    assert bad_result.status == "error"
    assert len(bad_result.errors) == 1
    assert "JSON válido" in bad_result.errors[0].message

    # 2. Ejes inválidos (> 2 ejes) y combinaciones duplicadas
    invalid_payload = {
        "schemaVersion": 1,
        "products": [
            {
                "name": "Zapatos",
                "isVariantParent": True,
                "variantAxes": ["Talla", "Color", "Material"],
                "variants": [
                    {"variantAttributes": {"Talla": "40", "Color": "Negro", "Material": "Cuero"}},
                ],
            },
            {
                "name": "Gorra",
                "isVariantParent": True,
                "variantAxes": ["Color"],
                "variants": [
                    {"variantAttributes": {"Color": "Rojo"}},
                    {"variantAttributes": {"Color": "rojo"}},
                ],
            },
        ],
    }
    inv_upload = _create_upload_file(json.dumps(invalid_payload), filename="inv.json")
    inv_result = await imports_controller.preview_import(
        import_type="jsonInventory",
        branch_id=None,
        file=inv_upload,
    )
    assert inv_result.isValid is False
    assert len(inv_result.errors) >= 2
    messages = " | ".join(err.message for err in inv_result.errors)
    assert "2 ejes" in messages
    assert "duplicada" in messages


@pytest.mark.asyncio
async def test_process_json_inventory_import_creates_simples_parent_and_variants():
    doc = JsonInventoryDocument.model_validate(_valid_payload())

    products_col = MagicMock()
    products_col.create_many_products = AsyncMock()
    accounts_col = MagicMock()
    accounts_col.create_many_product_accounts = AsyncMock()
    profiles_col = MagicMock()
    profiles_col.bulk_create_product_sale_profiles = AsyncMock()
    stats_col = MagicMock()
    stats_col.bulk_create_product_stats_if_not_exist = AsyncMock()
    transactions_col = MagicMock()
    transactions_col.create_many_product_transactions_with_session = AsyncMock()

    branches = [_branch("b1", is_commerce=True), _branch("b2", is_commerce=False)]

    with (
        patch(
            "kardex.core.imports.json_inventory.process_json_inventory_import.BranchesTool"
        ) as mock_branches_tool,
        patch(
            "kardex.core.imports.json_inventory.process_json_inventory_import.BranchesRepository"
        ) as mock_branches_repo,
        patch(
            "kardex.core.imports.json_inventory.process_json_inventory_import.MongoService"
        ) as mock_mongo,
        patch(
            "kardex.core.imports.json_inventory.process_json_inventory_import.ProductsCollection.get_instance",
            return_value=products_col,
        ),
        patch(
            "kardex.core.imports.json_inventory.process_json_inventory_import.ProductAccountsCollection.get_instance",
            return_value=accounts_col,
        ),
        patch(
            "kardex.core.imports.json_inventory.process_json_inventory_import.ProductSaleProfilesCollection.get_instance",
            return_value=profiles_col,
        ),
        patch(
            "kardex.core.imports.json_inventory.process_json_inventory_import.ProductStatsCollection.get_instance",
            return_value=stats_col,
        ),
        patch(
            "kardex.core.imports.json_inventory.process_json_inventory_import.ProductTransactionsCollection.get_instance",
            return_value=transactions_col,
        ),
    ):
        mock_branches_tool.return_value.get_branch_by_id.return_value = branches[0]
        mock_branches_repo.return_value.get_all_branches = AsyncMock(
            return_value=branches
        )
        mock_mongo.return_value.client = _fake_mongo_client()

        result = await process_json_inventory_import("b1", doc)

    assert result.simple_count == 1
    assert result.parent_count == 1
    assert result.variant_count == 2
    assert result.imported_count == 3

    inserted_products = products_col.create_many_products.call_args.args[0]
    assert len(inserted_products) == 4  # 1 simple + 1 padre + 2 hijos

    simple_doc = next(p for p in inserted_products if p["code"] == "ACE-001")
    assert simple_doc["isVariantParent"] is False
    assert simple_doc["parentId"] is None
    assert len(simple_doc["extraUnits"]) == 1

    parent_doc = next(p for p in inserted_products if p["isVariantParent"] is True)
    assert parent_doc["code"] == "CAM-001"
    assert parent_doc["variantAxes"] == ["Talla", "Color"]

    children = [p for p in inserted_products if p["parentId"] == parent_doc["id"]]
    assert len(children) == 2
    child_m = next(c for c in children if c["variantAttributes"]["Talla"] == "M")
    # Hereda imagen del padre cuando la variante viene con imagen vacía
    assert child_m["image"] == "https://cdn.example.com/camisa.png"
    assert len(child_m["extraUnits"]) == 1
    assert child_m["extraUnits"][0]["name"] == "Docena"

    child_l = next(c for c in children if c["variantAttributes"]["Talla"] == "L")
    assert child_l["code"] != ""  # Código autogenerado
    assert child_l["image"] == "https://cdn.example.com/camisa-azul.png"

    # Cuentas y perfiles: 4 productos * 2 sucursales = 8 registros
    inserted_accounts = accounts_col.create_many_product_accounts.call_args.kwargs[
        "product_accounts"
    ] if "product_accounts" in accounts_col.create_many_product_accounts.call_args.kwargs else accounts_col.create_many_product_accounts.call_args.args[0]
    assert len(inserted_accounts) == 8

    b1_child_m_acc = next(
        a for a in inserted_accounts if a["productId"] == child_m["id"] and a["branchId"] == "b1"
    )
    assert b1_child_m_acc["currentStock"] == 10
    assert b1_child_m_acc["averageCost"] == 1200

    b2_child_m_acc = next(
        a for a in inserted_accounts if a["productId"] == child_m["id"] and a["branchId"] == "b2"
    )
    assert b2_child_m_acc["currentStock"] == 0

    inserted_profiles = profiles_col.bulk_create_product_sale_profiles.call_args.args[0]
    assert len(inserted_profiles) == 8
    b1_child_m_prof = next(
        p for p in inserted_profiles if p["productId"] == child_m["id"] and p["branchId"] == "b1"
    )
    assert b1_child_m_prof["salePrice"] == 2000
    assert b1_child_m_prof["salePrice2"] == 1900
    assert b1_child_m_prof["salePrice3"] == 1800
    assert b1_child_m_prof["salePrice4"] == 1700
    assert b1_child_m_prof["salePrice5"] == 1600
    assert b1_child_m_prof["salePrice6"] == 1500

    # Stats para 3 productos vendibles (1 simple + 2 hijos)
    inserted_stats = stats_col.bulk_create_product_stats_if_not_exist.call_args.args[0]
    assert len(inserted_stats) == 3

    # Transacciones iniciales para los 3 productos con stock > 0
    inserted_txs = (
        transactions_col.create_many_product_transactions_with_session.call_args.args[0]
    )
    assert len(inserted_txs) == 3
    assert all(tx["hasDocument"] is False for tx in inserted_txs)


@pytest.mark.asyncio
async def test_export_json_inventory_groups_parents_and_roundtrip_preview():
    now = 1700000000000

    def _make_product_in_branch(
        *,
        pid: str,
        name: str,
        code: str,
        is_parent: bool = False,
        parent_id: str | None = None,
        axes: list[str] | None = None,
        attrs: dict[str, str] | None = None,
        stock: int = 0,
        cost: int = 0,
        prices: tuple[int, int, int, int, int, int] = (0, 0, 0, 0, 0, 0),
    ) -> ProductInDbInBranch:
        return ProductInDbInBranch(
            id=pid,
            name=name,
            code=code,
            brandName="Marca",
            unitName="Unidad",
            tags=["tag1"],
            extraUnits=[ExtraUnit(name="Caja", conversionFactor=6)],
            isVariantParent=is_parent,
            parentId=parent_id,
            variantAxes=axes or [],
            variantAttributes=attrs or {},
            createdAt=now,
            account=ProductAccountInDb(
                productId=pid,
                branchId="b1",
                currentStock=stock,
                averageCost=cost,
                lastCost=cost,
                maximumCost=cost,
                createdAt=now,
            ),
            saleProfile=ProductSaleProfileInDb(
                productId=pid,
                branchId="b1",
                salePrice=prices[0],
                salePrice2=prices[1],
                salePrice3=prices[2],
                salePrice4=prices[3],
                salePrice5=prices[4],
                salePrice6=prices[5],
                updatedAt=now,
            ),
        )

    items = [
        _make_product_in_branch(
            pid="p-simple",
            name="Bujía NGK",
            code="BUJ-1",
            stock=15,
            cost=200,
            prices=(350, 320, 300, 280, 260, 250),
        ),
        _make_product_in_branch(
            pid="p-parent",
            name="Zapato Running",
            code="ZAP-1",
            is_parent=True,
            axes=["Talla"],
        ),
        _make_product_in_branch(
            pid="p-child-1",
            name="Zapato Running - 42",
            code="ZAP-1-42",
            parent_id="p-parent",
            attrs={"Talla": "42"},
            stock=8,
            cost=2500,
            prices=(4000, 3800, 3600, 3400, 3200, 3000),
        ),
    ]

    async def _fake_stream(_params):
        for item in items:
            yield item

    with (
        patch(
            "kardex.core.imports.json_inventory.process_json_inventory_import.BranchesTool"
        ) as mock_branches_tool,
        patch(
            "kardex.core.imports.json_inventory.process_json_inventory_import.ProductsRepository"
        ) as mock_repo_cls,
    ):
        mock_branches_tool.return_value.get_branch_by_id.return_value = _branch("b1")
        mock_repo_cls.return_value.get_all_product_in_branch_streamed = _fake_stream

        doc = await build_json_inventory_export_document("b1")
        response = await exports_controller.export_inventory_json("b1")

    assert doc.schemaVersion == 1
    assert doc.branchId == "b1"
    assert len(doc.products) == 2

    parent_exported = next(p for p in doc.products if p.isVariantParent)
    assert parent_exported.code == "ZAP-1"
    assert len(parent_exported.variants) == 1
    assert parent_exported.variants[0].variantAttributes == {"Talla": "42"}
    assert parent_exported.variants[0].prices.salePrice6 == 3000

    assert response.media_type == "application/json"
    assert 'filename="inventory_b1.json"' in response.headers["Content-Disposition"]

    # Round-trip: Export -> Preview
    raw_json = bytes(response.body).decode("utf-8")
    with patch(
        "api.v1.imports.imports_controller.BranchesTool"
    ) as mock_imp_branches:
        mock_imp_branches.return_value.get_branch_by_id.return_value = _branch("b1")
        preview = await imports_controller.preview_import(
            import_type="jsonInventory",
            branch_id="b1",
            file=_create_upload_file(raw_json, filename="inventory_b1.json"),
        )

    assert preview.isValid is True
    assert preview.totalRows == 2
    assert preview.totalQuantity == 23  # 15 + 8


@pytest.mark.asyncio
async def test_create_json_inventory_import_controller_endpoint():
    payload = _valid_payload()
    upload = _create_upload_file(json.dumps(payload), filename="inventory.json")

    with (
        patch(
            "api.v1.imports.imports_controller.BranchesTool"
        ) as mock_branches_tool,
        patch(
            "api.v1.imports.imports_controller.process_json_inventory_import",
            new=AsyncMock(
                return_value=MagicMock(
                    imported_count=3, simple_count=1, parent_count=1, variant_count=2
                )
            ),
        ) as mock_process,
    ):
        mock_branches_tool.return_value.get_branch_by_id.return_value = _branch("b1")
        response = await imports_controller.create_json_inventory_import("b1", upload)

    assert response.status == "success"
    assert response.importedCount == 3
    mock_process.assert_awaited_once()
