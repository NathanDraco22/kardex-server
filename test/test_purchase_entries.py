import asyncio
import importlib
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, Literal, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException, Request

from app.api.v1.purchase_entries.purchase_entries_controller import (
    PurchaseEntriesController,
)
from kardex.core.counter_manager.counter_manager import CounterManager
from kardex.core.policies import (
    AppSettingsPolicy,
    PurchaseEntryFeaturePolicy,
    PurchaseEntryPricingPolicy,
)
from kardex.repos.v1.app_settings import (
    AppSettingInDb,
    AppSettingsRepository,
    PurchaseEntrySettings,
    UpdateAppSetting,
)
from kardex.repos.v1.branches.models.branch_model import BranchInDb
from kardex.repos.v1.common.filter_params import PurchaseEntryFilterParams
from kardex.repos.v1.common.models import UserInfo
from kardex.repos.v1.entry_histories import (
    EntryHistoriesRepository,
    purchase_entry_to_entry_history,
)
from kardex.repos.v1.expenses import ExpenseInDb
from kardex.repos.v1.products import ProductInDb
from kardex.repos.v1.products.models.product_model import ExtraUnit
from kardex.repos.v1.purchase_entries import (
    ApprovePurchaseEntry,
    CancelPurchaseEntry,
    CreatePurchaseEntry,
    CreatePurchaseEntryItem,
    PurchaseEntryInDb,
    PurchaseEntryItem,
    UpdatePurchaseEntry,
)
from kardex.repos.v1.suppliers import SupplierInDb
from kardex.tools import (
    BranchesTool,
    DocumentAlreadyExists,
    InvalidOperation,
)
from kardex.services.mongo_collections.v1 import (
    ProductSaleProfilesCollection,
    PurchaseEntriesCollection,
)
from kardex.tools.app_settings_tool import AppSettingsTool
from test.mock_helpers import fake

proc_mod = importlib.import_module(
    "kardex.core.purchase_entry_register.process_purchase_entry_approval"
)
manager_mod = importlib.import_module(
    "kardex.core.purchase_entry_register.purchase_entry_manager"
)

DOC_DATE = 1_700_000_000_000


class _FakeTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeSession:
    async def start_transaction(self):
        return _FakeTransaction()


@asynccontextmanager
async def _start_session():
    yield _FakeSession()


class _FakeClient:
    def start_session(self):
        return _start_session()


class _FakeMongoService:
    def __init__(self) -> None:
        self.client = _FakeClient()


def _mock_repo(**attributes: Any) -> Any:
    mock = MagicMock()
    for name, value in attributes.items():
        setattr(mock, name, value)
    return mock


def _settings(**flags: bool) -> AppSettingInDb:
    return AppSettingInDb.model_validate(
        {
            "id": "Default",
            "createdAt": 0,
            "purchaseEntries": PurchaseEntrySettings(
                **{
                    "enabled": True,
                    "useBonus": True,
                    "useInvoiceDiscount": True,
                    "useAdditionalDiscount": True,
                    "useSalePriceUpdate": True,
                    "applyGlobalDiscountsToCost": True,
                    **flags,
                }
            ),
        }
    )


def _branch() -> BranchInDb:
    return BranchInDb(
        id="b1",
        name="Sucursal Central",
        isCommerce=True,
        createdAt=0,
    )


def _supplier(credit_days: int = 30) -> SupplierInDb:
    return SupplierInDb(
        id="s1",
        name="Proveedor Uno",
        creditDays=credit_days,
        createdAt=0,
    )


def _product(
    *,
    price_unit_factor: int = 30,
    conversion_factor: int = 30,
) -> ProductInDb:
    return ProductInDb(
        id="p1",
        name="Acetaminofén 500mg",
        code="ACE-1",
        brandName="Genérico",
        unitName="tableta",
        tags=[],
        priceUnitFactor=price_unit_factor,
        extraUnits=[
            ExtraUnit(name="Caja x30", conversionFactor=conversion_factor)
        ],
        defaultUnitIndex=1,
        createdAt=0,
    )


def _item(**overrides: object) -> PurchaseEntryItem:
    data: dict[str, object] = {
        "productId": "p1",
        "productName": "Acetaminofén 500mg",
        "unitName": "Caja x30",
        "baseUnitName": "tableta",
        "priceUnitName": "Caja x30",
        "conversionFactor": 30,
        "priceUnitFactor": 30,
        "quantity": 300,
        "bonusQuantity": 60,
        "totalQuantity": 360,
        "cost": 9000,
        "grossSubtotal": 90000,
        "netLineTotal": 90000,
        "finalLineTotal": 76950,
        "effectiveBaseUnitCost": 214,
        "effectivePriceUnitCost": 6413,
    }
    data.update(overrides)
    return PurchaseEntryItem.model_validate(data)


def _purchase_entry(**overrides: object) -> PurchaseEntryInDb:
    data: dict[str, object] = {
        "id": "pe1",
        "supplierId": "s1",
        "supplierName": "Proveedor Uno",
        "docNumber": "C-0001",
        "supplierDocNumber": "F-001",
        "docDate": DOC_DATE,
        "branchId": "b1",
        "paymentType": "cash",
        "invoiceDiscountPercent": 10.0,
        "invoiceDiscountAmount": 9000,
        "additionalDiscountPercent": 5.0,
        "additionalDiscountAmount": 4050,
        "itemsSubtotal": 90000,
        "total": 76950,
        "status": "pending",
        "items": [_item()],
        "createdBy": UserInfo(id="creator", name="Creador"),
        "createdAt": DOC_DATE,
    }
    data.update(overrides)
    return PurchaseEntryInDb.model_validate(data)


def _build_manager(
    monkeypatch,
    *,
    settings: AppSettingInDb | None = None,
    purchase_repo=None,
    entry_docs_repo=None,
    suppliers_repo=None,
    products_repo=None,
    branch: BranchInDb | None = None,
):
    monkeypatch.setattr(manager_mod, "MongoService", _FakeMongoService)
    monkeypatch.setattr(
        manager_mod,
        "ensure_inventory_products",
        AsyncMock(return_value={"p1": 30}),
    )
    monkeypatch.setattr(
        manager_mod,
        "CounterManager",
        lambda: SimpleNamespace(
            next_purchase_entry_number=AsyncMock(return_value="C-0001")
        ),
    )

    if purchase_repo is None:
        purchase_repo = MagicMock()
        purchase_repo.get_purchase_entry_by_id = AsyncMock(return_value=None)
        purchase_repo.get_purchase_entry_by_supplier_doc_number = AsyncMock(
            return_value=None
        )
    if entry_docs_repo is None:
        entry_docs_repo = MagicMock()
        entry_docs_repo.get_entry_doc_by_doc_number_and_supplier = AsyncMock(
            return_value=None
        )
    if suppliers_repo is None:
        suppliers_repo = MagicMock()
        suppliers_repo.get_supplier_by_id = AsyncMock(
            return_value=_supplier()
        )
    if products_repo is None:
        products_repo = MagicMock()
        products_repo.get_product_by_ids = AsyncMock(
            return_value=[_product()]
        )

    return manager_mod.PurchaseEntryManager(
        purchase_entries_repo=purchase_repo,
        entry_docs_repo=entry_docs_repo,
        suppliers_repo=suppliers_repo,
        products_repo=products_repo,
        app_settings_tool=fake(
            AppSettingsTool,
            get_current_app_settings=AsyncMock(
                return_value=settings if settings is not None else _settings()
            ),
        ),
        branches_tool=fake(
            BranchesTool,
            get_branch_by_id=lambda _branch_id: branch or _branch(),
        ),
    )


def _create_body(**overrides: object) -> CreatePurchaseEntry:
    data: dict[str, object] = {
        "supplierId": "s1",
        "supplierDocNumber": "F-001",
        "docDate": DOC_DATE,
        "paymentType": "cash",
        "invoiceDiscountPercent": 10.0,
        "additionalDiscountPercent": 5.0,
        "useKardex": True,
        "registerAsExpense": True,
        "items": [
            CreatePurchaseEntryItem(
                productId="p1",
                unitName="Caja x30",
                conversionFactor=30,
                quantity=300,
                bonusQuantity=60,
                cost=9000,
                selectedPriceLevel=1,
            )
        ],
    }
    data.update(overrides)
    return CreatePurchaseEntry.model_validate(data)


# ---------------------------------------------------------------------------
# Pricing policy
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    (
        "cost",
        "quantity",
        "bonus",
        "factor",
        "invoice_bp",
        "additional_bp",
        "expected_base",
        "expected_price",
    ),
    [
        (250, 250, 0, 100, 0, 0, 3, 250),
        (300, 300, 60, 1, 0, 0, 250, 250),
        (300, 300, 60, 1, 1000, 500, 214, 214),
        (9000, 300, 60, 30, 0, 0, 250, 7500),
        (9000, 300, 60, 30, 1000, 500, 214, 6413),
        (10000, 10, 2, 1, 0, 0, 8333, 8333),
    ],
)
def test_calculate_line_matches_business_vectors(
    cost: int,
    quantity: int,
    bonus: int,
    factor: int,
    invoice_bp: int,
    additional_bp: int,
    expected_base: int,
    expected_price: int,
):
    line = PurchaseEntryPricingPolicy.calculate_line(
        cost,
        quantity,
        bonus,
        factor,
        invoice_basis_points=invoice_bp,
        additional_basis_points=additional_bp,
    )

    assert line.effectiveBaseUnitCost == expected_base
    assert line.effectivePriceUnitCost == expected_price


def test_pharmacy_base_and_price_costs_are_independent():
    line = PurchaseEntryPricingPolicy.calculate_line(
        9000,
        300,
        60,
        30,
        invoice_basis_points=1000,
        additional_basis_points=500,
    )

    assert line.effectiveBaseUnitCost * 30 != line.effectivePriceUnitCost
    assert line.effectiveBaseUnitCost == 214
    assert line.effectivePriceUnitCost == 6413


@pytest.mark.parametrize(
    ("discount_type", "discount_value", "expected_discount"),
    [
        ("none", 5000, 0),
        ("percentage", 10, 10000),
        ("amount", 15000, 15000),
        ("amount", 999999, 100000),
    ],
)
def test_line_discounts(
    discount_type: Literal["none", "percentage", "amount"],
    discount_value: int,
    expected_discount: int,
):
    line = PurchaseEntryPricingPolicy.calculate_line(
        10000,
        10,
        discount_type=discount_type,
        discount_value=discount_value,
    )

    assert line.grossSubtotal == 100000
    assert line.discountAmount == expected_discount
    assert line.netLineTotal == 100000 - expected_discount


@pytest.mark.parametrize(
    ("price_unit_factor", "expected_price_cost"),
    [(30, 7500), (1, 250)],
)
def test_apply_global_discounts_to_cost_false_keeps_inventory_cost(
    price_unit_factor: int,
    expected_price_cost: int,
):
    line = PurchaseEntryPricingPolicy.calculate_line(
        9000 if price_unit_factor == 30 else 300,
        300,
        60,
        price_unit_factor,
        invoice_basis_points=0,
        additional_basis_points=0,
    )
    totals = PurchaseEntryPricingPolicy.calculate_totals(
        [line.netLineTotal],
        invoice_basis_points=1000,
        additional_basis_points=500,
    )

    assert line.effectiveBaseUnitCost == 250
    assert line.effectivePriceUnitCost == expected_price_cost
    assert totals.total == 76950


def test_totals_use_net_line_total_and_cascade_discounts():
    totals = PurchaseEntryPricingPolicy.calculate_totals(
        [90000],
        invoice_basis_points=1000,
        additional_basis_points=500,
    )

    assert totals.itemsSubtotal == 90000
    assert totals.invoiceDiscountAmount == 9000
    assert totals.additionalDiscountAmount == 4050
    assert totals.total == 76950


def test_half_up_rounding_on_five_tenths():
    line = PurchaseEntryPricingPolicy.calculate_line(
        1850,
        25,
        0,
        100,
    )

    assert line.grossSubtotal == 463


def test_zero_quantity_returns_zero_costs():
    line = PurchaseEntryPricingPolicy.calculate_line(1000, 0, 0, 1)

    assert line.totalQuantity == 0
    assert line.effectiveBaseUnitCost == 0
    assert line.effectivePriceUnitCost == 0


# ---------------------------------------------------------------------------
# Feature policy and settings
# ---------------------------------------------------------------------------


def test_feature_policy_defaults_are_conservative():
    policy = PurchaseEntryFeaturePolicy(None)

    assert policy.enabled is False
    assert policy.allows_bonus is False
    assert policy.allows_invoice_discount is False
    assert policy.allows_additional_discount is False
    assert policy.allows_sale_price_update is True
    assert policy.applies_global_discounts_to_cost is True
    assert policy.module_decision().reason == "PURCHASE_ENTRIES_DISABLED"


@pytest.mark.parametrize(
    ("flags", "check"),
    [
        ({"enabled": True, "useBonus": False}, "bonus"),
        ({"enabled": True, "useInvoiceDiscount": False}, "invoice"),
        ({"enabled": True, "useAdditionalDiscount": False}, "additional"),
        ({"enabled": True, "useSalePriceUpdate": False}, "sale_price"),
    ],
)
def test_feature_policy_rejects_disabled_features(flags, check):
    policy = PurchaseEntryFeaturePolicy(PurchaseEntrySettings(**flags))

    if check == "bonus":
        decision = policy.bonus_decision(requested=True)
        assert decision.reason == "BONUS_NOT_ALLOWED"
    elif check == "invoice":
        decision = policy.invoice_discount_decision(requested=True)
        assert decision.reason == "INVOICE_DISCOUNT_NOT_ALLOWED"
    elif check == "additional":
        decision = policy.additional_discount_decision(requested=True)
        assert decision.reason == "ADDITIONAL_DISCOUNT_NOT_ALLOWED"
    else:
        decision = policy.sale_price_update_decision(requested=True)
        assert decision.reason == "SALE_PRICE_UPDATE_NOT_ALLOWED"

    assert decision.allowed is False


def test_app_settings_policy_reads_nested_purchase_entries():
    policy = AppSettingsPolicy(_settings(useBonus=False))

    assert policy.use_purchase_entries is True
    assert policy.purchase_entries.useBonus is False
    assert AppSettingsPolicy(None).use_purchase_entries is False


def test_app_settings_partial_update_flattens_nested_keys():
    updated_doc = _settings().model_dump()
    updated_doc["purchaseEntries"]["useBonus"] = True
    datasource = _mock_repo(
        update_app_setting_by_id=AsyncMock(return_value=updated_doc),
    )
    repo = AppSettingsRepository(datasource)

    asyncio.run(
        repo.update_app_setting_by_id(
            "Default",
            UpdateAppSetting.model_validate(
                {"purchaseEntries": {"useBonus": True}}
            ),
        )
    )

    _, update_data = datasource.update_app_setting_by_id.call_args.args
    assert update_data["purchaseEntries.useBonus"] is True
    assert "purchaseEntries" not in update_data
    assert "purchaseEntries.useInvoiceDiscount" not in update_data


def test_counter_formats_purchase_entry_number(monkeypatch):
    counter = CounterManager()
    monkeypatch.setattr(
        counter,
        "counters_repository",
        fake(
            object,
            increment_counter=AsyncMock(
                return_value=SimpleNamespace(value=1)
            ),
        ),
    )

    assert asyncio.run(counter.next_purchase_entry_number(None)) == "C-0001"


# ---------------------------------------------------------------------------
# Manager lifecycle
# ---------------------------------------------------------------------------


def test_create_purchase_entry_stores_pending_without_side_effects(monkeypatch):
    created: dict[str, Any] = {}

    async def _create(data, session):
        created.update(data)
        return PurchaseEntryInDb.model_validate(data)

    purchase_repo = _mock_repo(
        create_purchase_entry_with_session=AsyncMock(side_effect=_create),
        get_purchase_entry_by_id=AsyncMock(return_value=None),
        get_purchase_entry_by_supplier_doc_number=AsyncMock(return_value=None),
    )
    manager = _build_manager(monkeypatch, purchase_repo=purchase_repo)
    process_mock = AsyncMock()
    monkeypatch.setattr(
        manager_mod,
        "process_purchase_entry_approval",
        process_mock,
    )

    result = asyncio.run(
        manager.create_purchase_entry(
            _create_body(),
            branch_id="b1",
            created_by=UserInfo(id="u1", name="Usuario"),
        )
    )

    assert result.docNumber == "C-0001"
    assert created["status"] == "pending"
    assert created["branchId"] == "b1"
    assert created["supplierName"] == "Proveedor Uno"
    assert created["createdBy"] == {"id": "u1", "name": "Usuario"}
    assert created["total"] == 76950
    assert created["itemsSubtotal"] == 90000
    items = created["items"]
    assert items[0]["effectiveBaseUnitCost"] == 214
    assert items[0]["effectivePriceUnitCost"] == 6413
    process_mock.assert_not_awaited()


def test_create_purchase_entry_rejects_disabled_module(monkeypatch):
    manager = _build_manager(monkeypatch, settings=_settings(enabled=False))

    with pytest.raises(InvalidOperation, match="PURCHASE_ENTRIES_DISABLED"):
        asyncio.run(
            manager.create_purchase_entry(
                _create_body(),
                branch_id="b1",
                created_by=UserInfo(id="u1", name="Usuario"),
            )
        )


def test_create_purchase_entry_rejects_bonus_when_disabled(monkeypatch):
    manager = _build_manager(
        monkeypatch,
        settings=_settings(useBonus=False),
    )

    with pytest.raises(InvalidOperation, match="BONUS_NOT_ALLOWED"):
        asyncio.run(
            manager.create_purchase_entry(
                _create_body(),
                branch_id="b1",
                created_by=UserInfo(id="u1", name="Usuario"),
            )
        )


def test_create_purchase_entry_rejects_duplicate_products(monkeypatch):
    manager = _build_manager(monkeypatch)
    body = _create_body(
        items=[
            CreatePurchaseEntryItem(
                productId="p1",
                conversionFactor=30,
                quantity=300,
                cost=9000,
            ),
            CreatePurchaseEntryItem(
                productId="p1",
                conversionFactor=30,
                quantity=300,
                cost=9000,
            ),
        ]
    )

    with pytest.raises(
        InvalidOperation,
        match="DUPLICATE_PRODUCT_IN_PURCHASE",
    ):
        asyncio.run(
            manager.create_purchase_entry(
                body,
                branch_id="b1",
                created_by=UserInfo(id="u1", name="Usuario"),
            )
        )


def test_create_purchase_entry_rejects_duplicate_in_purchase_entries(
    monkeypatch,
):
    purchase_repo = _mock_repo(
        get_purchase_entry_by_supplier_doc_number=AsyncMock(
            return_value=_purchase_entry()
        ),
    )
    manager = _build_manager(monkeypatch, purchase_repo=purchase_repo)

    with pytest.raises(DocumentAlreadyExists, match="DOCUMENT_EXISTS"):
        asyncio.run(
            manager.create_purchase_entry(
                _create_body(),
                branch_id="b1",
                created_by=UserInfo(id="u1", name="Usuario"),
            )
        )


def test_create_purchase_entry_rejects_duplicate_in_entry_docs(monkeypatch):
    entry_docs_repo = _mock_repo(
        get_entry_doc_by_doc_number_and_supplier=AsyncMock(
            return_value={"id": "entry-1"}
        ),
    )
    manager = _build_manager(monkeypatch, entry_docs_repo=entry_docs_repo)

    with pytest.raises(DocumentAlreadyExists, match="DOCUMENT_EXISTS"):
        asyncio.run(
            manager.create_purchase_entry(
                _create_body(),
                branch_id="b1",
                created_by=UserInfo(id="u1", name="Usuario"),
            )
        )


def test_update_pending_recalculates_totals(monkeypatch):
    existing = _purchase_entry(
        invoiceDiscountPercent=0.0,
        invoiceDiscountAmount=0,
        additionalDiscountPercent=0.0,
        additionalDiscountAmount=0,
        itemsSubtotal=100000,
        total=100000,
        items=[
            _item(
                unitName="Caja",
                baseUnitName="caja",
                priceUnitName="Caja",
                conversionFactor=1,
                priceUnitFactor=1,
                quantity=10,
                bonusQuantity=0,
                totalQuantity=10,
                cost=10000,
                grossSubtotal=100000,
                netLineTotal=100000,
                finalLineTotal=100000,
                effectiveBaseUnitCost=10000,
                effectivePriceUnitCost=10000,
            )
        ],
    )
    captured: dict[str, Any] = {}

    async def _update(purchase_entry_id, branch_id, data):
        captured.update(data)
        return PurchaseEntryInDb.model_validate(
            {**existing.model_dump(), **data}
        )

    purchase_repo = _mock_repo(
        get_purchase_entry_by_id=AsyncMock(return_value=existing),
        get_purchase_entry_by_supplier_doc_number=AsyncMock(return_value=None),
        update_purchase_entry_by_id=AsyncMock(side_effect=_update),
    )
    manager = _build_manager(monkeypatch, purchase_repo=purchase_repo)

    result = asyncio.run(
        manager.update_purchase_entry(
            "pe1",
            UpdatePurchaseEntry(invoiceDiscountPercent=10.0),
            branch_id="b1",
        )
    )

    assert captured["invoiceDiscountAmount"] == 10000
    assert captured["total"] == 90000
    assert result.total == 90000


def test_update_rejects_non_pending_purchase(monkeypatch):
    purchase_repo = _mock_repo(
        get_purchase_entry_by_id=AsyncMock(
            return_value=_purchase_entry(status="approved")
        ),
    )
    manager = _build_manager(monkeypatch, purchase_repo=purchase_repo)

    with pytest.raises(
        InvalidOperation,
        match="ONLY_PENDING_PURCHASE_ENTRIES_CAN_BE_EDITED",
    ):
        asyncio.run(
            manager.update_purchase_entry(
                "pe1",
                UpdatePurchaseEntry(observations="x"),
                branch_id="b1",
            )
        )


def test_delete_pending_purchase(monkeypatch):
    purchase_repo = _mock_repo(
        get_purchase_entry_by_id=AsyncMock(return_value=_purchase_entry()),
        soft_delete_purchase_entry_by_id=AsyncMock(
            return_value=_purchase_entry(isDeleted=True)
        ),
    )
    manager = _build_manager(monkeypatch, purchase_repo=purchase_repo)

    result = asyncio.run(
        manager.delete_purchase_entry("pe1", branch_id="b1")
    )

    assert result.isDeleted is True


def test_delete_rejects_non_pending_purchase(monkeypatch):
    purchase_repo = _mock_repo(
        get_purchase_entry_by_id=AsyncMock(
            return_value=_purchase_entry(status="cancelled")
        ),
    )
    manager = _build_manager(monkeypatch, purchase_repo=purchase_repo)

    with pytest.raises(
        InvalidOperation,
        match="ONLY_PENDING_PURCHASE_ENTRIES_CAN_BE_DELETED",
    ):
        asyncio.run(manager.delete_purchase_entry("pe1", branch_id="b1"))


def test_cancel_pending_purchase_records_actor(monkeypatch):
    purchase_repo = _mock_repo(
        get_purchase_entry_by_id=AsyncMock(return_value=_purchase_entry()),
        cancel_purchase_entry_by_id=AsyncMock(
            return_value=_purchase_entry(
                status="cancelled",
                cancelledAt=1,
                cancelReason="error de captura",
            )
        ),
    )
    manager = _build_manager(monkeypatch, purchase_repo=purchase_repo)

    result = asyncio.run(
        manager.cancel_purchase_entry(
            "pe1",
            CancelPurchaseEntry(reason="error de captura"),
            branch_id="b1",
            cancelled_by=UserInfo(id="u2", name="Supervisor"),
        )
    )

    assert result.status == "cancelled"
    cancel_args = purchase_repo.cancel_purchase_entry_by_id.call_args.args
    assert cancel_args[2] == {"id": "u2", "name": "Supervisor"}
    assert cancel_args[4] == "error de captura"


def test_cancel_rejects_non_pending_purchase(monkeypatch):
    purchase_repo = _mock_repo(
        get_purchase_entry_by_id=AsyncMock(
            return_value=_purchase_entry(status="approved")
        ),
    )
    manager = _build_manager(monkeypatch, purchase_repo=purchase_repo)

    with pytest.raises(
        InvalidOperation,
        match="ONLY_PENDING_PURCHASE_ENTRIES_CAN_BE_CANCELLED",
    ):
        asyncio.run(
            manager.cancel_purchase_entry(
                "pe1",
                CancelPurchaseEntry(reason="x"),
                branch_id="b1",
                cancelled_by=UserInfo(id="u2", name="Supervisor"),
            )
        )


def test_approve_delegates_to_process_with_confirmed_flags(monkeypatch):
    pending = _purchase_entry()
    approved = _purchase_entry(status="approved", approvedAt=1)
    process_mock = AsyncMock(return_value=approved)
    monkeypatch.setattr(
        manager_mod,
        "process_purchase_entry_approval",
        process_mock,
    )
    purchase_repo = _mock_repo(
        get_purchase_entry_by_id=AsyncMock(return_value=pending),
    )
    manager = _build_manager(monkeypatch, purchase_repo=purchase_repo)

    result = asyncio.run(
        manager.approve_purchase_entry(
            "pe1",
            ApprovePurchaseEntry(useKardex=False, registerAsExpense=True),
            branch_id="b1",
            approved_by=UserInfo(id="u2", name="Supervisor"),
        )
    )

    assert result.status == "approved"
    kwargs = process_mock.call_args.kwargs
    assert kwargs["use_kardex"] is False
    assert kwargs["register_as_expense"] is True
    assert kwargs["supplier"].id == "s1"
    assert kwargs["is_commerce_branch"] is True


def test_approve_rejects_already_approved_purchase(monkeypatch):
    purchase_repo = _mock_repo(
        get_purchase_entry_by_id=AsyncMock(
            return_value=_purchase_entry(status="approved")
        ),
    )
    process_mock = AsyncMock()
    monkeypatch.setattr(
        manager_mod,
        "process_purchase_entry_approval",
        process_mock,
    )
    manager = _build_manager(monkeypatch, purchase_repo=purchase_repo)

    with pytest.raises(
        InvalidOperation,
        match="ONLY_PENDING_PURCHASE_ENTRIES_CAN_BE_APPROVED",
    ):
        asyncio.run(
            manager.approve_purchase_entry(
                "pe1",
                ApprovePurchaseEntry(),
                branch_id="b1",
                approved_by=UserInfo(id="u2", name="Supervisor"),
            )
        )

    process_mock.assert_not_awaited()


# ---------------------------------------------------------------------------
# Approval transaction
# ---------------------------------------------------------------------------


def _fake_purchase_collection(
    purchase: PurchaseEntryInDb,
    *,
    mark_result: bool = True,
) -> tuple[Any, dict[str, Any]]:
    documents = [purchase.model_dump(), purchase.model_dump()]
    captured: dict[str, Any] = {}

    async def _mark(
        purchase_entry_id: str,
        branch_id: str,
        update_fields: dict[str, Any],
        session,
    ) -> bool:
        captured.update(update_fields)
        documents[-1].update(update_fields)
        documents[-1]["status"] = "approved"
        return mark_result

    collection = _mock_repo(
        fetch_purchase_entry_by_id=AsyncMock(side_effect=documents),
        mark_approved_with_session=AsyncMock(side_effect=_mark),
    )
    return collection, captured


def _fake_expense_repo() -> tuple[Any, dict[str, Any]]:
    captured: dict[str, Any] = {}

    async def _create(expense, session=None):
        captured["expense"] = expense
        return ExpenseInDb.model_validate(
            {
                **expense.model_dump(),
                "id": "exp1",
                "createdAt": 0,
            }
        )

    repo = _mock_repo(
        create_expense=AsyncMock(side_effect=_create),
    )
    return repo, captured


def _patch_approval_process(
    monkeypatch,
    *,
    purchase_col,
    account_col,
    profile_col,
    stats_col,
    transaction_col,
    expenses_repo,
) -> None:
    monkeypatch.setattr(proc_mod, "MongoService", _FakeMongoService)
    monkeypatch.setattr(
        proc_mod,
        "PurchaseEntriesCollection",
        SimpleNamespace(get_instance=lambda: purchase_col),
    )
    monkeypatch.setattr(
        proc_mod,
        "ProductAccountsCollection",
        SimpleNamespace(get_instance=lambda: account_col),
    )
    monkeypatch.setattr(
        proc_mod,
        "ProductSaleProfilesCollection",
        SimpleNamespace(get_instance=lambda: profile_col),
    )
    monkeypatch.setattr(
        proc_mod,
        "ProductStatsCollection",
        SimpleNamespace(get_instance=lambda: stats_col),
    )
    monkeypatch.setattr(
        proc_mod,
        "ProductTransactionsCollection",
        SimpleNamespace(get_instance=lambda: transaction_col),
    )
    monkeypatch.setattr(
        proc_mod,
        "ExpensesRepository",
        SimpleNamespace(get_instance=lambda: expenses_repo),
    )


def _fake_accounts_collection() -> Any:
    return _mock_repo(
        get_accounts_by_branch_id=AsyncMock(return_value=[]),
        bulk_update_product_account_balance_with_average_cost=AsyncMock(
            return_value=True
        ),
        bulk_add_product_accounts_direct=AsyncMock(return_value=True),
    )


def _fake_profiles_collection(
    profile: dict | None = None,
    *,
    profiles: list[dict] | None = None,
) -> Any:
    bulk_profiles = profiles
    if bulk_profiles is None:
        bulk_profiles = [profile] if profile is not None else []

    return _mock_repo(
        fetch_product_sale_profile_by_branch_product_with_session=AsyncMock(
            return_value=profile
        ),
        fetch_product_sale_profiles_by_branch_products_with_session=AsyncMock(
            return_value=bulk_profiles
        ),
        bulk_create_product_sale_profiles=AsyncMock(),
        bulk_update_product_sale_profiles=AsyncMock(),
        bulk_upsert_product_sale_profiles=AsyncMock(),
    )


def _fake_stats_collection() -> Any:
    return _mock_repo(
        bulk_create_product_stats_if_not_exist=AsyncMock(),
    )


def _fake_transactions_collection() -> Any:
    return _mock_repo(
        create_many_product_transactions_with_session=AsyncMock(),
    )


def _features(**flags: bool) -> PurchaseEntryFeaturePolicy:
    data: dict[str, bool] = {
        "enabled": True,
        "useBonus": True,
        "useInvoiceDiscount": True,
        "useAdditionalDiscount": True,
        "useSalePriceUpdate": True,
        "applyGlobalDiscountsToCost": True,
    }
    data.update(flags)
    return PurchaseEntryFeaturePolicy(PurchaseEntrySettings(**data))


def test_approval_with_kardex_updates_stock_and_transaction(monkeypatch):
    purchase = _purchase_entry()
    purchase_col, mark_fields = _fake_purchase_collection(purchase)
    account_col = _fake_accounts_collection()
    profile_col = _fake_profiles_collection()
    stats_col = _fake_stats_collection()
    transaction_col = _fake_transactions_collection()
    expenses_repo, expense_capture = _fake_expense_repo()
    _patch_approval_process(
        monkeypatch,
        purchase_col=purchase_col,
        account_col=account_col,
        profile_col=profile_col,
        stats_col=stats_col,
        transaction_col=transaction_col,
        expenses_repo=expenses_repo,
    )

    result = asyncio.run(
        proc_mod.process_purchase_entry_approval(
            purchase,
            UserInfo(id="u2", name="Supervisor"),
            use_kardex=True,
            register_as_expense=True,
            feature=_features(),
            supplier=_supplier(),
            is_commerce_branch=True,
        )
    )

    assert result.status == "approved"
    assert purchase_col.fetch_purchase_entry_by_id.call_args.args == (
        "pe1",
        "b1",
    )
    account_kwargs = (
        account_col.bulk_update_product_account_balance_with_average_cost
    ).call_args.kwargs
    assert account_kwargs["branch_id"] == "b1"
    assert account_kwargs["bulk_data"][0]["last_cost"] == 6413
    assert account_kwargs["bulk_data"][0]["qty"] == 360

    transactions = (
        transaction_col.create_many_product_transactions_with_session
    ).call_args.args[0]
    assert transactions[0]["subtype"] == "purchase"
    assert transactions[0]["documentId"] == "pe1"
    assert transactions[0]["docNumber"] == "C-0001"
    assert transactions[0]["quantity"] == 360

    expense = expense_capture["expense"]
    assert expense.docNumber == ""
    assert expense.status == "paid"
    assert expense.amount == 76950
    assert expense.amountPaid == 76950
    assert expense.category == "Compra a Proveedor"
    assert expense.dateId == "2023-11-14"
    assert "Factura proveedor: F-001" in expense.description
    assert len(expense.payments) == 1
    assert expense.payments[0].paymentMethod == "cash"

    assert mark_fields["expenseId"] == "exp1"
    assert mark_fields["useKardex"] is True
    assert mark_fields["registerAsExpense"] is True
    assert mark_fields["total"] == 76950
    assert mark_fields["approvedBy"] == {"id": "u2", "name": "Supervisor"}


def test_approval_direct_with_credit_expense(monkeypatch):
    purchase = _purchase_entry(paymentType="credit")
    purchase_col, mark_fields = _fake_purchase_collection(purchase)
    account_col = _fake_accounts_collection()
    profile_col = _fake_profiles_collection()
    stats_col = _fake_stats_collection()
    transaction_col = _fake_transactions_collection()
    expenses_repo, expense_capture = _fake_expense_repo()
    _patch_approval_process(
        monkeypatch,
        purchase_col=purchase_col,
        account_col=account_col,
        profile_col=profile_col,
        stats_col=stats_col,
        transaction_col=transaction_col,
        expenses_repo=expenses_repo,
    )

    asyncio.run(
        proc_mod.process_purchase_entry_approval(
            purchase,
            UserInfo(id="u2", name="Supervisor"),
            use_kardex=False,
            register_as_expense=True,
            feature=_features(),
            supplier=_supplier(credit_days=30),
            is_commerce_branch=True,
        )
    )

    direct_kwargs = account_col.bulk_add_product_accounts_direct.call_args.kwargs
    assert direct_kwargs["items"][0]["quantity"] == 360
    assert direct_kwargs["items"][0]["cost"] == 6413
    transaction_col.create_many_product_transactions_with_session.assert_not_awaited()

    expense = expense_capture["expense"]
    assert expense.status == "open"
    assert expense.amountPaid == 0
    assert expense.payments == []
    assert expense.expirationDate == DOC_DATE + 30 * 86_400_000
    assert mark_fields["useKardex"] is False


def test_approval_without_expense_keeps_expense_id_empty(monkeypatch):
    purchase = _purchase_entry()
    purchase_col, mark_fields = _fake_purchase_collection(purchase)
    account_col = _fake_accounts_collection()
    profile_col = _fake_profiles_collection()
    stats_col = _fake_stats_collection()
    transaction_col = _fake_transactions_collection()
    expenses_repo, expense_capture = _fake_expense_repo()
    _patch_approval_process(
        monkeypatch,
        purchase_col=purchase_col,
        account_col=account_col,
        profile_col=profile_col,
        stats_col=stats_col,
        transaction_col=transaction_col,
        expenses_repo=expenses_repo,
    )

    asyncio.run(
        proc_mod.process_purchase_entry_approval(
            purchase,
            UserInfo(id="u2", name="Supervisor"),
            use_kardex=True,
            register_as_expense=False,
            feature=_features(),
            supplier=_supplier(),
            is_commerce_branch=True,
        )
    )

    assert "expense" not in expense_capture
    assert mark_fields["expenseId"] is None


def test_approval_updates_sale_profile_using_server_previous_price(
    monkeypatch,
):
    purchase = _purchase_entry(
        items=[_item(updatedSalePrice=12000, selectedPriceLevel=1)]
    )
    purchase_col, mark_fields = _fake_purchase_collection(purchase)
    account_col = _fake_accounts_collection()
    profile_col = _fake_profiles_collection(
        profile={"branchId": "b1", "productId": "p1", "salePrice": 10000}
    )
    stats_col = _fake_stats_collection()
    transaction_col = _fake_transactions_collection()
    expenses_repo, _ = _fake_expense_repo()
    _patch_approval_process(
        monkeypatch,
        purchase_col=purchase_col,
        account_col=account_col,
        profile_col=profile_col,
        stats_col=stats_col,
        transaction_col=transaction_col,
        expenses_repo=expenses_repo,
    )

    asyncio.run(
        proc_mod.process_purchase_entry_approval(
            purchase,
            UserInfo(id="u2", name="Supervisor"),
            use_kardex=False,
            register_as_expense=False,
            feature=_features(),
            supplier=_supplier(),
            is_commerce_branch=True,
        )
    )

    bulk_fetch = (
        profile_col.fetch_product_sale_profiles_by_branch_products_with_session
    )
    bulk_fetch.assert_awaited_once()
    assert bulk_fetch.call_args.args[0] == "b1"
    assert bulk_fetch.call_args.args[1] == ["p1"]
    (
        profile_col.fetch_product_sale_profile_by_branch_product_with_session
    ).assert_not_awaited()

    operations = profile_col.bulk_update_product_sale_profiles.call_args.args[0]
    assert operations[0].data == {"salePrice": 12000}
    assert mark_fields["items"][0]["previousSalePrice"] == 10000
    assert mark_fields["items"][0]["updatedSalePrice"] == 12000


def test_approval_bulk_loads_profiles_only_for_edited_items(monkeypatch):
    purchase = _purchase_entry(
        items=[
            _item(productId="p1"),
            _item(productId="p2", updatedSalePrice=12000),
            _item(productId="p3"),
        ]
    )
    purchase_col, mark_fields = _fake_purchase_collection(purchase)
    account_col = _fake_accounts_collection()
    profile_col = _fake_profiles_collection(
        profiles=[
            {"branchId": "b1", "productId": "p2", "salePrice": 10000},
        ]
    )
    stats_col = _fake_stats_collection()
    transaction_col = _fake_transactions_collection()
    expenses_repo, _ = _fake_expense_repo()
    _patch_approval_process(
        monkeypatch,
        purchase_col=purchase_col,
        account_col=account_col,
        profile_col=profile_col,
        stats_col=stats_col,
        transaction_col=transaction_col,
        expenses_repo=expenses_repo,
    )

    asyncio.run(
        proc_mod.process_purchase_entry_approval(
            purchase,
            UserInfo(id="u2", name="Supervisor"),
            use_kardex=False,
            register_as_expense=False,
            feature=_features(),
            supplier=_supplier(),
            is_commerce_branch=True,
        )
    )

    bulk_fetch = (
        profile_col.fetch_product_sale_profiles_by_branch_products_with_session
    )
    bulk_fetch.assert_awaited_once()
    assert bulk_fetch.call_args.args[:2] == ("b1", ["p2"])
    (
        profile_col.fetch_product_sale_profile_by_branch_product_with_session
    ).assert_not_awaited()

    operations = profile_col.bulk_update_product_sale_profiles.call_args.args[0]
    assert [operation.productId for operation in operations] == ["p2"]
    assert operations[0].data == {"salePrice": 12000}
    assert mark_fields["items"][0]["previousSalePrice"] == 0
    assert mark_fields["items"][1]["previousSalePrice"] == 10000
    assert mark_fields["items"][2]["previousSalePrice"] == 0


def test_approval_skips_profile_reads_without_sale_price_edits(monkeypatch):
    purchase = _purchase_entry()
    purchase_col, _ = _fake_purchase_collection(purchase)
    account_col = _fake_accounts_collection()
    profile_col = _fake_profiles_collection()
    stats_col = _fake_stats_collection()
    transaction_col = _fake_transactions_collection()
    expenses_repo, _ = _fake_expense_repo()
    _patch_approval_process(
        monkeypatch,
        purchase_col=purchase_col,
        account_col=account_col,
        profile_col=profile_col,
        stats_col=stats_col,
        transaction_col=transaction_col,
        expenses_repo=expenses_repo,
    )

    asyncio.run(
        proc_mod.process_purchase_entry_approval(
            purchase,
            UserInfo(id="u2", name="Supervisor"),
            use_kardex=False,
            register_as_expense=False,
            feature=_features(),
            supplier=_supplier(),
            is_commerce_branch=True,
        )
    )

    (
        profile_col.fetch_product_sale_profiles_by_branch_products_with_session
    ).assert_not_awaited()
    (
        profile_col.fetch_product_sale_profile_by_branch_product_with_session
    ).assert_not_awaited()


def test_approval_creates_sale_profile_when_missing(monkeypatch):
    purchase = _purchase_entry(
        items=[_item(updatedSalePrice=12000, selectedPriceLevel=2)]
    )
    purchase_col, _ = _fake_purchase_collection(purchase)
    account_col = _fake_accounts_collection()
    profile_col = _fake_profiles_collection(profile=None)
    stats_col = _fake_stats_collection()
    transaction_col = _fake_transactions_collection()
    expenses_repo, _ = _fake_expense_repo()
    _patch_approval_process(
        monkeypatch,
        purchase_col=purchase_col,
        account_col=account_col,
        profile_col=profile_col,
        stats_col=stats_col,
        transaction_col=transaction_col,
        expenses_repo=expenses_repo,
    )

    asyncio.run(
        proc_mod.process_purchase_entry_approval(
            purchase,
            UserInfo(id="u2", name="Supervisor"),
            use_kardex=False,
            register_as_expense=False,
            feature=_features(),
            supplier=_supplier(),
            is_commerce_branch=True,
        )
    )

    profiles = profile_col.bulk_upsert_product_sale_profiles.call_args.args[0]
    assert profiles[0]["salePrice2"] == 12000
    assert profiles[0]["salePrice"] == 0
    assert profiles[0]["discounts"] == []


def test_concurrent_approval_aborts_when_conditional_mark_fails(monkeypatch):
    purchase = _purchase_entry()
    purchase_col, _ = _fake_purchase_collection(
        purchase,
        mark_result=False,
    )
    account_col = _fake_accounts_collection()
    profile_col = _fake_profiles_collection()
    stats_col = _fake_stats_collection()
    transaction_col = _fake_transactions_collection()
    expenses_repo, _ = _fake_expense_repo()
    _patch_approval_process(
        monkeypatch,
        purchase_col=purchase_col,
        account_col=account_col,
        profile_col=profile_col,
        stats_col=stats_col,
        transaction_col=transaction_col,
        expenses_repo=expenses_repo,
    )

    with pytest.raises(
        InvalidOperation,
        match="PURCHASE_ALREADY_PROCESSED",
    ):
        asyncio.run(
            proc_mod.process_purchase_entry_approval(
                purchase,
                UserInfo(id="u2", name="Supervisor"),
                use_kardex=False,
                register_as_expense=False,
                feature=_features(),
                supplier=_supplier(),
                is_commerce_branch=True,
            )
        )

    account_col.bulk_add_product_accounts_direct.assert_awaited()


def test_approval_reads_purchase_with_branch_filter(monkeypatch):
    purchase = _purchase_entry()
    purchase_col, _ = _fake_purchase_collection(purchase)
    account_col = _fake_accounts_collection()
    profile_col = _fake_profiles_collection()
    stats_col = _fake_stats_collection()
    transaction_col = _fake_transactions_collection()
    expenses_repo, _ = _fake_expense_repo()
    _patch_approval_process(
        monkeypatch,
        purchase_col=purchase_col,
        account_col=account_col,
        profile_col=profile_col,
        stats_col=stats_col,
        transaction_col=transaction_col,
        expenses_repo=expenses_repo,
    )

    asyncio.run(
        proc_mod.process_purchase_entry_approval(
            purchase,
            UserInfo(id="u2", name="Supervisor"),
            use_kardex=False,
            register_as_expense=False,
            feature=_features(),
            supplier=_supplier(),
            is_commerce_branch=True,
        )
    )

    first_call = purchase_col.fetch_purchase_entry_by_id.call_args_list[0]
    assert first_call.args == ("pe1", "b1")


# ---------------------------------------------------------------------------
# Controller branch isolation
# ---------------------------------------------------------------------------


def _user(
    *,
    branches: list[str] | None = None,
    role_name: str = "Vendedor",
    username: str = "juan",
):
    return SimpleNamespace(
        id="u1",
        username=username,
        branches=["b1"] if branches is None else branches,
        userRole=SimpleNamespace(name=role_name),
    )


def _branches_tool(*branch_ids: str):
    branches = {branch_id: SimpleNamespace(id=branch_id) for branch_id in branch_ids}
    return SimpleNamespace(
        get_branch_by_id=lambda branch_id: branches.get(branch_id),
    )


def _controller(
    *,
    purchase_repo,
    manager,
    users_repo=None,
    branches_tool=None,
) -> PurchaseEntriesController:
    return PurchaseEntriesController(
        purchase_entries_repo=purchase_repo,
        purchase_entry_manager=manager,
        expiration_logs_repo=_mock_repo(
            create_many_expiration_logs=AsyncMock(),
        ),
        users_repo=users_repo
        or _mock_repo(
            get_user_by_id=AsyncMock(return_value=_user()),
        ),
        branches_tool=branches_tool or _branches_tool("b1", "b2"),
    )


def _request() -> Request:
    return cast(
        Request,
        SimpleNamespace(
            state=SimpleNamespace(
                auth_user_id="u1",
                auth_username="fallback",
            )
        ),
    )


def test_controller_create_uses_branch_and_actor_from_request():
    purchase = _purchase_entry()
    manager = _mock_repo(
        create_purchase_entry=AsyncMock(return_value=purchase),
    )
    controller = _controller(
        purchase_repo=_mock_repo(),
        manager=manager,
    )

    asyncio.run(
        controller.create_purchase_entry(
            _create_body(),
            _request(),
            branch_id="b1",
        )
    )

    kwargs = manager.create_purchase_entry.call_args.kwargs
    assert kwargs["branch_id"] == "b1"
    assert kwargs["created_by"] == UserInfo(id="u1", name="juan")


def test_controller_list_overrides_branch_id_from_query():
    repo = _mock_repo(
        get_paginated_purchase_entries=AsyncMock(return_value=[]),
    )
    controller = _controller(
        purchase_repo=repo,
        manager=_mock_repo(),
    )
    params = PurchaseEntryFilterParams(branchId="otra-sucursal")

    asyncio.run(
        controller.get_paginated_purchase_entries(
            params,
            _request(),
            branch_id="b1",
        )
    )

    sent_params = repo.get_paginated_purchase_entries.call_args.args[0]
    assert sent_params.branchId == "b1"


def test_controller_get_rejects_purchase_from_another_branch():
    repo = _mock_repo(
        get_purchase_entry_by_id=AsyncMock(return_value=None),
    )
    controller = _controller(
        purchase_repo=repo,
        manager=_mock_repo(),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            controller.get_purchase_entry_by_id(
                "pe1",
                _request(),
                branch_id="b1",
            )
        )

    assert error.value.status_code == 404
    repo.get_purchase_entry_by_id.assert_awaited_once_with("pe1", "b1")


def test_controller_rejects_branch_not_assigned_to_user():
    controller = _controller(
        purchase_repo=_mock_repo(),
        manager=_mock_repo(),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            controller.get_purchase_entry_by_id(
                "pe1",
                _request(),
                branch_id="b2",
            )
        )

    assert error.value.status_code == 403


def test_controller_rejects_unknown_branch():
    controller = _controller(
        purchase_repo=_mock_repo(),
        manager=_mock_repo(),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            controller.get_purchase_entry_by_id(
                "pe1",
                _request(),
                branch_id="b404",
            )
        )

    assert error.value.status_code == 404


def test_controller_allows_admin_on_any_existing_branch():
    repo = _mock_repo(
        get_purchase_entry_by_id=AsyncMock(return_value=None),
    )
    controller = _controller(
        purchase_repo=repo,
        manager=_mock_repo(),
        users_repo=_mock_repo(
            get_user_by_id=AsyncMock(
                return_value=_user(branches=[], role_name="Admin")
            ),
        ),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            controller.get_purchase_entry_by_id(
                "pe1",
                _request(),
                branch_id="b2",
            )
        )

    assert error.value.status_code == 404
    repo.get_purchase_entry_by_id.assert_awaited_once_with("pe1", "b2")


# ---------------------------------------------------------------------------
# Product entry history integration
# ---------------------------------------------------------------------------


def test_purchase_maps_to_entry_history_contract():
    purchase = _purchase_entry()

    history = purchase_entry_to_entry_history(purchase)

    assert history.source == "purchase"
    assert history.id == "pe1"
    assert history.docNumber == "F-001"
    assert history.supplier.name == "Proveedor Uno"
    assert history.branchId == "b1"
    assert history.createdBy.id == "creator"
    assert history.items[0].cost == 6413
    assert history.items[0].quantity == 360
    assert history.items[0].priceUnitFactor == 30


def test_entry_history_repository_merges_approved_purchases():
    purchase = _purchase_entry()
    entry_history = {
        "id": "entry-1",
        "supplierId": "s0",
        "supplier": {"name": "Proveedor Antiguo"},
        "docNumber": "E-001",
        "docDate": DOC_DATE - 5000,
        "branchId": "b1",
        "description": "",
        "items": [],
        "createdBy": {"id": "u0", "name": "Antiguo"},
        "createdAt": DOC_DATE - 5000,
    }
    entry_ds = _mock_repo(
        get_entry_docs_by_product_id=AsyncMock(
            return_value=[entry_history]
        ),
    )
    purchase_ds = _mock_repo(
        get_approved_purchase_entries_by_product_id=AsyncMock(
            return_value=[purchase.model_dump()]
        ),
    )
    repo = EntryHistoriesRepository(
        entry_histories_ds=entry_ds,
        purchase_entries_ds=purchase_ds,
    )

    histories = asyncio.run(repo.get_entry_docs_by_product_id("p1"))

    assert [history.source for history in histories] == ["purchase", "entry"]
    purchase_ds.get_approved_purchase_entries_by_product_id.assert_awaited_once_with(
        "p1"
    )
    entry_ds.get_entry_docs_by_product_id.assert_awaited_once_with("p1")


def test_collection_index_frees_cancelled_supplier_documents():
    raw_collection = MagicMock()
    raw_collection.create_indexes = AsyncMock()

    collection = PurchaseEntriesCollection.__new__(PurchaseEntriesCollection)
    collection._collection = raw_collection

    asyncio.run(collection.create_index())

    indexes = raw_collection.create_indexes.call_args.args[0]
    supplier_doc_index = next(
        index
        for index in indexes
        if index.document["key"].get("supplierId") == 1
        and index.document["key"].get("supplierDocNumber") == 1
    )

    assert supplier_doc_index.document["unique"] is True
    partial = supplier_doc_index.document["partialFilterExpression"]
    assert partial["isDeleted"] is False
    assert partial["$or"] == [
        {"status": "pending"},
        {"status": "approved"},
    ]


def test_collection_queries_only_approved_and_not_deleted_purchases():
    cursor = MagicMock()
    cursor.sort.return_value = cursor
    cursor.limit.return_value = cursor
    cursor.to_list = AsyncMock(return_value=[])
    cursor.close = AsyncMock()

    raw_collection = MagicMock()
    raw_collection.find.return_value = cursor

    collection = PurchaseEntriesCollection.__new__(PurchaseEntriesCollection)
    collection._collection = raw_collection

    asyncio.run(
        collection.fetch_approved_purchase_entries_by_product_id("p1")
    )

    query = raw_collection.find.call_args.args[0]
    assert query == {
        "items.productId": "p1",
        "status": "approved",
        "isDeleted": False,
    }


def test_collection_bulk_loads_sale_profiles_with_single_in_query():
    cursor = MagicMock()
    cursor.to_list = AsyncMock(return_value=[])
    raw_collection = MagicMock()
    raw_collection.find.return_value = cursor

    collection = ProductSaleProfilesCollection.__new__(
        ProductSaleProfilesCollection
    )
    collection._collection = raw_collection
    session = object()

    result = asyncio.run(
        collection.fetch_product_sale_profiles_by_branch_products_with_session(
            "b1",
            ["p1", "p1", "p2"],
            session,
        )
    )

    assert result == []
    raw_collection.find.assert_called_once_with(
        {
            "branchId": "b1",
            "productId": {"$in": ["p1", "p2"]},
        },
        session=session,
    )
    cursor.to_list.assert_awaited_once_with(length=None)
