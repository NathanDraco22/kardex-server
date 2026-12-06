from __future__ import annotations

from datetime import datetime
import re
from typing import Any

from kardex.core.policies.fiscal.honduras_sar_models import (
    format_honduras_fiscal_number,
)
from kardex.tools import TimeTools, UuidTool
from kardex.tools.kardex_exceptions import (
    FiscalAuthorizationConflictError,
    FiscalAuthorizationNotFound,
    FiscalValidationError,
)

from .data.fiscal_authorizations_datasource import FiscalAuthorizationsDataSource
from .models.fiscal_authorization_model import (
    CreateFiscalAuthorization,
    FiscalAuthorizationInDb,
    ReconcileSequenceRequest,
    UnusedRangeReport,
)


class FiscalAuthorizationsRepository:
    _instance: FiscalAuthorizationsRepository | None = None

    def __init__(self, ds: FiscalAuthorizationsDataSource) -> None:
        self._ds = ds

    @classmethod
    def get_instance(cls) -> FiscalAuthorizationsRepository:
        if cls._instance is None:
            cls._instance = cls(FiscalAuthorizationsDataSource())
        return cls._instance

    @staticmethod
    def _validate_three_digit_code(value: str, field_name: str) -> str:
        cleaned = value.strip()
        if not re.fullmatch(r"\d{3}", cleaned):
            raise FiscalValidationError(
                f"El campo {field_name} debe contener exactamente 3 dígitos numéricos."
            )
        return cleaned

    @staticmethod
    def _validate_emission_deadline(value: str) -> str:
        cleaned = value.strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
            raise FiscalValidationError(
                "La fecha límite de emisión debe tener formato YYYY-MM-DD."
            )
        try:
            datetime.strptime(cleaned, "%Y-%m-%d")
        except ValueError as exc:
            raise FiscalValidationError(
                "La fecha límite de emisión no es una fecha válida."
            ) from exc
        return cleaned

    async def create_authorization(
        self, data: CreateFiscalAuthorization
    ) -> FiscalAuthorizationInDb:
        cai = data.cai.strip()
        if not cai:
            raise FiscalValidationError("El CAI es obligatorio.")

        establishment_code = self._validate_three_digit_code(
            data.establishmentCode, "establishmentCode"
        )
        emission_point_code = self._validate_three_digit_code(
            data.emissionPointCode, "emissionPointCode"
        )
        emission_deadline = self._validate_emission_deadline(data.emissionDeadline)

        if data.rangeStart > data.rangeEnd:
            raise FiscalValidationError(
                "El rango inicial (rangeStart) no puede ser mayor que el rango final (rangeEnd)."
            )

        overlapping = await self._ds.find_overlapping(
            branch_id=data.branchId,
            establishment_code=establishment_code,
            emission_point_code=emission_point_code,
            document_type=data.documentType,
            range_start=data.rangeStart,
            range_end=data.rangeEnd,
        )
        if overlapping is not None:
            raise FiscalAuthorizationConflictError(
                "El rango autorizado se traslapa con otra autorización fiscal existente."
            )

        now_ms = TimeTools.get_now_in_milliseconds()
        status = "next"
        if data.activateImmediately:
            await self._ds.deactivate_active_for_branch_and_type(
                data.branchId,
                data.documentType,
                updated_at=now_ms,
            )
            status = "active"

        new_auth = FiscalAuthorizationInDb(
            id=UuidTool.generate_uuid(),
            createdAt=now_ms,
            branchId=data.branchId,
            documentType=data.documentType,
            cai=cai,
            establishmentCode=establishment_code,
            emissionPointCode=emission_point_code,
            rangeStart=data.rangeStart,
            rangeEnd=data.rangeEnd,
            currentSequence=data.rangeStart - 1,
            emissionDeadline=emission_deadline,
            status=status,
        )
        await self._ds.create(new_auth.model_dump())
        return new_auth

    async def get_all_authorizations(
        self,
        branch_id: str | None = None,
        document_type: str | None = None,
        status: str | None = None,
    ) -> list[FiscalAuthorizationInDb]:
        rows = await self._ds.fetch_all(
            branch_id=branch_id,
            document_type=document_type,
            status=status,
        )
        return [FiscalAuthorizationInDb.model_validate(row) for row in rows]

    async def activate_authorization(
        self, authorization_id: str
    ) -> FiscalAuthorizationInDb:
        existing = await self._ds.fetch_by_id(authorization_id)
        if existing is None:
            raise FiscalAuthorizationNotFound(
                "Autorización fiscal no encontrada.",
                authorization_id=authorization_id,
            )

        auth = FiscalAuthorizationInDb.model_validate(existing)
        if auth.status in ("exhausted", "expired") or auth.currentSequence >= auth.rangeEnd:
            raise FiscalValidationError(
                "No se puede activar una autorización fiscal agotada o vencida."
            )

        now_ms = TimeTools.get_now_in_milliseconds()
        await self._ds.deactivate_active_for_branch_and_type(
            auth.branchId,
            auth.documentType,
            exclude_id=authorization_id,
            updated_at=now_ms,
        )
        updated = await self._ds.update_by_id(
            authorization_id,
            {"status": "active", "updatedAt": now_ms},
        )
        if updated is None:
            raise FiscalAuthorizationNotFound(
                "Autorización fiscal no encontrada.",
                authorization_id=authorization_id,
            )
        return FiscalAuthorizationInDb.model_validate(updated)

    async def reconcile_sequence(
        self, authorization_id: str, request: ReconcileSequenceRequest
    ) -> FiscalAuthorizationInDb:
        existing = await self._ds.fetch_by_id(authorization_id)
        if existing is None:
            raise FiscalAuthorizationNotFound(
                "Autorización fiscal no encontrada.",
                authorization_id=authorization_id,
            )

        auth = FiscalAuthorizationInDb.model_validate(existing)
        if request.lastUsedSequence < auth.currentSequence:
            raise FiscalValidationError(
                "No se puede retroceder el correlativo actual mediante conciliación."
            )
        if request.lastUsedSequence > auth.rangeEnd:
            raise FiscalValidationError(
                "El correlativo conciliado excede el rango final autorizado."
            )

        now_ms = TimeTools.get_now_in_milliseconds()
        update_data: dict[str, Any] = {
            "currentSequence": request.lastUsedSequence,
            "lastReconciledAt": now_ms,
            "reconciliationNote": request.reason.strip(),
            "updatedAt": now_ms,
        }
        if request.lastUsedSequence >= auth.rangeEnd:
            update_data["status"] = "exhausted"

        updated = await self._ds.update_by_id(authorization_id, update_data)
        if updated is None:
            raise FiscalAuthorizationNotFound(
                "Autorización fiscal no encontrada.",
                authorization_id=authorization_id,
            )
        return FiscalAuthorizationInDb.model_validate(updated)

    async def get_unused_report(self, authorization_id: str) -> UnusedRangeReport:
        existing = await self._ds.fetch_by_id(authorization_id)
        if existing is None:
            raise FiscalAuthorizationNotFound(
                "Autorización fiscal no encontrada.",
                authorization_id=authorization_id,
            )

        auth = FiscalAuthorizationInDb.model_validate(existing)
        next_unused = max(auth.currentSequence + 1, auth.rangeStart)
        if next_unused > auth.rangeEnd:
            unused_start = 0
            unused_end = 0
            unused_count = 0
            unused_start_formatted = None
            unused_end_formatted = None
        else:
            unused_start = next_unused
            unused_end = auth.rangeEnd
            unused_count = auth.rangeEnd - next_unused + 1
            unused_start_formatted = format_honduras_fiscal_number(
                auth.establishmentCode,
                auth.emissionPointCode,
                auth.documentType,
                unused_start,
            )
            unused_end_formatted = format_honduras_fiscal_number(
                auth.establishmentCode,
                auth.emissionPointCode,
                auth.documentType,
                unused_end,
            )

        return UnusedRangeReport(
            authorizationId=auth.id,
            cai=auth.cai,
            branchId=auth.branchId,
            documentType=auth.documentType,
            unusedStart=unused_start,
            unusedEnd=unused_end,
            unusedCount=unused_count,
            unusedStartFormatted=unused_start_formatted,
            unusedEndFormatted=unused_end_formatted,
            sarNoticeDeadlineHint=(
                f"Notificar al SAR los correlativos no utilizados dentro de los 10 días "
                f"hábiles posteriores a la fecha límite ({auth.emissionDeadline})."
            ),
        )

    async def delete_authorization(
        self, authorization_id: str
    ) -> FiscalAuthorizationInDb:
        existing = await self._ds.fetch_by_id(authorization_id)
        if existing is None:
            raise FiscalAuthorizationNotFound(
                "Autorización fiscal no encontrada.",
                authorization_id=authorization_id,
            )

        auth = FiscalAuthorizationInDb.model_validate(existing)
        if auth.currentSequence >= auth.rangeStart:
            raise FiscalValidationError(
                "No se puede eliminar una autorización fiscal que ya tiene correlativos emitidos."
            )

        deleted = await self._ds.delete_by_id(authorization_id)
        if deleted is None:
            raise FiscalAuthorizationNotFound(
                "Autorización fiscal no encontrada.",
                authorization_id=authorization_id,
            )
        return FiscalAuthorizationInDb.model_validate(deleted)

    async def consume_next_sequence(
        self,
        branch_id: str,
        document_type: str,
        today_iso: str,
        *,
        session: Any = None,
    ) -> FiscalAuthorizationInDb | None:
        doc = await self._ds.consume_next_sequence(
            branch_id,
            document_type,
            today_iso,
            session=session,
        )
        if doc is None:
            return None
        return FiscalAuthorizationInDb.model_validate(doc)
