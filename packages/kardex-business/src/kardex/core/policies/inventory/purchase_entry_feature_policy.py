from kardex.core.policies.decisions import PolicyDecision
from kardex.repos.v1.app_settings.models.app_setting_model import (
    PurchaseEntrySettings,
)

PURCHASE_ENTRIES_DISABLED = "PURCHASE_ENTRIES_DISABLED"
BONUS_NOT_ALLOWED = "BONUS_NOT_ALLOWED"
INVOICE_DISCOUNT_NOT_ALLOWED = "INVOICE_DISCOUNT_NOT_ALLOWED"
ADDITIONAL_DISCOUNT_NOT_ALLOWED = "ADDITIONAL_DISCOUNT_NOT_ALLOWED"
SALE_PRICE_UPDATE_NOT_ALLOWED = "SALE_PRICE_UPDATE_NOT_ALLOWED"


class PurchaseEntryFeaturePolicy:
    """Decide qué datos del módulo de compras están permitidos por settings.

    Es pura: recibe la configuración ya resuelta. `settings=None` produce los
    defaults conservadores de `PurchaseEntrySettings` (módulo apagado).
    """

    def __init__(self, settings: PurchaseEntrySettings | None = None) -> None:
        self._settings = settings or PurchaseEntrySettings()

    @property
    def enabled(self) -> bool:
        return self._settings.enabled

    @property
    def allows_bonus(self) -> bool:
        return self._settings.useBonus

    @property
    def allows_invoice_discount(self) -> bool:
        return self._settings.useInvoiceDiscount

    @property
    def allows_additional_discount(self) -> bool:
        return self._settings.useAdditionalDiscount

    @property
    def allows_sale_price_update(self) -> bool:
        return self._settings.useSalePriceUpdate

    @property
    def applies_global_discounts_to_cost(self) -> bool:
        return self._settings.applyGlobalDiscountsToCost

    def module_decision(self) -> PolicyDecision:
        if not self.enabled:
            return PolicyDecision(
                allowed=False,
                reason=PURCHASE_ENTRIES_DISABLED,
            )
        return PolicyDecision(allowed=True)

    def bonus_decision(self, *, requested: bool) -> PolicyDecision:
        if requested and not self.allows_bonus:
            return PolicyDecision(allowed=False, reason=BONUS_NOT_ALLOWED)
        return PolicyDecision(allowed=True)

    def invoice_discount_decision(self, *, requested: bool) -> PolicyDecision:
        if requested and not self.allows_invoice_discount:
            return PolicyDecision(
                allowed=False,
                reason=INVOICE_DISCOUNT_NOT_ALLOWED,
            )
        return PolicyDecision(allowed=True)

    def additional_discount_decision(self, *, requested: bool) -> PolicyDecision:
        if requested and not self.allows_additional_discount:
            return PolicyDecision(
                allowed=False,
                reason=ADDITIONAL_DISCOUNT_NOT_ALLOWED,
            )
        return PolicyDecision(allowed=True)

    def sale_price_update_decision(self, *, requested: bool) -> PolicyDecision:
        if requested and not self.allows_sale_price_update:
            return PolicyDecision(
                allowed=False,
                reason=SALE_PRICE_UPDATE_NOT_ALLOWED,
            )
        return PolicyDecision(allowed=True)

    def validate_line(
        self,
        *,
        bonus_quantity: int = 0,
        updated_sale_price: int | None = None,
    ) -> PolicyDecision:
        decisions = (
            self.module_decision(),
            self.bonus_decision(requested=bonus_quantity > 0),
            self.sale_price_update_decision(
                requested=updated_sale_price is not None
                and updated_sale_price > 0
            ),
        )
        return next(
            (decision for decision in decisions if not decision.allowed),
            PolicyDecision(allowed=True),
        )

    def validate_header(
        self,
        *,
        invoice_discount_percent: float = 0.0,
        additional_discount_percent: float = 0.0,
    ) -> PolicyDecision:
        decisions = (
            self.module_decision(),
            self.invoice_discount_decision(
                requested=invoice_discount_percent > 0
            ),
            self.additional_discount_decision(
                requested=additional_discount_percent > 0
            ),
        )
        return next(
            (decision for decision in decisions if not decision.allowed),
            PolicyDecision(allowed=True),
        )
