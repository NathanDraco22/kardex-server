from typing import Any

from kardex.tools import UuidTool, TimeTools
from kardex.kardex_config import KardexConfig
from kardex.repos.v1.common.models import SaleItem
from kardex.repos.v1.invoices import CreateInvoice, InvoiceInDb
from kardex.repos.v1.product_accounts import ProductAccountInDb
from kardex.core.inventory import (
    InventoryBatchTransformer,
    InventoryExitBatchItem,
    InventoryEngine,
    calculate_line_amount,
    fetch_product_types_and_price_factors_map,
)
from kardex.core.counter_manager.counter_manager import CounterManager
from kardex.core.finance import ClientFinanceEngine, FinanceTransactionRequest
from kardex.repos.v1.clients import ClientInDb

from kardex.services import MongoService

from kardex.services.mongo_collections.v1 import (
    InvoicesCollection,
    ProductTransactionsCollection,
    ProductAccountsCollection,
    ClientsCollection,
    ClientTransactionsCollection,
    OrdersCollection,
)

from kardex.core.fiscal import FiscalProvider, NoOpFiscalProvider
from kardex.core.policies import (
    InvoiceDiscountType,
    InvoiceLineInput,
    InvoiceTotalsInput,
    InvoiceTotalsPolicy,
)
from kardex.core.invoice_register.process_bank_accounts import (
    resolve_invoice_bank_accounts,
    resolve_use_bank_accounts_flag,
)
from kardex.core.invoice_register.process_mixed_payment import (
    ensure_mixed_payments_enabled,
    normalize_mixed_payments,
    process_mixed_payment,
    validate_mixed_payment,
)


async def _prepare_and_execute_invoice_inventory(
    create_invoice: CreateInvoice,
    invoice_id: str,
    session: Any,
    product_account_col: ProductAccountsCollection,
    prd_transaction_col: ProductTransactionsCollection,
    is_order_fulfillment: bool = False,
) -> dict[str, ProductAccountInDb]:
    """Procesa la salida de inventario únicamente para ítems inventariables (`productType == 'item'`)."""
    product_ids = list({item.product.id for item in create_invoice.saleItems})
    product_types, price_unit_factors = await fetch_product_types_and_price_factors_map(
        product_ids
    )

    accounts_data = await product_account_col.get_accounts_by_branch_id(
        branch_id=create_invoice.branchId,
        product_ids=product_ids,
        session=session,
    )
    accounts_dict = {
        acc["productId"]: ProductAccountInDb.model_validate(acc)
        for acc in accounts_data
    }

    inventory_indices: list[int] = []
    batch_items: list[InventoryExitBatchItem] = []

    for idx, item in enumerate(create_invoice.saleItems):
        resolved_type = product_types.get(item.product.id, item.product.productType)
        item.product.productType = resolved_type
        item.priceUnitFactor = price_unit_factors.get(
            item.product.id, max(item.priceUnitFactor, 1)
        )

        if resolved_type == "item":
            total_qty = abs(item.quantity + item.bonQuantity)
            inventory_indices.append(idx)
            batch_items.append(
                InventoryExitBatchItem(
                    product_id=item.product.id,
                    quantity=total_qty,
                    product_name=item.product.name,
                )
            )
        else:
            account = accounts_dict.get(item.product.id)
            item.cost = account.averageCost if account is not None else 0

    if batch_items:
        batch_result = InventoryBatchTransformer.prepare_exit(
            branch_id=create_invoice.branchId,
            items=batch_items,
            existing_accounts_dict=accounts_dict,
            document_id=invoice_id,
            doc_number=create_invoice.docNumber,
            tx_type="exit",
            tx_subtype="invoice",
            is_order_fulfillment=is_order_fulfillment,
        )

        for batch_pos, item_idx in enumerate(inventory_indices):
            create_invoice.saleItems[item_idx].cost = batch_result.assigned_costs[
                batch_pos
            ]

        if is_order_fulfillment:
            await product_account_col.bulk_dispatch_promise_stock(
                branch_id=create_invoice.branchId,
                bulk_data=batch_result.stock_subtractions,
                session=session,
            )
            created_transactions_data = [
                t.model_dump() for t in batch_result.transactions
            ]
            if created_transactions_data:
                await prd_transaction_col.create_many_product_transactions_with_session(
                    created_transactions_data, session=session
                )
        else:
            await InventoryEngine.execute_exit(
                branch_id=create_invoice.branchId,
                batch_result=batch_result,
                session=session,
                account_col=product_account_col,
                transaction_col=prd_transaction_col,
                allow_negative=KardexConfig().letInvoiceWithNegative,
            )

    create_invoice.totalCost = sum(
        calculate_line_amount(
            item.cost,
            item.quantity + item.bonQuantity,
            item.priceUnitFactor,
        )
        for item in create_invoice.saleItems
    )

    return accounts_dict


def _resolve_line_discount(item: SaleItem) -> tuple[InvoiceDiscountType, int]:
    """Determina el tipo y valor solicitado de descuento de una línea."""

    if item.discountType == "percentage":
        return "percentage", max(0, min(item.discountPercentage, 100))
    if item.discountType == "amount":
        return "amount", max(0, item.totalDiscount)
    if item.discountPercentage > 0:
        return "percentage", min(item.discountPercentage, 100)
    if item.totalDiscount > 0:
        return "amount", item.totalDiscount
    return "none", 0


def normalize_invoice_discounts(
    create_invoice: CreateInvoice, *, round_up: bool = False
) -> None:
    """Valida y normaliza los subtotales y descuentos por ítem y el descuento global.

    En modo normal delega en ``InvoiceTotalsPolicy``, que trabaja en
    micro-centavos, redondea una sola vez a nivel de totales y reparte los
    centavos residuales entre las líneas para que la suma de líneas cuadre con
    la cabecera.

    Con `round_up=True` se reproduce el modo legado: subtotales de línea hacia
    arriba y descuentos hacia abajo a unidades enteras de la moneda.
    """
    line_inputs: list[InvoiceLineInput] = []
    resolved_discounts: list[tuple[InvoiceDiscountType, int]] = []

    for index, item in enumerate(create_invoice.saleItems):
        discount_type, discount_value = _resolve_line_discount(item)
        resolved_discounts.append((discount_type, discount_value))

        if item.price > 0 and item.quantity > 0:
            line_price = item.price
            line_quantity = item.quantity
            line_price_unit_factor = item.priceUnitFactor
        else:
            # Fallback histórico: sin precio o cantidad válidos se conserva
            # el subtotal recibido como monto base de la línea.
            line_price = max(item.subTotal, 0)
            line_quantity = 1
            line_price_unit_factor = 1

        line_inputs.append(
            InvoiceLineInput(
                index=index,
                price=line_price,
                quantity=line_quantity,
                price_unit_factor=line_price_unit_factor,
                discount_type=discount_type,
                discount_value=discount_value,
            )
        )

    totals = InvoiceTotalsPolicy.calculate(
        InvoiceTotalsInput(
            lines=tuple(line_inputs),
            discount_type=create_invoice.discountType,
            discount_value=create_invoice.discountValue,
            round_up=round_up,
        )
    )

    for item, (discount_type, discount_value), line in zip(
        create_invoice.saleItems,
        resolved_discounts,
        totals.lines,
    ):
        item.subTotal = line.sub_total
        item.totalDiscount = line.total_discount
        item.total = line.total

        if discount_type == "percentage":
            item.discountType = "percentage"
            item.discountPercentage = discount_value
        elif discount_type == "amount":
            item.discountType = "amount"
            item.discountPercentage = 0
        else:
            item.discountType = None
            item.discountPercentage = 0

    create_invoice.itemDiscounts = totals.item_discounts
    create_invoice.invoiceDiscount = totals.invoice_discount
    create_invoice.total = totals.total

    if create_invoice.discountType == "percentage":
        create_invoice.discountValue = max(0, min(100, create_invoice.discountValue))
    elif create_invoice.discountType == "amount":
        create_invoice.discountValue = totals.invoice_discount
    else:
        create_invoice.discountType = None
        create_invoice.discountValue = 0


async def process_invoice(
    create_invoice: CreateInvoice,
    *,
    round_up: bool = False,
    fiscal_provider: FiscalProvider | None = None,
    use_bank_accounts: bool | None = None,
) -> tuple[InvoiceInDb, ClientInDb]:
    mongo_client = MongoService().client

    prd_transaction_col = ProductTransactionsCollection.get_instance()
    product_account_col = ProductAccountsCollection.get_instance()
    invoice_col = InvoicesCollection.get_instance()
    order_col = OrdersCollection.get_instance()
    client_col = ClientsCollection.get_instance()
    client_tx_col = ClientTransactionsCollection.get_instance()

    async with mongo_client.start_session() as session:
        async with await session.start_transaction():
            new_invoice_id = UuidTool.generate_uuid()
            current_time = TimeTools.get_now_in_milliseconds()

            if len(create_invoice.docNumber) == 0:
                create_invoice.docNumber = await CounterManager().next_invoice_number(
                    session=session
                )

            is_order_fulfillment = bool(
                create_invoice.orderNumber and create_invoice.status == "open"
            )

            await _prepare_and_execute_invoice_inventory(
                create_invoice=create_invoice,
                invoice_id=new_invoice_id,
                session=session,
                product_account_col=product_account_col,
                prd_transaction_col=prd_transaction_col,
                is_order_fulfillment=is_order_fulfillment,
            )

            normalize_invoice_discounts(create_invoice, round_up=round_up)
            mixed_decision = validate_mixed_payment(
                payment_type=create_invoice.paymentType,
                total=create_invoice.total,
                parts=create_invoice.mixedPayments,
            )
            if create_invoice.paymentType == "mixed":
                await ensure_mixed_payments_enabled()
                create_invoice.mixedPayments = normalize_mixed_payments(
                    create_invoice.mixedPayments,
                    mixed_decision,
                )
            resolved_use_bank_accounts = await resolve_use_bank_accounts_flag(
                use_bank_accounts
            )
            await resolve_invoice_bank_accounts(
                create_invoice,
                use_bank_accounts=resolved_use_bank_accounts,
            )
            provider = fiscal_provider or NoOpFiscalProvider()
            await provider.prepare_before_issue(create_invoice, session=session)

            if create_invoice.status == "draft":
                create_invoice.status = "open"

            new_invoice_data = create_invoice.model_dump()
            new_invoice_data.update(
                {
                    "id": new_invoice_id,
                    "createdAt": current_time,
                    "status": "paid"
                    if create_invoice.paymentType != "credit"
                    else "open",
                    "amountPaid": create_invoice.total
                    if create_invoice.paymentType != "credit"
                    else 0,
                    "paidAt": current_time
                    if create_invoice.paymentType != "credit"
                    else None,
                    "saleItems": [
                        item.model_dump() for item in create_invoice.saleItems
                    ],
                }
            )

            await invoice_col.create_invoice_with_session(
                new_invoice_data, session=session
            )
            new_invoice_in_db = InvoiceInDb.model_validate(new_invoice_data)
            await provider.commit_after_save(new_invoice_in_db, session=session)

            # ==========================================
            # 4. ACTUALIZAR PEDIDO (USANDO TU MÉTODO EXISTENTE)
            # ==========================================
            if create_invoice.orderNumber:
                # Sincronizamos la orden completada con los totales y descuento finales de la factura
                order_update_payload = {
                    "invoiceId": new_invoice_id,
                    "status": "completed",
                    "discountType": new_invoice_in_db.discountType,
                    "discountValue": new_invoice_in_db.discountValue,
                    "invoiceDiscount": new_invoice_in_db.invoiceDiscount,
                    "total": new_invoice_in_db.total,
                    "updatedAt": current_time,
                }

                await order_col.update_order_by_doc_number(
                    doc_number=create_invoice.orderNumber,
                    order=order_update_payload,  # <--- Pasamos el dict aquí
                    session=session,
                )

            # ==========================================
            # 5. GESTIÓN FINANCIERA
            # ==========================================

            # A. Cargo (Deuda)
            client_account = await ClientFinanceEngine.process_movement(
                request=FinanceTransactionRequest(
                    client_id=create_invoice.clientId,
                    amount=new_invoice_in_db.total,
                    document_id=new_invoice_id,
                    doc_number=new_invoice_in_db.docNumber,
                    subtype="invoice",
                ),
                session=session,
                client_col=client_col,
                client_tx_col=client_tx_col,
            )

            # B. Pago Contado (Abono)
            if new_invoice_in_db.paymentType != "credit":
                client_account = await ClientFinanceEngine.process_movement(
                    request=FinanceTransactionRequest(
                        client_id=create_invoice.clientId,
                        amount=-(new_invoice_in_db.total),
                        document_id=new_invoice_id,
                        doc_number=new_invoice_in_db.docNumber,
                        subtype="invoice",
                    ),
                    session=session,
                    client_col=client_col,
                    client_tx_col=client_tx_col,
                )

            if new_invoice_in_db.paymentType == "mixed":
                await process_mixed_payment(
                    invoice=new_invoice_in_db,
                    mixed_payments=create_invoice.mixedPayments,
                    decision=mixed_decision,
                    session=session,
                )

            return new_invoice_in_db, client_account


async def process_anon_invoice(
    create_invoice: CreateInvoice,
    *,
    round_up: bool = False,
    fiscal_provider: FiscalProvider | None = None,
    use_bank_accounts: bool | None = None,
) -> tuple[InvoiceInDb, list[ProductAccountInDb]]:
    """
    Procesa una factura anónima (venta de mostrador) utilizando el motor de inventario unificado.
    """
    mongo_client = MongoService().client

    prd_transaction_col = ProductTransactionsCollection.get_instance()
    product_account_col = ProductAccountsCollection.get_instance()
    invoice_col = InvoicesCollection.get_instance()

    async with mongo_client.start_session() as session:
        async with await session.start_transaction():
            new_invoice_doc_id = UuidTool.generate_uuid()
            current_time = TimeTools.get_now_in_milliseconds()
            if len(create_invoice.docNumber) == 0:
                create_invoice.docNumber = await CounterManager().next_invoice_number(
                    session=session
                )

            accounts_dict = await _prepare_and_execute_invoice_inventory(
                create_invoice=create_invoice,
                invoice_id=new_invoice_doc_id,
                session=session,
                product_account_col=product_account_col,
                prd_transaction_col=prd_transaction_col,
                is_order_fulfillment=False,
            )

            normalize_invoice_discounts(create_invoice, round_up=round_up)
            mixed_decision = validate_mixed_payment(
                payment_type=create_invoice.paymentType,
                total=create_invoice.total,
                parts=create_invoice.mixedPayments,
            )
            if create_invoice.paymentType == "mixed":
                await ensure_mixed_payments_enabled()
                create_invoice.mixedPayments = normalize_mixed_payments(
                    create_invoice.mixedPayments,
                    mixed_decision,
                )
            resolved_use_bank_accounts = await resolve_use_bank_accounts_flag(
                use_bank_accounts
            )
            await resolve_invoice_bank_accounts(
                create_invoice,
                use_bank_accounts=resolved_use_bank_accounts,
            )
            provider = fiscal_provider or NoOpFiscalProvider()
            await provider.prepare_before_issue(create_invoice, session=session)

            # 6. GUARDAR LA FACTURA
            new_invoice_data = create_invoice.model_dump()
            new_invoice_data.update(
                {
                    "id": new_invoice_doc_id,
                    "createdAt": current_time,
                    "paidAt": current_time,  # Al ser anónima/contado, se paga al instante
                    "amountPaid": create_invoice.total,
                    # Guardamos los items ya con su campo 'cost' actualizado
                    "saleItems": [
                        item.model_dump() for item in create_invoice.saleItems
                    ],
                }
            )

            insert_result = await invoice_col.create_invoice_with_session(
                new_invoice_data,
                session=session,
            )

            new_invoice_in_db = InvoiceInDb.model_validate(insert_result)
            await provider.commit_after_save(new_invoice_in_db, session=session)

            if new_invoice_in_db.paymentType == "mixed":
                await process_mixed_payment(
                    invoice=new_invoice_in_db,
                    mixed_payments=create_invoice.mixedPayments,
                    decision=mixed_decision,
                    session=session,
                )

            # 7. PREPARAR RETORNO (Cuentas actualizadas)
            updated_accounts = list(accounts_dict.values())

            return new_invoice_in_db, updated_accounts
