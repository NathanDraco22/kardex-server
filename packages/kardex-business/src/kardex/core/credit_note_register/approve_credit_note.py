from typing import Any, List, cast

from kardex.core.fiscal import HondurasSarProvider, resolve_fiscal_provider
from kardex.core.policies import AppSettingsPolicy, CreditNotePolicy
from kardex.core.inventory import fetch_product_types_map
from kardex.repos.v1.app_settings import AppSettingsRepository
from kardex.repos.v1.common.models import UserInfo
from kardex.repos.v1.credit_notes import CreditNoteInDb
from kardex.repos.v1.invoices import InvoiceInDb
from kardex.repos.v1.product_accounts import ProductAccountInDb
from kardex.repos.v1.product_transactions import ProductTransactionInDb
from kardex.services.mongo_collections.v1 import (
    CreditNotesCollection,
    InvoicesCollection,
    ProductAccountsCollection,
    ProductTransactionsCollection,
)
from kardex.tools import InvalidOperation, UuidTool, TimeTools
from kardex.services import MongoService


async def approve_credit_note(
    credit_note_id: str,
    approved_by: UserInfo,
) -> CreditNoteInDb:
    """
    Aprueba una nota de crédito formalmente:
    1. Valida que la nota exista y su estado sea 'emitted'.
    2. Si es de tipo devolución ('devolution'):
       - Reingresa los productos al inventario físico (ProductAccount.currentStock).
       - Registra ProductTransaction (type='entry', subtype='credit_note').
    3. Cambia el estado a 'approved' y registra approvedBy y approvedAt.
    """
    credit_note_col = CreditNotesCollection.get_instance()
    prd_account_col = ProductAccountsCollection.get_instance()
    prd_transaction_col = ProductTransactionsCollection.get_instance()
    mongo_client = MongoService().client

    raw = await credit_note_col.fetch_credit_note_by_id(credit_note_id)
    if not raw:
        raise ValueError("Nota de crédito no encontrada.")

    credit_note = CreditNoteInDb.model_validate(raw)

    decision = CreditNotePolicy().approval_decision(credit_note)
    if not decision.allowed:
        raise InvalidOperation(cast(str, decision.reason))

    now_in_milliseconds = TimeTools.get_now_in_milliseconds()

    async with mongo_client.start_session() as session:
        async with await session.start_transaction():
            # 1. Si es devolución, reingresar stock físico y registrar transacciones solo para ítems inventariables
            if credit_note.type == "devolution" and credit_note.returnedItems:
                product_types = await fetch_product_types_map(
                    [item.product.id for item in credit_note.returnedItems]
                )
                created_transactions: List[ProductTransactionInDb] = []

                for item in credit_note.returnedItems:
                    resolved_type = product_types.get(
                        item.product.id, item.product.productType
                    )
                    if resolved_type != "item":
                        continue
                    quantity_to_add = abs(item.quantity)
                    if quantity_to_add == 0:
                        continue

                    updated_account_data = (
                        await prd_account_col.update_product_account_balance_data(
                            product_id=item.product.id,
                            branch_id=credit_note.branchId,
                            add_to_current_stock=quantity_to_add,
                            last_cost=item.cost,
                            session=session,
                        )
                    )
                    updated_account = ProductAccountInDb.model_validate(
                        updated_account_data
                    )

                    new_transaction = ProductTransactionInDb(
                        id=UuidTool.generate_uuid(),
                        documentId=credit_note.id,
                        docNumber=credit_note.docNumber,
                        type="entry",
                        subtype="credit_note",
                        productId=item.product.id,
                        branchId=credit_note.branchId,
                        quantity=quantity_to_add,
                        averageCost=updated_account.averageCost,
                        resultStock=updated_account.currentStock,
                        createdAt=now_in_milliseconds,
                    )
                    created_transactions.append(new_transaction)

                if created_transactions:
                    tx_data = [t.model_dump() for t in created_transactions]
                    await prd_transaction_col.create_many_product_transactions_with_session(
                        tx_data, session=session
                    )

            # 2. Actualizar estado y auditoría de la nota de crédito
            update_data: dict[str, Any] = {
                "status": "approved",
                "approvedBy": approved_by.model_dump(),
                "approvedAt": now_in_milliseconds,
                "updatedAt": now_in_milliseconds,
            }

            settings = (
                await AppSettingsRepository.get_instance().get_current_app_settings()
            )
            policy = AppSettingsPolicy(settings)
            provider = resolve_fiscal_provider(policy.fiscal_policy)
            if isinstance(provider, HondurasSarProvider):
                original_invoice: InvoiceInDb | None = None
                if credit_note.originalInvoiceId:
                    orig_raw = (
                        await InvoicesCollection.get_instance().fetch_invoice_by_id(
                            credit_note.originalInvoiceId
                        )
                    )
                    if orig_raw is not None:
                        original_invoice = InvoiceInDb.model_validate(orig_raw)
                        if original_invoice.status == "cancelled":
                            raise InvalidOperation(
                                "Cannot approve a credit note for a cancelled invoice."
                            )
                        orig_fiscal_decision = (
                            CreditNotePolicy().fiscal_original_invoice_decision(
                                original_invoice,
                                expected_regime=policy.fiscal_policy.regime.value,
                            )
                        )
                        if not orig_fiscal_decision.allowed:
                            raise InvalidOperation(
                                cast(str, orig_fiscal_decision.reason)
                            )
                fiscal_data = await provider.prepare_credit_note_on_approval(
                    credit_note,
                    original_invoice=original_invoice,
                    session=session,
                )
                update_data["fiscalData"] = fiscal_data.model_dump()
                if (
                    not policy.fiscal_policy.prices_include_tax
                    and credit_note.type == "devolution"
                    and credit_note.returnedItems
                ):
                    tb = fiscal_data.taxBreakdown
                    net_total = (
                        sum(line.baseAmount for line in tb.taxLines)
                        + tb.exemptAmount
                        + tb.exoneratedAmount
                        + tb.nonSubjectAmount
                        + tb.zeroRateAmount
                    )
                    update_data["amount"] = net_total + tb.totalTax

            await credit_note_col.update_credit_note_fields_by_id(
                credit_note_id, update_data, session=session
            )

    updated_raw = await credit_note_col.fetch_credit_note_by_id(credit_note_id)
    return CreditNoteInDb.model_validate(updated_raw)
