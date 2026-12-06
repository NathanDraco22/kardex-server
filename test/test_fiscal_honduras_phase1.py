from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from kardex.core.fiscal import (
    HondurasSarProvider,
    NoOpFiscalProvider,
    resolve_fiscal_provider,
)
from kardex.core.policies.fiscal import (
    FINAL_CONSUMER_ID_THRESHOLD_CENTS,
    FiscalPolicy,
    HondurasSarProps,
    HondurasSarTaxPolicy,
    HondurasSarValidationPolicy,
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
from kardex.repos.v1.fiscal_authorizations import (
    CreateFiscalAuthorization,
    FiscalAuthorizationsRepository,
    ReconcileSequenceRequest,
)
from kardex.repos.v1.fiscal_authorizations.data.fiscal_authorizations_datasource import (
    FiscalAuthorizationsDataSource,
)
from kardex.repos.v1.invoices import CreateInvoice, InvoiceInDb
from kardex.tools.kardex_exceptions import (
    FiscalAuthorizationConflictError,
    FiscalRangeUnavailableError,
    FiscalValidationError,
)


def _make_item(
    *,
    product_id: str = "prod-1",
    sub_total: int,
    total_discount: int = 0,
    tax_category: TaxCategory = "taxed",
    tax_rate: float = 15.0,
) -> SaleItem:
    return SaleItem(
        product=ProductItem(id=product_id, name=f"Producto {product_id}", unitName="UND"),
        quantity=1,
        cost=sub_total // 2,
        price=sub_total,
        subTotal=sub_total,
        totalDiscount=total_discount,
        total=max(0, sub_total - total_discount),
        taxCategory=tax_category,
        taxRate=tax_rate,
    )


def _make_invoice(
    *,
    items: list[SaleItem],
    total: int | None = None,
    invoice_discount: int = 0,
    client_name: str = "Consumidor Final",
    client_card_id: str | None = None,
    fiscal_data: InvoiceFiscalData | None = None,
) -> CreateInvoice:
    computed_total = (
        total
        if total is not None
        else max(0, sum(i.subTotal - i.totalDiscount for i in items) - invoice_discount)
    )
    return CreateInvoice(
        branchId="branch-1",
        clientId="client-1",
        clientInfo=ClientInfo(name=client_name, cardId=client_card_id),
        saleItems=items,
        status="paid",
        paymentType="cash",
        amountPaid=computed_total,
        invoiceDiscount=invoice_discount,
        totalCost=sum(i.cost for i in items),
        total=computed_total,
        createdBy=UserInfo(id="user-1", name="Cajero"),
        fiscalData=fiscal_data,
    )


class FakeFiscalAuthorizationsDataSource(FiscalAuthorizationsDataSource):
    """DataSource en memoria para pruebas unitarias de FiscalAuthorizationsRepository."""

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
        for doc in self._docs.values():
            if exclude_id is not None and doc["id"] == exclude_id:
                continue
            if (
                doc["branchId"] == branch_id
                and doc["establishmentCode"] == establishment_code
                and doc["emissionPointCode"] == emission_point_code
                and doc["documentType"] == document_type
                and doc["rangeStart"] <= range_end
                and doc["rangeEnd"] >= range_start
            ):
                return deepcopy(doc)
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
        for doc in self._docs.values():
            if exclude_id is not None and doc["id"] == exclude_id:
                continue
            if (
                doc["branchId"] == branch_id
                and doc["documentType"] == document_type
                and doc["status"] == "active"
            ):
                doc["status"] = "suspended"
                if updated_at is not None:
                    doc["updatedAt"] = updated_at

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


# ---------------------------------------------------------------------------
# HondurasSarTaxPolicy
# ---------------------------------------------------------------------------


def test_tax_policy_case1_base_15_percent_prices_exclude_tax() -> None:
    policy = HondurasSarTaxPolicy(prices_include_tax=False)
    items = [_make_item(sub_total=25000, tax_category="taxed", tax_rate=15.0)]

    breakdown, line_ivas = policy.calculate_breakdown(items)

    assert len(breakdown.taxLines) == 1
    assert breakdown.taxLines[0].rate == 15.0
    assert breakdown.taxLines[0].baseAmount == 25000
    assert breakdown.taxLines[0].taxAmount == 3750
    assert breakdown.totalTax == 3750
    assert line_ivas == [3750]
    assert breakdown.taxLines[0].baseAmount + breakdown.totalTax == 28750


def test_tax_policy_case2_mixed_15_18_and_exempt_prices_exclude_tax() -> None:
    policy = HondurasSarTaxPolicy(prices_include_tax=False)
    items = [
        _make_item(product_id="p15", sub_total=10000, tax_category="taxed", tax_rate=15.0),
        _make_item(product_id="p18", sub_total=10000, tax_category="taxed", tax_rate=18.0),
        _make_item(product_id="pex", sub_total=5000, tax_category="exempt", tax_rate=0.0),
    ]

    breakdown, line_ivas = policy.calculate_breakdown(items)

    lines_by_rate = {line.rate: line for line in breakdown.taxLines}
    assert lines_by_rate[15.0].baseAmount == 10000
    assert lines_by_rate[15.0].taxAmount == 1500
    assert lines_by_rate[18.0].baseAmount == 10000
    assert lines_by_rate[18.0].taxAmount == 1800
    assert breakdown.exemptAmount == 5000
    assert breakdown.totalTax == 3300
    assert line_ivas == [1500, 1800, 0]


def test_tax_policy_case3_prices_include_tax_15_percent() -> None:
    policy = HondurasSarTaxPolicy(prices_include_tax=True)
    items = [_make_item(sub_total=11500, tax_category="taxed", tax_rate=15.0)]

    breakdown, line_ivas = policy.calculate_breakdown(items)

    assert len(breakdown.taxLines) == 1
    assert breakdown.taxLines[0].baseAmount == 10000
    assert breakdown.taxLines[0].taxAmount == 1500
    assert breakdown.totalTax == 1500
    assert line_ivas == [1500]


def test_tax_policy_case4_half_up_rounding() -> None:
    policy = HondurasSarTaxPolicy(prices_include_tax=False)

    # L 0.10 (10 centavos) * 15% = 1.5 -> 2 centavos (half-up)
    breakdown_10, ivas_10 = policy.calculate_breakdown(
        [_make_item(sub_total=10, tax_category="taxed", tax_rate=15.0)]
    )
    assert breakdown_10.totalTax == 2
    assert ivas_10 == [2]

    # L 0.03 (3 centavos) * 15% = 0.45 -> 0 centavos (half-up)
    breakdown_3, ivas_3 = policy.calculate_breakdown(
        [_make_item(sub_total=3, tax_category="taxed", tax_rate=15.0)]
    )
    assert breakdown_3.totalTax == 0
    assert ivas_3 == [0]


def test_tax_policy_case5_deterministic_invoice_discount_proration() -> None:
    policy = HondurasSarTaxPolicy(prices_include_tax=True)
    items = [
        _make_item(product_id="p15", sub_total=10001, tax_category="taxed", tax_rate=15.0),
        _make_item(product_id="p18", sub_total=7777, tax_category="taxed", tax_rate=18.0),
        _make_item(product_id="pex", sub_total=3333, tax_category="exempt", tax_rate=0.0),
    ]
    invoice_discount = 1000

    breakdown, line_ivas = policy.calculate_breakdown(
        items, invoice_discount=invoice_discount
    )

    effective_total = sum(i.subTotal - i.totalDiscount for i in items) - invoice_discount
    total_bases = sum(line.baseAmount for line in breakdown.taxLines)
    assert (
        total_bases
        + breakdown.exemptAmount
        + breakdown.exoneratedAmount
        + breakdown.zeroRateAmount
        + breakdown.totalTax
        == effective_total
    )
    assert sum(line_ivas) == breakdown.totalTax


def test_tax_policy_case6_exonerated_sale() -> None:
    policy = HondurasSarTaxPolicy(prices_include_tax=False)
    items = [_make_item(sub_total=15000, tax_category="taxed", tax_rate=15.0)]

    breakdown, line_ivas = policy.calculate_breakdown(items, is_exonerated=True)

    assert breakdown.totalTax == 0
    assert breakdown.taxLines == []
    assert breakdown.exoneratedAmount == 15000
    assert line_ivas == [0]


def test_tax_policy_case7_zero_rate_sale() -> None:
    policy = HondurasSarTaxPolicy(prices_include_tax=False)
    items = [_make_item(sub_total=12000, tax_category="zeroRate", tax_rate=0.0)]

    breakdown, line_ivas = policy.calculate_breakdown(items)

    assert breakdown.totalTax == 0
    assert breakdown.taxLines == []
    assert breakdown.zeroRateAmount == 12000
    assert line_ivas == [0]


# ---------------------------------------------------------------------------
# HondurasSarValidationPolicy
# ---------------------------------------------------------------------------


def test_validation_final_consumer_at_threshold_allowed_without_id() -> None:
    decision = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="finalConsumer",
        total_cents=FINAL_CONSUMER_ID_THRESHOLD_CENTS,  # 1_000_000 = L 10,000.00
        buyer_name="Consumidor Final",
    )
    assert decision.allowed is True


def test_validation_final_consumer_above_threshold_rules() -> None:
    above_threshold = FINAL_CONSUMER_ID_THRESHOLD_CENTS + 1  # L 10,000.01

    # Sin nombre real
    no_real_name = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="finalConsumer",
        total_cents=above_threshold,
        buyer_name="Consumidor Final",
        buyer_id_type="DNI",
        buyer_id_number="0801199012345",
    )
    assert no_real_name.allowed is False

    # Sin tipo de ID
    no_id_type = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="finalConsumer",
        total_cents=above_threshold,
        buyer_name="Juan Pérez",
        buyer_id_type="",
        buyer_id_number="0801199012345",
    )
    assert no_id_type.allowed is False

    # Sin número de ID
    no_id_number = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="finalConsumer",
        total_cents=above_threshold,
        buyer_name="Juan Pérez",
        buyer_id_type="DNI",
        buyer_id_number="",
    )
    assert no_id_number.allowed is False

    # Con nombre real + DNI + número
    valid = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="finalConsumer",
        total_cents=above_threshold,
        buyer_name="Juan Pérez",
        buyer_id_type="DNI",
        buyer_id_number="0801199012345",
    )
    assert valid.allowed is True


def test_validation_taxpayer_rtn_14_digits() -> None:
    invalid_short = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="taxpayer",
        total_cents=50000,
        buyer_name="Empresa S.A.",
        buyer_id_type="RTN",
        buyer_id_number="0801900012345",  # 13 dígitos
    )
    assert invalid_short.allowed is False

    invalid_chars = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="taxpayer",
        total_cents=50000,
        buyer_name="Empresa S.A.",
        buyer_id_type="RTN",
        buyer_id_number="0801-9000-1234",
    )
    assert invalid_chars.allowed is False

    valid = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="taxpayer",
        total_cents=50000,
        buyer_name="Empresa S.A.",
        buyer_id_type="RTN",
        buyer_id_number="08019000123456",
    )
    assert valid.allowed is True


def test_validation_exonerated_requires_at_least_one_support_doc() -> None:
    missing_docs = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="exonerated",
        total_cents=50000,
        buyer_name="ONG Honduras",
        buyer_id_number="08019000123456",
    )
    assert missing_docs.allowed is False

    generic_consumer = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="exonerated",
        total_cents=50000,
        buyer_name="CONSUMIDOR FINAL",
        buyer_id_number="08019000123456",
        exempt_purchase_order="OCE-2026-001",
    )
    assert generic_consumer.allowed is False

    generic_no_client = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="exonerated",
        total_cents=50000,
        buyer_name="SIN CLIENTE",
        buyer_id_number="08019000123456",
        exempt_purchase_order="OCE-2026-001",
    )
    assert generic_no_client.allowed is False

    missing_id_number = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="exonerated",
        total_cents=50000,
        buyer_name="ONG Honduras",
        buyer_id_number="   ",
        exempt_purchase_order="OCE-2026-001",
    )
    assert missing_id_number.allowed is False

    valid_with_oce = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="exonerated",
        total_cents=50000,
        buyer_name="ONG Honduras",
        buyer_id_number="08019000123456",
        exempt_purchase_order="OCE-2026-001",
    )
    assert valid_with_oce.allowed is True

    valid_with_reg = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="exonerated",
        total_cents=50000,
        buyer_name="ONG Honduras",
        buyer_id_number="08019000123456",
        exonerated_registry="REG-EX-001",
    )
    assert valid_with_reg.allowed is True

    valid_with_sag = HondurasSarValidationPolicy.validate_buyer(
        buyer_type="exonerated",
        total_cents=50000,
        buyer_name="Agropecuaria S.A.",
        buyer_id_number="08019000123456",
        sag_registry="SAG-999",
    )
    assert valid_with_sag.allowed is True


# ---------------------------------------------------------------------------
# FiscalAuthorizationsRepository (con FakeDataSource en memoria)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_repository_rejects_overlapping_ranges() -> None:
    repo = FiscalAuthorizationsRepository(FakeFiscalAuthorizationsDataSource())
    await repo.create_authorization(
        CreateFiscalAuthorization(
            branchId="branch-1",
            documentType="01",
            cai="CAI-111111-222222",
            establishmentCode="000",
            emissionPointCode="001",
            rangeStart=1,
            rangeEnd=100,
            emissionDeadline="2099-12-31",
            activateImmediately=True,
        )
    )

    with pytest.raises(FiscalAuthorizationConflictError):
        await repo.create_authorization(
            CreateFiscalAuthorization(
                branchId="branch-1",
                documentType="01",
                cai="CAI-333333-444444",
                establishmentCode="000",
                emissionPointCode="001",
                rangeStart=50,
                rangeEnd=150,
                emissionDeadline="2099-12-31",
            )
        )


@pytest.mark.asyncio
async def test_repository_reconcile_sequence_rules() -> None:
    repo = FiscalAuthorizationsRepository(FakeFiscalAuthorizationsDataSource())
    auth = await repo.create_authorization(
        CreateFiscalAuthorization(
            branchId="branch-1",
            documentType="01",
            cai="CAI-RECONCILE",
            establishmentCode="000",
            emissionPointCode="001",
            rangeStart=1,
            rangeEnd=50,
            emissionDeadline="2099-12-31",
            activateImmediately=True,
        )
    )

    # Avanzar permitido
    reconciled = await repo.reconcile_sequence(
        auth.id,
        ReconcileSequenceRequest(lastUsedSequence=10, reason="Sincronización inicial"),
    )
    assert reconciled.currentSequence == 10

    # Retroceder rechazado
    with pytest.raises(FiscalValidationError):
        await repo.reconcile_sequence(
            auth.id,
            ReconcileSequenceRequest(lastUsedSequence=9, reason="Retroceso inválido"),
        )

    # Exceder rangeEnd rechazado
    with pytest.raises(FiscalValidationError):
        await repo.reconcile_sequence(
            auth.id,
            ReconcileSequenceRequest(lastUsedSequence=51, reason="Excede rango"),
        )


@pytest.mark.asyncio
async def test_repository_get_unused_report_calculation() -> None:
    repo = FiscalAuthorizationsRepository(FakeFiscalAuthorizationsDataSource())
    auth = await repo.create_authorization(
        CreateFiscalAuthorization(
            branchId="branch-1",
            documentType="01",
            cai="CAI-UNUSED",
            establishmentCode="000",
            emissionPointCode="001",
            rangeStart=1,
            rangeEnd=100,
            emissionDeadline="2099-12-31",
            activateImmediately=True,
        )
    )
    await repo.reconcile_sequence(
        auth.id,
        ReconcileSequenceRequest(lastUsedSequence=25, reason="Corte de rango"),
    )

    report = await repo.get_unused_report(auth.id)
    assert report.unusedStart == 26
    assert report.unusedEnd == 100
    assert report.unusedCount == 75
    assert report.unusedStartFormatted == "000-001-01-00000026"
    assert report.unusedEndFormatted == "000-001-01-00000100"


@pytest.mark.asyncio
async def test_repository_delete_authorization_rules() -> None:
    repo = FiscalAuthorizationsRepository(FakeFiscalAuthorizationsDataSource())

    # Permitido si aún no se emite ninguna factura (currentSequence == rangeStart - 1)
    auth_unused = await repo.create_authorization(
        CreateFiscalAuthorization(
            branchId="branch-1",
            documentType="01",
            cai="CAI-DEL-OK",
            establishmentCode="000",
            emissionPointCode="001",
            rangeStart=1,
            rangeEnd=50,
            emissionDeadline="2099-12-31",
        )
    )
    deleted = await repo.delete_authorization(auth_unused.id)
    assert deleted.id == auth_unused.id

    # Bloqueado si currentSequence >= rangeStart
    auth_used = await repo.create_authorization(
        CreateFiscalAuthorization(
            branchId="branch-1",
            documentType="01",
            cai="CAI-DEL-BLOCK",
            establishmentCode="000",
            emissionPointCode="001",
            rangeStart=1,
            rangeEnd=50,
            emissionDeadline="2099-12-31",
            activateImmediately=True,
        )
    )
    await repo.reconcile_sequence(
        auth_used.id,
        ReconcileSequenceRequest(lastUsedSequence=1, reason="Factura emitida"),
    )

    with pytest.raises(FiscalValidationError):
        await repo.delete_authorization(auth_used.id)


# ---------------------------------------------------------------------------
# HondurasSarProvider y resolve_fiscal_provider
# ---------------------------------------------------------------------------


def test_resolve_fiscal_provider_returns_honduras_sar_when_enabled() -> None:
    enabled_policy = FiscalPolicy(
        FiscalSettings(
            enabled=True,
            country="HN",
            regime="hondurasSar",
            pricesIncludeTax=True,
        )
    )
    provider = resolve_fiscal_provider(enabled_policy)
    assert isinstance(provider, HondurasSarProvider)

    disabled_policy = FiscalPolicy(
        FiscalSettings(enabled=False, country="HN", regime="hondurasSar")
    )
    assert isinstance(resolve_fiscal_provider(disabled_policy), NoOpFiscalProvider)


@pytest.mark.asyncio
async def test_provider_prepare_before_issue_assigns_sar_fields() -> None:
    repo = FiscalAuthorizationsRepository(FakeFiscalAuthorizationsDataSource())
    await repo.create_authorization(
        CreateFiscalAuthorization(
            branchId="branch-1",
            documentType="01",
            cai="ABCDEF-123456-789012-345678-901234-56",
            establishmentCode="000",
            emissionPointCode="001",
            rangeStart=1,
            rangeEnd=100,
            emissionDeadline="2099-12-31",
            activateImmediately=True,
        )
    )

    fiscal_policy = FiscalPolicy(
        FiscalSettings(
            enabled=True,
            country="HN",
            regime="hondurasSar",
            pricesIncludeTax=True,
        )
    )
    provider = HondurasSarProvider(fiscal_policy, authorizations_repo=repo)

    item = _make_item(sub_total=11500, tax_category="taxed", tax_rate=15.0)
    invoice = _make_invoice(items=[item], total=11500)

    await provider.prepare_before_issue(invoice)

    assert invoice.fiscalData is not None
    assert invoice.fiscalData.fiscalStatus == "issued"
    assert invoice.fiscalData.fiscalNumber == "000-001-01-00000001"
    assert invoice.fiscalData.taxBreakdown.totalTax == 1500
    assert invoice.fiscalData.taxBreakdown.taxLines[0].baseAmount == 10000
    assert item.iva == 1500

    sar_props = HondurasSarProps.model_validate(invoice.fiscalData.props)
    assert sar_props.cai == "ABCDEF-123456-789012-345678-901234-56"
    assert sar_props.authorizedRangeStart == "000-001-01-00000001"
    assert sar_props.authorizedRangeEnd == "000-001-01-00000100"
    assert sar_props.emissionDeadline == "2099-12-31"
    assert sar_props.buyerType == "finalConsumer"


@pytest.mark.asyncio
async def test_provider_prepare_before_issue_raises_when_no_range_available() -> None:
    repo = FiscalAuthorizationsRepository(FakeFiscalAuthorizationsDataSource())
    fiscal_policy = FiscalPolicy(
        FiscalSettings(
            enabled=True,
            country="HN",
            regime="hondurasSar",
            pricesIncludeTax=True,
        )
    )
    provider = HondurasSarProvider(fiscal_policy, authorizations_repo=repo)
    invoice = _make_invoice(
        items=[_make_item(sub_total=11500, tax_category="taxed", tax_rate=15.0)],
        total=11500,
    )

    with pytest.raises(FiscalRangeUnavailableError):
        await provider.prepare_before_issue(invoice)


@pytest.mark.asyncio
async def test_provider_prepare_before_issue_validates_effective_total_when_tax_excluded() -> None:
    repo = FiscalAuthorizationsRepository(FakeFiscalAuthorizationsDataSource())
    await repo.create_authorization(
        CreateFiscalAuthorization(
            branchId="branch-1",
            documentType="01",
            cai="ABCDEF-123456-789012-345678-901234-56",
            establishmentCode="000",
            emissionPointCode="001",
            rangeStart=1,
            rangeEnd=100,
            emissionDeadline="2099-12-31",
            activateImmediately=True,
        )
    )

    fiscal_policy = FiscalPolicy(
        FiscalSettings(
            enabled=True,
            country="HN",
            regime="hondurasSar",
            pricesIncludeTax=False,
        )
    )
    provider = HondurasSarProvider(fiscal_policy, authorizations_repo=repo)

    # Neto L 9,500.00 (950_000) + ISV 15% (142_500) = L 10,925.00 (1_092_500 > 1_000_000)
    invoice_without_id = _make_invoice(
        items=[_make_item(sub_total=950_000, tax_category="taxed", tax_rate=15.0)],
        total=950_000,
        client_name="Consumidor Final",
    )
    with pytest.raises(FiscalValidationError):
        await provider.prepare_before_issue(invoice_without_id)

    invoice_with_id = _make_invoice(
        items=[_make_item(sub_total=950_000, tax_category="taxed", tax_rate=15.0)],
        total=950_000,
        client_name="María López",
        fiscal_data=InvoiceFiscalData(
            country="HN",
            regime="hondurasSar",
            documentType="01",
            props={
                "buyerType": "finalConsumer",
                "buyerIdType": "DNI",
                "buyerIdNumber": "0801199012345",
            },
        ),
    )
    await provider.prepare_before_issue(invoice_with_id)
    assert invoice_with_id.total == 1_092_500
    assert invoice_with_id.fiscalData is not None
    assert invoice_with_id.fiscalData.taxBreakdown.totalTax == 142_500


@pytest.mark.asyncio
async def test_provider_invalidate_sets_fiscal_status_invalidated() -> None:
    fiscal_policy = FiscalPolicy(
        FiscalSettings(
            enabled=True,
            country="HN",
            regime="hondurasSar",
            pricesIncludeTax=True,
        )
    )
    provider = HondurasSarProvider(fiscal_policy)
    base_invoice = _make_invoice(
        items=[_make_item(sub_total=11500, tax_category="taxed", tax_rate=15.0)],
        total=11500,
        fiscal_data=InvoiceFiscalData(
            country="HN",
            regime="hondurasSar",
            documentType="01",
            fiscalStatus="issued",
            fiscalNumber="000-001-01-00000001",
        ),
    )
    invoice_in_db = InvoiceInDb.model_validate(
        {
            **base_invoice.model_dump(),
            "id": "inv-1",
            "docNumber": "FAC-0001",
            "createdAt": 1_700_000_000_000,
        }
    )

    await provider.invalidate(invoice_in_db, reason="Error de digitación")

    assert invoice_in_db.fiscalData is not None
    assert invoice_in_db.fiscalData.fiscalStatus == "invalidated"
