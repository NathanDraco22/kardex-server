from kardex.repos.v1.unit_scales import CreateUnitScale, UnitScaleInDb
from kardex.repos.v1.products.models.product_model import ExtraUnit
from kardex.services.mongo_collections.v1 import UnitScalesCollection
from kardex.tools import TimeTools

# Escalas viejas (base gramo/mililitro/centímetro/segundo). Se eliminan de las
# semillas porque la unidad base ahora es la fracción comercial mínima. Solo se
# borran si coinciden nombre y base, para no eliminar escalas personalizadas.
OLD_DEFAULT_SCALES: list[tuple[str, str]] = [
    ("Peso", "Gramo"),
    ("Volumen", "Mililitro"),
    ("Longitud", "Centímetro"),
    ("Tiempo", "Segundo"),
]

# IDs fijos de las semillas. No cambiar: tests, migraciones y un futuro
# `product.unitScaleId` pueden referenciar estos identificadores.
DEFAULT_UNIT_SCALE_IDS: dict[str, str] = {
    "Libra": "UNIT_SCALE_LIBRA",
    "Libra (Decimal)": "UNIT_SCALE_LIBRA_DECIMAL",
    "Kilo": "UNIT_SCALE_KILO",
    "Kilo (Decimal)": "UNIT_SCALE_KILO_DECIMAL",
    "Litro": "UNIT_SCALE_LITRO",
    "Litro (Decimal)": "UNIT_SCALE_LITRO_DECIMAL",
    "Metro": "UNIT_SCALE_METRO",
    "Metro (Decimal)": "UNIT_SCALE_METRO_DECIMAL",
    "Caja x10 - Fracción": "UNIT_SCALE_CAJA_X10_FRACCION",
    "Caja x12 - Fracción": "UNIT_SCALE_CAJA_X12_FRACCION",
    "Caja x20 - Fracción": "UNIT_SCALE_CAJA_X20_FRACCION",
    "Caja x24 - Fracción": "UNIT_SCALE_CAJA_X24_FRACCION",
    "Caja x30 - Fracción": "UNIT_SCALE_CAJA_X30_FRACCION",
    "Caja x50 - Fracción": "UNIT_SCALE_CAJA_X50_FRACCION",
    "Caja x60 - Fracción": "UNIT_SCALE_CAJA_X60_FRACCION",
    "Caja x100 - Fracción": "UNIT_SCALE_CAJA_X100_FRACCION",
    "Docena - Fracción": "UNIT_SCALE_DOCENA_FRACCION",
    "Caja x10 - Unidad": "UNIT_SCALE_CAJA_X10_UNIDAD",
    "Caja x12 - Unidad": "UNIT_SCALE_CAJA_X12_UNIDAD",
    "Caja x20 - Unidad": "UNIT_SCALE_CAJA_X20_UNIDAD",
    "Caja x24 - Unidad": "UNIT_SCALE_CAJA_X24_UNIDAD",
    "Caja x30 - Unidad": "UNIT_SCALE_CAJA_X30_UNIDAD",
    "Caja x50 - Unidad": "UNIT_SCALE_CAJA_X50_UNIDAD",
    "Caja x60 - Unidad": "UNIT_SCALE_CAJA_X60_UNIDAD",
    "Caja x100 - Unidad": "UNIT_SCALE_CAJA_X100_UNIDAD",
    "Docena - Unidad": "UNIT_SCALE_DOCENA_UNIDAD",
}

PACK_PRESETS: list[tuple[str, int]] = [
    ("Caja", 10),
    ("Caja", 12),
    ("Caja", 20),
    ("Caja", 24),
    ("Caja", 30),
    ("Caja", 50),
    ("Caja", 60),
    ("Caja", 100),
    ("Docena", 12),
]


def _pack_label(pack_name: str, units_per_pack: int) -> str:
    if pack_name.strip().lower() == "docena":
        return "Docena"
    return f"{pack_name} x{units_per_pack}"


def build_fraction_pack_scale(
    pack_name: str,
    units_per_pack: int,
) -> CreateUnitScale | None:
    """Construye una escala fraccionada para un empaque de N unidades.

    - N % 4 == 0: base un cuarto del empaque (factor 4 al empaque).
    - N % 2 == 0: base media parte del empaque (factor 2 al empaque).
    - N impar: no existe una fracción exacta; se usa empaque completo o pack.
    """
    if units_per_pack <= 1:
        return None

    label = _pack_label(pack_name, units_per_pack)

    if units_per_pack % 4 == 0:
        quarter_units = units_per_pack // 4
        half_units = units_per_pack // 2

        return CreateUnitScale(
            name=f"{label} - Fracción",
            scaleType="fractionPack",
            baseUnit=f"1/4 {label} ({quarter_units} u)",
            units=[
                ExtraUnit(
                    name=f"1/2 {label} ({half_units} u)",
                    conversionFactor=2,
                ),
                ExtraUnit(
                    name=f"{label} ({units_per_pack} u)",
                    conversionFactor=4,
                ),
            ],
            defaultUnitIndex=2,
            wholesaleUnitIndex=2,
        )

    if units_per_pack % 2 == 0:
        half_units = units_per_pack // 2

        return CreateUnitScale(
            name=f"{label} - Fracción",
            scaleType="fractionPack",
            baseUnit=f"1/2 {label} ({half_units} u)",
            units=[
                ExtraUnit(
                    name=f"{label} ({units_per_pack} u)",
                    conversionFactor=2,
                ),
            ],
            defaultUnitIndex=1,
            wholesaleUnitIndex=1,
        )

    return None


def build_pack_scale(
    pack_name: str,
    units_per_pack: int,
) -> CreateUnitScale | None:
    """Construye una escala de empaque con venta por unidad.

    - La base es `Unidad` para poder facturar unidades sueltas.
    - Si el empaque es par se agrega la media parte.
    - Siempre se agrega el empaque completo.
    - `defaultUnitIndex = 0`: el POS muestra y factura por unidad primero.
    """
    if units_per_pack <= 1:
        return None

    label = _pack_label(pack_name, units_per_pack)
    half_factor = units_per_pack // 2
    units: list[ExtraUnit] = []
    if units_per_pack % 2 == 0 and half_factor > 1:
        units.append(
            ExtraUnit(
                name=f"1/2 {label} ({half_factor} u)",
                conversionFactor=half_factor,
            )
        )
    units.append(
        ExtraUnit(
            name=f"{label} ({units_per_pack} u)",
            conversionFactor=units_per_pack,
        )
    )

    return CreateUnitScale(
        name=f"{label} - Unidad",
        scaleType="pack",
        baseUnit="Unidad",
        units=units,
        defaultUnitIndex=0,
        wholesaleUnitIndex=len(units),
        priceUnitFactor=1,
        showBasicUnit=True,
    )


# Escalas continuas:
# - Versión en cuartos (1/4, priceUnitFactor=1): múltiplos de 0.25.
# - Versión "(Decimal)" (0.01, priceUnitFactor=100): fracciones arbitrarias de
#   hasta 2 decimales (0.1, 0.25, 1.35...) con precio/costo por unidad principal.
default_unit_scales: list[CreateUnitScale] = [
    CreateUnitScale(
        name="Libra",
        scaleType="weight",
        baseUnit="1/4 Libra",
        units=[
            ExtraUnit(name="Libra", conversionFactor=4),
            ExtraUnit(name="Arroba (25 lb)", conversionFactor=100),
            ExtraUnit(name="Quintal (100 lb)", conversionFactor=400),
        ],
        defaultUnitIndex=1,
        wholesaleUnitIndex=3,
        showBasicUnit=False,
    ),
    CreateUnitScale(
        name="Libra (Decimal)",
        scaleType="weight",
        baseUnit="0.01 Libra",
        units=[
            ExtraUnit(name="Libra", conversionFactor=100),
            ExtraUnit(name="Arroba (25 lb)", conversionFactor=2500),
            ExtraUnit(name="Quintal (100 lb)", conversionFactor=10000),
        ],
        defaultUnitIndex=1,
        wholesaleUnitIndex=3,
        priceUnitFactor=100,
        showBasicUnit=False,
    ),
    CreateUnitScale(
        name="Kilo",
        scaleType="weight",
        baseUnit="1/4 Kilo",
        units=[
            ExtraUnit(name="Kilo", conversionFactor=4),
            ExtraUnit(name="Saco 25 kg", conversionFactor=100),
            ExtraUnit(name="Saco 50 kg", conversionFactor=200),
        ],
        defaultUnitIndex=1,
        wholesaleUnitIndex=3,
        showBasicUnit=False,
    ),
    CreateUnitScale(
        name="Kilo (Decimal)",
        scaleType="weight",
        baseUnit="0.01 Kilo",
        units=[
            ExtraUnit(name="Kilo", conversionFactor=100),
            ExtraUnit(name="Saco 25 kg", conversionFactor=2500),
            ExtraUnit(name="Saco 50 kg", conversionFactor=5000),
        ],
        defaultUnitIndex=1,
        wholesaleUnitIndex=3,
        priceUnitFactor=100,
        showBasicUnit=False,
    ),
    CreateUnitScale(
        name="Litro",
        scaleType="volume",
        baseUnit="1/4 Litro",
        units=[
            ExtraUnit(name="Litro", conversionFactor=4),
            ExtraUnit(name="Bidón 5 L", conversionFactor=20),
            ExtraUnit(name="Bidón 20 L", conversionFactor=80),
        ],
        defaultUnitIndex=1,
        wholesaleUnitIndex=3,
        showBasicUnit=False,
    ),
    CreateUnitScale(
        name="Litro (Decimal)",
        scaleType="volume",
        baseUnit="0.01 Litro",
        units=[
            ExtraUnit(name="Litro", conversionFactor=100),
            ExtraUnit(name="Bidón 5 L", conversionFactor=500),
            ExtraUnit(name="Bidón 20 L", conversionFactor=2000),
        ],
        defaultUnitIndex=1,
        wholesaleUnitIndex=3,
        priceUnitFactor=100,
        showBasicUnit=False,
    ),
    CreateUnitScale(
        name="Metro",
        scaleType="length",
        baseUnit="1/4 Metro",
        units=[
            ExtraUnit(name="Metro", conversionFactor=4),
            ExtraUnit(name="Rollo 50 m", conversionFactor=200),
            ExtraUnit(name="Rollo 100 m", conversionFactor=400),
        ],
        defaultUnitIndex=1,
        wholesaleUnitIndex=3,
        showBasicUnit=False,
    ),
    CreateUnitScale(
        name="Metro (Decimal)",
        scaleType="length",
        baseUnit="0.01 Metro",
        units=[
            ExtraUnit(name="Metro", conversionFactor=100),
            ExtraUnit(name="Rollo 50 m", conversionFactor=5000),
            ExtraUnit(name="Rollo 100 m", conversionFactor=10000),
        ],
        defaultUnitIndex=1,
        wholesaleUnitIndex=3,
        priceUnitFactor=100,
        showBasicUnit=False,
    ),
]

# Empaques fraccionados y su versión con venta por unidad. `time` queda
# pendiente para servicios.
for pack_name, units_per_pack in PACK_PRESETS:
    fraction_pack_scale = build_fraction_pack_scale(pack_name, units_per_pack)
    if fraction_pack_scale is not None:
        default_unit_scales.append(fraction_pack_scale)

    pack_scale = build_pack_scale(pack_name, units_per_pack)
    if pack_scale is not None:
        default_unit_scales.append(pack_scale)


def _get_default_unit_scale_id(name: str) -> str:
    scale_id = DEFAULT_UNIT_SCALE_IDS.get(name)
    if scale_id is None:
        raise RuntimeError(
            f"Falta un id fijo para la escala por defecto: {name}"
        )
    return scale_id


async def create_default_unit_scales() -> None:
    collection = UnitScalesCollection.get_instance()

    # Las escalas viejas se borran porque todavía no hay producción; si algún
    # día la hay, esta limpieza debe convertirse en una migración versionada.
    await collection.delete_unit_scales_by_name_and_base_unit(OLD_DEFAULT_SCALES)

    # TODO(id-fijo): backfill TEMPORAL por nombre. Cuando se verifique que todas
    # las instancias de producción ya tienen los IDs de DEFAULT_UNIT_SCALE_IDS
    # aplicados, eliminar esta fase y `sync_unit_scale_id_by_name`. El seed debe
    # quedar solo con la inserción por id (`create_unit_scale_if_absent_by_id`).
    #
    # Fase 1: fijar el id de las semillas que ya existen. Las bases creadas con
    # versiones anteriores tienen UUID aleatorios; solo se toca `id`, no
    # `createdAt` ni el resto del documento.
    for item in default_unit_scales:
        await collection.sync_unit_scale_id_by_name(
            item.name,
            _get_default_unit_scale_id(item.name),
        )

    # Fase 2: insertar las semillas que falten, buscando por id.
    for item in default_unit_scales:
        scale_id = _get_default_unit_scale_id(item.name)
        scale_db = UnitScaleInDb(
            id=scale_id,
            **item.model_dump(),
            createdAt=TimeTools.get_now_in_milliseconds(),
            updatedAt=None,
        )

        await collection.create_unit_scale_if_absent_by_id(
            scale_id,
            scale_db.model_dump(),
        )
