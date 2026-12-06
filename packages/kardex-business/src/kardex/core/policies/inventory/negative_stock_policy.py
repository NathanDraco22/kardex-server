from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kardex.repos.v1.app_settings import AppSettingInDb


class NegativeStockPolicy:
    """Interpreta si la configuración permite facturar con stock negativo.

    Es pura: recibe la configuración ya resuelta y no consulta Mongo ni
    `AppSettingsTool`. Si no hay configuración disponible se aplica el valor
    conservador (no permitir negativos).
    """

    def __init__(self, settings: AppSettingInDb | None) -> None:
        self._settings = settings

    @property
    def allows_invoice_negative(self) -> bool:
        """Indica si la facturación puede dejar el stock en negativo."""
        if self._settings is None:
            return False
        return bool(self._settings.allowNegativeStock)
