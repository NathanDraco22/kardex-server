from typing import Tuple, List
from kardex.core.inventory import (
    calculate_line_amount,
    fetch_product_types_and_price_factors_map,
)
from kardex.services.mongo_collections.v1 import (
    OrdersCollection,
    ProductAccountsCollection,
)
from kardex.repos.v1.common.models import DiscountType
from kardex.repos.v1.orders import CreateOrder, OrderInDb
from kardex.repos.v1.product_accounts import ProductAccountInDb
from kardex.tools import UuidTool, TimeTools, InsufficientBalanceError
from kardex.services import MongoService


def round_half_up_percentage(base_amount: int, pct: int) -> int:
    """Calcula `pct%` de `base_amount` con redondeo exacto mitad-hacia-arriba (`HALF_UP`)."""
    if base_amount <= 0 or pct <= 0:
        return 0
    clamped_pct = max(0, min(100, pct))
    return ((base_amount * clamped_pct) + 50) // 100


def compute_order_global_discount(
    items_net_total: int,
    discount_type: DiscountType | None,
    discount_value: int,
) -> tuple[DiscountType | None, int, int]:
    """Calcula `(discountType, discountValue, invoiceDiscount)` sobre `items_net_total`."""
    if discount_type == "percentage":
        pct = max(0, min(100, discount_value))
        return "percentage", pct, round_half_up_percentage(items_net_total, pct)
    if discount_type == "amount":
        amt = max(0, min(items_net_total, discount_value))
        return "amount", amt, amt
    return None, 0, 0


def normalize_order_totals(create_order: CreateOrder) -> None:
    """Recalcula subtotales, descuentos y totales de un pedido usando `priceUnitFactor`."""
    for item in create_order.saleItems:
        if item.price > 0 and item.quantity > 0:
            item.subTotal = calculate_line_amount(
                item.price,
                item.quantity,
                max(item.priceUnitFactor, 1),
            )
        else:
            item.subTotal = max(0, item.subTotal)
        if item.discountPercentage > 0:
            pct = max(0, min(100, item.discountPercentage))
            item.discountPercentage = pct
            item.totalDiscount = round_half_up_percentage(item.subTotal, pct)
        else:
            item.totalDiscount = max(0, min(item.subTotal, item.totalDiscount))
        item.total = max(0, item.subTotal - item.totalDiscount)

    items_net_total = sum(item.total for item in create_order.saleItems)
    resolved_type, resolved_value, invoice_discount = compute_order_global_discount(
        items_net_total,
        create_order.discountType,
        create_order.discountValue,
    )
    create_order.discountType = resolved_type
    create_order.discountValue = resolved_value
    create_order.invoiceDiscount = invoice_discount
    create_order.total = max(0, items_net_total - invoice_discount)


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
            product_types, price_unit_factors = (
                await fetch_product_types_and_price_factors_map(all_product_ids)
            )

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
                        consolidated_reservation.get(item.product.id, 0) + qty_to_reserve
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
                        product_id=p_id, product_name=p_name,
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
                        product_id=p_id, product_name=p_name,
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
                elif product_types.get(item.product.id, item.product.productType) != "item":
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
