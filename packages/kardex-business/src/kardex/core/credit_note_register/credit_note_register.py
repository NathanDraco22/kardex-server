import asyncio
from typing import cast

from pymongo.errors import DuplicateKeyError, OperationFailure

from kardex.core.policies import CreditNotePolicy, PolicyDecision
from kardex.core.policies.fiscal import FiscalPolicy
from kardex.repos.v1.credit_notes import CreateCreditNote, CreditNoteInDb
from kardex.repos.v1.clients import ClientsRepository
from kardex.repos.v1.invoices import InvoicesRepository
from kardex.repos.v1.branches import BranchesRepository
from kardex.services.mongo_collections.v1 import CreditNotesCollection
from kardex.core.default_values import SALE_CLIENT_ID
from kardex.tools import InvalidOperation, BranchNotFound, ClientNotFound
from kardex.tools.app_settings_tool import AppSettingsTool

from .process_credit_note import process_credit_note


def _ensure_allowed(decision: PolicyDecision) -> None:
    if decision.allowed:
        return
    raise InvalidOperation(cast(str, decision.reason))


class CreditNoteRegister:
    def __init__(
        self,
        branches_repo: BranchesRepository,
        clients_repo: ClientsRepository,
        invoices_repo: InvoicesRepository,
    ) -> None:
        self.branches_repo = branches_repo
        self.clients_repo = clients_repo
        self.invoices_repo = invoices_repo

    async def _find_by_idempotency_key(
        self, create_credit_note: CreateCreditNote
    ) -> CreditNoteInDb | None:
        if not create_credit_note.idempotencyKey:
            return None
        existing = await CreditNotesCollection.get_instance().fetch_credit_note_by_idempotency_key(
            create_credit_note.branchId, create_credit_note.idempotencyKey
        )
        if existing is None:
            return None
        return CreditNoteInDb.model_validate(existing)

    async def register_credit_note(
        self, create_credit_note: CreateCreditNote
    ) -> CreditNoteInDb:
        idempotency_key = (create_credit_note.idempotencyKey or "").strip() or None
        create_credit_note.idempotencyKey = idempotency_key

        # Reintentos con la misma llave devuelven la nota ya creada.
        existing = await self._find_by_idempotency_key(create_credit_note)
        if existing is not None:
            return existing

        await self._validate_credit_note(create_credit_note)

        max_retries = 3
        for _ in range(max_retries):
            try:
                return await process_credit_note(create_credit_note)
            except DuplicateKeyError:
                existing = await self._find_by_idempotency_key(create_credit_note)
                if existing is not None:
                    return existing
                raise InvalidOperation(
                    "A credit note with the same idempotency key already exists."
                )
            except OperationFailure as e:
                if e.code == 112:  # WriteConflict
                    await asyncio.sleep(0.3)
                else:
                    raise InvalidOperation(f"Database error: {e}")
            except InvalidOperation:
                raise
            except Exception as e:
                raise InvalidOperation(f"An unexpected error occurred: {e}")

        raise InvalidOperation("Server is too busy, please try again later")

    async def _validate_credit_note(self, doc: CreateCreditNote):
        # 1. Validar sucursal
        branch = await self.branches_repo.get_branch_by_id(doc.branchId)
        if branch is None:
            raise BranchNotFound("BRANCH_NOT_FOUND", branch_id=doc.branchId)

        policy = CreditNotePolicy()
        settings = await AppSettingsTool().get_current_app_settings()
        fiscal_policy = FiscalPolicy(settings.fiscal if settings is not None else None)

        # 2. Validar cliente (requerido para tipo 'amount')
        if doc.type == "amount":
            _ensure_allowed(
                policy.amount_request_decision(
                    doc,
                    sale_client_id=SALE_CLIENT_ID,
                    require_original_invoice=fiscal_policy.is_fiscal_enabled,
                )
            )
            if fiscal_policy.is_fiscal_enabled and doc.originalInvoiceId:
                invoice = await self.invoices_repo.get_invoice_by_id(
                    doc.originalInvoiceId
                )
                if invoice is None:
                    raise InvalidOperation(
                        f"Original invoice {doc.originalInvoiceId} not found."
                    )
                if invoice.status == "cancelled":
                    raise InvalidOperation(
                        "Cannot create a credit note for a cancelled invoice."
                    )
                if invoice.branchId != doc.branchId:
                    raise InvalidOperation(
                        "La factura origen pertenece a una sucursal distinta."
                    )
                if invoice.clientId != doc.clientId:
                    raise InvalidOperation(
                        "La factura origen pertenece a un cliente distinto."
                    )
                _ensure_allowed(
                    policy.fiscal_original_invoice_decision(
                        invoice, expected_regime=fiscal_policy.regime.value
                    )
                )
                if not doc.originalInvoiceDocNumber:
                    doc.originalInvoiceDocNumber = invoice.docNumber

        if doc.clientId != SALE_CLIENT_ID:
            client = await self.clients_repo.get_client_by_id(doc.clientId)
            if client is None:
                raise ClientNotFound("CLIENT_NOT_FOUND", client_id=doc.clientId)

        # 3. Validar tipo 'devolution'
        if doc.type == "devolution":
            _ensure_allowed(policy.devolution_request_decision(doc))
            invoice = await self.invoices_repo.get_invoice_by_id(doc.originalInvoiceId)
            if invoice is None:
                raise InvalidOperation(
                    f"Original invoice {doc.originalInvoiceId} not found."
                )
            _ensure_allowed(
                policy.devolution_invoice_decision(
                    invoice, is_fiscal_enabled=fiscal_policy.is_fiscal_enabled
                )
            )
            if fiscal_policy.is_fiscal_enabled:
                _ensure_allowed(
                    policy.fiscal_original_invoice_decision(
                        invoice, expected_regime=fiscal_policy.regime.value
                    )
                )
            _ensure_allowed(policy.devolution_items_decision(doc))
            # El monto de una devolución se recalcula en process_credit_note
            # desde la factura; no se confía en el valor enviado por el cliente.
