from typing import Any, Literal

from pydantic import BaseModel, Field

FiscalCountry = Literal["NONE", "HN", "SV"]
FiscalRegime = Literal["none", "hondurasSar", "elSalvadorDte"]
FiscalStatus = Literal[
    "notApplicable",
    "issued",
    "pendingContingency",
    "rejected",
    "invalidated",
]
TaxCategory = Literal["taxed", "exempt", "exonerated", "nonSubject", "zeroRate"]
ProductTaxCategory = Literal["taxed", "exempt", "nonSubject", "zeroRate"]


class FiscalTaxLine(BaseModel):
    rate: float = Field(ge=0, le=100)
    baseAmount: int = Field(default=0, ge=0)
    taxAmount: int = Field(default=0, ge=0)


class FiscalTaxBreakdown(BaseModel):
    taxLines: list[FiscalTaxLine] = Field(default_factory=list)
    exemptAmount: int = 0
    exoneratedAmount: int = 0
    nonSubjectAmount: int = 0
    zeroRateAmount: int = 0
    totalTax: int = 0
    withheldTax: int = 0
    perceivedTax: int = 0


class InvoiceFiscalData(BaseModel):
    country: str = "NONE"
    regime: str = "none"
    documentType: str = ""
    fiscalStatus: FiscalStatus = "notApplicable"
    fiscalNumber: str = ""
    currencyCode: str | None = None
    exchangeRateAtIssue: float | None = None
    taxBreakdown: FiscalTaxBreakdown = Field(default_factory=FiscalTaxBreakdown)
    props: dict[str, Any] = Field(default_factory=dict)
