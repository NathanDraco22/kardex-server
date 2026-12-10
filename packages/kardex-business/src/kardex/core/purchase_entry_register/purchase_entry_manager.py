import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

from pymongo.errors import OperationFailure

from kardex.core.counter_manager.counter_manager import CounterManager
from kardex.core.inventory import ensure_inventory_products
from kardex.core.policies.inventory import (
    PurchaseEntryFeaturePolicy,
    PurchaseEntryTotalsCalculation,
)
from kardex.kardex_config import KardexConfig
from kardex.repos.v1.branches import BranchInDb
from kardex.repos.v1.common.models import UserInfo
from kardex.repos.v1.entry_docs import (
    EntryDocsDataSource,
    EntryDocsRepository,
)
from kardex.repos.v1.products import (
    ProductInDb,
    ProductsDataSource,
    ProductsRepository,
)
from kardex.repos.v1.purchase_entries import (
    ApprovePurchaseEntry,
    CancelPurchaseEntry,
    CreatePurchaseEntry,
    CreatePurchaseEntryItem,
    PurchaseEntriesDataSource,
    PurchaseEntriesRepository,
    PurchaseEntryInDb,
    PurchaseEntryItem,
    UpdatePurchaseEntry,
)
from kardex.repos.v1.suppliers import (
    SupplierInDb,
    SuppliersDataSource,
    SuppliersRepository,
)
from kardex.services import MongoService
from kardex.tools import (
    BranchNotFound,
    BranchesTool,
    DocumentAlreadyExists,
    InvalidOperation,
    KardexException,
    TimeTools,
    UuidTool,
)
from kardex.tools.app_settings_tool import AppSettingsTool

from ._shared import (
    build_purchase_items,
    normalize_supplier_doc_number,
    recalculate_purchase_items,
    resolve_discount_basis_points,
)
from .process_purchase_entry_approval import process_purchase_entry_approval

T = TypeVar("T")


class PurchaseEntryManager:
    def __init__(
        self,
        *,
        purchase_entries_repo: PurchaseEntriesRepository | None = None,
        entry_docs_repo: EntryDocsRepository | None = None,
        suppliers_repo: SuppliersRepository | None = None,
        products_repo: ProductsRepository | None = None,
        app_settings_tool: AppSettingsTool | None = None,
        branches_tool: BranchesTool | None = None,
    ) -> None:
        self.purchase_entries_repo = purchase_entries_repo or (
            PurchaseEntriesRepository(PurchaseEntriesDataSource())
        )
        self.entry_docs_repo = entry_docs_repo or EntryDocsRepository(
            EntryDocsDataSource()
        )
        self.suppliers_repo = suppliers_repo or SuppliersRepository(
            SuppliersDataSource()
        )
        self.products_repo = products_repo or ProductsRepository(
            ProductsDataSource()
        )
        self.app_settings_tool = app_settings_tool or AppSettingsTool()
        self.branches_tool = branches_tool or BranchesTool()

    async def _get_feature_and_tax_settings(
        self,
    ) -> tuple[PurchaseEntryFeaturePolicy, str, float]:
        settings = await self.app_settings_tool.get_current_app_settings()
        return (
            PurchaseEntryFeaturePolicy(settings.purchaseEntries if settings else None),
            settings.taxName if settings else "IVA",
            settings.taxRate if settings else 15.0,
        )

    async def _get_feature_policy(self) -> PurchaseEntryFeaturePolicy:
        settings = await self.app_settings_tool.get_current_app_settings()
        return PurchaseEntryFeaturePolicy(settings.purchaseEntries if settings else None)

    async def _validate_branch(self, branch_id: str) -> BranchInDb:
        branch = self.branches_tool.get_branch_by_id(branch_id)
        if branch is None:
            raise BranchNotFound("BRANCH_NOT_FOUND", branch_id=branch_id)
        return branch

    async def _validate_supplier(self, supplier_id: str) -> SupplierInDb:
        supplier = await self.suppliers_repo.get_supplier_by_id(supplier_id)
        if supplier is None or supplier.isDeleted:
            raise InvalidOperation("SUPPLIER_NOT_FOUND")
        return supplier

    def _ensure_unique_products(
        self,
        items: list[CreatePurchaseEntryItem] | list[PurchaseEntryItem],
    ) -> list[str]:
        product_ids = [item.productId for item in items]
        if len(set(product_ids)) != len(product_ids):
            raise InvalidOperation("DUPLICATE_PRODUCT_IN_PURCHASE")
        return list(dict.fromkeys(product_ids))

    async def _ensure_no_duplicate_document(
        self,
        supplier_id: str,
        supplier_doc_number: str,
        *,
        exclude_id: str | None = None,
    ) -> None:
        if not supplier_doc_number:
            return

        existing_purchase = (
            await self.purchase_entries_repo.get_purchase_entry_by_supplier_doc_number(
                supplier_id,
                supplier_doc_number,
                exclude_id=exclude_id,
            )
        )
        if existing_purchase is not None:
            raise DocumentAlreadyExists(
                "DOCUMENT_EXISTS",
                doc_number=supplier_doc_number,
            )

        existing_entry = (
            await self.entry_docs_repo.get_entry_doc_by_doc_number_and_supplier(
                supplier_id,
                supplier_doc_number,
            )
        )
        if existing_entry is not None:
            raise DocumentAlreadyExists(
                "DOCUMENT_EXISTS",
                doc_number=supplier_doc_number,
            )

    def _validate_features(
        self,
        feature: PurchaseEntryFeaturePolicy,
        *,
        invoice_discount_percent: float,
        additional_discount_percent: float,
        items: list[CreatePurchaseEntryItem] | list[PurchaseEntryItem],
    ) -> None:
        header_decision = feature.validate_header(
            invoice_discount_percent=invoice_discount_percent,
            additional_discount_percent=additional_discount_percent,
        )
        if not header_decision.allowed:
            raise InvalidOperation(header_decision.reason or "INVALID_PURCHASE_ENTRY")

        for item in items:
            line_decision = feature.validate_line(
                bonus_quantity=item.bonusQuantity,
                updated_sale_price=item.updatedSalePrice,
            )
            if not line_decision.allowed:
                raise InvalidOperation(
                    line_decision.reason or "INVALID_PURCHASE_ENTRY_LINE"
                )

    def _discount_basis_points(
        self,
        feature: PurchaseEntryFeaturePolicy,
        invoice_discount_percent: float,
        additional_discount_percent: float,
    ) -> tuple[int, int, int, int]:
        invoice_bp, additional_bp = resolve_discount_basis_points(
            invoice_discount_percent,
            additional_discount_percent,
            allows_invoice_discount=feature.allows_invoice_discount,
            allows_additional_discount=feature.allows_additional_discount,
        )
        cost_invoice_bp = (
            invoice_bp if feature.applies_global_discounts_to_cost else 0
        )
        cost_additional_bp = (
            additional_bp if feature.applies_global_discounts_to_cost else 0
        )
        return invoice_bp, additional_bp, cost_invoice_bp, cost_additional_bp

    async def _prepare_items(
        self,
        items: list[CreatePurchaseEntryItem],
        feature: PurchaseEntryFeaturePolicy,
        invoice_discount_percent: float,
        additional_discount_percent: float,
        *,
        tax_rate: float = 0.0,
    ) -> tuple[list[PurchaseEntryItem], PurchaseEntryTotalsCalculation]:
        product_ids = self._ensure_unique_products(items)

        price_unit_factors = await ensure_inventory_products(
            product_ids,
            operation_label="entradas por compra",
        )
        products = await self.products_repo.get_product_by_ids(product_ids)
        products_map: dict[str, ProductInDb] = {}
        for product in products:
            product.priceUnitFactor = price_unit_factors.get(
                product.id,
                max(int(product.priceUnitFactor or 1), 1),
            )
            products_map[product.id] = product

        missing = [product_id for product_id in product_ids if product_id not in products_map]
        if missing:
            raise InvalidOperation(
                "PRODUCT_NOT_FOUND: " + ", ".join(missing)
            )

        invoice_bp, additional_bp, cost_invoice_bp, cost_additional_bp = (
            self._discount_basis_points(
                feature,
                invoice_discount_percent,
                additional_discount_percent,
            )
        )

        return build_purchase_items(
            items,
            products_map,
            invoice_basis_points=invoice_bp,
            additional_basis_points=additional_bp,
            cost_invoice_basis_points=cost_invoice_bp,
            cost_additional_basis_points=cost_additional_bp,
            tax_rate=tax_rate,
        )

    def _recalculate_existing_items(
        self,
        items: list[PurchaseEntryItem],
        feature: PurchaseEntryFeaturePolicy,
        invoice_discount_percent: float,
        additional_discount_percent: float,
        *,
        tax_rate: float = 0.0,
    ) -> tuple[list[PurchaseEntryItem], PurchaseEntryTotalsCalculation]:
        invoice_bp, additional_bp, cost_invoice_bp, cost_additional_bp = (
            self._discount_basis_points(
                feature,
                invoice_discount_percent,
                additional_discount_percent,
            )
        )
        return recalculate_purchase_items(
            items,
            invoice_basis_points=invoice_bp,
            additional_basis_points=additional_bp,
            cost_invoice_basis_points=cost_invoice_bp,
            cost_additional_basis_points=cost_additional_bp,
            tax_rate=tax_rate,
        )

    async def create_purchase_entry(
        self,
        create_purchase_entry: CreatePurchaseEntry,
        *,
        branch_id: str,
        created_by: UserInfo,
    ) -> PurchaseEntryInDb:
        feature, tax_name, tax_rate = await self._get_feature_and_tax_settings()
        self._validate_features(
            feature,
            invoice_discount_percent=create_purchase_entry.invoiceDiscountPercent,
            additional_discount_percent=(
                create_purchase_entry.additionalDiscountPercent
            ),
            items=create_purchase_entry.items,
        )

        await self._validate_branch(branch_id)
        supplier = await self._validate_supplier(create_purchase_entry.supplierId)
        supplier_doc_number = normalize_supplier_doc_number(
            create_purchase_entry.supplierDocNumber
        )
        await self._ensure_no_duplicate_document(
            supplier.id,
            supplier_doc_number,
        )

        items, totals = await self._prepare_items(
            create_purchase_entry.items,
            feature,
            create_purchase_entry.invoiceDiscountPercent,
            create_purchase_entry.additionalDiscountPercent,
            tax_rate=tax_rate,
        )

        async def _create() -> PurchaseEntryInDb:
            async with MongoService().client.start_session() as session:
                async with await session.start_transaction():
                    doc_number = await CounterManager().next_purchase_entry_number(
                        session
                    )
                    now = TimeTools.get_now_in_milliseconds()
                    new_purchase = PurchaseEntryInDb(
                        id=UuidTool.generate_uuid(),
                        supplierId=supplier.id,
                        supplierName=supplier.name,
                        docNumber=doc_number,
                        supplierDocNumber=supplier_doc_number,
                        docDate=create_purchase_entry.docDate,
                        branchId=branch_id,
                        paymentType=create_purchase_entry.paymentType,
                        invoiceDiscountPercent=(
                            create_purchase_entry.invoiceDiscountPercent
                        ),
                        invoiceDiscountAmount=totals.invoiceDiscountAmount,
                        additionalDiscountPercent=(
                            create_purchase_entry.additionalDiscountPercent
                        ),
                        additionalDiscountAmount=(
                            totals.additionalDiscountAmount
                        ),
                        itemsSubtotal=totals.itemsSubtotal,
                        taxName=tax_name,
                        taxRate=tax_rate,
                        taxAmount=totals.taxAmount,
                        total=totals.total,
                        useKardex=KardexConfig().followTransaction,
                        registerAsExpense=create_purchase_entry.registerAsExpense,
                        status="pending",
                        observations=create_purchase_entry.observations,
                        items=items,
                        createdBy=created_by,
                        createdAt=now,
                        updatedAt=None,
                    )
                    return (
                        await self.purchase_entries_repo
                        .create_purchase_entry_with_session(
                            new_purchase.model_dump(),
                            session,
                        )
                    )

        return await self._run_with_retry(_create)

    async def update_purchase_entry(
        self,
        purchase_entry_id: str,
        update_purchase_entry: UpdatePurchaseEntry,
        *,
        branch_id: str,
    ) -> PurchaseEntryInDb:
        existing = await self.purchase_entries_repo.get_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
        )
        if existing is None:
            raise InvalidOperation("PURCHASE_ENTRY_NOT_FOUND")
        if existing.status != "pending":
            raise InvalidOperation("ONLY_PENDING_PURCHASE_ENTRIES_CAN_BE_EDITED")

        feature, settings_tax_name, settings_tax_rate = (
            await self._get_feature_and_tax_settings()
        )
        supplier_id = update_purchase_entry.supplierId or existing.supplierId
        supplier_doc_number = normalize_supplier_doc_number(
            update_purchase_entry.supplierDocNumber
            if update_purchase_entry.supplierDocNumber is not None
            else existing.supplierDocNumber
        )
        invoice_discount_percent = (
            update_purchase_entry.invoiceDiscountPercent
            if update_purchase_entry.invoiceDiscountPercent is not None
            else existing.invoiceDiscountPercent
        )
        additional_discount_percent = (
            update_purchase_entry.additionalDiscountPercent
            if update_purchase_entry.additionalDiscountPercent is not None
            else existing.additionalDiscountPercent
        )
        merged_items: list[CreatePurchaseEntryItem] | list[PurchaseEntryItem]
        merged_items = (
            update_purchase_entry.items
            if update_purchase_entry.items is not None
            else existing.items
        )

        self._validate_features(
            feature,
            invoice_discount_percent=invoice_discount_percent,
            additional_discount_percent=additional_discount_percent,
            items=merged_items,
        )

        await self._validate_branch(branch_id)
        supplier = await self._validate_supplier(supplier_id)
        await self._ensure_no_duplicate_document(
            supplier.id,
            supplier_doc_number,
            exclude_id=purchase_entry_id,
        )

        if update_purchase_entry.items is not None:
            tax_name = settings_tax_name
            tax_rate = settings_tax_rate
            items, totals = await self._prepare_items(
                update_purchase_entry.items,
                feature,
                invoice_discount_percent,
                additional_discount_percent,
                tax_rate=tax_rate,
            )
        else:
            tax_name = existing.taxName
            tax_rate = existing.taxRate
            items, totals = self._recalculate_existing_items(
                existing.items,
                feature,
                invoice_discount_percent,
                additional_discount_percent,
                tax_rate=tax_rate,
            )

        update_data = {
            "supplierId": supplier.id,
            "supplierName": supplier.name,
            "supplierDocNumber": supplier_doc_number,
            "docDate": (
                update_purchase_entry.docDate
                if update_purchase_entry.docDate is not None
                else existing.docDate
            ),
            "paymentType": (
                update_purchase_entry.paymentType
                if update_purchase_entry.paymentType is not None
                else existing.paymentType
            ),
            "invoiceDiscountPercent": invoice_discount_percent,
            "invoiceDiscountAmount": totals.invoiceDiscountAmount,
            "additionalDiscountPercent": additional_discount_percent,
            "additionalDiscountAmount": totals.additionalDiscountAmount,
            "itemsSubtotal": totals.itemsSubtotal,
            "taxName": tax_name,
            "taxRate": tax_rate,
            "taxAmount": totals.taxAmount,
            "total": totals.total,
            "useKardex": KardexConfig().followTransaction,
            "registerAsExpense": (
                update_purchase_entry.registerAsExpense
                if update_purchase_entry.registerAsExpense is not None
                else existing.registerAsExpense
            ),
            "observations": (
                update_purchase_entry.observations
                if update_purchase_entry.observations is not None
                else existing.observations
            ),
            "items": [item.model_dump() for item in items],
        }

        async def _update() -> PurchaseEntryInDb:
            updated = await self.purchase_entries_repo.update_purchase_entry_by_id(
                purchase_entry_id,
                branch_id,
                update_data,
            )
            if updated is None:
                raise InvalidOperation("PURCHASE_ENTRY_ALREADY_PROCESSED")
            return updated

        return await self._run_with_retry(_update)

    async def delete_purchase_entry(
        self,
        purchase_entry_id: str,
        *,
        branch_id: str,
    ) -> PurchaseEntryInDb:
        existing = await self.purchase_entries_repo.get_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
        )
        if existing is None:
            raise InvalidOperation("PURCHASE_ENTRY_NOT_FOUND")
        if existing.status != "pending":
            raise InvalidOperation("ONLY_PENDING_PURCHASE_ENTRIES_CAN_BE_DELETED")

        deleted = await self.purchase_entries_repo.soft_delete_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
            TimeTools.get_now_in_milliseconds(),
        )
        if deleted is None:
            raise InvalidOperation("PURCHASE_ENTRY_ALREADY_PROCESSED")
        return deleted

    async def cancel_purchase_entry(
        self,
        purchase_entry_id: str,
        body: CancelPurchaseEntry,
        *,
        branch_id: str,
        cancelled_by: UserInfo,
    ) -> PurchaseEntryInDb:
        existing = await self.purchase_entries_repo.get_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
        )
        if existing is None:
            raise InvalidOperation("PURCHASE_ENTRY_NOT_FOUND")
        if existing.status != "pending":
            raise InvalidOperation("ONLY_PENDING_PURCHASE_ENTRIES_CAN_BE_CANCELLED")

        cancelled = await self.purchase_entries_repo.cancel_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
            cancelled_by.model_dump(),
            TimeTools.get_now_in_milliseconds(),
            (body.reason or "").strip(),
        )
        if cancelled is None:
            raise InvalidOperation("PURCHASE_ENTRY_ALREADY_PROCESSED")
        return cancelled

    async def approve_purchase_entry(
        self,
        purchase_entry_id: str,
        body: ApprovePurchaseEntry,
        *,
        branch_id: str,
        approved_by: UserInfo,
    ) -> PurchaseEntryInDb:
        purchase = await self.purchase_entries_repo.get_purchase_entry_by_id(
            purchase_entry_id,
            branch_id,
        )
        if purchase is None:
            raise InvalidOperation("PURCHASE_ENTRY_NOT_FOUND")
        if purchase.status != "pending":
            raise InvalidOperation(
                "ONLY_PENDING_PURCHASE_ENTRIES_CAN_BE_APPROVED"
            )

        feature, settings_tax_name, settings_tax_rate = (
            await self._get_feature_and_tax_settings()
        )
        self._validate_features(
            feature,
            invoice_discount_percent=purchase.invoiceDiscountPercent,
            additional_discount_percent=purchase.additionalDiscountPercent,
            items=purchase.items,
        )

        branch = await self._validate_branch(branch_id)
        supplier = await self._validate_supplier(purchase.supplierId)

        use_kardex = KardexConfig().followTransaction
        register_as_expense = (
            body.registerAsExpense
            if body.registerAsExpense is not None
            else purchase.registerAsExpense
        )

        async def _approve() -> PurchaseEntryInDb:
            return await process_purchase_entry_approval(
                purchase,
                approved_by,
                use_kardex=use_kardex,
                register_as_expense=register_as_expense,
                feature=feature,
                supplier=supplier,
                is_commerce_branch=branch.isCommerce,
            )

        return await self._run_with_retry(_approve)

    async def _run_with_retry(
        self,
        operation: Callable[[], Awaitable[T]],
    ) -> T:
        for _ in range(3):
            try:
                return await operation()
            except OperationFailure as error:
                if error.code == 112:
                    await asyncio.sleep(0.3)
                    continue
                if error.code == 11000:
                    raise DocumentAlreadyExists("DOCUMENT_EXISTS")
                raise InvalidOperation(
                    "Error processing purchase entry \n" + str(error)
                )
            except KardexException:
                raise
            except Exception as error:
                raise InvalidOperation(
                    "Error processing purchase entry \n" + str(error)
                )

        raise InvalidOperation("Server is too busy, try again later")


purchase_entry_manager = PurchaseEntryManager(
    app_settings_tool=AppSettingsTool(),
    branches_tool=BranchesTool(),
)

__all__ = [
    "PurchaseEntryManager",
    "purchase_entry_manager",
]
