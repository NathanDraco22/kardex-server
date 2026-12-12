from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from kardex.repos.v1.common.models.fiscal_models import FiscalCountry, FiscalRegime

CurrencyCode = Literal["NIO", "USD", "HNL", "GTQ", "CRC", "COP", "MXN", "EUR"]
ProductFeatureScope = Literal["none", "all", "some"]


class VariantAttributeDefinition(BaseModel):
    """Atributo sugerido para construir variantes de producto.

    Los valores son solo sugerencias de UI: cada variante guarda su propio
    texto en `Product.variantAttributes`, por lo que editar o eliminar estos
    presets nunca altera productos ya creados.
    """

    name: str = Field(min_length=1, max_length=32)
    values: list[str] = Field(default_factory=list)

    @field_validator("name", mode="before")
    @classmethod
    def _normalize_name(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.strip()
            if not normalized:
                raise ValueError("El nombre del atributo de variante no puede estar vacío")
            return normalized
        return value

    @field_validator("values", mode="before")
    @classmethod
    def _normalize_values(cls, value: object) -> object:
        if value is None:
            return []
        if not isinstance(value, (list, tuple)):
            return value

        normalized_values: list[str] = []
        seen: set[str] = set()
        for raw_value in value:
            if not isinstance(raw_value, str):
                raise ValueError(
                    "Los valores de un atributo de variante deben ser texto"
                )
            normalized = raw_value.strip()
            if not normalized:
                raise ValueError(
                    "Los valores de un atributo de variante no pueden estar vacíos"
                )
            key = normalized.casefold()
            if key in seen:
                raise ValueError(
                    f"El valor '{normalized}' está duplicado en el atributo de variante"
                )
            seen.add(key)
            normalized_values.append(normalized)
        return normalized_values


def _validate_unique_variant_attributes(
    attributes: list[VariantAttributeDefinition],
) -> list[VariantAttributeDefinition]:
    seen: set[str] = set()
    for attribute in attributes:
        key = attribute.name.casefold()
        if key in seen:
            raise ValueError(
                f"El atributo de variante '{attribute.name}' está duplicado"
            )
        seen.add(key)
    return attributes


class PurchaseEntrySettings(BaseModel):
    """Banderas del módulo "Entrada por Compra a Proveedor".

    Los defaults son conservadores: el módulo inicia apagado, la bonificación y
    los descuentos globales quedan opt-in y la actualización de precio de venta
    sí se permite cuando el módulo se habilita.
    """

    enabled: bool = False
    useBonus: bool = False
    useInvoiceDiscount: bool = False
    useAdditionalDiscount: bool = False
    useSalePriceUpdate: bool = True
    applyGlobalDiscountsToCost: bool = True


class UpdatePurchaseEntrySettings(BaseModel):
    enabled: bool | None = None
    useBonus: bool | None = None
    useInvoiceDiscount: bool | None = None
    useAdditionalDiscount: bool | None = None
    useSalePriceUpdate: bool | None = None
    applyGlobalDiscountsToCost: bool | None = None


class PriceLabelsSettings(BaseModel):
    """Nombres visuales de los niveles de precio.

    Son solo etiquetas de interfaz: el límite de longitud y su normalización
    viven en el frontend. El backend conserva los defaults para documentos
    legacy que todavía no tengan el objeto.
    """

    price1: str = "Precio 1"
    price2: str = "Precio 2"
    price3: str = "Precio 3"
    price4: str = "Precio 4"
    price5: str = "Precio 5"
    price6: str = "Precio 6"


class UpdatePriceLabelsSettings(BaseModel):
    price1: str | None = None
    price2: str | None = None
    price3: str | None = None
    price4: str | None = None
    price5: str | None = None
    price6: str | None = None


class FiscalSettings(BaseModel):
    enabled: bool = False
    country: FiscalCountry = "NONE"
    regime: FiscalRegime = "none"
    pricesIncludeTax: bool = True
    props: dict[str, Any] = Field(default_factory=dict)


class UpdateFiscalSettings(BaseModel):
    enabled: bool | None = None
    country: FiscalCountry | None = None
    regime: FiscalRegime | None = None
    pricesIncludeTax: bool | None = None
    props: dict[str, Any] | None = None


class BaseAppSetting(BaseModel):
    useDefaultProfitMargin: bool = False
    defaultProfitMargin: float = 20.0
    useExpirationDates: bool = True
    useOrders: bool = True
    useQuotations: bool = True
    allowNegativeStock: bool = False
    alertMinStock: bool = True
    defaultPaymentTermDays: int = 30
    useHoldSales: bool = True
    useQuickProductSearch: bool = False
    autoAddProductByCodeInTerminal: bool = True
    useCashDrawerButton: bool = False
    currency: CurrencyCode = "NIO"
    secondaryCurrency: CurrencyCode = "USD"
    exchangeRate: float = Field(default=0.0, ge=0)
    showInvoiceTotalInSecondaryCurrency: bool = False
    allowSecondaryCurrencyPayment: bool = False
    useAbonoReceivedAmount: bool = False
    useMixedPayments: bool = False
    useBankAccounts: bool = False
    confirmPaymentOnOrderConversion: bool = True
    showInvoiceItemsSummary: bool = False
    showInvoiceOrderCreator: bool = False
    showInvoiceReturns: bool = False
    companyLogoUrl: str | None = None
    useShifts: bool = False
    chargeConvertedOrdersToShift: bool = False
    requireShiftForConvertedOrders: bool = False
    useInvoiceCancellations: bool = False
    useReceiptCancellations: bool = False
    allowCancellationsOutsideShift: bool = False
    useDiscounts: bool = False
    roundUpInvoiceTotals: bool = False
    useClientPreferredPrices: bool = True
    usePriceConditions: bool = False
    useExtraPrices: bool = False
    useProductVariants: bool = False
    variantAttributes: list[VariantAttributeDefinition] = Field(
        default_factory=list
    )
    useProductName2: bool = False
    productName2Label: str = Field(
        default="Nombre 2", min_length=1, max_length=16
    )
    priceLabels: PriceLabelsSettings = Field(
        default_factory=PriceLabelsSettings
    )
    taxIdLabel: str = Field(default="RUC", min_length=1, max_length=32)
    taxName: str = Field(default="IVA", min_length=1, max_length=24)
    taxRate: float = Field(default=15.0, ge=0, le=100)
    invoiceExpirationAndBatchMode: ProductFeatureScope = "none"
    saleUniqueIdMode: ProductFeatureScope = "none"
    saleUniqueIdLabel: str = Field(default="UID", min_length=1, max_length=32)
    purchaseEntries: PurchaseEntrySettings = Field(
        default_factory=PurchaseEntrySettings
    )
    fiscal: FiscalSettings = Field(default_factory=FiscalSettings)

    @field_validator("variantAttributes")
    @classmethod
    def _validate_variant_attributes(
        cls, value: list[VariantAttributeDefinition]
    ) -> list[VariantAttributeDefinition]:
        return _validate_unique_variant_attributes(value)


class CreateAppSetting(BaseAppSetting):
    id: str = "Default"


class UpdateAppSetting(BaseModel):
    useDefaultProfitMargin: bool | None = None
    defaultProfitMargin: float | None = None
    useExpirationDates: bool | None = None
    useOrders: bool | None = None
    useQuotations: bool | None = None
    allowNegativeStock: bool | None = None
    alertMinStock: bool | None = None
    defaultPaymentTermDays: int | None = None
    useHoldSales: bool | None = None
    useQuickProductSearch: bool | None = None
    autoAddProductByCodeInTerminal: bool | None = None
    useCashDrawerButton: bool | None = None
    currency: CurrencyCode | None = None
    secondaryCurrency: CurrencyCode | None = None
    exchangeRate: float | None = Field(default=None, ge=0)
    showInvoiceTotalInSecondaryCurrency: bool | None = None
    allowSecondaryCurrencyPayment: bool | None = None
    useAbonoReceivedAmount: bool | None = None
    useMixedPayments: bool | None = None
    useBankAccounts: bool | None = None
    confirmPaymentOnOrderConversion: bool | None = None
    showInvoiceItemsSummary: bool | None = None
    showInvoiceOrderCreator: bool | None = None
    showInvoiceReturns: bool | None = None
    companyLogoUrl: str | None = None
    useShifts: bool | None = None
    chargeConvertedOrdersToShift: bool | None = None
    requireShiftForConvertedOrders: bool | None = None
    useInvoiceCancellations: bool | None = None
    useReceiptCancellations: bool | None = None
    allowCancellationsOutsideShift: bool | None = None
    useDiscounts: bool | None = None
    roundUpInvoiceTotals: bool | None = None
    useClientPreferredPrices: bool | None = None
    usePriceConditions: bool | None = None
    useExtraPrices: bool | None = None
    useProductVariants: bool | None = None
    variantAttributes: list[VariantAttributeDefinition] | None = None
    useProductName2: bool | None = None
    productName2Label: str | None = Field(
        default=None, min_length=1, max_length=16
    )
    priceLabels: UpdatePriceLabelsSettings | None = None
    taxIdLabel: str | None = Field(default=None, min_length=1, max_length=32)
    taxName: str | None = Field(default=None, min_length=1, max_length=24)
    taxRate: float | None = Field(default=None, ge=0, le=100)
    invoiceExpirationAndBatchMode: ProductFeatureScope | None = None
    saleUniqueIdMode: ProductFeatureScope | None = None
    saleUniqueIdLabel: str | None = Field(default=None, min_length=1, max_length=32)
    purchaseEntries: UpdatePurchaseEntrySettings | None = None
    fiscal: UpdateFiscalSettings | None = None

    @field_validator("variantAttributes")
    @classmethod
    def _validate_variant_attributes(
        cls, value: list[VariantAttributeDefinition] | None
    ) -> list[VariantAttributeDefinition] | None:
        if value is None:
            return None
        return _validate_unique_variant_attributes(value)


class AppSettingInDb(BaseAppSetting):
    id: str = "Default"
    createdAt: int
    updatedAt: int | None = None
