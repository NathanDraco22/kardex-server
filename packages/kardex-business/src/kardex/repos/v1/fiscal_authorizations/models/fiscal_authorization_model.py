from typing import Literal

from pydantic import BaseModel, Field

from kardex.core.policies.fiscal.honduras_sar_models import HondurasDocumentType

FiscalAuthorizationStatus = Literal[
    "active", "next", "exhausted", "expired", "suspended"
]


class BaseFiscalAuthorization(BaseModel):
    branchId: str
    documentType: HondurasDocumentType = "01"
    cai: str
    establishmentCode: str
    emissionPointCode: str
    rangeStart: int = Field(ge=1)
    rangeEnd: int = Field(ge=1)
    currentSequence: int = Field(default=0, ge=0)
    emissionDeadline: str
    status: FiscalAuthorizationStatus = "next"
    lastReconciledAt: int | None = None
    reconciliationNote: str | None = None


class CreateFiscalAuthorization(BaseModel):
    branchId: str
    documentType: HondurasDocumentType = "01"
    cai: str
    establishmentCode: str
    emissionPointCode: str
    rangeStart: int = Field(ge=1)
    rangeEnd: int = Field(ge=1)
    emissionDeadline: str
    activateImmediately: bool = False


class FiscalAuthorizationInDb(BaseFiscalAuthorization):
    id: str
    createdAt: int
    updatedAt: int | None = None


class ReconcileSequenceRequest(BaseModel):
    lastUsedSequence: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=256)


class UnusedRangeReport(BaseModel):
    authorizationId: str
    cai: str
    branchId: str
    documentType: str
    unusedStart: int
    unusedEnd: int
    unusedCount: int
    unusedStartFormatted: str | None = None
    unusedEndFormatted: str | None = None
    sarNoticeDeadlineHint: str
