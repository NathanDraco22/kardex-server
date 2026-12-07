from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from kardex.core.policies.fiscal import FiscalPolicy
    from kardex.repos.v1.invoices import CreateInvoice, InvoiceInDb


class FiscalProvider(Protocol):
    """Contrato de integración fiscal para el ciclo de vida de facturas."""

    async def prepare_before_issue(
        self, create_invoice: CreateInvoice, *, session: Any = None
    ) -> None: ...

    async def commit_after_save(
        self, invoice: InvoiceInDb, *, session: Any = None
    ) -> None: ...

    async def invalidate(
        self, invoice: InvoiceInDb, *, reason: str = "", session: Any = None
    ) -> None: ...


class NoOpFiscalProvider:
    """Implementación nula de `FiscalProvider` sin efectos secundarios."""

    async def prepare_before_issue(
        self, create_invoice: CreateInvoice, *, session: Any = None
    ) -> None:
        return None

    async def commit_after_save(
        self, invoice: InvoiceInDb, *, session: Any = None
    ) -> None:
        return None

    async def invalidate(
        self, invoice: InvoiceInDb, *, reason: str = "", session: Any = None
    ) -> None:
        return None


def resolve_fiscal_provider(fiscal_policy: FiscalPolicy) -> FiscalProvider:
    """Resuelve el proveedor fiscal según la política configurada."""
    from kardex.core.policies.fiscal import FiscalRegimeEnum

    from .honduras_sar_provider import HondurasSarProvider

    if (
        fiscal_policy.is_fiscal_enabled
        and fiscal_policy.regime == FiscalRegimeEnum.HONDURAS_SAR
    ):
        return HondurasSarProvider(fiscal_policy)
    return NoOpFiscalProvider()
