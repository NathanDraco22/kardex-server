from typing import Tuple, List

from kardex.core.inventory import fetch_product_types_map
from kardex.core.policies.fiscal import FiscalPolicy
from kardex.repos.v1.devolutions import DevolutionInDb, DevolutionStatus
from kardex.repos.v1.product_accounts import ProductAccountInDb
from kardex.repos.v1.product_transactions import ProductTransactionInDb
from kardex.services.mongo_collections.v1 import (
    DevolutionsCollection,
    ProductAccountsCollection,
    ProductTransactionsCollection,
)
from kardex.tools import InvalidOperation, UuidTool, TimeTools
from kardex.tools.app_settings_tool import AppSettingsTool
from kardex.services import MongoService


async def ensure_devolutions_allowed() -> None:
    """Rechaza devoluciones directas cuando el régimen fiscal está activo."""
    settings = await AppSettingsTool().get_current_app_settings()
    if settings is not None and not FiscalPolicy(settings.fiscal).allows_devolutions:
        raise InvalidOperation(
            "Las devoluciones directas no están permitidas con el régimen fiscal activo. "
            "Debe emitir una Nota de Crédito."
        )


async def process_devolution(
    devolution: DevolutionInDb,
) -> DevolutionInDb:
    """
    Procesa una devolución de forma atómica.
    1. Suma los productos de vuelta al inventario, recalculando el costo promedio.
    2. Resta (acredita) el monto del saldo de la cuenta del cliente.
    3. Guarda el documento de la devolución.
    4. Crea las transacciones de producto y de cliente para el Kardex.
    """
    await ensure_devolutions_allowed()
    mongo_client = MongoService().client
    devolution_col = DevolutionsCollection.get_instance()
    prd_account_col = ProductAccountsCollection.get_instance()
    prd_transaction_col = ProductTransactionsCollection.get_instance()

    async with mongo_client.start_session() as session:
        async with await session.start_transaction():
            product_types = await fetch_product_types_map(
                [item.product.id for item in devolution.returnedItems]
            )
            created_product_transactions: List[ProductTransactionInDb] = []

            for item in devolution.returnedItems:
                resolved_type = product_types.get(
                    item.product.id, item.product.productType
                )
                if resolved_type != "item":
                    continue
                quantity_to_add = abs(item.quantity + item.bonQuantity)
                if quantity_to_add == 0:
                    continue

                updated_account_data = (
                    await prd_account_col.update_product_account_balance_data(
                        product_id=item.product.id,
                        branch_id=devolution.branchId,
                        add_to_current_stock=quantity_to_add,
                        last_cost=item.cost,
                        session=session,
                    )
                )
                updated_product_account = ProductAccountInDb.model_validate(
                    updated_account_data
                )

                new_prod_transaction = ProductTransactionInDb(
                    id=UuidTool.generate_uuid(),
                    documentId=devolution.id,
                    docNumber=devolution.docNumber,
                    type="entry",
                    subtype="devolution",
                    productId=item.product.id,
                    branchId=devolution.branchId,
                    quantity=quantity_to_add,
                    averageCost=updated_product_account.averageCost,
                    resultStock=updated_product_account.currentStock,
                    createdAt=TimeTools.get_now_in_milliseconds(),
                )
                created_product_transactions.append(new_prod_transaction)

            product_transactions_data = [
                t.model_dump() for t in created_product_transactions
            ]
            if product_transactions_data:
                await prd_transaction_col.create_many_product_transactions_with_session(
                    product_transactions_data, session=session
                )

            new_status: DevolutionStatus = "confirmed"
            confirmed_devolution_data = (
                await devolution_col.update_devolution_status_by_id(
                    devolution_id=devolution.id,
                    status=new_status,
                    session=session,
                    original_invoice_payment_type=devolution.originalInvoicePaymentType,
                )
            )

            confirmed_devolution = DevolutionInDb.model_validate(
                confirmed_devolution_data
            )

            return confirmed_devolution


async def process_anon_devolution(
    devolution: DevolutionInDb,
) -> Tuple[DevolutionInDb, List[ProductAccountInDb]]:
    """
    Confirma una devolución anónima (sin cliente) de forma atómica.
    1. Suma los productos de vuelta al inventario.
    2. Guarda las transacciones de producto para el Kardex.
    3. Actualiza el estado de la devolución a "confirmed".
    """
    await ensure_devolutions_allowed()
    mongo_client = MongoService().client
    devolution_col = DevolutionsCollection.get_instance()
    prd_account_col = ProductAccountsCollection.get_instance()
    prd_transaction_col = ProductTransactionsCollection.get_instance()

    async with mongo_client.start_session() as session:
        async with await session.start_transaction():
            product_types = await fetch_product_types_map(
                [item.product.id for item in devolution.returnedItems]
            )
            created_product_transactions: List[ProductTransactionInDb] = []
            updated_product_accounts: List[ProductAccountInDb] = []

            for item in devolution.returnedItems:
                resolved_type = product_types.get(
                    item.product.id, item.product.productType
                )
                if resolved_type != "item":
                    continue
                quantity_to_add = abs(item.quantity + item.bonQuantity)
                if quantity_to_add == 0:
                    continue

                updated_account_data = (
                    await prd_account_col.update_product_account_balance_data(
                        product_id=item.product.id,
                        branch_id=devolution.branchId,
                        add_to_current_stock=quantity_to_add,
                        last_cost=item.cost,
                        session=session,
                    )
                )
                updated_product_account = ProductAccountInDb.model_validate(
                    updated_account_data
                )
                updated_product_accounts.append(updated_product_account)

                new_prod_transaction = ProductTransactionInDb(
                    id=UuidTool.generate_uuid(),
                    documentId=devolution.id,
                    docNumber=devolution.docNumber,
                    type="entry",
                    subtype="devolution",
                    productId=item.product.id,
                    branchId=devolution.branchId,
                    quantity=quantity_to_add,
                    averageCost=updated_product_account.averageCost,
                    resultStock=updated_product_account.currentStock,
                    createdAt=TimeTools.get_now_in_milliseconds(),
                )
                created_product_transactions.append(new_prod_transaction)

            product_transactions_data = [
                t.model_dump() for t in created_product_transactions
            ]
            if product_transactions_data:
                await prd_transaction_col.create_many_product_transactions_with_session(
                    product_transactions_data, session=session
                )

            confirmed_devolution_data = (
                await devolution_col.update_devolution_status_by_id(
                    devolution_id=devolution.id,
                    status="confirmed",
                    session=session,
                    original_invoice_payment_type=devolution.originalInvoicePaymentType,
                )
            )
            confirmed_devolution = DevolutionInDb.model_validate(
                confirmed_devolution_data
            )

            return confirmed_devolution, updated_product_accounts
