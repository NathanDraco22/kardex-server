from typing import Any

from kardex.core.inventory import (
    InventoryBatchTransformer,
    InventoryEngine,
    InventoryEntryBatchItem,
)
from kardex.core.policies.inventory import PurchaseEntryFeaturePolicy
from kardex.repos.v1.common.models import UserInfo
from kardex.repos.v1.expenses import ExpensesRepository
from kardex.repos.v1.product_accounts import ProductAccountInDb
from kardex.repos.v1.purchase_entries import (
    PurchaseEntryInDb,
    PurchaseEntryItem,
)
from kardex.repos.v1.suppliers.models.supplier_model import SupplierInDb
from kardex.services import MongoService
from kardex.services.mongo_collections.v1 import (
    ProductAccountsCollection,
    ProductSaleProfilesCollection,
    ProductStatsCollection,
    ProductTransactionsCollection,
    PurchaseEntriesCollection,
)
from kardex.services.mongo_collections.v1.product_sale_profiles_collection import (
    UpdateSaleProfileOperation,
)
from kardex.tools import InvalidOperation, TimeTools

from ._shared import (
    SALE_PRICE_FIELDS,
    build_purchase_entry_expense,
    recalculate_purchase_items,
    resolve_discount_basis_points,
)


def _build_sale_price_plan(
    items: list[PurchaseEntryItem],
    branch_id: str,
    profiles: dict[tuple[str, str], dict[str, Any]],
) -> tuple[list[UpdateSaleProfileOperation], list[dict[str, Any]]]:
    updates: list[UpdateSaleProfileOperation] = []
    new_profiles: list[dict[str, Any]] = []

    for item in items:
        if item.updatedSalePrice is None or item.updatedSalePrice <= 0:
            continue

        field = SALE_PRICE_FIELDS.get(item.selectedPriceLevel, "salePrice")
        profile = profiles.get((branch_id, item.productId))
        previous = int(profile.get(field) or 0) if profile else 0
        item.previousSalePrice = previous

        if item.updatedSalePrice == previous:
            continue

        if profile is None:
            new_profiles.append(
                {
                    "branchId": branch_id,
                    "productId": item.productId,
                    "salePrice": 0,
                    "salePrice2": 0,
                    "salePrice3": 0,
                    "salePrice4": 0,
                    "salePrice5": 0,
                    "salePrice6": 0,
                    "discounts": [],
                    field: item.updatedSalePrice,
                }
            )
        else:
            updates.append(
                UpdateSaleProfileOperation(
                    branchId=branch_id,
                    productId=item.productId,
                    data={field: item.updatedSalePrice},
                )
            )

    return updates, new_profiles


async def process_purchase_entry_approval(
    purchase_entry: PurchaseEntryInDb,
    approved_by: UserInfo,
    *,
    use_kardex: bool,
    register_as_expense: bool,
    feature: PurchaseEntryFeaturePolicy,
    supplier: SupplierInDb,
    is_commerce_branch: bool,
) -> PurchaseEntryInDb:
    """Aprueba una compra pendiente dentro de una sola transacción Mongo.

    Orden: recalcular, leer perfiles de venta, registrar gasto/CxP, mover
    inventario y marcar la compra como aprobada condicionalmente. Cualquier
    fallo aborta la transacción y no deja stock ni gastos parciales.
    """

    mongo_client = MongoService().client

    purchase_col = PurchaseEntriesCollection.get_instance()
    account_col = ProductAccountsCollection.get_instance()
    profile_col = ProductSaleProfilesCollection.get_instance()
    stats_col = ProductStatsCollection.get_instance()
    transaction_col = ProductTransactionsCollection.get_instance()
    expenses_repo = ExpensesRepository.get_instance()

    async with mongo_client.start_session() as session:
        async with await session.start_transaction():
            current = await purchase_col.fetch_purchase_entry_by_id(
                purchase_entry.id,
                purchase_entry.branchId,
                session=session,
            )
            if current is None:
                raise InvalidOperation("PURCHASE_ENTRY_NOT_FOUND")
            if current.get("status") != "pending":
                raise InvalidOperation("PURCHASE_ALREADY_PROCESSED")

            purchase = PurchaseEntryInDb.model_validate(current)

            invoice_bp, additional_bp = resolve_discount_basis_points(
                purchase.invoiceDiscountPercent,
                purchase.additionalDiscountPercent,
                allows_invoice_discount=feature.allows_invoice_discount,
                allows_additional_discount=feature.allows_additional_discount,
            )
            cost_invoice_bp = (
                invoice_bp if feature.applies_global_discounts_to_cost else 0
            )
            cost_additional_bp = (
                additional_bp if feature.applies_global_discounts_to_cost else 0
            )

            items, totals = recalculate_purchase_items(
                purchase.items,
                invoice_basis_points=invoice_bp,
                additional_basis_points=additional_bp,
                cost_invoice_basis_points=cost_invoice_bp,
                cost_additional_basis_points=cost_additional_bp,
                tax_rate=purchase.taxRate,
            )

            sale_price_updates: list[UpdateSaleProfileOperation] = []
            new_sale_profiles: list[dict[str, Any]] = []
            items_with_sale_price = [
                item
                for item in items
                if item.updatedSalePrice is not None
                and item.updatedSalePrice > 0
            ]
            if feature.allows_sale_price_update and items_with_sale_price:
                profile_documents = (
                    await profile_col
                    .fetch_product_sale_profiles_by_branch_products_with_session(
                        purchase.branchId,
                        [item.productId for item in items_with_sale_price],
                        session,
                    )
                )
                profiles: dict[tuple[str, str], dict[str, Any]] = {
                    (
                        str(profile.get("branchId") or purchase.branchId),
                        str(profile.get("productId") or ""),
                    ): profile
                    for profile in profile_documents
                }

                sale_price_updates, new_sale_profiles = _build_sale_price_plan(
                    items,
                    purchase.branchId,
                    profiles,
                )

            expense_id: str | None = None
            if register_as_expense:
                create_expense = build_purchase_entry_expense(
                    doc_number=purchase.docNumber,
                    supplier=supplier,
                    branch_id=purchase.branchId,
                    doc_date=purchase.docDate,
                    total=totals.total,
                    payment_type=purchase.paymentType,
                    supplier_doc_number=purchase.supplierDocNumber,
                    observations=purchase.observations,
                    created_by=approved_by,
                )
                expense = await expenses_repo.create_expense(
                    create_expense,
                    session=session,
                )
                expense_id = expense.id

            if use_kardex:
                batch_items = [
                    InventoryEntryBatchItem(
                        product_id=item.productId,
                        quantity=item.quantity + item.bonusQuantity,
                        unit_cost=item.effectivePriceUnitCost,
                    )
                    for item in items
                ]

                existing_accounts_data = await account_col.get_accounts_by_branch_id(
                    branch_id=purchase.branchId,
                    product_ids=[item.product_id for item in batch_items],
                    session=session,
                )
                accounts_dict = {
                    account["productId"]: ProductAccountInDb.model_validate(account)
                    for account in existing_accounts_data
                }

                batch_result = InventoryBatchTransformer.prepare_entry(
                    branch_id=purchase.branchId,
                    is_commerce_branch=is_commerce_branch,
                    items=batch_items,
                    existing_accounts_dict=accounts_dict,
                    document_id=purchase.id,
                    doc_number=purchase.docNumber,
                    tx_type="entry",
                    tx_subtype="purchase",
                )

                await InventoryEngine.execute_entry(
                    branch_id=purchase.branchId,
                    batch_result=batch_result,
                    session=session,
                    account_col=account_col,
                    profile_col=profile_col,
                    stats_col=stats_col,
                    transaction_col=transaction_col,
                )
            else:
                await account_col.bulk_add_product_accounts_direct(
                    branch_id=purchase.branchId,
                    items=[
                        {
                            "productId": item.productId,
                            "quantity": item.quantity + item.bonusQuantity,
                            "cost": item.effectivePriceUnitCost,
                        }
                        for item in items
                    ],
                    session=session,
                )

            if new_sale_profiles:
                # Se usa upsert (no `$setOnInsert`) porque `InventoryEngine`
                # pudo crear el perfil con precios en 0 al registrar la entrada.
                await profile_col.bulk_upsert_product_sale_profiles(
                    new_sale_profiles,
                    session=session,
                )
            if sale_price_updates:
                await profile_col.bulk_update_product_sale_profiles(
                    sale_price_updates,
                    session=session,
                )

            approved_at = TimeTools.get_now_in_milliseconds()
            update_fields = {
                "useKardex": use_kardex,
                "registerAsExpense": register_as_expense,
                "expenseId": expense_id,
                "approvedBy": approved_by.model_dump(),
                "approvedAt": approved_at,
                "items": [item.model_dump() for item in items],
                "itemsSubtotal": totals.itemsSubtotal,
                "invoiceDiscountAmount": totals.invoiceDiscountAmount,
                "additionalDiscountAmount": totals.additionalDiscountAmount,
                "total": totals.total,
            }

            marked = await purchase_col.mark_approved_with_session(
                purchase.id,
                purchase.branchId,
                update_fields,
                session,
            )
            if not marked:
                raise InvalidOperation("PURCHASE_ALREADY_PROCESSED")

            updated = await purchase_col.fetch_purchase_entry_by_id(
                purchase.id,
                purchase.branchId,
                session=session,
            )
            if updated is None:
                raise InvalidOperation("PURCHASE_ENTRY_NOT_FOUND")
            return PurchaseEntryInDb.model_validate(updated)
