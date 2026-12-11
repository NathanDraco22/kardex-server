from fastapi import HTTPException, status
from kardex.repos.v1.invoices.models.invoice_model import (
    InvoiceInDb,
    CreateInvoice,
    InvoiceStatus,
    OrderInfo,
)
from kardex.repos.v1.common.models.invoice_product_sale import ProductSalesTotal
from kardex.core.inventory import calculate_line_amount
from kardex.core.order_register.order_register import OrderRegister
from kardex.core.order_register.process_order import (
    compute_order_global_discount,
    normalize_order_items_and_totals,
    normalize_order_totals,
)
from kardex.core.invoice_register.invoice_register import InvoiceRegister
from kardex.core.policies import AppSettingsPolicy
from kardex.core.order_register.cancel_order import cancel_order
from kardex.core.counter_manager.counter_manager import CounterManager
from kardex.repos.v1.orders import (
    CreateOrder,
    UpdateOrder,
    OrderInDb,
    OrdersRepository,
    OrdersDataSource,
)

from responses.v1 import ListResponse
from kardex.repos.v1.common.filter_params import OrderFilterParams
from kardex.repos.v1.common.models import (
    ClientInfo,
    DiscountType,
    InvoiceFiscalData,
    PaymentDetail,
    PaymentType,
    ProductStockDemand,
    UserInfo,
)
from kardex.repos.v1.users import UsersRepository, UsersDataSource
from kardex.tools.app_settings_tool import AppSettingsTool


class OrdersController:
    def __init__(
        self,
        orders_repo: OrdersRepository,
        users_repo: UsersRepository | None = None,
        app_settings_tool: AppSettingsTool | None = None,
    ) -> None:
        self.orders_repo = orders_repo
        self.users_repo = users_repo or UsersRepository(UsersDataSource())
        self.app_settings_tool = app_settings_tool or AppSettingsTool()
        self.order_register = OrderRegister()
        self.invoice_register = InvoiceRegister()

    async def create_order(self, body: CreateOrder) -> OrderInDb:
        if body.status == "draft":
            body.docNumber = await CounterManager().next_order_number()

            current_order = await self.orders_repo.get_order_by_doc_number(
                body.docNumber
            )
            if current_order is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Order with this document number already exists",
                )

            await self.order_register.validate_document(body)
            normalize_order_totals(body)
            return await self.orders_repo.create_draft_order(body)
        else:
            res, _ = await self.order_register.regis_order(body)
        return res

    async def convert_order_to_invoice(
        self,
        order_id: str,
        invoiced_by_user_id: str | None = None,
        invoiced_by_username: str | None = None,
        shift_id: str | None = None,
        payment_type: PaymentType | None = None,
        bank_reference: str | None = None,
        bank_account_id: str | None = None,
        payment_detail: PaymentDetail | None = None,
        fiscal_data: InvoiceFiscalData | None = None,
        client_info: ClientInfo | None = None,
        discount_type: DiscountType | None = None,
        discount_value: int | None = None,
        override_discount: bool = False,
        has_discount_type: bool = False,
        has_discount_value: bool = False,
    ) -> tuple[InvoiceInDb, OrderInDb]:
        order = await self.orders_repo.get_order_by_id(order_id)

        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Order not found",
            )

        allowed_statuses = ["open", "draft"]

        if order.status not in allowed_statuses:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Order is not open",
            )

        new_invoice_status: InvoiceStatus = "open"

        if order.status == "draft":
            new_invoice_status = "draft"

        # Recalcular totalCost desde los items con costos actualizados
        # (process_invoice reasignará los costs con el costo real del inventario)
        order_total_cost = sum(
            calculate_line_amount(
                item.cost,
                item.quantity + item.bonQuantity,
                item.priceUnitFactor,
            )
            for item in order.saleItems
        )

        invoiced_by: UserInfo | None = None
        if invoiced_by_user_id:
            auth_user = await self.users_repo.get_user_by_id(invoiced_by_user_id)
            resolved_name = (auth_user.username if auth_user is not None else "") or (
                invoiced_by_username or ""
            )
            if resolved_name.strip():
                invoiced_by = UserInfo(
                    id=invoiced_by_user_id,
                    name=resolved_name.strip(),
                )

        settings = await self.app_settings_tool.get_current_app_settings()
        shift_policy = AppSettingsPolicy(settings).converted_order_shift_policy
        target_shift_id: str | None = (
            ((shift_id or "").strip() or None) if shift_policy.links_to_shift else None
        )
        if shift_policy.requires_open_shift and target_shift_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="An open shift is required to invoice this order.",
            )

        effective_payment_type: PaymentType = payment_type or order.paymentType
        effective_bank_reference = (
            (bank_reference or "").strip() if effective_payment_type != "credit" else ""
        )
        effective_payment_detail = (
            payment_detail if effective_payment_type != "credit" else None
        )

        if override_discount or has_discount_type or has_discount_value:
            effective_discount_type = (
                discount_type
                if (override_discount or has_discount_type)
                else order.discountType
            )
            effective_discount_value = (
                (
                    (discount_value or 0)
                    if (override_discount or has_discount_value)
                    else order.discountValue
                )
                if effective_discount_type is not None
                else 0
            )
        else:
            effective_discount_type = order.discountType
            effective_discount_value = order.discountValue

        create_invoice = CreateInvoice(
            branchId=order.branchId,
            clientId=order.clientId,
            clientInfo=client_info if client_info is not None else order.clientInfo,
            orderNumber=order.docNumber,
            orderInfo=OrderInfo(
                id=order.id,
                docNumber=order.docNumber,
                createdAt=order.createdAt,
                createdBy=order.createdBy,
            ),
            saleItems=order.saleItems,
            description=order.description,
            amountPaid=order.amountPaid,
            totalCost=order_total_cost,
            paymentType=effective_payment_type,
            bankReference=effective_bank_reference,
            bankAccountId=bank_account_id,
            paymentDetail=effective_payment_detail,
            discountType=effective_discount_type,
            discountValue=effective_discount_value,
            status=new_invoice_status,
            total=order.total,
            createdBy=order.createdBy,
            invoicedBy=invoiced_by,
            shiftId=target_shift_id,
            fiscalData=fiscal_data,
        )

        res, _ = await self.invoice_register.regis_invoice(create_invoice)
        order = await self.orders_repo.get_order_by_id(order_id)

        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Order not found",
            )

        return res, order

    async def get_paginated_orders(
        self, params: OrderFilterParams
    ) -> ListResponse[OrderInDb]:
        res = await self.orders_repo.get_paginated_orders(params)
        return ListResponse(
            count=len(res),
            data=res,
        )

    async def get_product_in_orders(
        self, params: OrderFilterParams
    ) -> ListResponse[ProductSalesTotal]:
        res = await self.orders_repo.get_products_in_orders(params)
        return ListResponse(count=len(res), data=res)

    async def get_product_demand_vs_inventory(
        self, params: OrderFilterParams
    ) -> ListResponse[ProductStockDemand]:
        res = await self.orders_repo.get_demand_vs_stock(params)
        return ListResponse(count=len(res), data=res)

    async def get_order_by_id(self, order_id: str) -> OrderInDb:
        order = await self.orders_repo.get_order_by_id(order_id)
        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Order not found",
            )
        return order

    async def update_order_draft_by_id(
        self, order_id: str, body: UpdateOrder
    ) -> OrderInDb:
        existing = await self.orders_repo.get_order_by_id(order_id)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Order not found",
            )

        if existing.status == "open":
            allowed_open_fields = {
                "discountType",
                "discountValue",
                "invoiceDiscount",
                "total",
            }
            if not body.model_fields_set.issubset(allowed_open_fields):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Only global discount can be updated on open orders",
                )

        payload = body
        if (
            body.saleItems is not None
            or "discountType" in body.model_fields_set
            or "discountValue" in body.model_fields_set
        ):
            raw_type = (
                body.discountType
                if "discountType" in body.model_fields_set
                else existing.discountType
            )
            raw_value = (
                (body.discountValue or 0)
                if "discountValue" in body.model_fields_set
                else existing.discountValue
            )
            update_dict = body.model_dump(exclude_unset=True)
            if body.saleItems is not None:
                items = [item.model_copy(deep=True) for item in body.saleItems]
                resolved_type, resolved_value, invoice_discount, total = (
                    normalize_order_items_and_totals(items, raw_type, raw_value)
                )
                update_dict["saleItems"] = items
            else:
                items_net_total = sum(item.total for item in existing.saleItems)
                resolved_type, resolved_value, invoice_discount, total = (
                    compute_order_global_discount(items_net_total, raw_type, raw_value)
                )
            update_dict["discountType"] = resolved_type
            update_dict["discountValue"] = resolved_value
            update_dict["invoiceDiscount"] = invoice_discount
            update_dict["total"] = total
            payload = UpdateOrder(**update_dict)

        if existing.status == "open":
            updated_order = await self.orders_repo.update_order_discount_by_id(
                order_id, payload
            )
        else:
            updated_order = await self.orders_repo.update_order_draft_by_id(
                order_id, payload
            )

        if updated_order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Order not found",
            )
        return updated_order

    async def cancel_order_by_id(self, order_id: str) -> OrderInDb:
        order = await self.orders_repo.get_order_by_id(order_id)
        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Order not found",
            )

        allowed_statuses = ["open", "draft"]

        if order.status not in allowed_statuses:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Order is not open",
            )

        cancelled_order = await cancel_order(order)

        return cancelled_order

    async def delete_order_draft_by_id(self, order_id: str) -> OrderInDb:
        res = await self.orders_repo.delete_order_draft_by_id(order_id)
        if res is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Order is not found",
            )
        return res


orders_controller = OrdersController(
    orders_repo=OrdersRepository(
        orders_ds=OrdersDataSource(),
    ),
)
