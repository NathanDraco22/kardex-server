from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError
from pytz import timezone

from kardex.core.policies.fiscal import (
    FiscalPolicy,
    HondurasEmisorProps,
    HondurasSarProps,
    HondurasSarTaxPolicy,
    HondurasSarValidationPolicy,
    format_honduras_fiscal_number,
)
from kardex.repos.v1.common.models.fiscal_models import InvoiceFiscalData
from kardex.repos.v1.fiscal_authorizations import FiscalAuthorizationsRepository
from kardex.tools.kardex_exceptions import (
    FiscalRangeUnavailableError,
    FiscalValidationError,
)

if TYPE_CHECKING:
    from kardex.repos.v1.invoices import CreateInvoice, InvoiceInDb

_HONDURAS_TZ = timezone("America/Tegucigalpa")


class HondurasSarProvider:
    """Proveedor fiscal para el régimen SAR de Honduras."""

    def __init__(
        self,
        fiscal_policy: FiscalPolicy,
        authorizations_repo: FiscalAuthorizationsRepository | None = None,
    ) -> None:
        self._fiscal_policy = fiscal_policy
        self._authorizations_repo_override = authorizations_repo

    @property
    def _authorizations_repo(self) -> FiscalAuthorizationsRepository:
        if self._authorizations_repo_override is not None:
            return self._authorizations_repo_override
        return FiscalAuthorizationsRepository.get_instance()

    def _resolve_default_tax_rate(self) -> float:
        settings = getattr(self._fiscal_policy, "_settings", None)
        if settings is None:
            return 15.0
        try:
            emisor = HondurasEmisorProps.model_validate(settings.props)
            return emisor.defaultTaxRate
        except ValidationError:
            return 15.0

    async def prepare_before_issue(
        self, create_invoice: CreateInvoice, *, session: Any = None
    ) -> None:
        fiscal_data = create_invoice.fiscalData
        if fiscal_data is None:
            fiscal_data = InvoiceFiscalData(
                country="HN",
                regime="hondurasSar",
                documentType="01",
            )
        else:
            if not fiscal_data.country or fiscal_data.country == "NONE":
                fiscal_data.country = "HN"
            if not fiscal_data.regime or fiscal_data.regime == "none":
                fiscal_data.regime = "hondurasSar"
            if not fiscal_data.documentType:
                fiscal_data.documentType = "01"

        try:
            props = HondurasSarProps.model_validate(fiscal_data.props)
        except ValidationError as exc:
            raise FiscalValidationError(
                f"Propiedades fiscales SAR inválidas: {exc}"
            ) from exc

        tax_policy = HondurasSarTaxPolicy(
            prices_include_tax=self._fiscal_policy.prices_include_tax,
            default_tax_rate=self._resolve_default_tax_rate(),
        )
        tax_breakdown, line_ivas = tax_policy.calculate_breakdown(
            create_invoice.saleItems,
            invoice_discount=create_invoice.invoiceDiscount,
            is_exonerated=(props.buyerType == "exonerated"),
        )
        if not self._fiscal_policy.prices_include_tax:
            net_total = (
                sum(line.baseAmount for line in tax_breakdown.taxLines)
                + tax_breakdown.exemptAmount
                + tax_breakdown.exoneratedAmount
                + tax_breakdown.nonSubjectAmount
                + tax_breakdown.zeroRateAmount
            )
            effective_total = net_total + tax_breakdown.totalTax
        else:
            effective_total = create_invoice.total

        buyer_id_number = props.buyerIdNumber or (create_invoice.clientInfo.cardId or "")
        decision = HondurasSarValidationPolicy.validate_buyer(
            buyer_type=props.buyerType,
            total_cents=effective_total,
            buyer_name=create_invoice.clientInfo.name,
            buyer_id_type=props.buyerIdType,
            buyer_id_number=buyer_id_number,
            exempt_purchase_order=props.exemptPurchaseOrderNumber,
            exonerated_registry=props.exoneratedRegistryNumber,
            sag_registry=props.sagRegistryNumber,
        )
        if not decision.allowed:
            raise FiscalValidationError(
                decision.reason or "Datos fiscales del comprador inválidos."
            )

        for item, line_iva in zip(create_invoice.saleItems, line_ivas):
            item.iva = line_iva

        create_invoice.total = effective_total

        today_hn = datetime.now(_HONDURAS_TZ).strftime("%Y-%m-%d")
        doc_type = fiscal_data.documentType or "01"
        auth = await self._authorizations_repo.consume_next_sequence(
            branch_id=create_invoice.branchId,
            document_type=doc_type,
            today_iso=today_hn,
            session=session,
        )
        if auth is None:
            raise FiscalRangeUnavailableError(
                "No hay un rango CAI activo y vigente disponible para emitir el documento fiscal.",
                branch_id=create_invoice.branchId,
                document_type=doc_type,
            )

        fiscal_number = format_honduras_fiscal_number(
            auth.establishmentCode,
            auth.emissionPointCode,
            auth.documentType,
            auth.currentSequence,
        )

        props.cai = auth.cai
        props.authorizedRangeStart = format_honduras_fiscal_number(
            auth.establishmentCode,
            auth.emissionPointCode,
            auth.documentType,
            auth.rangeStart,
        )
        props.authorizedRangeEnd = format_honduras_fiscal_number(
            auth.establishmentCode,
            auth.emissionPointCode,
            auth.documentType,
            auth.rangeEnd,
        )
        props.emissionDeadline = auth.emissionDeadline

        fiscal_data.fiscalStatus = "issued"
        fiscal_data.fiscalNumber = fiscal_number
        fiscal_data.taxBreakdown = tax_breakdown
        fiscal_data.props = props.model_dump()
        create_invoice.fiscalData = fiscal_data

    async def commit_after_save(
        self, invoice: InvoiceInDb, *, session: Any = None
    ) -> None:
        return None

    async def invalidate(
        self, invoice: InvoiceInDb, *, reason: str = "", session: Any = None
    ) -> None:
        _ = reason, session
        if invoice.fiscalData is not None:
            invoice.fiscalData.fiscalStatus = "invalidated"
