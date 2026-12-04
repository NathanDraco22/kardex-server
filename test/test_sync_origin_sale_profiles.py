import importlib.util
from pathlib import Path

_SCRIPT_PATH = (
    Path(__file__).resolve().parent.parent / "tools" / "sync_origin_sale_profiles.py"
)
_SPEC = importlib.util.spec_from_file_location(
    "sync_origin_sale_profiles", _SCRIPT_PATH
)
assert _SPEC is not None and _SPEC.loader is not None
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)

build_missing_origin_profiles = _MODULE.build_missing_origin_profiles
chunk_items = _MODULE.chunk_items
select_source_profile = _MODULE.select_source_profile


def test_build_missing_origin_profiles_respects_existing_and_copies_missing():
    origin_id = "branch-origin"
    other_profiles = [
        {
            "branchId": "branch-2",
            "productId": "prod-existing",
            "salePrice": 999,
            "salePrice2": 888,
            "updatedAt": 2000,
        },
        {
            "branchId": "branch-2",
            "productId": "prod-missing",
            "salePrice": 1500,
            "salePrice2": 1400,
            "salePrice3": 1300,
            "salePrice4": 1200,
            "salePrice5": 1100,
            "salePrice6": 1000,
            "discounts": [
                {
                    "name": "Promo",
                    "percentValue": 10,
                    "autoApply": True,
                    "isActive": True,
                }
            ],
            "updatedAt": 1000,
        },
    ]
    products_map = {
        "prod-existing": {"id": "prod-existing", "name": "Existente", "isDeleted": False},
        "prod-missing": {"id": "prod-missing", "name": "Faltante", "isDeleted": False},
    }

    to_insert, skipped = build_missing_origin_profiles(
        origin_id=origin_id,
        other_profiles=other_profiles,
        existing_origin_product_ids={"prod-existing"},
        products_map=products_map,
        now_ms=5555,
    )

    assert skipped == []
    assert len(to_insert) == 1
    created = to_insert[0]
    assert created["branchId"] == origin_id
    assert created["productId"] == "prod-missing"
    assert created["salePrice"] == 1500
    assert created["salePrice2"] == 1400
    assert created["salePrice3"] == 1300
    assert created["salePrice4"] == 1200
    assert created["salePrice5"] == 1100
    assert created["salePrice6"] == 1000
    assert created["updatedAt"] == 5555
    assert len(created["discounts"]) == 1
    assert created["discounts"][0]["name"] == "Promo"


def test_build_missing_origin_profiles_skips_deleted_and_missing_products():
    other_profiles = [
        {"branchId": "branch-2", "productId": "prod-deleted", "salePrice": 500},
        {"branchId": "branch-2", "productId": "prod-ghost", "salePrice": 600},
    ]
    products_map = {
        "prod-deleted": {"id": "prod-deleted", "name": "Eliminado", "isDeleted": True},
    }

    to_insert, skipped = build_missing_origin_profiles(
        origin_id="branch-origin",
        other_profiles=other_profiles,
        existing_origin_product_ids=set(),
        products_map=products_map,
        now_ms=1234,
        include_deleted=False,
    )

    assert to_insert == []
    assert skipped == [
        {"productId": "prod-deleted", "name": "Eliminado", "reason": "deleted_product"},
        {"productId": "prod-ghost", "reason": "missing_product"},
    ]

    to_insert_with_deleted, skipped_with_deleted = build_missing_origin_profiles(
        origin_id="branch-origin",
        other_profiles=other_profiles,
        existing_origin_product_ids=set(),
        products_map=products_map,
        now_ms=1234,
        include_deleted=True,
    )
    assert len(to_insert_with_deleted) == 1
    assert to_insert_with_deleted[0]["productId"] == "prod-deleted"
    assert skipped_with_deleted == [{"productId": "prod-ghost", "reason": "missing_product"}]


def test_select_source_profile_deterministic_priority():
    candidates = [
        {"branchId": "branch-b", "salePrice": 0, "updatedAt": 9000},
        {"branchId": "branch-c", "salePrice": 1000, "updatedAt": 5000},
        {"branchId": "branch-a", "salePrice": 1200, "updatedAt": 7000},
    ]

    chosen = select_source_profile(candidates)
    assert chosen["branchId"] == "branch-a"

    chosen_explicit = select_source_profile(
        candidates, source_ids=["branch-b", "branch-c"]
    )
    assert chosen_explicit["branchId"] == "branch-b"


def test_chunk_items():
    assert chunk_items([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]
