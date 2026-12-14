from __future__ import annotations

from copy import deepcopy
from typing import Any, Literal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.api.v1.app_settings.app_settings_controller import AppSettingsController
from kardex.core.credit_note_register.approve_credit_note import approve_credit_note
from kardex.core.credit_note_register.credit_note_register import CreditNoteRegister
from kardex.core.credit_note_register.reverse_credit_note import reverse_credit_note
from kardex.core.default_values import SALE_CLIENT_ID
from kardex.core.devolution_register.devolution_register import DevolutionRegister
from kardex.core.fiscal import HondurasSarProvider
from kardex.core.invoice_register.process_mixed_payment import (
    ensure_mixed_payments_enabled,
)
from kardex.core.policies import AppSettingsPolicy, CreditNotePolicy
from kardex.core.policies.fiscal import FiscalPolicy, HondurasSarProps
from kardex.repos.v1.app_settings.models.app_setting_model import (
    AppSettingInDb,
    FiscalSettings,
    UpdateAppSetting,
    UpdateFiscalSettings,
)
from kardex.repos.v1.common.models import (
    ClientInfo,
    InvoiceFiscalData,
    ProductItem,
    SaleItem,
    UserInfo,
)
from kardex.repos.v1.credit_notes import CreateCreditNote, CreditNoteInDb
from kardex.repos.v1.devolutions import CreateDevolution
from kardex.repos.v1.fiscal_authorizations import (
    CreateFiscalAuthorization,
    FiscalAuthorizationsRepository,
)
from kardex.repos.v1.invoices import CreateInvoice, InvoiceInDb
from kardex.tools import InvalidOperation
from test.test_fiscal_honduras_phase1b import _FakeFiscalAuthorizationsDataSource


def _hn_settings(
    *,
    enabled: bool = True,
    prices_include_tax: bool = True,
    use_mixed_payments: bool = True,
) -> AppSettingInDb:
    return AppSettingInDb(
        id="settings-1",
        useMixedPayments=use_mixed_payments,
        fiscal=FiscalSettings(
            enabled=enabled,
            country="HN" if enabled else "NONE",
            regime="hondurasSar" if enabled else "none",
            pricesIncludeTax=prices_include_tax,
            props={"defaultTaxRate": 15.0} if enabled else {},
        ),
        createdAt=1700000000000,
    )


def _make_item(
    *,
    product_id: str = "p1",
    sub_total: int = 10000,
    tax_rate: float = 15.0,
) -> SaleItem:
    return SaleItem(
        product=ProductItem(
            id=product_id,
            name="Producto Test",
            unitName="UND",
            productType="service",
        ),
        quantity=1,
        cost=5000,
        price=sub_total,
        subTotal=sub_total,
        totalDiscount=0,
        total=sub_total,
        taxCategory="taxed",
        taxRate=tax_rate,
    )


def _make_invoice(
    *,
    payment_type: Literal["cash", "credit", "transfer", "card", "check", "other", "mixed"] = "cash",
    status: Literal["draft", "open", "paid", "partiallyPaid", "cancelled"] = "paid",
    client_id: str = "client-1",
    with_fiscal: bool = True,
    fiscal_status: Literal["notApplicable", "issued", "pendingContingency", "rejected", "invalidated"] = "issued",
    cai: str = "CAI-ORIG-01",
    fiscal_number: str = "000-001-01-00000010",
) -> InvoiceInDb:
    fiscal_data: InvoiceFiscalData | None = None
    if with_fiscal:
        fiscal_data = InvoiceFiscalData(
            country="HN",
            regime="hondurasSar",
            documentType="01",
            fiscalStatus=fiscal_status,
            fiscalNumber=fiscal_number,
            props=HondurasSarProps(cai=cai, buyerType="finalConsumer").model_dump(),
        )
    return InvoiceInDb(
        id="inv-1",
        branchId="branch-1",
        clientId=client_id,
        clientInfo=ClientInfo(name="Cliente Contado"),
        docNumber="FAC-0010",
        saleItems=[_make_item()],
        status=status,
        paymentType=payment_type,
        amountPaid=11500,
        invoiceDiscount=0,
        totalCost=5000,
        total=11500,
        createdBy=UserInfo(id="u1", name="Cajero"),
        createdAt=1700000000000,
        fiscalData=fiscal_data,
    )


# ── H-14 / H-15: Políticas fiscales base ────────────────────────────────────


def test_fiscal_policy_blocks_mixed_payments_and_devolutions() -> None:
    fiscal_on = FiscalPolicy(_hn_settings(enabled=True).fiscal)
    assert fiscal_on.allows_mixed_payments is False
    assert fiscal_on.allows_devolutions is False

    fiscal_off = FiscalPolicy(_hn_settings(enabled=False).fiscal)
    assert fiscal_off.allows_mixed_payments is True
    assert fiscal_off.allows_devolutions is True

    app_policy_on = AppSettingsPolicy(_hn_settings(enabled=True, use_mixed_payments=True))
    assert app_policy_on.use_mixed_payments is False

    app_policy_off = AppSettingsPolicy(_hn_settings(enabled=False, use_mixed_payments=True))
    assert app_policy_off.use_mixed_payments is True


@pytest.mark.asyncio
async def test_ensure_mixed_payments_enabled_rejects_in_fiscal_mode() -> None:
    settings = _hn_settings(enabled=True, use_mixed_payments=True)
    with patch(
        "kardex.core.invoice_register.process_mixed_payment.AppSettingsTool.get_current_app_settings",
        new=AsyncMock(return_value=settings),
    ):
        with pytest.raises(InvalidOperation, match="régimen fiscal"):
            await ensure_mixed_payments_enabled()


@pytest.mark.asyncio
async def test_devolution_register_blocks_create_and_confirm_in_fiscal_mode() -> None:
    settings = _hn_settings(enabled=True)
    register = DevolutionRegister(
        devolutions_repo=MagicMock(),
        branches_repo=MagicMock(),
        products_repo=MagicMock(),
        clients_repo=MagicMock(),
        invoices_repo=MagicMock(),
    )
    body = CreateDevolution(
        branchId="branch-1",
        clientId="client-1",
        clientInfo=ClientInfo(name="Cliente"),
        originalInvoiceId="inv-1",
        returnedItems=[_make_item()],
        description="Devolución de prueba",
        totalCost=5000,
        total=10000,
        createdBy=UserInfo(id="u1", name="Cajero"),
    )

    with patch(
        "kardex.core.devolution_register.process_devolution.AppSettingsTool.get_current_app_settings",
        new=AsyncMock(return_value=settings),
    ):
        with pytest.raises(InvalidOperation, match="Nota de Crédito"):
            await register.create_devolution(body)
        with pytest.raises(InvalidOperation, match="Nota de Crédito"):
            await register.confirm_devolution("dev-1")
        with pytest.raises(InvalidOperation, match="Nota de Crédito"):
            await register.confirm_anon_devolution("dev-1")


# ── H-01 / H-03 / H-07: NC en contado/anónima, factura fiscal y NC por monto ──


def test_credit_note_policy_h01_h03_h07() -> None:
    policy = CreditNotePolicy()

    cash_invoice = _make_invoice(payment_type="cash")
    assert policy.devolution_invoice_decision(cash_invoice, is_fiscal_enabled=False).allowed is False
    assert policy.devolution_invoice_decision(cash_invoice, is_fiscal_enabled=True).allowed is True

    cancelled_invoice = _make_invoice(payment_type="cash", status="cancelled")
    assert policy.devolution_invoice_decision(cancelled_invoice, is_fiscal_enabled=True).allowed is False

    # H-07: factura origen fiscal
    assert (
        policy.fiscal_original_invoice_decision(
            cash_invoice, expected_regime="hondurasSar"
        ).allowed
        is True
    )
    non_fiscal_invoice = _make_invoice(with_fiscal=False)
    assert (
        policy.fiscal_original_invoice_decision(
            non_fiscal_invoice, expected_regime="hondurasSar"
        ).allowed
        is False
    )
    no_cai_invoice = _make_invoice(cai="")
    assert (
        policy.fiscal_original_invoice_decision(
            no_cai_invoice, expected_regime="hondurasSar"
        ).allowed
        is False
    )

    # H-03: NC por monto requiere originalInvoiceId en fiscal
    cn_amount_no_inv = CreateCreditNote(
        branchId="branch-1",
        clientId="client-1",
        clientInfo=ClientInfo(name="Cliente"),
        type="amount",
        amount=5000,
        description="Ajuste de precio",
        createdBy=UserInfo(id="u1", name="Cajero"),
    )
    assert (
        policy.amount_request_decision(
            cn_amount_no_inv,
            sale_client_id=SALE_CLIENT_ID,
            require_original_invoice=False,
        ).allowed
        is True
    )
    assert (
        policy.amount_request_decision(
            cn_amount_no_inv,
            sale_client_id=SALE_CLIENT_ID,
            require_original_invoice=True,
        ).allowed
        is False
    )


@pytest.mark.asyncio
async def test_credit_note_register_allows_cash_anonymous_and_validates_fiscal_origin() -> None:
    settings = _hn_settings(enabled=True)
    branches_repo = MagicMock()
    branches_repo.get_branch_by_id = AsyncMock(return_value=MagicMock())
    clients_repo = MagicMock()
    clients_repo.get_client_by_id = AsyncMock(return_value=MagicMock())
    invoices_repo = MagicMock()

    register = CreditNoteRegister(
        branches_repo=branches_repo,
        clients_repo=clients_repo,
        invoices_repo=invoices_repo,
    )

    # H-01: Devolución sobre factura de contado anónima (SALE_CLIENT_ID)
    anon_cash_invoice = _make_invoice(
        payment_type="cash", client_id=SALE_CLIENT_ID, with_fiscal=True
    )
    invoices_repo.get_invoice_by_id = AsyncMock(return_value=anon_cash_invoice)
    cn_dev = CreateCreditNote(
        branchId="branch-1",
        clientId=SALE_CLIENT_ID,
        clientInfo=ClientInfo(name="Consumidor Final"),
        type="devolution",
        originalInvoiceId="inv-1",
        returnedItems=[_make_item()],
        amount=10000,
        createdBy=UserInfo(id="u1", name="Cajero"),
    )
    with patch(
        "kardex.core.credit_note_register.credit_note_register.AppSettingsTool.get_current_app_settings",
        new=AsyncMock(return_value=settings),
    ):
        await register._validate_credit_note(cn_dev)

    # H-07: Rechaza factura sin fiscalData
    invoices_repo.get_invoice_by_id = AsyncMock(
        return_value=_make_invoice(payment_type="cash", with_fiscal=False)
    )
    with patch(
        "kardex.core.credit_note_register.credit_note_register.AppSettingsTool.get_current_app_settings",
        new=AsyncMock(return_value=settings),
    ):
        with pytest.raises(InvalidOperation, match="datos fiscales"):
            await register._validate_credit_note(cn_dev)

    # H-03: NC por monto rellena originalInvoiceDocNumber cuando la factura es válida
    valid_fiscal_inv = _make_invoice(payment_type="credit", with_fiscal=True)
    invoices_repo.get_invoice_by_id = AsyncMock(return_value=valid_fiscal_inv)
    cn_amount = CreateCreditNote(
        branchId="branch-1",
        clientId="client-1",
        clientInfo=ClientInfo(name="Empresa"),
        type="amount",
        originalInvoiceId="inv-1",
        amount=5000,
        description="Bonificación",
        createdBy=UserInfo(id="u1", name="Cajero"),
    )
    with patch(
        "kardex.core.credit_note_register.credit_note_register.AppSettingsTool.get_current_app_settings",
        new=AsyncMock(return_value=settings),
    ):
        await register._validate_credit_note(cn_amount)
    assert cn_amount.originalInvoiceDocNumber == "FAC-0010"


# ── H-02: Reversión de NC fiscal sin borrado físico ─────────────────────────


@pytest.mark.asyncio
async def test_reverse_credit_note_rejects_already_cancelled() -> None:
    cn_cancelled = CreditNoteInDb(
        id="cn-cancelled",
        branchId="branch-1",
        clientId="client-1",
        clientInfo=ClientInfo(name="Cliente"),
        type="amount",
        amount=5000,
        status="cancelled",
        createdBy=UserInfo(id="u1", name="Admin"),
        createdAt=1700000000000,
    )
    mock_cn_col = MagicMock()
    mock_cn_col.fetch_credit_note_by_id = AsyncMock(return_value=cn_cancelled.model_dump())

    with (
        patch(
            "kardex.core.credit_note_register.reverse_credit_note.CreditNotesCollection.get_instance",
            return_value=mock_cn_col,
        ),
        patch(
            "kardex.core.credit_note_register.reverse_credit_note.ProductAccountsCollection.get_instance",
            return_value=MagicMock(),
        ),
        patch(
            "kardex.core.credit_note_register.reverse_credit_note.ProductTransactionsCollection.get_instance",
            return_value=MagicMock(),
        ),
        patch(
            "kardex.core.credit_note_register.reverse_credit_note.MongoService",
            return_value=MagicMock(),
        ),
    ):
        with pytest.raises(ValueError, match="ya se encuentra anulada"):
            await reverse_credit_note("cn-cancelled")


# ── H-05: Desglose ISV con pricesIncludeTax = false ─────────────────────────


@pytest.mark.asyncio
async def test_approve_devolution_cn_with_prices_exclude_tax_updates_amount_to_gross() -> None:
    repo = FiscalAuthorizationsRepository(_FakeFiscalAuthorizationsDataSource())
    await repo.create_authorization(
        CreateFiscalAuthorization(
            branchId="branch-1",
            cai="CAI-NC-06-2026",
            establishmentCode="000",
            emissionPointCode="001",
            documentType="06",
            rangeStart=1,
            rangeEnd=100,
            emissionDeadline="2099-12-31",
            activateImmediately=True,
        )
    )

    orig_invoice = _make_invoice(payment_type="cash", with_fiscal=True)
    # 100.00 L neto + 15% ISV = 115.00 L bruto (11500 centavos)
    cn = CreditNoteInDb(
        id="cn-net-1",
        branchId="branch-1",
        clientId="client-1",
        clientInfo=ClientInfo(name="Cliente"),
        type="devolution",
        docNumber="NC-0001",
        originalInvoiceId="inv-1",
        originalInvoiceDocNumber="FAC-0010",
        returnedItems=[_make_item(sub_total=10000, tax_rate=15.0)],
        amount=10000,
        description="Devolución neto + ISV",
        status="emitted",
        createdBy=UserInfo(id="u1", name="Cajero"),
        createdAt=1700000100000,
    )
    cn_dict = cn.model_dump()

    mock_cn_col = MagicMock()
    mock_cn_col.fetch_credit_note_by_id = AsyncMock(return_value=deepcopy(cn_dict))
    mock_cn_col.update_credit_note_fields_by_id = AsyncMock(return_value=cn_dict)

    mock_inv_col = MagicMock()
    mock_inv_col.fetch_invoice_by_id = AsyncMock(return_value=orig_invoice.model_dump())

    mock_session = MagicMock()
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=False)
    mock_tx = MagicMock()
    mock_tx.__aenter__ = AsyncMock(return_value=mock_tx)
    mock_tx.__aexit__ = AsyncMock(return_value=False)
    mock_session.start_transaction = AsyncMock(return_value=mock_tx)
    mock_mongo = MagicMock()
    mock_mongo.client.start_session = MagicMock(return_value=mock_session)

    mock_settings_repo = MagicMock()
    mock_settings_repo.get_current_app_settings = AsyncMock(
        return_value=_hn_settings(enabled=True, prices_include_tax=False)
    )

    with (
        patch(
            "kardex.core.credit_note_register.approve_credit_note.MongoService",
            return_value=mock_mongo,
        ),
        patch(
            "kardex.core.credit_note_register.approve_credit_note.CreditNotesCollection.get_instance",
            return_value=mock_cn_col,
        ),
        patch(
            "kardex.core.credit_note_register.approve_credit_note.ProductAccountsCollection.get_instance",
            return_value=MagicMock(),
        ),
        patch(
            "kardex.core.credit_note_register.approve_credit_note.ProductTransactionsCollection.get_instance",
            return_value=MagicMock(),
        ),
        patch(
            "kardex.core.credit_note_register.approve_credit_note.InvoicesCollection.get_instance",
            return_value=mock_inv_col,
        ),
        patch(
            "kardex.core.credit_note_register.approve_credit_note.AppSettingsRepository.get_instance",
            return_value=mock_settings_repo,
        ),
        patch(
            "kardex.core.fiscal.honduras_sar_provider.FiscalAuthorizationsRepository.get_instance",
            return_value=repo,
        ),
        patch(
            "kardex.core.credit_note_register.approve_credit_note.fetch_product_types_map",
            new=AsyncMock(return_value={"p1": "service"}),
        ),
    ):
        await approve_credit_note("cn-net-1", UserInfo(id="admin", name="Admin"))

    update_data: dict[str, Any] = mock_cn_col.update_credit_note_fields_by_id.call_args.args[1]
    assert update_data["amount"] == 11500
    assert update_data["fiscalData"]["taxBreakdown"]["totalTax"] == 1500
    assert update_data["fiscalData"]["taxBreakdown"]["taxLines"][0]["baseAmount"] == 10000
    assert update_data["fiscalData"]["taxBreakdown"]["taxLines"][0]["taxAmount"] == 1500


@pytest.mark.asyncio
async def test_prepare_amount_cn_with_prices_exclude_tax_keeps_amount_coherent() -> None:
    repo = FiscalAuthorizationsRepository(_FakeFiscalAuthorizationsDataSource())
    await repo.create_authorization(
        CreateFiscalAuthorization(
            branchId="branch-1",
            cai="CAI-NC-06-2026",
            establishmentCode="000",
            emissionPointCode="001",
            documentType="06",
            rangeStart=1,
            rangeEnd=100,
            emissionDeadline="2099-12-31",
            activateImmediately=True,
        )
    )
    provider = HondurasSarProvider(
        FiscalPolicy(_hn_settings(enabled=True, prices_include_tax=False).fiscal),
        authorizations_repo=repo,
    )
    cn = CreditNoteInDb(
        id="cn-amt-1",
        branchId="branch-1",
        clientId="client-1",
        clientInfo=ClientInfo(name="Cliente"),
        type="amount",
        docNumber="NC-0002",
        originalInvoiceId="inv-1",
        originalInvoiceDocNumber="FAC-0010",
        amount=11500,
        description="Ajuste total L 115.00",
        status="emitted",
        createdBy=UserInfo(id="u1", name="Cajero"),
        createdAt=1700000100000,
    )
    fiscal_data = await provider.prepare_credit_note_on_approval(
        cn, original_invoice=_make_invoice(with_fiscal=True)
    )
    assert fiscal_data.taxBreakdown.taxLines[0].baseAmount == 10000
    assert fiscal_data.taxBreakdown.totalTax == 1500
    assert fiscal_data.currencyCode == "HNL"
    assert fiscal_data.exchangeRateAtIssue is None


# ── H-06 / H-13: Moneda HNL y sellado forzado de documento/régimen ──────────


def test_fiscal_policy_locks_currency_for_honduras_sar() -> None:
    fiscal_on = FiscalPolicy(_hn_settings(enabled=True).fiscal)
    assert fiscal_on.locked_currency_code == "HNL"
    assert fiscal_on.allows_currency_change is False

    fiscal_off = FiscalPolicy(_hn_settings(enabled=False).fiscal)
    assert fiscal_off.locked_currency_code is None
    assert fiscal_off.allows_currency_change is True


@pytest.mark.asyncio
async def test_prepare_before_issue_forces_document_type_01_regime_and_hnl_currency() -> None:
    repo = FiscalAuthorizationsRepository(_FakeFiscalAuthorizationsDataSource())
    await repo.create_authorization(
        CreateFiscalAuthorization(
            branchId="branch-1",
            cai="CAI-FAC-01-2026",
            establishmentCode="000",
            emissionPointCode="001",
            documentType="01",
            rangeStart=1,
            rangeEnd=100,
            emissionDeadline="2099-12-31",
            activateImmediately=True,
        )
    )
    provider = HondurasSarProvider(
        FiscalPolicy(_hn_settings(enabled=True).fiscal),
        authorizations_repo=repo,
    )
    create_invoice = CreateInvoice(
        branchId="branch-1",
        clientId="client-1",
        clientInfo=ClientInfo(name="Consumidor Final"),
        saleItems=[_make_item(sub_total=11500, tax_rate=15.0)],
        status="paid",
        paymentType="cash",
        amountPaid=11500,
        invoiceDiscount=0,
        totalCost=5000,
        total=11500,
        createdBy=UserInfo(id="u1", name="Cajero"),
        fiscalData=InvoiceFiscalData(
            country="SV",
            regime="none",
            documentType="06",
            currencyCode="USD",
            exchangeRateAtIssue=25.0,
            props=HondurasSarProps(buyerType="finalConsumer").model_dump(),
        ),
    )

    await provider.prepare_before_issue(create_invoice)

    assert create_invoice.fiscalData is not None
    assert create_invoice.fiscalData.country == "HN"
    assert create_invoice.fiscalData.regime == "hondurasSar"
    assert create_invoice.fiscalData.documentType == "01"
    assert create_invoice.fiscalData.currencyCode == "HNL"
    assert create_invoice.fiscalData.exchangeRateAtIssue is None


@pytest.mark.asyncio
async def test_app_settings_controller_rejects_non_hnl_currency_when_honduras_sar_active() -> None:
    settings = _hn_settings(enabled=True)
    mock_repo = MagicMock()
    mock_repo.get_app_setting_by_id = AsyncMock(return_value=settings)
    mock_repo.update_app_setting_by_id = AsyncMock(return_value=settings)
    controller = AppSettingsController(app_settings_repo=mock_repo)

    with pytest.raises(InvalidOperation, match="HNL"):
        await controller.update_app_setting_by_id(
            "settings-1",
            UpdateAppSetting(currency="USD"),
        )
    mock_repo.update_app_setting_by_id.assert_not_awaited()


@pytest.mark.asyncio
async def test_credit_note_amount_rejects_mismatched_branch_or_client() -> None:
    settings = _hn_settings(enabled=True)
    branches_repo = MagicMock()
    branches_repo.get_branch_by_id = AsyncMock(return_value=MagicMock())
    clients_repo = MagicMock()
    clients_repo.get_client_by_id = AsyncMock(return_value=MagicMock())
    invoices_repo = MagicMock()
    invoices_repo.get_invoice_by_id = AsyncMock(
        return_value=_make_invoice(payment_type="credit", client_id="client-1", with_fiscal=True)
    )

    register = CreditNoteRegister(
        branches_repo=branches_repo,
        clients_repo=clients_repo,
        invoices_repo=invoices_repo,
    )

    cn_wrong_branch = CreateCreditNote(
        branchId="branch-2",
        clientId="client-1",
        clientInfo=ClientInfo(name="Empresa"),
        type="amount",
        originalInvoiceId="inv-1",
        amount=5000,
        description="Ajuste sucursal distinta",
        createdBy=UserInfo(id="u1", name="Cajero"),
    )
    with patch(
        "kardex.core.credit_note_register.credit_note_register.AppSettingsTool.get_current_app_settings",
        new=AsyncMock(return_value=settings),
    ):
        with pytest.raises(InvalidOperation, match="sucursal distinta"):
            await register._validate_credit_note(cn_wrong_branch)

    cn_wrong_client = CreateCreditNote(
        branchId="branch-1",
        clientId="client-2",
        clientInfo=ClientInfo(name="Otro Cliente"),
        type="amount",
        originalInvoiceId="inv-1",
        amount=5000,
        description="Ajuste cliente distinto",
        createdBy=UserInfo(id="u1", name="Cajero"),
    )
    with patch(
        "kardex.core.credit_note_register.credit_note_register.AppSettingsTool.get_current_app_settings",
        new=AsyncMock(return_value=settings),
    ):
        with pytest.raises(InvalidOperation, match="cliente distinto"):
            await register._validate_credit_note(cn_wrong_client)


@pytest.mark.asyncio
async def test_approve_credit_note_rejects_cancelled_or_invalidated_original_invoice() -> None:
    cn = CreditNoteInDb(
        id="cn-reval-1",
        branchId="branch-1",
        clientId="client-1",
        clientInfo=ClientInfo(name="Cliente"),
        type="amount",
        docNumber="NC-0003",
        originalInvoiceId="inv-1",
        originalInvoiceDocNumber="FAC-0010",
        amount=5000,
        description="Ajuste",
        status="emitted",
        createdBy=UserInfo(id="u1", name="Cajero"),
        createdAt=1700000100000,
    )

    mock_cn_col = MagicMock()
    mock_cn_col.fetch_credit_note_by_id = AsyncMock(return_value=cn.model_dump())
    mock_cn_col.update_credit_note_fields_by_id = AsyncMock()

    mock_session = MagicMock()
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=False)
    mock_tx = MagicMock()
    mock_tx.__aenter__ = AsyncMock(return_value=mock_tx)
    mock_tx.__aexit__ = AsyncMock(return_value=False)
    mock_session.start_transaction = AsyncMock(return_value=mock_tx)
    mock_mongo = MagicMock()
    mock_mongo.client.start_session = MagicMock(return_value=mock_session)

    mock_settings_repo = MagicMock()
    mock_settings_repo.get_current_app_settings = AsyncMock(
        return_value=_hn_settings(enabled=True)
    )

    for bad_invoice, match_text in [
        (_make_invoice(status="cancelled", with_fiscal=True), "cancelled"),
        (
            _make_invoice(status="paid", fiscal_status="invalidated", with_fiscal=True),
            "estado fiscal emitido",
        ),
    ]:
        mock_inv_col = MagicMock()
        mock_inv_col.fetch_invoice_by_id = AsyncMock(return_value=bad_invoice.model_dump())
        with (
            patch(
                "kardex.core.credit_note_register.approve_credit_note.MongoService",
                return_value=mock_mongo,
            ),
            patch(
                "kardex.core.credit_note_register.approve_credit_note.CreditNotesCollection.get_instance",
                return_value=mock_cn_col,
            ),
            patch(
                "kardex.core.credit_note_register.approve_credit_note.ProductAccountsCollection.get_instance",
                return_value=MagicMock(),
            ),
            patch(
                "kardex.core.credit_note_register.approve_credit_note.ProductTransactionsCollection.get_instance",
                return_value=MagicMock(),
            ),
            patch(
                "kardex.core.credit_note_register.approve_credit_note.InvoicesCollection.get_instance",
                return_value=mock_inv_col,
            ),
            patch(
                "kardex.core.credit_note_register.approve_credit_note.AppSettingsRepository.get_instance",
                return_value=mock_settings_repo,
            ),
        ):
            with pytest.raises(InvalidOperation, match=match_text):
                await approve_credit_note("cn-reval-1", UserInfo(id="admin", name="Admin"))

    mock_cn_col.update_credit_note_fields_by_id.assert_not_awaited()


@pytest.mark.asyncio
async def test_app_settings_controller_forces_hnl_when_enabling_honduras_sar_from_usd() -> None:
    existing_usd = AppSettingInDb(
        id="settings-1",
        currency="USD",
        fiscal=FiscalSettings(enabled=False, country="NONE", regime="none"),
        createdAt=1700000000000,
    )
    updated_hnl = existing_usd.model_copy(
        update={
            "currency": "HNL",
            "fiscal": FiscalSettings(
                enabled=True, country="HN", regime="hondurasSar"
            ),
        }
    )
    mock_repo = MagicMock()
    mock_repo.get_app_setting_by_id = AsyncMock(return_value=existing_usd)
    mock_repo.update_app_setting_by_id = AsyncMock(return_value=updated_hnl)
    controller = AppSettingsController(app_settings_repo=mock_repo)

    with (
        patch(
            "app.api.v1.app_settings.app_settings_controller.AppSettingsTool.refresh_current_app_settings",
            new=AsyncMock(return_value=updated_hnl),
        ),
        patch(
            "app.api.v1.app_settings.app_settings_controller.sync_negative_stock_flag",
        ),
    ):
        await controller.update_app_setting_by_id(
            "settings-1",
            UpdateAppSetting(
                fiscal=UpdateFiscalSettings(
                    enabled=True, country="HN", regime="hondurasSar"
                )
            ),
        )

    sent_body: UpdateAppSetting = mock_repo.update_app_setting_by_id.call_args.args[1]
    assert sent_body.currency == "HNL"
