from unittest.mock import AsyncMock, patch

import pytest

from kardex.core.default_values.create_default_unit_scales import (
    DEFAULT_UNIT_SCALE_IDS,
    build_pack_scale,
    create_default_unit_scales,
    default_unit_scales,
)
from kardex.services.mongo_collections.v1 import UnitScalesCollection


def test_every_default_scale_has_a_fixed_and_unique_id() -> None:
    names = [scale.name for scale in default_unit_scales]

    assert len(names) == len(set(names))
    assert set(names) == set(DEFAULT_UNIT_SCALE_IDS)

    ids = list(DEFAULT_UNIT_SCALE_IDS.values())
    assert len(ids) == len(set(ids))
    assert all(scale_id.startswith("UNIT_SCALE_") for scale_id in ids)


def test_pack_default_scales_sell_by_unit_first() -> None:
    pack_scales = [
        scale for scale in default_unit_scales if scale.scaleType == "pack"
    ]

    assert len(pack_scales) == 9
    for scale in pack_scales:
        assert scale.baseUnit == "Unidad"
        assert scale.defaultUnitIndex == 0
        assert scale.wholesaleUnitIndex == len(scale.units)
        assert scale.priceUnitFactor == 1
        assert scale.showBasicUnit is True
        assert scale.units[-1].conversionFactor > 1


def test_pack_caja_x12_shape_and_fixed_id() -> None:
    by_name = {scale.name: scale for scale in default_unit_scales}
    scale = by_name["Caja x12 - Unidad"]

    assert scale.scaleType == "pack"
    assert scale.baseUnit == "Unidad"
    assert [(unit.name, unit.conversionFactor) for unit in scale.units] == [
        ("1/2 Caja x12 (6 u)", 6),
        ("Caja x12 (12 u)", 12),
    ]
    assert DEFAULT_UNIT_SCALE_IDS["Caja x12 - Unidad"] == (
        "UNIT_SCALE_CAJA_X12_UNIDAD"
    )


def test_fraction_pack_scales_keep_their_fixed_ids() -> None:
    expected_ids = {
        "Caja x10 - Fracción": "UNIT_SCALE_CAJA_X10_FRACCION",
        "Caja x12 - Fracción": "UNIT_SCALE_CAJA_X12_FRACCION",
        "Caja x20 - Fracción": "UNIT_SCALE_CAJA_X20_FRACCION",
        "Caja x24 - Fracción": "UNIT_SCALE_CAJA_X24_FRACCION",
        "Caja x30 - Fracción": "UNIT_SCALE_CAJA_X30_FRACCION",
        "Caja x50 - Fracción": "UNIT_SCALE_CAJA_X50_FRACCION",
        "Caja x60 - Fracción": "UNIT_SCALE_CAJA_X60_FRACCION",
        "Caja x100 - Fracción": "UNIT_SCALE_CAJA_X100_FRACCION",
        "Docena - Fracción": "UNIT_SCALE_DOCENA_FRACCION",
    }

    by_name = {scale.name: scale for scale in default_unit_scales}
    for name, expected_id in expected_ids.items():
        assert name in by_name
        assert DEFAULT_UNIT_SCALE_IDS[name] == expected_id


def test_build_pack_scale_omits_half_for_odd_packs() -> None:
    scale = build_pack_scale("Caja", 5)

    assert scale is not None
    assert scale.baseUnit == "Unidad"
    assert [(unit.name, unit.conversionFactor) for unit in scale.units] == [
        ("Caja x5 (5 u)", 5),
    ]
    assert scale.defaultUnitIndex == 0
    assert scale.wholesaleUnitIndex == 1


def test_build_pack_scale_rejects_single_unit_packs() -> None:
    assert build_pack_scale("Caja", 1) is None


@pytest.mark.asyncio
async def test_seed_backfills_ids_before_inserting_missing_scales() -> None:
    collection = AsyncMock()
    with patch.object(
        UnitScalesCollection,
        "get_instance",
        return_value=collection,
    ):
        await create_default_unit_scales()

    expected_ids = [
        DEFAULT_UNIT_SCALE_IDS[scale.name] for scale in default_unit_scales
    ]

    assert [
        call.args[1]
        for call in collection.sync_unit_scale_id_by_name.await_args_list
    ] == expected_ids
    assert [
        call.args[0]
        for call in collection.create_unit_scale_if_absent_by_id.await_args_list
    ] == expected_ids

    method_names = [call[0] for call in collection.method_calls]
    total = len(default_unit_scales)
    assert method_names == (
        ["delete_unit_scales_by_name_and_base_unit"]
        + ["sync_unit_scale_id_by_name"] * total
        + ["create_unit_scale_if_absent_by_id"] * total
    )

    for call, item in zip(
        collection.create_unit_scale_if_absent_by_id.await_args_list,
        default_unit_scales,
        strict=True,
    ):
        scale_id, payload = call.args
        assert payload["id"] == scale_id
        assert scale_id == DEFAULT_UNIT_SCALE_IDS[item.name]
