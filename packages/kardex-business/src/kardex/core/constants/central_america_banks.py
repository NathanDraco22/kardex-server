from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BankCatalogEntry:
    """Entrada inmutable del catálogo de bancos de Centroamérica."""

    code: str
    countryCode: str
    countryName: str
    name: str
    shortName: str
    iconAsset: str | None = None


_ICON_ASSET_BY_CODE: dict[str, str] = {
    # atlantida.png
    "HN_ATLANTIDA": "assets/images/banks/atlantida.png",
    "SV_ATLANTIDA": "assets/images/banks/atlantida.png",
    "NI_ATLANTIDA": "assets/images/banks/atlantida.png",
    "GT_ATLANTIDA": "assets/images/banks/atlantida.png",
    "PA_ATLANTIDA": "assets/images/banks/atlantida.png",
    # avanz.png
    "NI_AVANZ": "assets/images/banks/avanz.png",
    # bac.png
    "HN_BAC": "assets/images/banks/bac.png",
    "SV_BAC": "assets/images/banks/bac.png",
    "GT_BAC": "assets/images/banks/bac.png",
    "NI_BAC": "assets/images/banks/bac.png",
    "CR_BAC": "assets/images/banks/bac.png",
    "PA_BAC": "assets/images/banks/bac.png",
    # bam.png
    "GT_BAM": "assets/images/banks/bam.png",
    # banco_agricola.png
    "SV_AGRICOLA": "assets/images/banks/banco_agricola.png",
    # banco_azul.png
    "SV_AZUL": "assets/images/banks/banco_azul.png",
    # banco_de_occidente.png
    "HN_OCCIDENTE": "assets/images/banks/banco_de_occidente.png",
    # banco_general.png
    "CR_GENERAL": "assets/images/banks/banco_general.png",
    "PA_GENERAL": "assets/images/banks/banco_general.png",
    # banco_hipotecario.png
    "SV_HIPOTECARIO": "assets/images/banks/banco_hipotecario.png",
    # banco_popular.png
    "HN_POPULAR": "assets/images/banks/banco_popular.png",
    "CR_POPULAR": "assets/images/banks/banco_popular.png",
    # banistmo.png
    "PA_BANISTMO": "assets/images/banks/banistmo.png",
    # banpais.png
    "HN_BANPAIS": "assets/images/banks/banpais.png",
    # banpro.png
    "NI_BANPRO": "assets/images/banks/banpro.png",
    # banrural.png
    "HN_BANRURAL": "assets/images/banks/banrural.png",
    "GT_BANRURAL": "assets/images/banks/banrural.png",
    # bantrab.png
    "HN_BANTRAB": "assets/images/banks/bantrab.png",
    "GT_BANTRAB": "assets/images/banks/bantrab.png",
    # bcr_costa_rica.png
    "CR_BCR": "assets/images/banks/bcr_costa_rica.png",
    # bdf.png
    "NI_BDF": "assets/images/banks/bdf.png",
    # bi.png
    "GT_INDUSTRIAL": "assets/images/banks/bi.png",
    "SV_INDUSTRIAL": "assets/images/banks/bi.png",
    "HN_INDUSTRIAL": "assets/images/banks/bi.png",
    "PA_INDUSTRIAL": "assets/images/banks/bi.png",
    # bn_costa_rica.png
    "CR_BNCR": "assets/images/banks/bn_costa_rica.png",
    # cuscatlan.png
    "HN_CUSCATLAN": "assets/images/banks/cuscatlan.png",
    "SV_CUSCATLAN": "assets/images/banks/cuscatlan.png",
    "GT_CUSCATLAN": "assets/images/banks/cuscatlan.png",
    # davivienda.png
    "HN_DAVIVIENDA": "assets/images/banks/davivienda.png",
    "SV_DAVIVIENDA": "assets/images/banks/davivienda.png",
    "CR_DAVIVIENDA": "assets/images/banks/davivienda.png",
    "PA_DAVIVIENDA": "assets/images/banks/davivienda.png",
    # ficohsa.png
    "HN_FICOHSA": "assets/images/banks/ficohsa.png",
    "GT_FICOHSA": "assets/images/banks/ficohsa.png",
    "NI_FICOHSA": "assets/images/banks/ficohsa.png",
    "PA_FICOHSA": "assets/images/banks/ficohsa.png",
    # gt_continental.png
    "GT_GYT": "assets/images/banks/gt_continental.png",
    "SV_GYT": "assets/images/banks/gt_continental.png",
    "CR_GYT": "assets/images/banks/gt_continental.png",
    "PA_GYT": "assets/images/banks/gt_continental.png",
    # lafise.png
    "HN_LAFISE": "assets/images/banks/lafise.png",
    "NI_LAFISE": "assets/images/banks/lafise.png",
    "CR_LAFISE": "assets/images/banks/lafise.png",
    "PA_LAFISE": "assets/images/banks/lafise.png",
    "GT_LAFISE": "assets/images/banks/lafise.png",
    # promerica.png
    "HN_PROMERICA": "assets/images/banks/promerica.png",
    "SV_PROMERICA": "assets/images/banks/promerica.png",
    "GT_PROMERICA": "assets/images/banks/promerica.png",
    "CR_PROMERICA": "assets/images/banks/promerica.png",
    "NI_PROMERICA": "assets/images/banks/promerica.png",
    "PA_PROMERICA": "assets/images/banks/promerica.png",
}


def _bank(
    code: str,
    country_code: str,
    country_name: str,
    name: str,
    short_name: str,
) -> BankCatalogEntry:
    return BankCatalogEntry(
        code=code,
        countryCode=country_code,
        countryName=country_name,
        name=name,
        shortName=short_name,
        iconAsset=_ICON_ASSET_BY_CODE.get(code),
    )


CENTRAL_AMERICA_BANKS: tuple[BankCatalogEntry, ...] = (
    # Honduras (HN)
    _bank("HN_ATLANTIDA", "HN", "Honduras", "Banco Atlántida", "Banco Atlántida"),
    _bank("HN_BAC", "HN", "Honduras", "BAC Credomatic Honduras", "BAC Credomatic"),
    _bank("HN_FICOHSA", "HN", "Honduras", "Banco Ficohsa", "Ficohsa"),
    _bank("HN_OCCIDENTE", "HN", "Honduras", "Banco de Occidente", "Banco de Occidente"),
    _bank("HN_BANPAIS", "HN", "Honduras", "Banco del País (Banpaís)", "Banpaís"),
    _bank("HN_DAVIVIENDA", "HN", "Honduras", "Banco Davivienda Honduras", "Davivienda"),
    _bank("HN_LAFISE", "HN", "Honduras", "Banco LAFISE Honduras", "LAFISE"),
    _bank("HN_PROMERICA", "HN", "Honduras", "Banco Promerica Honduras", "Promerica"),
    _bank("HN_BANRURAL", "HN", "Honduras", "Banrural Honduras", "Banrural"),
    _bank("HN_FICENSA", "HN", "Honduras", "Banco Ficensa", "Ficensa"),
    _bank("HN_BANHCAFE", "HN", "Honduras", "Banco Hondureño del Café (Banhcafé)", "Banhcafé"),
    _bank("HN_BANTRAB", "HN", "Honduras", "Banco de los Trabajadores (Bantrab)", "Bantrab"),
    _bank("HN_POPULAR", "HN", "Honduras", "Banco Popular", "Banco Popular"),
    _bank("HN_CUSCATLAN", "HN", "Honduras", "Banco Cuscatlán Honduras", "Cuscatlán"),
    _bank("HN_AZTECA", "HN", "Honduras", "Banco Azteca Honduras", "Banco Azteca"),
    _bank("HN_INDUSTRIAL", "HN", "Honduras", "Banco Industrial Honduras", "Banco Industrial"),
    # El Salvador (SV)
    _bank("SV_AGRICOLA", "SV", "El Salvador", "Banco Agrícola", "Banco Agrícola"),
    _bank("SV_CUSCATLAN", "SV", "El Salvador", "Banco Cuscatlán", "Cuscatlán"),
    _bank("SV_BAC", "SV", "El Salvador", "BAC Credomatic El Salvador", "BAC Credomatic"),
    _bank("SV_DAVIVIENDA", "SV", "El Salvador", "Banco Davivienda Salvadoreño", "Davivienda"),
    _bank("SV_PROMERICA", "SV", "El Salvador", "Banco Promerica El Salvador", "Promerica"),
    _bank("SV_HIPOTECARIO", "SV", "El Salvador", "Banco Hipotecario de El Salvador", "Banco Hipotecario"),
    _bank("SV_BFA", "SV", "El Salvador", "Banco de Fomento Agropecuario (BFA)", "BFA"),
    _bank("SV_INDUSTRIAL", "SV", "El Salvador", "Banco Industrial El Salvador", "Banco Industrial"),
    _bank("SV_ABANK", "SV", "El Salvador", "ABANK", "ABANK"),
    _bank("SV_ATLANTIDA", "SV", "El Salvador", "Banco Atlántida El Salvador", "Banco Atlántida"),
    _bank("SV_AZUL", "SV", "El Salvador", "Banco Azul", "Banco Azul"),
    _bank("SV_AZTECA", "SV", "El Salvador", "Banco Azteca El Salvador", "Banco Azteca"),
    _bank("SV_FEDECREDITO", "SV", "El Salvador", "Sistema Fedecrédito", "Fedecrédito"),
    _bank("SV_GYT", "SV", "El Salvador", "Banco G&T Continental El Salvador", "G&T Continental"),
    # Guatemala (GT)
    _bank("GT_INDUSTRIAL", "GT", "Guatemala", "Banco Industrial (BI)", "Banco Industrial"),
    _bank("GT_BANRURAL", "GT", "Guatemala", "Banco de Desarrollo Rural (Banrural)", "Banrural"),
    _bank("GT_GYT", "GT", "Guatemala", "Banco G&T Continental", "G&T Continental"),
    _bank("GT_BAM", "GT", "Guatemala", "Banco Agromercantil (BAM)", "BAM"),
    _bank("GT_BAC", "GT", "Guatemala", "BAC Credomatic Guatemala", "BAC Credomatic"),
    _bank("GT_BANTRAB", "GT", "Guatemala", "Banco de los Trabajadores (Bantrab)", "Bantrab"),
    _bank("GT_PROMERICA", "GT", "Guatemala", "Banco Promerica Guatemala", "Promerica"),
    _bank("GT_FICOHSA", "GT", "Guatemala", "Banco Ficohsa Guatemala", "Ficohsa"),
    _bank("GT_INTERBANCO", "GT", "Guatemala", "InterBanco", "InterBanco"),
    _bank("GT_INMOBILIARIO", "GT", "Guatemala", "Banco Inmobiliario", "Banco Inmobiliario"),
    _bank("GT_CHN", "GT", "Guatemala", "Crédito Hipotecario Nacional (CHN)", "CHN"),
    _bank("GT_VIVIBANCO", "GT", "Guatemala", "Vivibanco", "Vivibanco"),
    _bank("GT_AZTECA", "GT", "Guatemala", "Banco Azteca Guatemala", "Banco Azteca"),
    _bank("GT_NEXA", "GT", "Guatemala", "Nexa Banco", "Nexa"),
    _bank("GT_LAFISE", "GT", "Guatemala", "Banco LAFISE Guatemala", "LAFISE"),
    _bank("GT_CUSCATLAN", "GT", "Guatemala", "Banco Cuscatlán Guatemala", "Cuscatlán"),
    _bank("GT_ATLANTIDA", "GT", "Guatemala", "Banco Atlántida Guatemala", "Banco Atlántida"),
    # Nicaragua (NI)
    _bank("NI_LAFISE", "NI", "Nicaragua", "Banco LAFISE Bancentro", "LAFISE Bancentro"),
    _bank("NI_BAC", "NI", "Nicaragua", "BAC Credomatic Nicaragua", "BAC Credomatic"),
    _bank("NI_BANPRO", "NI", "Nicaragua", "Banco de la Producción (Banpro)", "Banpro"),
    _bank("NI_BDF", "NI", "Nicaragua", "Banco de Finanzas (BDF)", "BDF"),
    _bank("NI_FICOHSA", "NI", "Nicaragua", "Banco Ficohsa Nicaragua", "Ficohsa"),
    _bank("NI_AVANZ", "NI", "Nicaragua", "Banco Avanz", "Avanz"),
    _bank("NI_ATLANTIDA", "NI", "Nicaragua", "Banco Atlántida Nicaragua", "Banco Atlántida"),
    _bank("NI_PROMERICA", "NI", "Nicaragua", "Banco Promerica Nicaragua", "Promerica"),
    # Costa Rica (CR)
    _bank("CR_BNCR", "CR", "Costa Rica", "Banco Nacional de Costa Rica (BN)", "Banco Nacional"),
    _bank("CR_BCR", "CR", "Costa Rica", "Banco de Costa Rica (BCR)", "BCR"),
    _bank("CR_POPULAR", "CR", "Costa Rica", "Banco Popular y de Desarrollo Comunal", "Banco Popular"),
    _bank("CR_BAC", "CR", "Costa Rica", "BAC Credomatic Costa Rica", "BAC Credomatic"),
    _bank("CR_DAVIVIENDA", "CR", "Costa Rica", "Banco Davivienda Costa Rica", "Davivienda"),
    _bank("CR_SCOTIABANK", "CR", "Costa Rica", "Scotiabank Costa Rica", "Scotiabank"),
    _bank("CR_PROMERICA", "CR", "Costa Rica", "Banco Promerica Costa Rica", "Promerica"),
    _bank("CR_LAFISE", "CR", "Costa Rica", "Banco LAFISE Costa Rica", "LAFISE"),
    _bank("CR_BCT", "CR", "Costa Rica", "Banco BCT", "BCT"),
    _bank("CR_IMPROSA", "CR", "Costa Rica", "Banco Improsa", "Improsa"),
    _bank("CR_GENERAL", "CR", "Costa Rica", "Banco General Costa Rica", "Banco General"),
    _bank("CR_PRIVAL", "CR", "Costa Rica", "Prival Bank Costa Rica", "Prival"),
    _bank("CR_GYT", "CR", "Costa Rica", "Banco G&T Continental Costa Rica", "G&T Continental"),
    # Panamá (PA)
    _bank("PA_GENERAL", "PA", "Panamá", "Banco General", "Banco General"),
    _bank("PA_NACIONAL", "PA", "Panamá", "Banco Nacional de Panamá (Banconal)", "Banco Nacional"),
    _bank("PA_CAJA_AHORROS", "PA", "Panamá", "Caja de Ahorros", "Caja de Ahorros"),
    _bank("PA_BANISTMO", "PA", "Panamá", "Banistmo", "Banistmo"),
    _bank("PA_BAC", "PA", "Panamá", "BAC Credomatic Panamá", "BAC Credomatic"),
    _bank("PA_GLOBAL", "PA", "Panamá", "Global Bank", "Global Bank"),
    _bank("PA_MULTIBANK", "PA", "Panamá", "Multibank", "Multibank"),
    _bank("PA_CREDICORP", "PA", "Panamá", "Credicorp Bank", "Credicorp"),
    _bank("PA_SCOTIABANK", "PA", "Panamá", "Scotiabank Panamá", "Scotiabank"),
    _bank("PA_STGEORGES", "PA", "Panamá", "St. Georges Bank", "St. Georges Bank"),
    _bank("PA_LAFISE", "PA", "Panamá", "Banco LAFISE Panamá", "LAFISE"),
    _bank("PA_FICOHSA", "PA", "Panamá", "Banco Ficohsa Panamá", "Ficohsa"),
    _bank("PA_TOWERBANK", "PA", "Panamá", "Towerbank", "Towerbank"),
    _bank("PA_BCT", "PA", "Panamá", "BCT Bank International", "BCT"),
    _bank("PA_INDUSTRIAL", "PA", "Panamá", "Banco Industrial Panamá", "Banco Industrial"),
    _bank("PA_PROMERICA", "PA", "Panamá", "Banco Promerica Panamá", "Promerica"),
    _bank("PA_ATLANTIDA", "PA", "Panamá", "Banco Atlántida Panamá", "Banco Atlántida"),
    _bank("PA_DAVIVIENDA", "PA", "Panamá", "Banco Davivienda Panamá", "Davivienda"),
    _bank("PA_GYT", "PA", "Panamá", "Banco G&T Continental Panamá", "G&T Continental"),
    # Genérico / Personalizado (OTHER)
    BankCatalogEntry("OTHER", "", "Otro", "Otro Banco / Cooperativa", "Otro", None),
)

_BANKS_BY_CODE: dict[str, BankCatalogEntry] = {
    entry.code: entry for entry in CENTRAL_AMERICA_BANKS
}

COUNTRY_BANK_PRESETS: dict[str, tuple[str, ...]] = {
    "GT": (
        "GT_BAC",
        "GT_INDUSTRIAL",
        "GT_FICOHSA",
        "GT_LAFISE",
        "GT_PROMERICA",
        "GT_CUSCATLAN",
        "GT_ATLANTIDA",
        "GT_BANRURAL",
        "GT_GYT",
        "GT_BAM",
        "GT_BANTRAB",
    ),
    "SV": (
        "SV_BAC",
        "SV_INDUSTRIAL",
        "SV_PROMERICA",
        "SV_CUSCATLAN",
        "SV_ATLANTIDA",
        "SV_DAVIVIENDA",
        "SV_GYT",
        "SV_AGRICOLA",
        "SV_HIPOTECARIO",
        "SV_AZUL",
    ),
    "HN": (
        "HN_BAC",
        "HN_INDUSTRIAL",
        "HN_FICOHSA",
        "HN_LAFISE",
        "HN_PROMERICA",
        "HN_CUSCATLAN",
        "HN_ATLANTIDA",
        "HN_DAVIVIENDA",
        "HN_BANRURAL",
        "HN_OCCIDENTE",
        "HN_BANPAIS",
    ),
    "NI": (
        "NI_BAC",
        "NI_FICOHSA",
        "NI_LAFISE",
        "NI_PROMERICA",
        "NI_ATLANTIDA",
        "NI_BANPRO",
        "NI_BDF",
        "NI_AVANZ",
    ),
    "CR": (
        "CR_BAC",
        "CR_LAFISE",
        "CR_PROMERICA",
        "CR_DAVIVIENDA",
        "CR_GYT",
        "CR_BNCR",
        "CR_BCR",
        "CR_POPULAR",
        "CR_GENERAL",
    ),
    "PA": (
        "PA_BAC",
        "PA_INDUSTRIAL",
        "PA_FICOHSA",
        "PA_LAFISE",
        "PA_PROMERICA",
        "PA_ATLANTIDA",
        "PA_DAVIVIENDA",
        "PA_GYT",
        "PA_GENERAL",
        "PA_BANISTMO",
    ),
}


def get_bank_by_code(code: str) -> BankCatalogEntry | None:
    """Obtiene una entrada del catálogo por su código (ej. 'HN_BAC', 'OTHER')."""
    if not code:
        return None
    return _BANKS_BY_CODE.get(code.strip().upper())


def get_banks_by_country(
    country_code: str,
    *,
    include_other: bool = False,
) -> list[BankCatalogEntry]:
    """Filtra el catálogo por código de país (ej. 'HN', 'SV', 'GT', 'NI', 'CR', 'PA')."""
    normalized = country_code.strip().upper()
    if not normalized:
        return []
    banks = [
        entry
        for entry in CENTRAL_AMERICA_BANKS
        if entry.countryCode == normalized
    ]
    if include_other and normalized != "OTHER":
        other = _BANKS_BY_CODE.get("OTHER")
        if other is not None:
            banks.append(other)
    return banks


def get_preset_banks_by_country(country_code: str) -> list[BankCatalogEntry]:
    """Retorna la lista ordenada de bancos recomendados (preset) para un país."""
    normalized = country_code.strip().upper()
    preset_codes = COUNTRY_BANK_PRESETS.get(normalized, ())
    return [
        _BANKS_BY_CODE[code]
        for code in preset_codes
        if code in _BANKS_BY_CODE
    ]
