from __future__ import annotations

import asyncio
from typing import Any

from kardex.core.policies.fiscal import (
    FiscalRegimeEnum,
    FiscalSalesReport,
    FiscalSalesReportPolicy,
)
from kardex.services.mongo_collections.v1 import (
    CreditNotesCollection,
    InvoicesCollection,
)


def _build_fiscal_date_query(
    *,
    start_date: int | None,
    end_date: int | None,
    branch_id: str | None,
    regime: str,
) -> dict[str, Any]:
    query: dict[str, Any] = {"fiscalData.regime": regime}
    if branch_id:
        query["branchId"] = branch_id
    if start_date is not None or end_date is not None:
        date_filter: dict[str, Any] = {}
        if start_date is not None:
            date_filter["$gte"] = start_date
        if end_date is not None:
            date_filter["$lte"] = end_date
        query["createdAt"] = date_filter
    return query


async def _fetch_collection_docs(
    collection: Any, query: dict[str, Any]
) -> list[dict[str, Any]]:
    cursor = collection._collection.find(query).sort("createdAt", 1)
    docs: list[dict[str, Any]] = await cursor.to_list(length=None)
    await cursor.close()
    return docs


async def get_fiscal_sales_report(
    *,
    start_date: int | None = None,
    end_date: int | None = None,
    branch_id: str | None = None,
    document_type: str | None = None,
    include_invalidated: bool = True,
    regime: str = FiscalRegimeEnum.HONDURAS_SAR.value,
) -> FiscalSalesReport:
    """Consulta facturas y notas de crédito fiscales y construye el Libro de Ventas SAR."""
    query = _build_fiscal_date_query(
        start_date=start_date,
        end_date=end_date,
        branch_id=branch_id,
        regime=regime,
    )

    fetch_invoices = document_type in (None, "", "01")
    fetch_credit_notes = document_type in (None, "", "06")

    invoices: list[dict[str, Any]] = []
    credit_notes: list[dict[str, Any]] = []

    if fetch_invoices and fetch_credit_notes:
        invoices, credit_notes = await asyncio.gather(
            _fetch_collection_docs(InvoicesCollection.get_instance(), query),
            _fetch_collection_docs(CreditNotesCollection.get_instance(), query),
        )
    elif fetch_invoices:
        invoices = await _fetch_collection_docs(
            InvoicesCollection.get_instance(), query
        )
    elif fetch_credit_notes:
        credit_notes = await _fetch_collection_docs(
            CreditNotesCollection.get_instance(), query
        )

    return FiscalSalesReportPolicy.build_report(
        invoices=invoices,
        credit_notes=credit_notes,
        start_date=start_date,
        end_date=end_date,
        branch_id=branch_id,
        regime=regime,
        document_type=document_type,
        include_invalidated=include_invalidated,
    )
