from typing import Any, AsyncGenerator
from kardex.repos.v1.common.models.history_params import HistoryClientParams
from .data.invoices_datasource import InvoicesDataSource
from .models.invoice_model import UpdateInvoice, InvoiceInDb
from .models.invoice_totals_model import InvoiceTotals
from kardex.repos.v1.common.models.invoice_product_sale import (
    ProductSalesSummary,
    ProductSalesTotal,
)
from kardex.repos.v1.invoices.models.invoice_summary import BranchPortfolioSummary
from kardex.repos.v1.invoices.models.pending_invoice_total import PendingInvoiceTotalsByBranch
from kardex.repos.v1.common.filter_params import InvoiceFilterParams, TotalsFilterParams


class InvoicesRepository:
    _instance: "InvoicesRepository|None" = None

    def __init__(self, invoices_ds: InvoicesDataSource):
        self.invoices_ds = invoices_ds

    @classmethod
    def get_instance(cls) -> "InvoicesRepository":
        if not cls._instance:
            cls._instance = cls(InvoicesDataSource())
        return cls._instance

    async def get_all_invoices(self, params: InvoiceFilterParams) -> list[InvoiceInDb]:
        results = await self.invoices_ds.get_all_invoices(**params.model_dump(exclude_unset=True))
        models = [InvoiceInDb.model_validate(result) for result in results]
        return models

    async def get_all_invoices_by_product(
        self, product_id: str, params: InvoiceFilterParams
    ) -> list[InvoiceInDb]:
        results = await self.invoices_ds.get_all_invoices_by_product(
            product_id, **params.model_dump(exclude_unset=True)
        )
        models = [InvoiceInDb.model_validate(result) for result in results]
        return models

    async def get_product_sales_summary(
        self, product_id: str, params: InvoiceFilterParams
    ) -> ProductSalesSummary:
        result = await self.invoices_ds.get_product_sales_summary(
            product_id, **params.model_dump(exclude_unset=True)
        )
        return ProductSalesSummary.model_validate(result)

    async def get_all_product_sales(self, params: InvoiceFilterParams) -> list[ProductSalesTotal]:
        results = await self.invoices_ds.get_all_product_sales(
            **params.model_dump(exclude_unset=True)
        )
        models = [ProductSalesTotal.model_validate(result) for result in results]
        return models

    async def get_all_invoices_stream(
        self, params: InvoiceFilterParams
    ) -> AsyncGenerator[InvoiceInDb, None]:
        async for result in self.invoices_ds.get_all_invoices_stream(
            **params.model_dump(exclude_unset=True)
        ):
            yield InvoiceInDb.model_validate(result)

    async def get_totals_from_invoices(self, params: InvoiceFilterParams) -> InvoiceTotals:
        res = await self.invoices_ds.get_totals_from_invoices(
            **params.model_dump(exclude_unset=True)
        )
        return InvoiceTotals(**res)

    async def get_cash_totals_by_users_and_date(
        self,
        branch_id: str,
        user_ids: list[str],
        start_date: int,
        end_date: int,
    ) -> list[dict[str, Any]]:
        return await self.invoices_ds.get_cash_totals_by_users_and_date(
            branch_id, user_ids, start_date, end_date
        )

    async def get_payment_totals_by_users_and_date(
        self,
        branch_id: str,
        user_ids: list[str],
        start_date: int,
        end_date: int,
    ) -> list[dict[str, Any]]:
        return await self.invoices_ds.get_payment_totals_by_users_and_date(
            branch_id, user_ids, start_date, end_date
        )

    async def get_card_transfer_bank_breakdown_by_users_and_date(
        self,
        branch_id: str,
        user_ids: list[str],
        start_date: int,
        end_date: int,
    ) -> list[dict[str, Any]]:
        return (
            await self.invoices_ds.get_card_transfer_bank_breakdown_by_users_and_date(
                branch_id, user_ids, start_date, end_date
            )
        )

    async def get_totals_invoices_by_payment_type(
        self, params: TotalsFilterParams
    ) -> list[InvoiceTotals]:
        res = await self.invoices_ds.get_totals_invoices_by_payment_type(
            **params.model_dump(exclude_none=True)
        )
        return [InvoiceTotals(**result) for result in res]

    async def get_invoice_by_id(self, invoice_id: str) -> InvoiceInDb | None:
        result = await self.invoices_ds.get_invoice_by_id(invoice_id)

        if result is None:
            return None

        return InvoiceInDb.model_validate(result)

    async def get_invoice_by_doc_number(self, doc_number: str) -> InvoiceInDb | None:
        result = await self.invoices_ds.get_invoice_by_doc_number(doc_number)

        if result is None:
            return None

        return InvoiceInDb.model_validate(result)

    async def get_invoice_by(
        self, client_id: str, offset: int, limit: int
    ) -> list[InvoiceInDb]:
        results = await self.invoices_ds.get_invoice_by(client_id, offset, limit)
        models = [InvoiceInDb.model_validate(result) for result in results]
        return models

    async def get_pending_to_paid_invoices(self, client_id: str) -> list[InvoiceInDb]:
        results = await self.invoices_ds.get_pending_to_paid_invoices(client_id)
        models = [InvoiceInDb.model_validate(result) for result in results]
        return models

    async def update_invoice_by_id(
        self, invoice_id: str, invoice: UpdateInvoice
    ) -> InvoiceInDb | None:
        # TODO: implement update
        raise NotImplementedError()

    async def get_invoice_history(
        self, params: HistoryClientParams
    ) -> list[InvoiceInDb]:
        params_data = params.to_query_params()
        results = await self.invoices_ds.get_invoice_history(**params_data)
        models = [InvoiceInDb.model_validate(result) for result in results]
        return models

    async def get_invoice_summary(self, **kwargs) -> list[BranchPortfolioSummary]:
        result = await self.invoices_ds.get_invoice_resume(**kwargs)

        models = [BranchPortfolioSummary.model_validate(result) for result in result]

        return models

    async def get_pending_invoice_totals_by_branch(
        self, **kwargs
    ) -> list[PendingInvoiceTotalsByBranch]:
        result = await self.invoices_ds.get_pending_invoice_totals_by_branch(**kwargs)

        models = [
            PendingInvoiceTotalsByBranch.model_validate(result) for result in result
        ]

        return models
