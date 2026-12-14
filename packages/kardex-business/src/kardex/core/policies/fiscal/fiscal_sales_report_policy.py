from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, Field

from .fiscal_policy import FiscalRegimeEnum

FiscalSalesDocumentType = Literal["01", "06"]
FiscalSalesRowStatus = Literal["issued", "invalidated"]


class FiscalSalesReportRow(BaseModel):
    """Fila individual del Libro de Ventas / Reporte Fiscal Honduras SAR."""

    id: str
    date: int
    branchId: str
    documentType: FiscalSalesDocumentType
    fiscalNumber: str
    cai: str = ""
    clientName: str = ""
    buyerIdNumber: str = ""
    status: FiscalSalesRowStatus
    sourceInvoiceFiscalNumber: str | None = None
    exemptAmount: int = 0
    exoneratedAmount: int = 0
    zeroRatedAmount: int = 0
    taxedBase15: int = 0
    taxedBase18: int = 0
    isv15: int = 0
    isv18: int = 0
    totalDiscount: int = 0
    total: int = 0
    currencyCode: str = "HNL"


class FiscalSalesReportSummary(BaseModel):
    """Resumen consolidado de facturas, notas de crédito y totales netos."""

    invoicesIssuedCount: int = 0
    invoicesInvalidatedCount: int = 0
    creditNotesIssuedCount: int = 0
    creditNotesInvalidatedCount: int = 0

    invoicesTotal: int = 0
    invoicesTaxedBase15: int = 0
    invoicesTaxedBase18: int = 0
    invoicesIsv15: int = 0
    invoicesIsv18: int = 0
    invoicesExempt: int = 0
    invoicesExonerated: int = 0
    invoicesZeroRated: int = 0
    invoicesDiscount: int = 0

    creditNotesTotal: int = 0
    creditNotesTaxedBase15: int = 0
    creditNotesTaxedBase18: int = 0
    creditNotesIsv15: int = 0
    creditNotesIsv18: int = 0
    creditNotesExempt: int = 0
    creditNotesExonerated: int = 0
    creditNotesZeroRated: int = 0
    creditNotesDiscount: int = 0

    netTotal: int = 0
    netTaxedBase15: int = 0
    netTaxedBase18: int = 0
    netIsv15: int = 0
    netIsv18: int = 0
    netExempt: int = 0
    netExonerated: int = 0
    netZeroRated: int = 0
    netDiscount: int = 0


class FiscalSalesReport(BaseModel):
    """Reporte fiscal exportable (Libro de Ventas SAR)."""

    startDate: int | None = None
    endDate: int | None = None
    branchId: str | None = None
    regime: str = FiscalRegimeEnum.HONDURAS_SAR.value
    rows: list[FiscalSalesReportRow] = Field(default_factory=list)
    summary: FiscalSalesReportSummary = Field(default_factory=FiscalSalesReportSummary)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _extract_tax_buckets(tax_breakdown: Any) -> dict[str, int]:
    taxed_base_15 = 0
    taxed_base_18 = 0
    isv_15 = 0
    isv_18 = 0

    tax_lines = _get(tax_breakdown, "taxLines", []) or []
    for line in tax_lines:
        rate = float(_get(line, "rate", 0.0) or 0.0)
        base_amount = int(_get(line, "baseAmount", 0) or 0)
        tax_amount = int(_get(line, "taxAmount", 0) or 0)
        if abs(rate - 15.0) < 0.01:
            taxed_base_15 += base_amount
            isv_15 += tax_amount
        elif abs(rate - 18.0) < 0.01:
            taxed_base_18 += base_amount
            isv_18 += tax_amount

    return {
        "exemptAmount": int(_get(tax_breakdown, "exemptAmount", 0) or 0),
        "exoneratedAmount": int(_get(tax_breakdown, "exoneratedAmount", 0) or 0),
        "zeroRatedAmount": int(_get(tax_breakdown, "zeroRateAmount", 0) or 0),
        "taxedBase15": taxed_base_15,
        "taxedBase18": taxed_base_18,
        "isv15": isv_15,
        "isv18": isv_18,
    }


def _extract_invoice_discount(invoice: Any) -> int:
    item_discounts = int(_get(invoice, "itemDiscounts", 0) or 0)
    if item_discounts == 0:
        sale_items = _get(invoice, "saleItems", []) or []
        item_discounts = sum(
            int(_get(item, "totalDiscount", 0) or 0) for item in sale_items
        )
    invoice_discount = int(_get(invoice, "invoiceDiscount", 0) or 0)
    return item_discounts + invoice_discount


def _extract_credit_note_discount(credit_note: Any) -> int:
    returned_items = _get(credit_note, "returnedItems", []) or []
    return sum(int(_get(item, "totalDiscount", 0) or 0) for item in returned_items)


class FiscalSalesReportPolicy:
    """Política pura para construir el Libro de Ventas / Reporte Fiscal Honduras SAR."""

    @staticmethod
    def build_report(
        *,
        invoices: Sequence[Any],
        credit_notes: Sequence[Any],
        start_date: int | None = None,
        end_date: int | None = None,
        branch_id: str | None = None,
        regime: str = FiscalRegimeEnum.HONDURAS_SAR.value,
        document_type: str | None = None,
        include_invalidated: bool = True,
    ) -> FiscalSalesReport:
        rows: list[FiscalSalesReportRow] = []

        inv_issued_count = 0
        inv_invalidated_count = 0
        inv_total = 0
        inv_base_15 = 0
        inv_base_18 = 0
        inv_isv_15 = 0
        inv_isv_18 = 0
        inv_exempt = 0
        inv_exonerated = 0
        inv_zero_rated = 0
        inv_discount = 0

        cn_issued_count = 0
        cn_invalidated_count = 0
        cn_total = 0
        cn_base_15 = 0
        cn_base_18 = 0
        cn_isv_15 = 0
        cn_isv_18 = 0
        cn_exempt = 0
        cn_exonerated = 0
        cn_zero_rated = 0
        cn_discount = 0

        if document_type in (None, "", "01"):
            for inv in invoices:
                fiscal_data = _get(inv, "fiscalData")
                if not fiscal_data or _get(fiscal_data, "regime") != regime:
                    continue

                fiscal_status = str(_get(fiscal_data, "fiscalStatus", "") or "")
                if fiscal_status in ("notApplicable", "rejected"):
                    continue

                doc_status = str(_get(inv, "status", "") or "")
                is_invalidated = (
                    fiscal_status == "invalidated" or doc_status == "cancelled"
                )
                row_status: FiscalSalesRowStatus = (
                    "invalidated" if is_invalidated else "issued"
                )

                buckets = _extract_tax_buckets(_get(fiscal_data, "taxBreakdown"))
                props = _get(fiscal_data, "props", {}) or {}
                client_info = _get(inv, "clientInfo")
                discount = _extract_invoice_discount(inv)
                total = int(_get(inv, "total", 0) or 0)

                row = FiscalSalesReportRow(
                    id=str(_get(inv, "id", "") or ""),
                    date=int(_get(inv, "createdAt", 0) or 0),
                    branchId=str(_get(inv, "branchId", "") or ""),
                    documentType="01",
                    fiscalNumber=str(_get(fiscal_data, "fiscalNumber", "") or ""),
                    cai=str(_get(props, "cai", "") or ""),
                    clientName=str(_get(client_info, "name", "") or ""),
                    buyerIdNumber=str(_get(props, "buyerIdNumber", "") or ""),
                    status=row_status,
                    sourceInvoiceFiscalNumber=None,
                    exemptAmount=buckets["exemptAmount"],
                    exoneratedAmount=buckets["exoneratedAmount"],
                    zeroRatedAmount=buckets["zeroRatedAmount"],
                    taxedBase15=buckets["taxedBase15"],
                    taxedBase18=buckets["taxedBase18"],
                    isv15=buckets["isv15"],
                    isv18=buckets["isv18"],
                    totalDiscount=discount,
                    total=total,
                    currencyCode=str(_get(fiscal_data, "currencyCode", "HNL") or "HNL"),
                )

                if is_invalidated:
                    inv_invalidated_count += 1
                    if include_invalidated:
                        rows.append(row)
                else:
                    inv_issued_count += 1
                    inv_total += total
                    inv_base_15 += buckets["taxedBase15"]
                    inv_base_18 += buckets["taxedBase18"]
                    inv_isv_15 += buckets["isv15"]
                    inv_isv_18 += buckets["isv18"]
                    inv_exempt += buckets["exemptAmount"]
                    inv_exonerated += buckets["exoneratedAmount"]
                    inv_zero_rated += buckets["zeroRatedAmount"]
                    inv_discount += discount
                    rows.append(row)

        if document_type in (None, "", "06"):
            for cn in credit_notes:
                fiscal_data = _get(cn, "fiscalData")
                if not fiscal_data or _get(fiscal_data, "regime") != regime:
                    continue

                fiscal_status = str(_get(fiscal_data, "fiscalStatus", "") or "")
                if fiscal_status in ("notApplicable", "rejected"):
                    continue

                doc_status = str(_get(cn, "status", "") or "")
                is_invalidated = (
                    fiscal_status == "invalidated" or doc_status == "cancelled"
                )
                row_status = "invalidated" if is_invalidated else "issued"

                buckets = _extract_tax_buckets(_get(fiscal_data, "taxBreakdown"))
                props = _get(fiscal_data, "props", {}) or {}
                client_info = _get(cn, "clientInfo")
                discount = _extract_credit_note_discount(cn)
                total = int(_get(cn, "amount", 0) or 0)
                source_number = _get(props, "sourceInvoiceFiscalNumber")

                row = FiscalSalesReportRow(
                    id=str(_get(cn, "id", "") or ""),
                    date=int(_get(cn, "createdAt", 0) or 0),
                    branchId=str(_get(cn, "branchId", "") or ""),
                    documentType="06",
                    fiscalNumber=str(_get(fiscal_data, "fiscalNumber", "") or ""),
                    cai=str(_get(props, "cai", "") or ""),
                    clientName=str(_get(client_info, "name", "") or ""),
                    buyerIdNumber=str(_get(props, "buyerIdNumber", "") or ""),
                    status=row_status,
                    sourceInvoiceFiscalNumber=(
                        str(source_number) if source_number else None
                    ),
                    exemptAmount=buckets["exemptAmount"],
                    exoneratedAmount=buckets["exoneratedAmount"],
                    zeroRatedAmount=buckets["zeroRatedAmount"],
                    taxedBase15=buckets["taxedBase15"],
                    taxedBase18=buckets["taxedBase18"],
                    isv15=buckets["isv15"],
                    isv18=buckets["isv18"],
                    totalDiscount=discount,
                    total=total,
                    currencyCode=str(_get(fiscal_data, "currencyCode", "HNL") or "HNL"),
                )

                if is_invalidated:
                    cn_invalidated_count += 1
                    if include_invalidated:
                        rows.append(row)
                else:
                    cn_issued_count += 1
                    cn_total += total
                    cn_base_15 += buckets["taxedBase15"]
                    cn_base_18 += buckets["taxedBase18"]
                    cn_isv_15 += buckets["isv15"]
                    cn_isv_18 += buckets["isv18"]
                    cn_exempt += buckets["exemptAmount"]
                    cn_exonerated += buckets["exoneratedAmount"]
                    cn_zero_rated += buckets["zeroRatedAmount"]
                    cn_discount += discount
                    rows.append(row)

        rows.sort(key=lambda r: (r.date, r.fiscalNumber))

        summary = FiscalSalesReportSummary(
            invoicesIssuedCount=inv_issued_count,
            invoicesInvalidatedCount=inv_invalidated_count,
            creditNotesIssuedCount=cn_issued_count,
            creditNotesInvalidatedCount=cn_invalidated_count,
            invoicesTotal=inv_total,
            invoicesTaxedBase15=inv_base_15,
            invoicesTaxedBase18=inv_base_18,
            invoicesIsv15=inv_isv_15,
            invoicesIsv18=inv_isv_18,
            invoicesExempt=inv_exempt,
            invoicesExonerated=inv_exonerated,
            invoicesZeroRated=inv_zero_rated,
            invoicesDiscount=inv_discount,
            creditNotesTotal=cn_total,
            creditNotesTaxedBase15=cn_base_15,
            creditNotesTaxedBase18=cn_base_18,
            creditNotesIsv15=cn_isv_15,
            creditNotesIsv18=cn_isv_18,
            creditNotesExempt=cn_exempt,
            creditNotesExonerated=cn_exonerated,
            creditNotesZeroRated=cn_zero_rated,
            creditNotesDiscount=cn_discount,
            netTotal=inv_total - cn_total,
            netTaxedBase15=inv_base_15 - cn_base_15,
            netTaxedBase18=inv_base_18 - cn_base_18,
            netIsv15=inv_isv_15 - cn_isv_15,
            netIsv18=inv_isv_18 - cn_isv_18,
            netExempt=inv_exempt - cn_exempt,
            netExonerated=inv_exonerated - cn_exonerated,
            netZeroRated=inv_zero_rated - cn_zero_rated,
            netDiscount=inv_discount - cn_discount,
        )

        return FiscalSalesReport(
            startDate=start_date,
            endDate=end_date,
            branchId=branch_id,
            regime=regime,
            rows=rows,
            summary=summary,
        )
