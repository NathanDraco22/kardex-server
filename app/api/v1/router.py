from fastapi import APIRouter, Depends

from app_middleware.depends import multi_tenant_middleware

from .adjust_entries.adjust_entries_router import adjust_entries_router
from .adjust_exits.adjust_exits_router import adjust_exits_router
from .adjustment_requests.adjustment_requests_router import adjustment_requests_router
from .admin_panels.admin_panels_router import admin_panels_router
from .api_keys.api_keys_router import api_keys_router
from .app_settings.app_settings_router import app_settings_router
from .auths.auths_router import auths_router
from .bank_accounts.bank_accounts_router import bank_accounts_router
from .bi.bi_router import bi_router
from .branches.branches_router import branches_router
from .client_groups.client_groups_router import c_groups_router
from .client_transactions.client_transactions_router import client_transactions_router
from .clients.clients_router import clients_router
from .core_settings.core_settings_router import core_settings_router
from .credit_notes.credit_notes_router import credit_notes_router
from .composite.composite_router import composite_router
from .daily_summaries.daily_summaries_router import daily_summaries_router
from .devolutions.devolutions_router import devolutions_router
from .entry_docs.entry_docs_router import entry_docs_router
from .entry_histories.entry_histories_router import entry_histories_router
from .executive_summaries.executive_summaries_router import executive_summaries_router
from .exit_docs.exit_docs_router import exit_docs_router
from .exit_histories.exit_histories_router import exit_histories_router
from .expense_categories.expense_categories_router import expense_categories_router
from .expenses.expenses_router import expenses_router
from .expiration_logs.expiration_logs_router import expiration_logs_router
from .exports.exports_router import exports_router
from .fiscal_authorizations.fiscal_authorizations_router import (
    fiscal_authorizations_router,
)
from .hold_sales.hold_sales_router import hold_sales_router
from .imports.imports_router import imports_router
from .integrations.integrations_router import integrations_router
from .inventories.inventories_router import inventories_router
from .invoice_cancellation_requests.invoice_cancellation_requests_router import (
    invoice_cancellation_requests_router,
)
from .invoice_devolutions.invoice_devolutions_router import invoice_devolutions_router
from .invoices.invoices_router import invoices_router
from .orders.orders_router import orders_router
from .product_accounts.product_accounts_router import product_accounts_router
from .product_categories.product_categories_router import product_categories_router
from .product_prices.product_prices_router import product_prices_router
from .product_sale_profiles.product_sale_profiles_router import sale_prof_router
from .product_stats.product_stats_router import product_stats_router
from .product_transactions.product_transactions_router import prod_tx_router
from .products.products_router import products_router
from .purchase_entries.purchase_entries_router import purchase_entries_router
from .receipt_cancellation_requests.receipt_cancellation_requests_router import (
    receipt_cancellation_requests_router,
)
from .receipts.receipts_router import receipts_router
from .reports.reports_router import reports_router
from .shift_cash_movements.shift_cash_movements_router import shift_cash_movements_router
from .shifts.shifts_router import shifts_router
from .suppliers.suppliers_router import suppliers_router
from .transfers.transfers_router import transfers_router
from .unit_scales.unit_scales_router import unit_scales_router
from .units.units_router import units_router
from .user_roles.user_roles_router import user_roles_router
from .users.users_router import users_router

router_v1 = APIRouter(
    tags=["apiV1"],
    dependencies=[Depends(multi_tenant_middleware)],
)

router_v1.include_router(adjust_entries_router, prefix="/adjust-entries")
router_v1.include_router(adjust_exits_router, prefix="/adjust-exits")
router_v1.include_router(adjustment_requests_router, prefix="/adjustment-requests")
router_v1.include_router(admin_panels_router, prefix="/admin-panels")
router_v1.include_router(api_keys_router)
router_v1.include_router(app_settings_router, prefix="/app-settings")
router_v1.include_router(auths_router, prefix="/auths")
router_v1.include_router(bank_accounts_router, prefix="/bank-accounts")
router_v1.include_router(bi_router)
router_v1.include_router(branches_router, prefix="/branches")
router_v1.include_router(c_groups_router, prefix="/client-groups")
router_v1.include_router(client_transactions_router, prefix="/client-transactions")
router_v1.include_router(clients_router, prefix="/clients")
router_v1.include_router(core_settings_router, prefix="/core-settings")
router_v1.include_router(credit_notes_router, prefix='/credit-notes')
router_v1.include_router(composite_router, prefix="/composite")
router_v1.include_router(daily_summaries_router, prefix="/daily-summaries")
router_v1.include_router(devolutions_router, prefix="/devolutions")
router_v1.include_router(entry_docs_router, prefix="/entry-docs")
router_v1.include_router(entry_histories_router, prefix="/entry-histories")
router_v1.include_router(executive_summaries_router, prefix="/executive-summaries")
router_v1.include_router(exit_docs_router, prefix="/exit-docs")
router_v1.include_router(exit_histories_router, prefix="/exit-histories")
router_v1.include_router(expense_categories_router, prefix='/expense-categories')
router_v1.include_router(expenses_router, prefix="/expenses")
router_v1.include_router(expiration_logs_router, prefix="/expiration-logs")
router_v1.include_router(exports_router, prefix="/exports")
router_v1.include_router(
    fiscal_authorizations_router, prefix="/fiscal/honduras/authorizations"
)
router_v1.include_router(hold_sales_router, prefix='/hold-sales')
router_v1.include_router(imports_router, prefix='/imports')
router_v1.include_router(integrations_router, prefix="/integrations")
router_v1.include_router(inventories_router, prefix="/inventories")
router_v1.include_router(
    invoice_cancellation_requests_router, prefix="/invoice-cancellation-requests"
)
router_v1.include_router(invoice_devolutions_router, prefix="/invoice-devolutions")
router_v1.include_router(invoices_router, prefix="/invoices")
router_v1.include_router(orders_router, prefix="/orders")
router_v1.include_router(prod_tx_router, prefix="/product-transactions")
router_v1.include_router(product_accounts_router, prefix="/product-accounts")
router_v1.include_router(product_categories_router, prefix="/product-categories")
router_v1.include_router(product_prices_router, prefix="/product-prices")
router_v1.include_router(product_stats_router, prefix="/product-stats")
router_v1.include_router(products_router, prefix="/products")
router_v1.include_router(
    purchase_entries_router, prefix="/purchase-entries"
)
router_v1.include_router(
    receipt_cancellation_requests_router, prefix="/receipt-cancellation-requests"
)
router_v1.include_router(receipts_router, prefix="/receipts")
router_v1.include_router(reports_router, prefix="/reports")
router_v1.include_router(sale_prof_router, prefix="/product-sale-profiles")
router_v1.include_router(shift_cash_movements_router, prefix="/shift-cash-movements")
router_v1.include_router(shifts_router, prefix="/shifts")
router_v1.include_router(suppliers_router, prefix="/suppliers")
router_v1.include_router(transfers_router, prefix="/transfers")
router_v1.include_router(unit_scales_router, prefix='/unit-scales')
router_v1.include_router(units_router, prefix="/units")
router_v1.include_router(user_roles_router, prefix="/user-roles")
router_v1.include_router(users_router, prefix="/users")

