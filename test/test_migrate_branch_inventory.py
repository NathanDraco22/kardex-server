import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

_SCRIPT_PATH = (
    Path(__file__).resolve().parent.parent / "tools" / "migrate_branch_inventory.py"
)
_SPEC = importlib.util.spec_from_file_location(
    "migrate_branch_inventory", _SCRIPT_PATH
)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)

build_transfer_items = _MOD.build_transfer_items
chunk_items = _MOD.chunk_items
resolve_sale_prices = _MOD.resolve_sale_prices
run_migration = _MOD.run_migration


def test_chunk_items_splits_in_batches_of_100():
    items = list(range(250))
    batches = chunk_items(items, 100)
    assert [len(b) for b in batches] == [100, 100, 50]

    with pytest.raises(ValueError):
        chunk_items(items, 0)


def test_resolve_sale_prices_preserves_dest_or_copies_origin():
    origin = {"p1": {"salePrice": 1500, "salePrice2": 1400, "salePrice3": 0, "salePrice4": 0}}
    dest = {"p1": {"salePrice": 2000, "salePrice2": 1900, "salePrice3": 1800, "salePrice4": 0}}

    # Por defecto preserva destino si existe
    assert resolve_sale_prices("p1", origin, dest, copy_origin_prices=False) == {
        "salePrice": 2000,
        "salePrice2": 1900,
        "salePrice3": 1800,
        "salePrice4": 0,
    }
    # Con copy_origin_prices=True toma origen
    assert resolve_sale_prices("p1", origin, dest, copy_origin_prices=True) == {
        "salePrice": 1500,
        "salePrice2": 1400,
        "salePrice3": 0,
        "salePrice4": 0,
    }
    # Si no existe en destino, usa origen como fallback
    assert resolve_sale_prices("p1", origin, {}, copy_origin_prices=False) == {
        "salePrice": 1500,
        "salePrice2": 1400,
        "salePrice3": 0,
        "salePrice4": 0,
    }


def test_build_transfer_items_filters_non_inventory_deleted_and_promised():
    accounts = [
        {"productId": "p_ok", "currentStock": 15, "promiseStock": 5, "averageCost": 300},
        {"productId": "p_promised", "currentStock": 4, "promiseStock": 4, "averageCost": 100},
        {"productId": "p_service", "currentStock": 10, "promiseStock": 0, "averageCost": 0},
        {"productId": "p_deleted", "currentStock": 8, "promiseStock": 0, "averageCost": 50},
    ]
    products_map = {
        "p_ok": {
            "id": "p_ok",
            "name": "Tornillo",
            "unitName": "Unidad",
            "brandName": "Acme",
            "code": "T-1",
            "productType": "item",
            "priceUnitFactor": 1,
            "isDeleted": False,
        },
        "p_promised": {
            "id": "p_promised",
            "name": "Clavo",
            "unitName": "Unidad",
            "brandName": "Acme",
            "productType": "item",
            "isDeleted": False,
        },
        "p_service": {
            "id": "p_service",
            "name": "Instalación",
            "unitName": "Servicio",
            "brandName": "",
            "productType": "service",
            "isDeleted": False,
        },
        "p_deleted": {
            "id": "p_deleted",
            "name": "Viejo",
            "unitName": "Unidad",
            "brandName": "",
            "productType": "item",
            "isDeleted": True,
        },
    }
    origin_profiles = {"p_ok": {"salePrice": 500}}

    items, skipped = build_transfer_items(
        accounts=accounts,
        products_map=products_map,
        origin_profiles=origin_profiles,
        dest_profiles={},
    )

    assert len(items) == 1
    assert items[0].id == "p_ok"
    assert items[0].quantity == 10  # 15 - 5
    assert items[0].cost == 300
    assert items[0].salePrice == 500

    reasons = {s["productId"]: s["reason"] for s in skipped}
    assert reasons == {
        "p_promised": "no_available_stock",
        "p_service": "non_inventory:service",
        "p_deleted": "deleted_or_missing",
    }


class _FakeCursor:
    def __init__(self, docs):
        self._docs = docs

    async def to_list(self, length=None):
        return self._docs


class _FakeCollection:
    def __init__(self, docs):
        self._docs = docs

    def find(self, query):
        return _FakeCursor(self._docs)


@pytest.mark.asyncio
async def test_run_migration_batches_of_100_and_dry_run(monkeypatch):
    mod = _MOD

    accounts = [
        {"productId": f"p{i}", "currentStock": 2, "promiseStock": 0, "averageCost": 100}
        for i in range(250)
    ]
    products = [
        {
            "id": f"p{i}",
            "name": f"Producto {i:03d}",
            "unitName": "Unidad",
            "brandName": "Marca",
            "productType": "item",
            "isDeleted": False,
        }
        for i in range(250)
    ]

    fake_client = MagicMock()
    fake_client.close = AsyncMock()

    fake_mongo = MagicMock()
    fake_mongo.client = fake_client
    fake_mongo.init_service = AsyncMock()
    fake_mongo.get_collection.side_effect = [
        _FakeCollection(accounts),
        _FakeCollection(products),
        _FakeCollection([]),
    ]

    fake_branches = MagicMock()
    fake_branches.refresh_current_branches = AsyncMock()
    fake_branches.get_branch_by_id.side_effect = lambda bid: (
        SimpleNamespace(id="b1", name="Bodega 1")
        if bid == "b1"
        else SimpleNamespace(id="b2", name="Bodega 2")
    )

    fake_tm = MagicMock()
    fake_tm.regis_outgoing_transfer = AsyncMock(
        side_effect=[
            SimpleNamespace(id="t1", docNumber="TR-1", status="inTransit"),
            SimpleNamespace(id="t2", docNumber="TR-2", status="inTransit"),
            SimpleNamespace(id="t3", docNumber="TR-3", status="inTransit"),
        ]
    )
    fake_tm.regis_incoming_transfer = AsyncMock(
        side_effect=[
            SimpleNamespace(id="t1", docNumber="TR-1", status="received"),
            SimpleNamespace(id="t2", docNumber="TR-2", status="received"),
            SimpleNamespace(id="t3", docNumber="TR-3", status="received"),
        ]
    )

    monkeypatch.setattr(mod, "MongoService", lambda: fake_mongo)
    monkeypatch.setattr(mod, "BranchesTool", lambda: fake_branches)
    monkeypatch.setattr(mod, "TransferManager", lambda: fake_tm)

    # 1. Dry-run no llama a TransferManager
    dry_res = await run_migration(
        origin_id="b1",
        destination_id="b2",
        batch_size=100,
        dry_run=True,
    )
    assert dry_res["batches"] == 3
    assert dry_res["items"] == 250
    assert dry_res["units"] == 500
    assert fake_tm.regis_outgoing_transfer.await_count == 0

    # Reiniciar side_effect de get_collection para ejecución real
    fake_mongo.get_collection.side_effect = [
        _FakeCollection(accounts),
        _FakeCollection(products),
        _FakeCollection([]),
    ]

    # 2. Ejecución real en 3 lotes de 100, 100, 50
    res = await run_migration(
        origin_id="b1",
        destination_id="b2",
        batch_size=100,
        dry_run=False,
    )
    assert res["batches"] == 3
    assert res["transfers"] == ["TR-1", "TR-2", "TR-3"]
    assert fake_tm.regis_outgoing_transfer.await_count == 3
    assert fake_tm.regis_incoming_transfer.await_count == 3
    sent_sizes = [
        len(call.args[0].items)
        for call in fake_tm.regis_outgoing_transfer.await_args_list
    ]
    assert sent_sizes == [100, 100, 50]
