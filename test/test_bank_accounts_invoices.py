from typing import Any, cast

import pytest

from kardex.core.invoice_register.process_bank_accounts import (
    resolve_invoice_bank_accounts,
    resolve_receipt_bank_account,
    resolve_use_bank_accounts_flag,
)
from kardex.core.invoice_register.process_mixed_payment import (
    process_mixed_payment,
    validate_mixed_payment,
)
from kardex.core.policies import AppSettingsPolicy
from kardex.repos.v1.app_settings import AppSettingInDb
from kardex.repos.v1.bank_accounts import (
    BankAccountInDb,
    BankAccountSnapshot,
    BankAccountsRepository,
)
from kardex.repos.v1.common.models import (
    ClientInfo,
    MixedPaymentPart,
    PaymentType,
    ProductItem,
    SaleItem,
    UserInfo,
)
from kardex.repos.v1.invoices import CreateInvoice, InvoiceInDb
from kardex.repos.v1.receipts import CreateReceipt
from kardex.repos.v1.receipts.models.receipt_model import PaymentMethod
from kardex.services.mongo_collections.v1 import ReceiptsCollection
from kardex.tools.kardex_exceptions import InvalidOperation


class _FakeBankAccountsRepo:
    def __init__(self, accounts: dict[str, BankAccountInDb]) -> None:
        self._accounts = accounts

    async def get_bank_account_by_id(
        self, bank_account_id: str
    ) -> BankAccountInDb | None:
        account = self._accounts.get(bank_account_id)
        if account is None or account.isDeleted:
            return None
        return account


class _FakeReceiptsCollection:
    def __init__(self) -> None:
        self.created_docs: list[dict[str, Any]] = []

    async def create_receipt_with_session(
        self, receipt_data: dict[str, Any], session: Any = None
    ) -> dict[str, Any]:
        self.created_docs.append(receipt_data)
        return receipt_data


def _active_account(
    account_id: str = "ba_1",
    *,
    bank_code: str = "HN_BAC",
    bank_name: str = "BAC Credomatic Honduras",
    account_name: str = "BAC POS",
    holder_name: str = "Empresa S.A.",
    account_number: str = "123456789",
    is_active: bool = True,
    is_deleted: bool = False,
) -> BankAccountInDb:
    return BankAccountInDb(
        id=account_id,
        bankCode=bank_code,
        bankName=bank_name,
        countryCode="HN",
        accountName=account_name,
        holderName=holder_name,
        accountNumber=account_number,
        isActive=is_active,
        isDeleted=is_deleted,
        createdAt=1000,
    )


def _fake_snapshot(account_id: str = "fake_id") -> BankAccountSnapshot:
    return BankAccountSnapshot(
        id=account_id,
        bankCode="FAKE",
        bankName="Banco Falso del Cliente",
        accountName="Cuenta Falsa",
        holderName="Impostor",
        accountNumber="0000",
    )


def _sample_invoice(
    *,
    payment_type: PaymentType = "transfer",
    bank_account_id: str | None = None,
    bank_account_snapshot: BankAccountSnapshot | None = None,
    mixed_payments: list[MixedPaymentPart] | None = None,
    total: int = 10000,
) -> CreateInvoice:
    return CreateInvoice(
        branchId="branch_1",
        clientId="client_1",
        clientInfo=ClientInfo(name="Cliente Prueba"),
        saleItems=[
            SaleItem(
                product=ProductItem(id="prod_1", name="Producto 1", unitName="UND"),
                quantity=1,
                cost=5000,
                price=total,
                subTotal=total,
                total=total,
            )
        ],
        status="open",
        paymentType=payment_type,
        bankAccountId=bank_account_id,
        bankAccountSnapshot=bank_account_snapshot,
        mixedPayments=mixed_payments or [],
        totalCost=5000,
        total=total,
        createdBy=UserInfo(id="user_1", name="Cajero"),
    )


@pytest.mark.asyncio
async def test_use_bank_accounts_true_requires_valid_active_account_and_builds_server_snapshot() -> None:
    repo = cast(
        BankAccountsRepository,
        _FakeBankAccountsRepo(
            {
                "ba_active": _active_account("ba_active"),
                "ba_inactive": _active_account("ba_inactive", is_active=False),
                "ba_deleted": _active_account("ba_deleted", is_deleted=True),
            }
        ),
    )

    # Sin bankAccountId en transfer / card -> falla
    payment_types: tuple[PaymentType, ...] = ("transfer", "card")
    for payment_type in payment_types:
        inv = _sample_invoice(payment_type=payment_type, bank_account_id=None)
        with pytest.raises(InvalidOperation):
            await resolve_invoice_bank_accounts(
                inv,
                use_bank_accounts=True,
                bank_accounts_repo=repo,
            )

    # Cuenta inexistente, inactiva o eliminada -> falla
    for bad_id in ("ba_missing", "ba_inactive", "ba_deleted"):
        inv = _sample_invoice(payment_type="transfer", bank_account_id=bad_id)
        with pytest.raises(InvalidOperation):
            await resolve_invoice_bank_accounts(
                inv,
                use_bank_accounts=True,
                bank_accounts_repo=repo,
            )

    # Cuenta activa -> construye snapshot en servidor e ignora snapshot falso del cliente
    inv_ok = _sample_invoice(
        payment_type="card",
        bank_account_id="  ba_active  ",
        bank_account_snapshot=_fake_snapshot("spoofed"),
    )
    await resolve_invoice_bank_accounts(
        inv_ok,
        use_bank_accounts=True,
        bank_accounts_repo=repo,
    )
    assert inv_ok.bankAccountId == "ba_active"
    assert inv_ok.bankAccountSnapshot is not None
    assert inv_ok.bankAccountSnapshot.id == "ba_active"
    assert inv_ok.bankAccountSnapshot.bankName == "BAC Credomatic Honduras"
    assert inv_ok.bankAccountSnapshot.accountName == "BAC POS"


@pytest.mark.asyncio
async def test_use_bank_accounts_true_clears_cash_and_credit() -> None:
    repo = cast(
        BankAccountsRepository,
        _FakeBankAccountsRepo({"ba_active": _active_account("ba_active")}),
    )

    payment_types: tuple[PaymentType, ...] = ("cash", "credit")
    for payment_type in payment_types:
        inv = _sample_invoice(
            payment_type=payment_type,
            bank_account_id="ba_active",
            bank_account_snapshot=_fake_snapshot(),
        )
        await resolve_invoice_bank_accounts(
            inv,
            use_bank_accounts=True,
            bank_accounts_repo=repo,
        )
        assert inv.bankAccountId is None
        assert inv.bankAccountSnapshot is None


@pytest.mark.asyncio
async def test_use_bank_accounts_false_passes_and_clears_sent_values() -> None:
    repo = cast(BankAccountsRepository, _FakeBankAccountsRepo({}))

    inv_transfer = _sample_invoice(
        payment_type="transfer",
        bank_account_id="ba_old",
        bank_account_snapshot=_fake_snapshot(),
    )
    await resolve_invoice_bank_accounts(
        inv_transfer,
        use_bank_accounts=False,
        bank_accounts_repo=repo,
    )
    assert inv_transfer.bankAccountId is None
    assert inv_transfer.bankAccountSnapshot is None

    inv_mixed = _sample_invoice(
        payment_type="mixed",
        mixed_payments=[
            MixedPaymentPart(
                method="card",
                amount=5000,
                bankAccountId="ba_old",
                bankAccountSnapshot=_fake_snapshot(),
            ),
            MixedPaymentPart(method="cash", amount=5000),
        ],
    )
    await resolve_invoice_bank_accounts(
        inv_mixed,
        use_bank_accounts=False,
        bank_accounts_repo=repo,
    )
    assert inv_mixed.mixedPayments[0].bankAccountId is None
    assert inv_mixed.mixedPayments[0].bankAccountSnapshot is None


@pytest.mark.asyncio
async def test_mixed_payment_validates_and_propagates_to_generated_receipts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = cast(
        BankAccountsRepository,
        _FakeBankAccountsRepo(
            {
                "ba_bac": _active_account("ba_bac", account_name="BAC POS"),
                "ba_ficohsa": _active_account(
                    "ba_ficohsa",
                    bank_code="HN_FICOHSA",
                    bank_name="Banco Ficohsa",
                    account_name="Ficohsa Transfer",
                ),
            }
        ),
    )

    # Parte transfer sin cuenta -> falla
    bad_mixed = _sample_invoice(
        payment_type="mixed",
        mixed_payments=[
            MixedPaymentPart(method="cash", amount=4000),
            MixedPaymentPart(method="transfer", amount=6000, bankAccountId=None),
        ],
    )
    with pytest.raises(InvalidOperation):
        await resolve_invoice_bank_accounts(
            bad_mixed,
            use_bank_accounts=True,
            bank_accounts_repo=repo,
        )

    # Pago mixto válido: cash + card + transfer
    inv = _sample_invoice(
        payment_type="mixed",
        bank_account_id="should_be_cleared",
        bank_account_snapshot=_fake_snapshot(),
        mixed_payments=[
            MixedPaymentPart(
                method="cash",
                amount=2000,
                bankAccountId="ignored_cash",
                bankAccountSnapshot=_fake_snapshot(),
            ),
            MixedPaymentPart(
                method="card",
                amount=3000,
                bankAccountId="ba_bac",
                bankAccountSnapshot=_fake_snapshot("spoofed"),
            ),
            MixedPaymentPart(
                method="transfer",
                amount=5000,
                bankAccountId="ba_ficohsa",
            ),
        ],
    )

    await resolve_invoice_bank_accounts(
        inv,
        use_bank_accounts=True,
        bank_accounts_repo=repo,
    )

    assert inv.bankAccountId is None
    assert inv.bankAccountSnapshot is None

    assert inv.mixedPayments[0].bankAccountId is None
    assert inv.mixedPayments[0].bankAccountSnapshot is None

    assert inv.mixedPayments[1].bankAccountId == "ba_bac"
    assert inv.mixedPayments[1].bankAccountSnapshot is not None
    assert inv.mixedPayments[1].bankAccountSnapshot.id == "ba_bac"
    assert inv.mixedPayments[1].bankAccountSnapshot.accountName == "BAC POS"

    assert inv.mixedPayments[2].bankAccountId == "ba_ficohsa"
    assert inv.mixedPayments[2].bankAccountSnapshot is not None
    assert inv.mixedPayments[2].bankAccountSnapshot.id == "ba_ficohsa"
    assert inv.mixedPayments[2].bankAccountSnapshot.bankName == "Banco Ficohsa"

    # Propagación a recibos generados por process_mixed_payment
    decision = validate_mixed_payment(
        payment_type=inv.paymentType,
        total=inv.total,
        parts=inv.mixedPayments,
    )
    invoice_in_db = InvoiceInDb(
        id="inv_1",
        docNumber="FAC-0001",
        createdAt=1000,
        **inv.model_dump(exclude={"docNumber"}),
    )

    seq = {"n": 0}

    async def _fake_next_receipt_number(self: Any, session: Any = None) -> str:
        seq["n"] += 1
        return f"REC-{seq['n']:04d}"

    monkeypatch.setattr(
        "kardex.core.invoice_register.process_mixed_payment.CounterManager.next_receipt_number",
        _fake_next_receipt_number,
    )

    fake_receipt_col = cast(ReceiptsCollection, _FakeReceiptsCollection())
    receipts = await process_mixed_payment(
        invoice=invoice_in_db,
        mixed_payments=inv.mixedPayments,
        decision=decision,
        session=None,
        receipt_col=fake_receipt_col,
    )

    assert len(receipts) == 3
    assert receipts[0].paymentMethod == "cash"
    assert receipts[0].bankAccountId is None
    assert receipts[0].bankAccountSnapshot is None

    assert receipts[1].paymentMethod == "card"
    assert receipts[1].bankAccountId == "ba_bac"
    assert receipts[1].bankAccountSnapshot is not None
    assert receipts[1].bankAccountSnapshot.id == "ba_bac"

    assert receipts[2].paymentMethod == "transfer"
    assert receipts[2].bankAccountId == "ba_ficohsa"
    assert receipts[2].bankAccountSnapshot is not None
    assert receipts[2].bankAccountSnapshot.id == "ba_ficohsa"


@pytest.mark.asyncio
async def test_resolve_use_bank_accounts_flag_from_app_settings_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert AppSettingsPolicy(None).use_bank_accounts is False
    assert (
        AppSettingsPolicy(
            AppSettingInDb(id="Default", createdAt=0, useBankAccounts=True)
        ).use_bank_accounts
        is True
    )

    async def _fake_get_settings(self: Any) -> AppSettingInDb:
        return AppSettingInDb(id="Default", createdAt=0, useBankAccounts=True)

    monkeypatch.setattr(
        "kardex.core.invoice_register.process_bank_accounts.AppSettingsTool.get_current_app_settings",
        _fake_get_settings,
    )
    assert await resolve_use_bank_accounts_flag(None) is True
    assert await resolve_use_bank_accounts_flag(False) is False


def _sample_receipt(
    *,
    payment_method: PaymentMethod = "transfer",
    bank_account_id: str | None = None,
    bank_account_snapshot: BankAccountSnapshot | None = None,
) -> CreateReceipt:
    return CreateReceipt(
        branchId="branch_1",
        clientId="client_1",
        clientInfo=ClientInfo(name="Cliente Prueba"),
        paymentMethod=payment_method,
        bankAccountId=bank_account_id,
        bankAccountSnapshot=bank_account_snapshot,
        total=5000,
        createdBy=UserInfo(id="user_1", name="Cajero"),
    )


@pytest.mark.asyncio
async def test_resolve_receipt_bank_account_use_bank_accounts_true() -> None:
    repo = cast(
        BankAccountsRepository,
        _FakeBankAccountsRepo(
            {
                "ba_active": _active_account("ba_active"),
                "ba_inactive": _active_account("ba_inactive", is_active=False),
                "ba_deleted": _active_account("ba_deleted", is_deleted=True),
            }
        ),
    )

    # transfer / card sin cuenta -> falla
    methods: tuple[PaymentMethod, ...] = ("transfer", "card")
    for method in methods:
        rec = _sample_receipt(payment_method=method, bank_account_id=None)
        with pytest.raises(InvalidOperation):
            await resolve_receipt_bank_account(
                rec,
                use_bank_accounts=True,
                bank_accounts_repo=repo,
            )

    # cuenta inexistente / inactiva / eliminada -> falla
    for bad_id in ("ba_missing", "ba_inactive", "ba_deleted"):
        rec = _sample_receipt(payment_method="transfer", bank_account_id=bad_id)
        with pytest.raises(InvalidOperation):
            await resolve_receipt_bank_account(
                rec,
                use_bank_accounts=True,
                bank_accounts_repo=repo,
            )

    # cuenta activa -> construye snapshot en servidor (ignora snapshot falso)
    rec_ok = _sample_receipt(
        payment_method="card",
        bank_account_id=" ba_active ",
        bank_account_snapshot=_fake_snapshot("spoofed"),
    )
    await resolve_receipt_bank_account(
        rec_ok,
        use_bank_accounts=True,
        bank_accounts_repo=repo,
    )
    assert rec_ok.bankAccountId == "ba_active"
    assert rec_ok.bankAccountSnapshot is not None
    assert rec_ok.bankAccountSnapshot.id == "ba_active"
    assert rec_ok.bankAccountSnapshot.accountName == "BAC POS"

    # cash / check / other -> limpia campos
    other_methods: tuple[PaymentMethod, ...] = ("cash", "check", "other")
    for method in other_methods:
        rec_other = _sample_receipt(
            payment_method=method,
            bank_account_id="ba_active",
            bank_account_snapshot=_fake_snapshot(),
        )
        await resolve_receipt_bank_account(
            rec_other,
            use_bank_accounts=True,
            bank_accounts_repo=repo,
        )
        assert rec_other.bankAccountId is None
        assert rec_other.bankAccountSnapshot is None


@pytest.mark.asyncio
async def test_resolve_receipt_bank_account_use_bank_accounts_false_clears_fields() -> None:
    repo = cast(BankAccountsRepository, _FakeBankAccountsRepo({}))
    rec = _sample_receipt(
        payment_method="transfer",
        bank_account_id="ba_old",
        bank_account_snapshot=_fake_snapshot(),
    )
    await resolve_receipt_bank_account(
        rec,
        use_bank_accounts=False,
        bank_accounts_repo=repo,
    )
    assert rec.bankAccountId is None
    assert rec.bankAccountSnapshot is None
