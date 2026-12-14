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
from kardex.repos.v1.common.models.sale_item import ProductItem, SaleItem
from kardex.repos.v1.fiscal_authorizations import FiscalAuthorizationsRepository
from kardex.tools.kardex_exceptions import (
    FiscalRangeUnavailableError,
    FiscalValidationError,
)

if TYPE_CHECKING:
    from kardex.repos.v1.credit_notes import CreditNoteInDb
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
            fiscal_data = InvoiceFiscalData()

        # H-13 / H-06: El servidor sella siempre país, régimen, tipo de documento
        # y moneda legal (Lempiras - HNL) ignorando overrides del cliente.
        fiscal_data.country = "HN"
        fiscal_data.regime = "hondurasSar"
        fiscal_data.documentType = "01"
        fiscal_data.currencyCode = "HNL"
        fiscal_data.exchangeRateAtIssue = None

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

    async def prepare_credit_note_on_approval(
        self,
        credit_note: CreditNoteInDb,
        *,
        original_invoice: InvoiceInDb | None,
        session: Any = None,
    ) -> InvoiceFiscalData:
        """Asigna CAI 06, desglose ISV y referencia a factura original al aprobar NC."""
        today_hn = datetime.now(_HONDURAS_TZ).strftime("%Y-%m-%d")
        auth = await self._authorizations_repo.consume_next_sequence(
            branch_id=credit_note.branchId,
            document_type="06",
            today_iso=today_hn,
            session=session,
        )
        if auth is None:
            raise FiscalRangeUnavailableError(
                "No hay un rango CAI activo y vigente de Nota de Crédito (06) para esta sucursal.",
                branch_id=credit_note.branchId,
                document_type="06",
            )

        fiscal_number = format_honduras_fiscal_number(
            auth.establishmentCode,
            auth.emissionPointCode,
            auth.documentType,
            auth.currentSequence,
        )

        orig_props: HondurasSarProps | None = None
        if original_invoice is not None and original_invoice.fiscalData is not None:
            try:
                orig_props = HondurasSarProps.model_validate(
                    original_invoice.fiscalData.props
                )
            except ValidationError:
                orig_props = None

        cn_props: HondurasSarProps | None = None
        cn_raw_props: dict[str, Any] = {}
        if credit_note.fiscalData is not None:
            cn_raw_props = credit_note.fiscalData.props or {}
            try:
                cn_props = HondurasSarProps.model_validate(cn_raw_props)
            except ValidationError:
                cn_props = None

        if cn_props is not None and "buyerType" in cn_raw_props:
            buyer_type = cn_props.buyerType
        elif orig_props is not None:
            buyer_type = orig_props.buyerType
        else:
            buyer_type = "finalConsumer"

        is_exonerated = buyer_type == "exonerated"
        default_tax_rate = self._resolve_default_tax_rate()

        if credit_note.type == "devolution" and credit_note.returnedItems:
            tax_policy = HondurasSarTaxPolicy(
                prices_include_tax=self._fiscal_policy.prices_include_tax,
                default_tax_rate=default_tax_rate,
            )
            tax_breakdown, _ = tax_policy.calculate_breakdown(
                credit_note.returnedItems,
                invoice_discount=0,
                is_exonerated=is_exonerated,
            )
        else:
            # En NC por monto, credit_note.amount ya representa el monto total a acreditar.
            tax_policy = HondurasSarTaxPolicy(
                prices_include_tax=True,
                default_tax_rate=default_tax_rate,
            )
            synthetic_item = SaleItem(
                product=ProductItem(
                    id="credit-note-amount",
                    name=credit_note.description or "Nota de crédito por monto",
                    unitName="UND",
                ),
                quantity=1,
                cost=0,
                price=credit_note.amount,
                subTotal=credit_note.amount,
                totalDiscount=0,
                total=credit_note.amount,
                taxCategory="exonerated" if is_exonerated else "taxed",
                taxRate=0.0 if is_exonerated else default_tax_rate,
            )
            tax_breakdown, _ = tax_policy.calculate_breakdown(
                [synthetic_item],
                invoice_discount=0,
                is_exonerated=is_exonerated,
            )

        buyer_id_type = (
            (cn_props.buyerIdType if cn_props and cn_props.buyerIdType else "")
            or (orig_props.buyerIdType if orig_props else "")
        )
        buyer_id_number = (
            (cn_props.buyerIdNumber if cn_props and cn_props.buyerIdNumber else "")
            or (orig_props.buyerIdNumber if orig_props and orig_props.buyerIdNumber else "")
            or (credit_note.clientInfo.cardId or "")
        )

        source_fiscal_number: str | None = None
        if (
            original_invoice is not None
            and original_invoice.fiscalData is not None
            and original_invoice.fiscalData.fiscalNumber
        ):
            source_fiscal_number = original_invoice.fiscalData.fiscalNumber
        elif credit_note.originalInvoiceDocNumber:
            source_fiscal_number = credit_note.originalInvoiceDocNumber

        hn_props = HondurasSarProps(
            cai=auth.cai,
            authorizedRangeStart=format_honduras_fiscal_number(
                auth.establishmentCode,
                auth.emissionPointCode,
                auth.documentType,
                auth.rangeStart,
            ),
            authorizedRangeEnd=format_honduras_fiscal_number(
                auth.establishmentCode,
                auth.emissionPointCode,
                auth.documentType,
                auth.rangeEnd,
            ),
            emissionDeadline=auth.emissionDeadline,
            buyerType=buyer_type,
            buyerIdType=buyer_id_type,
            buyerIdNumber=buyer_id_number,
            exemptPurchaseOrderNumber=(
                (cn_props.exemptPurchaseOrderNumber if cn_props and cn_props.exemptPurchaseOrderNumber else "")
                or (orig_props.exemptPurchaseOrderNumber if orig_props else "")
            ),
            exoneratedRegistryNumber=(
                (cn_props.exoneratedRegistryNumber if cn_props and cn_props.exoneratedRegistryNumber else "")
                or (orig_props.exoneratedRegistryNumber if orig_props else "")
            ),
            sagRegistryNumber=(
                (cn_props.sagRegistryNumber if cn_props and cn_props.sagRegistryNumber else "")
                or (orig_props.sagRegistryNumber if orig_props else "")
            ),
            sourceInvoiceFiscalNumber=source_fiscal_number,
            sourceInvoiceCai=orig_props.cai if orig_props and orig_props.cai else None,
            sourceInvoiceDate=(
                original_invoice.createdAt if original_invoice is not None else None
            ),
            creditNoteReason=credit_note.description,
        )

        return InvoiceFiscalData(
            country="HN",
            regime="hondurasSar",
            documentType="06",
            fiscalStatus="issued",
            fiscalNumber=fiscal_number,
            currencyCode="HNL",
            exchangeRateAtIssue=None,
            taxBreakdown=tax_breakdown,
            props=hn_props.model_dump(),
        )

    async def invalidate(
        self, invoice: InvoiceInDb, *, reason: str = "", session: Any = None
    ) -> None:
        _ = reason, session
        if invoice.fiscalData is not None:
            invoice.fiscalData.fiscalStatus = "invalidated"
