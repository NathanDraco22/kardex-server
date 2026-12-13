from typing import Tuple, List
from kardex.core.inventory import (
    calculate_line_amount,
    fetch_product_types_and_price_factors_map,
)
from kardex.core.policies import (
    InvoiceDiscountType,
    InvoiceLineInput,
    InvoiceTotalsInput,
    InvoiceTotalsPolicy,
)
from kardex.services.mongo_collections.v1 import (
    OrdersCollection,
    ProductAccountsCollection,
)
from kardex.repos.v1.common.models import DiscountType, SaleItem
from kardex.repos.v1.orders import CreateOrder, OrderInDb
from kardex.repos.v1.product_accounts import ProductAccountInDb
from kardex.tools import UuidTool, TimeTools, InsufficientBalanceError
from kardex.services import MongoService


def compute_order_global_discount(
    items_net_total: int,
    discount_type: DiscountType | None,
    discount_value: int,
) -> tuple[DiscountType | None, int, int, int]:
    """Calcula `(discountType, discountValue, invoiceDiscount, total)` usando `InvoiceTotalsPolicy`
    sobre un total neto de líneas ya persistido (sin recalcular líneas históricas).
    """
    totals = InvoiceTotalsPolicy.calculate(
        InvoiceTotalsInput(
            lines=(
                InvoiceLineInput(
                    index=0,
                    price=max(items_net_total, 0),
                    quantity=1,
                    price_unit_factor=1,
                ),
            ),
            discount_type=discount_type,
            discount_value=discount_value,
            round_up=False,
        )
    )
    if discount_type == "percentage":
        resolved_type: DiscountType | None = "percentage"
        resolved_value = max(0, min(100, discount_value))
    elif discount_type == "amount":
        resolved_type = "amount"
        resolved_value = totals.invoice_discount
    else:
        resolved_type = None
        resolved_value = 0
    return resolved_type, resolved_value, totals.invoice_discount, totals.total


def _resolve_order_line_discount(item: SaleItem) -> tuple[InvoiceDiscountType, int]:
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


def normalize_order_items_and_totals(
    sale_items: list[SaleItem],
    discount_type: DiscountType | None,
    discount_value: int,
) -> tuple[DiscountType | None, int, int, int]:
    """Recalcula líneas y totales de un pedido delegando en `InvoiceTotalsPolicy`.

    Mutates ``sale_items`` in-place y retorna
    ``(discountType, discountValue, invoiceDiscount, total)``.
    """
    line_inputs: list[InvoiceLineInput] = []
    resolved_discounts: list[tuple[InvoiceDiscountType, int]] = []

    for index, item in enumerate(sale_items):
        line_discount_type, line_discount_value = _resolve_order_line_discount(item)
        resolved_discounts.append((line_discount_type, line_discount_value))

        if item.price > 0 and item.quantity > 0:
            line_price = item.price
            line_quantity = item.quantity
            line_price_unit_factor = max(item.priceUnitFactor, 1)
        else:
            line_price = max(item.subTotal, 0)
            line_quantity = 1
            line_price_unit_factor = 1

        line_inputs.append(
            InvoiceLineInput(
                index=index,
                price=line_price,
                quantity=line_quantity,
                price_unit_factor=line_price_unit_factor,
                discount_type=line_discount_type,
                discount_value=line_discount_value,
            )
        )

    totals = InvoiceTotalsPolicy.calculate(
        InvoiceTotalsInput(
            lines=tuple(line_inputs),
            discount_type=discount_type,
            discount_value=discount_value,
            round_up=False,
        )
    )

    for item, (line_discount_type, line_discount_value), line in zip(
        sale_items,
        resolved_discounts,
        totals.lines,
    ):
        item.subTotal = line.sub_total
        item.totalDiscount = line.total_discount
        item.total = line.total

        if line_discount_type == "percentage":
            item.discountType = "percentage"
            item.discountPercentage = line_discount_value
        elif line_discount_type == "amount":
            item.discountType = "amount"
            item.discountPercentage = 0
        else:
            item.discountType = None
            item.discountPercentage = 0

    if discount_type == "percentage":
        resolved_type: DiscountType | None = "percentage"
        resolved_value = max(0, min(100, discount_value))
    elif discount_type == "amount":
        resolved_type = "amount"
        resolved_value = totals.invoice_discount
    else:
        resolved_type = None
        resolved_value = 0

    return resolved_type, resolved_value, totals.invoice_discount, totals.total


def normalize_order_totals(create_order: CreateOrder) -> None:
    """Recalcula subtotales, descuentos y totales de un pedido delegando en `InvoiceTotalsPolicy`."""
    resolved_type, resolved_value, invoice_discount, total = (
        normalize_order_items_and_totals(
            create_order.saleItems,
            create_order.discountType,
            create_order.discountValue,
        )
    )
    create_order.discountType = resolved_type
    create_order.discountValue = resolved_value
    create_order.invoiceDiscount = invoice_discount
    create_order.total = total


async def process_order(
    create_order: CreateOrder,
) -> Tuple[OrderInDb, List[ProductAccountInDb]]:
    mongo_client = MongoService().client
    prd_account_col = ProductAccountsCollection.get_instance()
    order_col = OrdersCollection.get_instance()

    async with mongo_client.start_session() as session:
        async with await session.start_transaction():
            # ==========================================
            # 1. PREPARACIÓN DE DATOS
            # ==========================================
            all_product_ids = list({item.product.id for item in create_order.saleItems})
            (
                product_types,
                price_unit_factors,
            ) = await fetch_product_types_and_price_factors_map(all_product_ids)

            # Agrupamos por ID para saber la cantidad total a reservar solo en inventariables
            consolidated_reservation: dict[str, int] = {}
            id_name_map: dict[str, str] = {}

            for item in create_order.saleItems:
                resolved_type = product_types.get(
                    item.product.id, item.product.productType
                )
                item.product.productType = resolved_type
                item.priceUnitFactor = price_unit_factors.get(
                    item.product.id, max(item.priceUnitFactor, 1)
                )
                if resolved_type == "item":
                    qty_to_reserve = abs(item.quantity + item.bonQuantity)
                    consolidated_reservation[item.product.id] = (
                        consolidated_reservation.get(item.product.id, 0)
                        + qty_to_reserve
                    )
                id_name_map[item.product.id] = item.product.name

            # ==========================================
            # 2. OBTENER CUENTAS (SNAPSHOT READ)
            # ==========================================
            accounts_data = await prd_account_col.get_accounts_by_branch_id(
                branch_id=create_order.branchId,
                product_ids=all_product_ids,
                session=session,
            )

            accounts_dict = {
                acc["productId"]: ProductAccountInDb.model_validate(acc)
                for acc in accounts_data
            }

            # ==========================================
            # 3. VALIDACIÓN EN MEMORIA Y ASIGNACIÓN DE COSTOS
            # ==========================================
            bulk_reserve_data: list[tuple[str, int]] = []
            updated_product_accounts: List[ProductAccountInDb] = []

            for p_id, qty_needed in consolidated_reservation.items():
                p_name = id_name_map.get(p_id, "Producto Desconocido")

                if p_id not in accounts_dict:
                    raise InsufficientBalanceError(
                        f"El producto '{p_name}' no tiene cuenta en esta sucursal.",
                        product_id=p_id,
                        product_name=p_name,
                    )

                account = accounts_dict[p_id]

                # Cálculo de Stock Disponible Real
                current = account.currentStock
                promised = account.promiseStock if account.promiseStock else 0
                available = current - promised

                # Validación: ¿Hay suficiente "espacio libre" para reservar?
                if qty_needed > available:
                    raise InsufficientBalanceError(
                        f"Stock insuficiente para reservar '{p_name}'. "
                        f"Requerido: {qty_needed}, "
                        f"Físico: {current}, "
                        f"Comprometido: {promised}, "
                        f"Disponible: {available}",
                        product_id=p_id,
                        product_name=p_name,
                    )

                # Preparamos datos para el Bulk Write
                bulk_reserve_data.append((p_id, qty_needed))

                # Simulamos la actualización en memoria para el retorno
                # (Incrementamos el promiseStock)
                account.promiseStock = promised + qty_needed
                updated_product_accounts.append(account)

            # ASIGNAR COSTOS A LOS ITEMS DEL PEDIDO
            for item in create_order.saleItems:
                if item.product.id in accounts_dict:
                    item.cost = accounts_dict[item.product.id].averageCost
                elif (
                    product_types.get(item.product.id, item.product.productType)
                    != "item"
                ):
                    item.cost = 0

            # Recalcular totalCost y totales de venta con los costos y factores reales
            create_order.totalCost = sum(
                calculate_line_amount(
                    item.cost,
                    item.quantity + item.bonQuantity,
                    item.priceUnitFactor,
                )
                for item in create_order.saleItems
            )
            normalize_order_totals(create_order)

            # ==========================================
            # 4. RESERVA MASIVA (PERSISTENCIA)
            # ==========================================
            if bulk_reserve_data:
                await prd_account_col.bulk_add_to_promise_stock(
                    branch_id=create_order.branchId,
                    bulk_data=bulk_reserve_data,
                    session=session,
                )

            # ==========================================
            # 5. GUARDAR PEDIDO
            # ==========================================
            new_order_data = create_order.model_dump()
            new_order_data.update(
                {
                    "id": UuidTool.generate_uuid(),
                    "createdAt": TimeTools.get_now_in_milliseconds(),
                    # Guardamos los items con el costo actualizado
                    "saleItems": [item.model_dump() for item in create_order.saleItems],
                }
            )

            insert_result = await order_col.create_order_with_session(
                new_order_data,
                session=session,
            )
            new_order_in_db = OrderInDb.model_validate(insert_result)

            return new_order_in_db, updated_product_accounts
