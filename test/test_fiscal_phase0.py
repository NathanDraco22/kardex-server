import asyncio

import pytest

from kardex.core.fiscal import NoOpFiscalProvider, resolve_fiscal_provider
from kardex.core.policies import (
    AppSettingsPolicy,
    FiscalInvoiceTemplatePolicy,
    FiscalPolicy,
    FiscalRegimeEnum,
    InvoiceTemplateKind,
)
from kardex.repos.v1.app_settings.app_settings_repository import _flatten_update
from kardex.repos.v1.app_settings.models.app_setting_model import (
    AppSettingInDb,
    BaseAppSetting,
    FiscalSettings,
    UpdateAppSetting,
    UpdateFiscalSettings,
)
from kardex.repos.v1.clients.models.client_model import ClientInDb
from kardex.repos.v1.common.models import (
    ClientInfo,
    FiscalTaxBreakdown,
    FiscalTaxLine,
    InvoiceFiscalData,
    SaleItem,
)
from kardex.repos.v1.invoices.models.invoice_model import CreateInvoice, InvoiceInDb
from kardex.repos.v1.products.models.product_model import ProductInDb


def test_base_app_setting_fiscal_defaults():
    settings = BaseAppSetting()

    assert settings.fiscal.enabled is False
    assert settings.fiscal.country == "NONE"
    assert settings.fiscal.regime == "none"
    assert settings.fiscal.pricesIncludeTax is True
    assert settings.fiscal.props == {}


def test_flatten_update_ignores_none_inside_fiscal_settings():
    payload = UpdateAppSetting(
        fiscal=UpdateFiscalSettings(
            enabled=True,
            country="HN",
            regime="hondurasSar",
            pricesIncludeTax=None,
            props=None,
        )
    )

    flattened = _flatten_update(payload.model_dump(exclude_unset=True))

    assert flattened == {
        "fiscal.enabled": True,
        "fiscal.country": "HN",
        "fiscal.regime": "hondurasSar",
    }
    assert all(
        not (key.startswith("fiscal.") and value is None)
        for key, value in flattened.items()
    )


def test_flatten_update_ignores_explicit_none_fiscal_object():
    payload = UpdateAppSetting(fiscal=None)

    flattened = _flatten_update(payload.model_dump(exclude_unset=True))

    assert flattened == {}


def test_legacy_models_validate_without_fiscal_fields():
    client_info = ClientInfo.model_validate({"name": "Consumidor Final"})
    assert client_info.fiscalProps == {}

    client = ClientInDb.model_validate(
        {
            "id": "client-1",
            "name": "Cliente Legacy",
            "createdAt": 1700000000000,
        }
    )
    assert client.fiscalProps == {}

    product = ProductInDb.model_validate(
        {
            "id": "prod-1",
            "name": "Producto Legacy",
            "unitName": "Unidad",
            "tags": [],
            "createdAt": 1700000000000,
        }
    )
    assert product.taxCategory == "taxed"
    assert product.customTaxRate is None
    assert product.fiscalProps == {}

    sale_item_dict = {
        "product": {
            "id": "prod-1",
            "name": "Producto Legacy",
            "unitName": "Unidad",
        },
        "quantity": 2,
        "cost": 500,
        "price": 1000,
        "subTotal": 2000,
        "total": 2000,
    }
    sale_item = SaleItem.model_validate(sale_item_dict)
    assert sale_item.taxCategory == "taxed"
    assert sale_item.taxRate == 0.0
    assert sale_item.fiscalProps == {}

    invoice = InvoiceInDb.model_validate(
        {
            "id": "inv-1",
            "branchId": "branch-1",
            "clientId": "client-1",
            "clientInfo": {"name": "Cliente Legacy"},
            "saleItems": [sale_item_dict],
            "status": "paid",
            "paymentType": "cash",
            "totalCost": 1000,
            "total": 2000,
            "createdBy": {"id": "user-1", "name": "Cajero"},
            "createdAt": 1700000000000,
        }
    )
    assert invoice.fiscalData is None


def test_round_up_invoice_totals_disabled_when_honduras_sar_fiscal_enabled():
    settings = AppSettingInDb.model_validate(
        {
            "id": "Default",
            "createdAt": 0,
            "roundUpInvoiceTotals": True,
            "fiscal": {
                "enabled": True,
                "country": "HN",
                "regime": "hondurasSar",
            },
        }
    )

    policy = AppSettingsPolicy(settings)

    assert policy.use_fiscal is True
    assert policy.round_up_invoice_totals is False


@pytest.mark.parametrize("active_regime", ["hondurasSar", "elSalvadorDte"])
def test_fiscal_invoice_template_historic_invoice_uses_standard(
    active_regime: str,
):
    fiscal_policy = FiscalPolicy(
        FiscalSettings.model_validate(
            {
                "enabled": True,
                "country": "HN" if active_regime == "hondurasSar" else "SV",
                "regime": active_regime,
            }
        )
    )
    template_policy = FiscalInvoiceTemplatePolicy(fiscal_policy)

    decision = template_policy.resolve(None, is_preview=False)

    assert decision.kind is InvoiceTemplateKind.STANDARD
    assert decision.regime is FiscalRegimeEnum.NONE
    assert decision.requires_cai_block is False
    assert decision.requires_amount_in_words is False
    assert decision.requires_qr_code is False
    assert decision.requires_json_attachment is False


def test_fiscal_invoice_template_reprint_honduras_sar_under_el_salvador_regime():
    fiscal_policy = FiscalPolicy(
        FiscalSettings(enabled=True, country="SV", regime="elSalvadorDte")
    )
    template_policy = FiscalInvoiceTemplatePolicy(fiscal_policy)
    invoice_fiscal_data = InvoiceFiscalData(
        country="HN",
        regime="hondurasSar",
        fiscalStatus="issued",
        fiscalNumber="000-001-01-00000001",
    )

    decision = template_policy.resolve(invoice_fiscal_data, is_preview=False)

    assert decision.kind is InvoiceTemplateKind.HONDURAS_SAR
    assert decision.regime is FiscalRegimeEnum.HONDURAS_SAR
    assert decision.requires_cai_block is True
    assert decision.requires_amount_in_words is True
    assert decision.requires_qr_code is False
    assert decision.requires_json_attachment is False


def test_fiscal_invoice_template_el_salvador_dte_ccf():
    template_policy = FiscalInvoiceTemplatePolicy(FiscalPolicy())
    invoice_fiscal_data = InvoiceFiscalData(
        country="SV",
        regime="elSalvadorDte",
        documentType="03",
        fiscalStatus="issued",
    )

    decision = template_policy.resolve(invoice_fiscal_data)

    assert decision.kind is InvoiceTemplateKind.EL_SALVADOR_DTE_CCF
    assert decision.regime is FiscalRegimeEnum.EL_SALVADOR_DTE
    assert decision.requires_qr_code is True
    assert decision.requires_json_attachment is True


def test_fiscal_invoice_template_el_salvador_dte_factura():
    template_policy = FiscalInvoiceTemplatePolicy(FiscalPolicy())
    invoice_fiscal_data = InvoiceFiscalData(
        country="SV",
        regime="elSalvadorDte",
        documentType="01",
        fiscalStatus="issued",
    )

    decision = template_policy.resolve(invoice_fiscal_data)

    assert decision.kind is InvoiceTemplateKind.EL_SALVADOR_DTE_FACTURA
    assert decision.regime is FiscalRegimeEnum.EL_SALVADOR_DTE
    assert decision.requires_qr_code is True
    assert decision.requires_json_attachment is True


def test_fiscal_invoice_template_preview_uses_active_honduras_sar_regime():
    fiscal_policy = FiscalPolicy(
        FiscalSettings(enabled=True, country="HN", regime="hondurasSar")
    )
    template_policy = FiscalInvoiceTemplatePolicy(fiscal_policy)

    decision = template_policy.resolve(None, is_preview=True)

    assert decision.kind is InvoiceTemplateKind.HONDURAS_SAR
    assert decision.regime is FiscalRegimeEnum.HONDURAS_SAR
    assert decision.requires_cai_block is True
    assert decision.requires_amount_in_words is True


def test_noop_fiscal_provider_and_resolver():
    provider = resolve_fiscal_provider(FiscalPolicy())
    assert isinstance(provider, NoOpFiscalProvider)

    sale_item = {
        "product": {
            "id": "prod-1",
            "name": "Producto",
            "unitName": "Unidad",
        },
        "quantity": 1,
        "cost": 100,
        "price": 200,
        "subTotal": 200,
        "total": 200,
    }
    create_invoice = CreateInvoice.model_validate(
        {
            "branchId": "branch-1",
            "clientId": "client-1",
            "clientInfo": {"name": "Cliente"},
            "saleItems": [sale_item],
            "status": "paid",
            "paymentType": "cash",
            "totalCost": 100,
            "total": 200,
            "createdBy": {"id": "user-1", "name": "Cajero"},
        }
    )
    invoice_in_db = InvoiceInDb.model_validate(
        {
            **create_invoice.model_dump(),
            "id": "inv-1",
            "createdAt": 1700000000000,
        }
    )

    async def _exercise_provider() -> None:
        assert await provider.prepare_before_issue(create_invoice) is None
        assert await provider.commit_after_save(invoice_in_db) is None
        assert await provider.invalidate(invoice_in_db, reason="Anulación") is None

    asyncio.run(_exercise_provider())


def test_flatten_update_allows_none_inside_fiscal_props():
    payload = UpdateAppSetting(
        fiscal=UpdateFiscalSettings(props={"a": None, "b": "x"})
    )

    flattened = _flatten_update(payload.model_dump(exclude_unset=True))

    assert flattened == {
        "fiscal.props.a": None,
        "fiscal.props.b": "x",
    }


def test_flatten_update_emits_empty_fiscal_props_dict():
    payload = UpdateAppSetting(fiscal=UpdateFiscalSettings(props={}))

    flattened = _flatten_update(payload.model_dump(exclude_unset=True))

    assert flattened == {"fiscal.props": {}}


def test_flatten_update_omits_none_fiscal_props():
    payload = UpdateAppSetting(fiscal=UpdateFiscalSettings(props=None))

    flattened = _flatten_update(payload.model_dump(exclude_unset=True))

    assert flattened == {}


def test_invoice_fiscal_data_and_tax_breakdown_round_trip():
    breakdown = FiscalTaxBreakdown(
        taxLines=[
            FiscalTaxLine(rate=15.0, baseAmount=10000, taxAmount=1500),
            FiscalTaxLine(rate=18.0, baseAmount=5000, taxAmount=900),
        ],
        exemptAmount=2000,
        exoneratedAmount=500,
        nonSubjectAmount=100,
        zeroRateAmount=300,
        totalTax=2400,
        withheldTax=0,
        perceivedTax=0,
    )
    fiscal_data = InvoiceFiscalData(
        country="HN",
        regime="hondurasSar",
        documentType="01",
        fiscalStatus="issued",
        fiscalNumber="000-001-01-00000042",
        currencyCode="HNL",
        exchangeRateAtIssue=1.0,
        taxBreakdown=breakdown,
        props={"cai": "ABC-123", "rangeEnd": "000-001-01-00001000"},
    )

    dumped_breakdown = breakdown.model_dump()
    assert FiscalTaxBreakdown.model_validate(dumped_breakdown) == breakdown

    dumped_fiscal_data = fiscal_data.model_dump()
    assert InvoiceFiscalData.model_validate(dumped_fiscal_data) == fiscal_data


def test_fiscal_policy_enabled_with_none_regime_is_disabled_and_allows_round_up():
    policy = FiscalPolicy(
        FiscalSettings(enabled=True, country="HN", regime="none")
    )

    assert policy.is_fiscal_enabled is False
    assert policy.allows_round_up_invoice_totals is True
