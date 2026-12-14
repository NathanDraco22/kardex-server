from __future__ import annotations

from copy import deepcopy
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from kardex.core.credit_note_register.approve_credit_note import approve_credit_note
from kardex.core.credit_note_register.reverse_credit_note import reverse_credit_note
from kardex.core.fiscal import HondurasSarProvider
from kardex.core.policies.fiscal import (
    FiscalPolicy,
    HondurasBuyerType,
    HondurasSarProps,
)
from kardex.repos.v1.app_settings.models.app_setting_model import FiscalSettings
from kardex.repos.v1.common.models import (
    ClientInfo,
    InvoiceFiscalData,
    ProductItem,
    SaleItem,
    UserInfo,
)
from kardex.repos.v1.common.models.fiscal_models import TaxCategory
from kardex.repos.v1.credit_notes import CreditNoteInDb, CreditNoteType
from kardex.repos.v1.fiscal_authorizations import (
    CreateFiscalAuthorization,
    FiscalAuthorizationsRepository,
)
from kardex.repos.v1.fiscal_authorizations.data.fiscal_authorizations_datasource import (
    FiscalAuthorizationsDataSource,
)
from kardex.repos.v1.invoices import InvoiceInDb
from kardex.tools.kardex_exceptions import FiscalRangeUnavailableError


class _FakeFiscalAuthorizationsDataSource(FiscalAuthorizationsDataSource):
    def __init__(self) -> None:
        self._docs: dict[str, dict[str, Any]] = {}

    async def create(self, data: dict[str, Any]) -> dict[str, Any]:
        self._docs[data["id"]] = deepcopy(data)
        return deepcopy(data)

    async def fetch_all(
        self,
        branch_id: str | None = None,
        document_type: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for doc in self._docs.values():
            if branch_id is not None and doc["branchId"] != branch_id:
                continue
            if document_type is not None and doc["documentType"] != document_type:
                continue
            if status is not None and doc["status"] != status:
                continue
            results.append(deepcopy(doc))
        return results

    async def fetch_by_id(self, authorization_id: str) -> dict[str, Any] | None:
        doc = self._docs.get(authorization_id)
        return deepcopy(doc) if doc is not None else None

    async def find_overlapping(
        self,
        *,
        branch_id: str,
        establishment_code: str,
        emission_point_code: str,
        document_type: str,
        range_start: int,
        range_end: int,
        exclude_id: str | None = None,
    ) -> dict[str, Any] | None:
        return None

    async def update_by_id(
        self,
        authorization_id: str,
        update_data: dict[str, Any],
        *,
        session: Any = None,
    ) -> dict[str, Any] | None:
        _ = session
        doc = self._docs.get(authorization_id)
        if doc is None:
            return None
        doc.update(deepcopy(update_data))
        return deepcopy(doc)

    async def deactivate_active_for_branch_and_type(
        self,
        branch_id: str,
        document_type: str,
        *,
        exclude_id: str | None = None,
        updated_at: int | None = None,
    ) -> None:
        return None

    async def delete_by_id(self, authorization_id: str) -> dict[str, Any] | None:
        doc = self._docs.pop(authorization_id, None)
        return deepcopy(doc) if doc is not None else None

    async def consume_next_sequence(
        self,
        branch_id: str,
        document_type: str,
        today_iso: str,
        *,
        session: Any = None,
    ) -> dict[str, Any] | None:
        _ = session
        for doc in self._docs.values():
            if (
                doc["branchId"] == branch_id
                and doc["documentType"] == document_type
                and doc["status"] == "active"
                and doc["emissionDeadline"] >= today_iso
                and doc["currentSequence"] < doc["rangeEnd"]
            ):
                doc["currentSequence"] += 1
                if doc["currentSequence"] >= doc["rangeEnd"]:
                    doc["status"] = "exhausted"
                return deepcopy(doc)
        return None


def _make_item(
    *,
    product_id: str,
    sub_total: int,
    tax_category: TaxCategory = "taxed",
    tax_rate: float = 15.0,
) -> SaleItem:
    return SaleItem(
        product=ProductItem(
            id=product_id,
            name=f"Producto {product_id}",
            unitName="UND",
            productType="service",
        ),
        quantity=1,
        cost=sub_total // 2,
        price=sub_total,
        subTotal=sub_total,
        totalDiscount=0,
        total=sub_total,
        taxCategory=tax_category,
        taxRate=tax_rate,
    )


def _make_original_invoice(
    *,
    buyer_type: HondurasBuyerType = "taxpayer",
    cai: str = "CAI-ORIG-01",
    fiscal_number: str = "000-001-01-00000042",
    created_at: int = 1700000000000,
) -> InvoiceInDb:
    return InvoiceInDb(
        id="inv-orig-1",
        branchId="branch-1",
        clientId="client-1",
        clientInfo=ClientInfo(name="Empresa S.A.", cardId="08019999123456"),
        saleItems=[],
        status="paid",
        paymentType="cash",
        amountPaid=11500,
        invoiceDiscount=0,
        totalCost=5000,
        total=11500,
        createdBy=UserInfo(id="user-1", name="Cajero"),
        createdAt=created_at,
        fiscalData=InvoiceFiscalData(
            country="HN",
            regime="hondurasSar",
            documentType="01",
            fiscalStatus="issued",
            fiscalNumber=fiscal_number,
            props=HondurasSarProps(
                cai=cai,
                buyerType=buyer_type,
                buyerIdType="RTN",
                buyerIdNumber="08019999123456",
            ).model_dump(),
        ),
    )


def _make_credit_note(
    *,
    cn_type: CreditNoteType = "devolution",
    items: list[SaleItem] | None = None,
    amount: int = 0,
    description: str = "Devolución por defecto",
    fiscal_data: InvoiceFiscalData | None = None,
) -> CreditNoteInDb:
    return CreditNoteInDb(
        id="cn-1",
        branchId="branch-1",
        clientId="client-1",
        clientInfo=ClientInfo(name="Empresa S.A.", cardId="08019999123456"),
        type=cn_type,
        docNumber="NC-0001",
        originalInvoiceId="inv-orig-1",
        originalInvoiceDocNumber="FAC-0042",
        returnedItems=items or [],
        amount=amount,
        description=description,
        status="emitted",
        createdBy=UserInfo(id="user-1", name="Cajero"),
        createdAt=1700000100000,
        fiscalData=fiscal_data,
    )


def _build_provider_and_repo() -> tuple[HondurasSarProvider, FiscalAuthorizationsRepository]:
    repo = FiscalAuthorizationsRepository(_FakeFiscalAuthorizationsDataSource())
    fiscal_settings = FiscalSettings(
        enabled=True,
        country="HN",
        regime="hondurasSar",
        pricesIncludeTax=True,
        props={"defaultTaxRate": 15.0},
    )
    provider = HondurasSarProvider(
        FiscalPolicy(fiscal_settings),
        authorizations_repo=repo,
    )
    return provider, repo


async def _seed_cai_06(repo: FiscalAuthorizationsRepository) -> None:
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


def test_credit_note_in_db_backwards_compatible_without_fiscal_data() -> None:
    raw = {
        "id": "cn-legacy",
        "branchId": "branch-1",
        "clientId": "client-1",
        "clientInfo": {"name": "Cliente Legacy"},
        "type": "amount",
        "amount": 5000,
        "createdBy": {"id": "u1", "name": "Admin"},
        "createdAt": 1700000000000,
    }
    cn = CreditNoteInDb.model_validate(raw)
    assert cn.fiscalData is None


@pytest.mark.asyncio
async def test_prepare_credit_note_on_approval_devolution_mixed_items() -> None:
    provider, repo = _build_provider_and_repo()
    await _seed_cai_06(repo)

    orig_invoice = _make_original_invoice()
    # 115.00 L gravado 15% (base 100.00, ISV 15.00) + 50.00 L exento
    items = [
        _make_item(product_id="p1", sub_total=11500, tax_category="taxed", tax_rate=15.0),
        _make_item(product_id="p2", sub_total=5000, tax_category="exempt", tax_rate=0.0),
    ]
    cn = _make_credit_note(
        cn_type="devolution",
        items=items,
        amount=16500,
        description="Producto dañado",
    )

    fiscal_data = await provider.prepare_credit_note_on_approval(
        cn, original_invoice=orig_invoice
    )

    assert fiscal_data.country == "HN"
    assert fiscal_data.regime == "hondurasSar"
    assert fiscal_data.documentType == "06"
    assert fiscal_data.fiscalStatus == "issued"
    assert fiscal_data.fiscalNumber == "000-001-06-00000001"

    assert fiscal_data.taxBreakdown.exemptAmount == 5000
    assert fiscal_data.taxBreakdown.totalTax == 1500
    assert len(fiscal_data.taxBreakdown.taxLines) == 1
    assert fiscal_data.taxBreakdown.taxLines[0].rate == 15.0
    assert fiscal_data.taxBreakdown.taxLines[0].baseAmount == 10000
    assert fiscal_data.taxBreakdown.taxLines[0].taxAmount == 1500

    props = HondurasSarProps.model_validate(fiscal_data.props)
    assert props.cai == "CAI-NC-06-2026"
    assert props.authorizedRangeStart == "000-001-06-00000001"
    assert props.authorizedRangeEnd == "000-001-06-00000100"
    assert props.sourceInvoiceFiscalNumber == "000-001-01-00000042"
    assert props.sourceInvoiceCai == "CAI-ORIG-01"
    assert props.sourceInvoiceDate == 1700000000000
    assert props.creditNoteReason == "Producto dañado"
    assert props.buyerType == "taxpayer"
    assert props.buyerIdType == "RTN"
    assert props.buyerIdNumber == "08019999123456"


@pytest.mark.asyncio
async def test_prepare_credit_note_on_approval_amount_type() -> None:
    provider, repo = _build_provider_and_repo()
    await _seed_cai_06(repo)

    orig_invoice = _make_original_invoice(buyer_type="finalConsumer")
    # 230.00 L con ISV 15% incluido -> base 200.00 (20000), ISV 30.00 (3000)
    cn = _make_credit_note(
        cn_type="amount",
        items=[],
        amount=23000,
        description="Ajuste de precio",
    )

    fiscal_data = await provider.prepare_credit_note_on_approval(
        cn, original_invoice=orig_invoice
    )

    assert fiscal_data.documentType == "06"
    assert fiscal_data.fiscalStatus == "issued"
    assert fiscal_data.fiscalNumber == "000-001-06-00000001"
    assert fiscal_data.taxBreakdown.totalTax == 3000
    assert len(fiscal_data.taxBreakdown.taxLines) == 1
    assert fiscal_data.taxBreakdown.taxLines[0].baseAmount == 20000
    assert fiscal_data.taxBreakdown.taxLines[0].taxAmount == 3000

    props = HondurasSarProps.model_validate(fiscal_data.props)
    assert props.sourceInvoiceFiscalNumber == "000-001-01-00000042"
    assert props.sourceInvoiceCai == "CAI-ORIG-01"
    assert props.sourceInvoiceDate == 1700000000000
    assert props.creditNoteReason == "Ajuste de precio"


@pytest.mark.asyncio
async def test_prepare_credit_note_raises_when_no_cai_06() -> None:
    provider, _ = _build_provider_and_repo()
    orig_invoice = _make_original_invoice()
    cn = _make_credit_note(cn_type="amount", amount=11500)

    with pytest.raises(FiscalRangeUnavailableError):
        await provider.prepare_credit_note_on_approval(
            cn, original_invoice=orig_invoice
        )


@pytest.mark.asyncio
async def test_approve_and_reverse_credit_note_integration() -> None:
    _, repo = _build_provider_and_repo()
    await _seed_cai_06(repo)

    orig_invoice = _make_original_invoice()
    cn = _make_credit_note(cn_type="amount", amount=11500, description="Descuento post-venta")
    cn_dict = cn.model_dump()

    mock_cn_col = MagicMock()
    mock_cn_col.fetch_credit_note_by_id = AsyncMock(return_value=cn_dict)
    mock_cn_col.update_credit_note_fields_by_id = AsyncMock(return_value=cn_dict)
    mock_cn_col.delete_credit_note_by_id_with_session = AsyncMock(return_value=None)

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

    mock_settings = MagicMock()
    mock_settings.fiscal = FiscalSettings(
        enabled=True,
        country="HN",
        regime="hondurasSar",
        pricesIncludeTax=True,
        props={"defaultTaxRate": 15.0},
    )
    mock_settings_repo = MagicMock()
    mock_settings_repo.get_current_app_settings = AsyncMock(return_value=mock_settings)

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
    ):
        await approve_credit_note("cn-1", UserInfo(id="admin", name="Admin"))

    update_call = mock_cn_col.update_credit_note_fields_by_id.call_args
    assert update_call is not None
    update_data = update_call.args[1]
    assert update_data["status"] == "approved"
    assert update_data["fiscalData"]["documentType"] == "06"
    assert update_data["fiscalData"]["fiscalStatus"] == "issued"
    assert update_data["fiscalData"]["fiscalNumber"] == "000-001-06-00000001"

    # Ahora probar reverse_credit_note con fiscalData presente
    cn_with_fiscal = deepcopy(cn_dict)
    cn_with_fiscal["status"] = "approved"
    cn_with_fiscal["fiscalData"] = update_data["fiscalData"]
    mock_cn_col.fetch_credit_note_by_id = AsyncMock(return_value=cn_with_fiscal)
    mock_cn_col.update_credit_note_fields_by_id.reset_mock()

    with (
        patch(
            "kardex.core.credit_note_register.reverse_credit_note.MongoService",
            return_value=mock_mongo,
        ),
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
    ):
        reversed_cn = await reverse_credit_note("cn-1")

    rev_update_call = mock_cn_col.update_credit_note_fields_by_id.call_args
    assert rev_update_call is not None
    assert rev_update_call.args[1] == {
        "status": "cancelled",
        "fiscalData.fiscalStatus": "invalidated",
    }
    mock_cn_col.delete_credit_note_by_id_with_session.assert_not_awaited()
    assert reversed_cn.status == "cancelled"
    assert reversed_cn.fiscalData is not None
    assert reversed_cn.fiscalData.fiscalStatus == "invalidated"
