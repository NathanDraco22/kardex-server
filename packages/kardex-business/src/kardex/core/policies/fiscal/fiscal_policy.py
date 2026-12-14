from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kardex.repos.v1.app_settings.models.app_setting_model import FiscalSettings
    from kardex.repos.v1.common.models.fiscal_models import InvoiceFiscalData


class FiscalCountryEnum(str, Enum):
    """Países soportados para configuración fiscal."""

    NONE = "NONE"
    HN = "HN"
    SV = "SV"


class FiscalRegimeEnum(str, Enum):
    """Regímenes fiscales soportados."""

    NONE = "none"
    HONDURAS_SAR = "hondurasSar"
    EL_SALVADOR_DTE = "elSalvadorDte"


class InvoiceTemplateKind(str, Enum):
    """Variante de plantilla fiscal aplicable a una factura."""

    STANDARD = "standard"
    HONDURAS_SAR = "hondurasSar"
    EL_SALVADOR_DTE_FACTURA = "elSalvadorDteFactura"
    EL_SALVADOR_DTE_CCF = "elSalvadorDteCcf"


@dataclass(frozen=True)
class InvoiceTemplateDecision:
    """Decisión de plantilla y requisitos visuales/fiscales de una factura."""

    kind: InvoiceTemplateKind
    regime: FiscalRegimeEnum
    requires_cai_block: bool = False
    requires_amount_in_words: bool = False
    requires_qr_code: bool = False
    requires_json_attachment: bool = False


class FiscalPolicy:
    """Política pura para interpretar la configuración fiscal activa."""

    def __init__(self, settings: FiscalSettings | None = None) -> None:
        self._settings = settings

    @property
    def is_fiscal_enabled(self) -> bool:
        """Indica si el modo fiscal está habilitado con un régimen activo."""
        return (
            self._settings is not None
            and self._settings.enabled
            and self._settings.regime != FiscalRegimeEnum.NONE.value
        )

    @property
    def country(self) -> FiscalCountryEnum:
        """País fiscal configurado, con fallback a `NONE`."""
        if self._settings is None:
            return FiscalCountryEnum.NONE
        try:
            return FiscalCountryEnum(self._settings.country)
        except ValueError:
            return FiscalCountryEnum.NONE

    @property
    def regime(self) -> FiscalRegimeEnum:
        """Régimen fiscal configurado, con fallback a `NONE`."""
        if self._settings is None:
            return FiscalRegimeEnum.NONE
        try:
            return FiscalRegimeEnum(self._settings.regime)
        except ValueError:
            return FiscalRegimeEnum.NONE

    @property
    def prices_include_tax(self) -> bool:
        """Indica si los precios configurados incluyen impuesto."""
        if self._settings is None:
            return True
        return self._settings.pricesIncludeTax

    @property
    def allows_round_up_invoice_totals(self) -> bool:
        """Indica si se permite redondear hacia arriba los totales de factura."""
        return not self.is_fiscal_enabled

    @property
    def allows_mixed_payments(self) -> bool:
        """Indica si se permiten pagos combinados (bloqueados en modo fiscal)."""
        return not self.is_fiscal_enabled

    @property
    def allows_devolutions(self) -> bool:
        """Indica si se permiten devoluciones directas (bloqueadas en modo fiscal)."""
        return not self.is_fiscal_enabled

    @property
    def locked_currency_code(self) -> str | None:
        """Código de moneda obligatorio para el régimen fiscal activo, o `None`."""
        if (
            self.is_fiscal_enabled
            and self.regime == FiscalRegimeEnum.HONDURAS_SAR
        ):
            return "HNL"
        return None

    @property
    def allows_currency_change(self) -> bool:
        """Indica si se permite cambiar la moneda principal libremente."""
        return self.locked_currency_code is None


class FiscalInvoiceTemplatePolicy:
    """Resuelve la plantilla de factura según datos fiscales o vista previa."""

    def __init__(self, fiscal_policy: FiscalPolicy) -> None:
        self._fiscal_policy = fiscal_policy

    @staticmethod
    def _decision_for_regime(
        regime: str, document_type: str = ""
    ) -> InvoiceTemplateDecision:
        if regime == FiscalRegimeEnum.HONDURAS_SAR.value:
            return InvoiceTemplateDecision(
                kind=InvoiceTemplateKind.HONDURAS_SAR,
                regime=FiscalRegimeEnum.HONDURAS_SAR,
                requires_cai_block=True,
                requires_amount_in_words=True,
            )
        if regime == FiscalRegimeEnum.EL_SALVADOR_DTE.value:
            kind = (
                InvoiceTemplateKind.EL_SALVADOR_DTE_CCF
                if document_type == "03"
                else InvoiceTemplateKind.EL_SALVADOR_DTE_FACTURA
            )
            return InvoiceTemplateDecision(
                kind=kind,
                regime=FiscalRegimeEnum.EL_SALVADOR_DTE,
                requires_qr_code=True,
                requires_json_attachment=True,
            )
        return InvoiceTemplateDecision(
            kind=InvoiceTemplateKind.STANDARD,
            regime=FiscalRegimeEnum.NONE,
        )

    def resolve(
        self,
        invoice_fiscal_data: InvoiceFiscalData | None,
        *,
        is_preview: bool = False,
    ) -> InvoiceTemplateDecision:
        """Determina la plantilla fiscal para una factura emitida o una vista previa."""
        if (
            invoice_fiscal_data is not None
            and invoice_fiscal_data.regime != FiscalRegimeEnum.NONE.value
        ):
            return self._decision_for_regime(
                invoice_fiscal_data.regime,
                invoice_fiscal_data.documentType,
            )

        if invoice_fiscal_data is None and is_preview:
            if self._fiscal_policy.is_fiscal_enabled:
                return self._decision_for_regime(self._fiscal_policy.regime.value)

        return InvoiceTemplateDecision(
            kind=InvoiceTemplateKind.STANDARD,
            regime=FiscalRegimeEnum.NONE,
        )
