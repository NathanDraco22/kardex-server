from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

HondurasBuyerType = Literal["finalConsumer", "taxpayer", "exonerated"]
HondurasBuyerIdType = Literal[
    "",
    "RTN",
    "DNI",
    "PASAPORTE",
    "CARNET_RESIDENTE",
]
HondurasDocumentType = Literal["01", "06", "07"]


class HondurasEmisorProps(BaseModel):
    """Propiedades del emisor para el régimen fiscal Honduras SAR."""

    legalName: str = ""
    commercialName: str = ""
    rtn: str = ""
    headquartersAddress: str = ""
    email: str = ""
    phone: str = ""
    defaultTaxRate: float = 15.0
    lowRangeAlertThreshold: int = 50
    expiringDaysAlertThreshold: int = 15


class HondurasSarProps(BaseModel):
    """Propiedades fiscales SAR asociadas a un documento emitido."""

    cai: str = ""
    authorizedRangeStart: str = ""
    authorizedRangeEnd: str = ""
    emissionDeadline: str = ""
    buyerType: HondurasBuyerType = "finalConsumer"
    buyerIdType: HondurasBuyerIdType = ""
    buyerIdNumber: str = ""
    exemptPurchaseOrderNumber: str = ""
    exoneratedRegistryNumber: str = ""
    sagRegistryNumber: str = ""
    sourceInvoiceFiscalNumber: str | None = None
    sourceInvoiceCai: str | None = None
    sourceInvoiceDate: int | None = None
    creditNoteReason: str | None = None


class HondurasClientFiscalProps(BaseModel):
    """Propiedades fiscales SAR almacenadas en un cliente."""

    buyerType: HondurasBuyerType = "finalConsumer"
    idType: HondurasBuyerIdType = ""
    exoneratedRegistryNumber: str = ""
    sagRegistryNumber: str = ""


def format_honduras_fiscal_number(
    establishment_code: str,
    emission_point_code: str,
    document_type: str,
    sequence: int,
) -> str:
    """Formatea un número fiscal SAR Honduras: EEE-PPP-TT-SSSSSSSS."""
    return (
        f"{int(establishment_code):03d}-"
        f"{int(emission_point_code):03d}-"
        f"{int(document_type):02d}-"
        f"{sequence:08d}"
    )
