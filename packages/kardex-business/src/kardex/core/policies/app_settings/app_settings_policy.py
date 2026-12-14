from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING

from kardex.core.policies.fiscal import FiscalPolicy
from kardex.repos.v1.app_settings.models.app_setting_model import (
    FiscalSettings,
    PurchaseEntrySettings,
    VariantAttributeDefinition,
)

if TYPE_CHECKING:
    from kardex.repos.v1.app_settings import AppSettingInDb


class ConvertedOrderShiftPolicy(str, Enum):
    """Política de turno aplicada al convertir una orden en factura."""

    NEVER = "never"
    OPTIONAL = "optional"
    REQUIRED = "required"

    @property
    def links_to_shift(self) -> bool:
        """Indica si la factura convertida debe cargarse a un turno."""
        return self is not ConvertedOrderShiftPolicy.NEVER

    @property
    def requires_open_shift(self) -> bool:
        """Indica si la conversión se bloquea cuando no llega un turno."""
        return self is ConvertedOrderShiftPolicy.REQUIRED


class AppSettingsPolicy:
    """Lectura tipada de las banderas de configuración, sin IO.

    Centraliza la interpretación de combinaciones de banderas para que los
    procesos de dominio no repitan cascadas de condiciones. Si no hay
    configuración disponible se aplican los valores conservadores.
    """

    def __init__(self, settings: AppSettingInDb | None) -> None:
        self._settings = settings

    @property
    def use_shifts(self) -> bool:
        """Indica si la funcionalidad de turnos está habilitada."""
        if self._settings is None:
            return False
        return self._settings.useShifts

    @property
    def use_bank_accounts(self) -> bool:
        """Indica si el uso de cuentas bancarias en pagos está habilitado."""
        if self._settings is None:
            return False
        return self._settings.useBankAccounts

    @property
    def converted_order_shift_policy(self) -> ConvertedOrderShiftPolicy:
        """Resuelve cómo interactúa la conversión de órdenes con los turnos."""
        if self._settings is None or not self._settings.useShifts:
            return ConvertedOrderShiftPolicy.NEVER
        if not self._settings.chargeConvertedOrdersToShift:
            return ConvertedOrderShiftPolicy.NEVER
        if self._settings.requireShiftForConvertedOrders:
            return ConvertedOrderShiftPolicy.REQUIRED
        return ConvertedOrderShiftPolicy.OPTIONAL

    @property
    def round_up_invoice_totals(self) -> bool:
        """Indica si las facturas nuevas redondean sus totales hacia arriba."""
        if self.use_fiscal:
            return False
        if self._settings is None:
            return False
        return self._settings.roundUpInvoiceTotals

    @property
    def use_mixed_payments(self) -> bool:
        """Indica si los pagos combinados están habilitados."""
        if not self.fiscal_policy.allows_mixed_payments:
            return False
        if self._settings is None:
            return False
        return self._settings.useMixedPayments

    @property
    def allows_cancellations_outside_shift(self) -> bool:
        """Indica si se permite anular documentos de turnos ya cerrados."""
        if self._settings is None:
            return False
        return self._settings.allowCancellationsOutsideShift

    @property
    def purchase_entries(self) -> PurchaseEntrySettings:
        """Configuración del módulo de entradas por compra."""
        if self._settings is None:
            return PurchaseEntrySettings()
        return self._settings.purchaseEntries

    @property
    def use_purchase_entries(self) -> bool:
        """Indica si el módulo de entradas por compra está habilitado."""
        return self.purchase_entries.enabled

    @property
    def fiscal(self) -> FiscalSettings:
        """Configuración fiscal del sistema."""
        if self._settings is None:
            return FiscalSettings()
        return self._settings.fiscal

    @property
    def fiscal_policy(self) -> FiscalPolicy:
        """Política fiscal construida a partir de la configuración."""
        return FiscalPolicy(self.fiscal)

    @property
    def use_fiscal(self) -> bool:
        """Indica si la facturación fiscal está habilitada."""
        return self.fiscal_policy.is_fiscal_enabled

    @property
    def use_product_variants(self) -> bool:
        """Indica si la funcionalidad de variantes de producto está habilitada."""
        if self._settings is None:
            return False
        return self._settings.useProductVariants

    @property
    def variant_attributes(self) -> list[VariantAttributeDefinition]:
        """Atributos sugeridos para construir variantes de producto."""
        if self._settings is None:
            return []
        return self._settings.variantAttributes
