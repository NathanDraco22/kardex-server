from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.api.v1.orders.orders_controller import OrdersController
from kardex.core.order_register.process_order import normalize_order_totals
from kardex.repos.v1.common.models import (
    ClientInfo,
    DiscountType,
    ProductItem,
    SaleItem,
    UserInfo,
)
from kardex.repos.v1.orders import CreateOrder, OrderInDb, UpdateOrder
from kardex.repos.v1.orders.models.order_model import OrderStatus


def _build_sale_item(price: int = 1000, quantity: int = 2) -> SaleItem:
    return SaleItem(
        product=ProductItem(
            id="prod-1",
            name="Producto Prueba",
            code="P1",
            unitName="Unidad",
            productType="item",
        ),
        cost=500,
        price=price,
        quantity=quantity,
        subTotal=price * quantity,
        total=price * quantity,
    )


def _build_order(
    *,
    status: OrderStatus = "draft",
    discount_type: DiscountType | None = None,
    discount_value: int = 0,
    invoice_discount: int = 0,
    total: int = 2000,
) -> OrderInDb:
    return OrderInDb(
        id="ord-1",
        branchId="br-1",
        clientId="cl-1",
        clientInfo=ClientInfo(name="Cliente Demo", phone="99999999"),
        docNumber="ORD-0001",
        saleItems=[_build_sale_item(price=1000, quantity=2)],
        status=status,
        paymentType="cash",
        discountType=discount_type,
        discountValue=discount_value,
        invoiceDiscount=invoice_discount,
        totalCost=1000,
        total=total,
        createdBy=UserInfo(id="u-1", name="Admin"),
        createdAt=1700000000000,
    )


def test_normalize_order_totals_computes_percentage_and_amount_discounts():
    pct_order = CreateOrder(
        branchId="br-1",
        clientId="cl-1",
        clientInfo=ClientInfo(name="Cliente Demo", phone="99999999"),
        saleItems=[_build_sale_item(price=1000, quantity=2)],
        status="draft",
        paymentType="cash",
        discountType="percentage",
        discountValue=10,
        totalCost=1000,
        total=2000,
        createdBy=UserInfo(id="u-1", name="Admin"),
    )
    normalize_order_totals(pct_order)
    assert pct_order.invoiceDiscount == 200
    assert pct_order.total == 1800

    amt_order = pct_order.model_copy(
        update={"discountType": "amount", "discountValue": 5000}
    )
    normalize_order_totals(amt_order)
    assert amt_order.discountValue == 2000
    assert amt_order.invoiceDiscount == 2000
    assert amt_order.total == 0

    cleared_order = amt_order.model_copy(
        update={"discountType": None, "discountValue": 500}
    )
    normalize_order_totals(cleared_order)
    assert cleared_order.discountValue == 0
    assert cleared_order.invoiceDiscount == 0
    assert cleared_order.total == 2000

    # Caso borde HALF_UP: 1005 * 50% = 502.5 -> 503 (igual que Dart)
    half_up_order = CreateOrder(
        branchId="br-1",
        clientId="cl-1",
        clientInfo=ClientInfo(name="Cliente Demo", phone="99999999"),
        saleItems=[_build_sale_item(price=1005, quantity=1)],
        status="draft",
        paymentType="cash",
        discountType="percentage",
        discountValue=50,
        totalCost=500,
        total=1005,
        createdBy=UserInfo(id="u-1", name="Admin"),
    )
    normalize_order_totals(half_up_order)
    assert half_up_order.invoiceDiscount == 503
    assert half_up_order.total == 502


def test_normalize_order_totals_uses_invoice_totals_policy_residual_distribution():
    """3 líneas de 100/3 deben repartir 34, 33, 33 y cuadrar en 100 (paridad con InvoiceTotalsPolicy)."""
    items = [
        SaleItem(
            product=ProductItem(
                id=f"prod-{i}",
                name=f"Producto {i}",
                code=f"P{i}",
                unitName="Unidad",
                productType="item",
            ),
            cost=10,
            price=100,
            quantity=1,
            priceUnitFactor=3,
            subTotal=0,
            total=0,
        )
        for i in range(3)
    ]
    order = CreateOrder(
        branchId="br-1",
        clientId="cl-1",
        clientInfo=ClientInfo(name="Cliente Demo", phone="99999999"),
        saleItems=items,
        status="draft",
        paymentType="cash",
        totalCost=30,
        total=0,
        createdBy=UserInfo(id="u-1", name="Admin"),
    )
    normalize_order_totals(order)
    assert [item.subTotal for item in order.saleItems] == [34, 33, 33]
    assert [item.total for item in order.saleItems] == [34, 33, 33]
    assert order.total == 100


@pytest.mark.asyncio
async def test_update_order_open_persists_discount_only():
    from fastapi import HTTPException

    existing = _build_order(status="open", total=2000)
    orders_repo = MagicMock()
    orders_repo.get_order_by_id = AsyncMock(return_value=existing)
    orders_repo.update_order_discount_by_id = AsyncMock(
        side_effect=lambda _id, payload: existing.model_copy(
            update=payload.model_dump(exclude_unset=True)
        )
    )

    controller = OrdersController(
        orders_repo=orders_repo,
        users_repo=MagicMock(),
        app_settings_tool=MagicMock(),
    )

    res = await controller.update_order_draft_by_id(
        "ord-1",
        UpdateOrder(discountType="percentage", discountValue=10),
    )
    assert res.invoiceDiscount == 200
    assert res.total == 1800

    with pytest.raises(HTTPException) as exc_info:
        await controller.update_order_draft_by_id(
            "ord-1",
            UpdateOrder(saleItems=[_build_sale_item(price=500, quantity=1)]),
        )
    assert exc_info.value.status_code == 400


@pytest.mark.asyncio
async def test_update_order_draft_applies_modifies_and_clears_discount():
    existing = _build_order(status="draft", total=2000)
    orders_repo = MagicMock()
    orders_repo.get_order_by_id = AsyncMock(return_value=existing)
    orders_repo.update_order_draft_by_id = AsyncMock(
        side_effect=lambda _id, payload: existing.model_copy(
            update=payload.model_dump(exclude_unset=True)
        )
    )

    controller = OrdersController(
        orders_repo=orders_repo,
        users_repo=MagicMock(),
        app_settings_tool=MagicMock(),
    )

    # 1. Aplicar 15% de descuento
    res1 = await controller.update_order_draft_by_id(
        "ord-1",
        UpdateOrder(discountType="percentage", discountValue=15),
    )
    assert res1.discountType == "percentage"
    assert res1.discountValue == 15
    assert res1.invoiceDiscount == 300
    assert res1.total == 1700

    # 2. Quitar descuento enviando discountType=None
    res2 = await controller.update_order_draft_by_id(
        "ord-1",
        UpdateOrder(discountType=None, discountValue=0),
    )
    assert res2.discountType is None
    assert res2.discountValue == 0
    assert res2.invoiceDiscount == 0
    assert res2.total == 2000


@pytest.mark.asyncio
async def test_convert_order_to_invoice_inherits_and_allows_discount_override():
    order = _build_order(
        status="draft",
        discount_type="percentage",
        discount_value=10,
        invoice_discount=200,
        total=1800,
    )
    completed = order.model_copy(update={"status": "completed", "invoiceId": "inv-1"})

    orders_repo = MagicMock()
    orders_repo.get_order_by_id = AsyncMock(
        side_effect=[order, completed, order, completed, order, completed]
    )

    users_repo = MagicMock()
    users_repo.get_user_by_id = AsyncMock(
        return_value=SimpleNamespace(username="admin")
    )

    app_settings_tool = MagicMock()
    app_settings_tool.get_current_app_settings = AsyncMock(return_value=None)

    controller = OrdersController(
        orders_repo=orders_repo,
        users_repo=users_repo,
        app_settings_tool=app_settings_tool,
    )
    captured_invoices = []

    async def _fake_regis(create_invoice):
        captured_invoices.append(create_invoice)
        return SimpleNamespace(id="inv-1"), []

    controller.invoice_register = MagicMock()
    controller.invoice_register.regis_invoice = AsyncMock(side_effect=_fake_regis)

    # Hereda descuento de la cotización
    await controller.convert_order_to_invoice("ord-1")
    assert captured_invoices[0].discountType == "percentage"
    assert captured_invoices[0].discountValue == 10

    # Override borrando descuento al facturar
    await controller.convert_order_to_invoice(
        "ord-1",
        discount_type=None,
        discount_value=0,
        override_discount=True,
    )
    assert captured_invoices[1].discountType is None
    assert captured_invoices[1].discountValue == 0

    # Override parcial solo con discountValue hereda discountType de la orden
    await controller.convert_order_to_invoice(
        "ord-1",
        discount_value=15,
        has_discount_value=True,
    )
    assert captured_invoices[2].discountType == "percentage"
    assert captured_invoices[2].discountValue == 15


@pytest.mark.asyncio
async def test_update_order_draft_normalizes_fractional_items_with_policy():
    """Al actualizar saleItems en draft con factor 3 y descuento global, usa InvoiceTotalsPolicy."""
    existing = _build_order(
        status="draft",
        discount_type="percentage",
        discount_value=10,
        invoice_discount=200,
        total=1800,
    )
    fractional_items = [
        SaleItem(
            product=ProductItem(
                id=f"prod-{i}",
                name=f"Producto {i}",
                code=f"P{i}",
                unitName="Unidad",
                productType="item",
            ),
            cost=10,
            price=100,
            quantity=1,
            priceUnitFactor=3,
            subTotal=33,
            total=33,
        )
        for i in range(3)
    ]

    orders_repo = MagicMock()
    orders_repo.get_order_by_id = AsyncMock(return_value=existing)
    captured: list[UpdateOrder] = []

    async def _fake_update(_order_id: str, payload: UpdateOrder) -> OrderInDb:
        captured.append(payload)
        return existing.model_copy(
            update={
                "saleItems": payload.saleItems or existing.saleItems,
                "invoiceDiscount": payload.invoiceDiscount or 0,
                "total": payload.total or 0,
            }
        )

    orders_repo.update_order_draft_by_id = AsyncMock(side_effect=_fake_update)
    controller = OrdersController(orders_repo=orders_repo)

    await controller.update_order_draft_by_id(
        "ord-1",
        UpdateOrder(saleItems=fractional_items, total=99, totalCost=30),
    )

    assert len(captured) == 1
    sent = captured[0]
    assert sent.saleItems is not None
    assert [item.subTotal for item in sent.saleItems] == [34, 33, 33]
    assert sent.invoiceDiscount == 10
    assert sent.total == 90
