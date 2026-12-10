from kardex.core.policies.inventory import NegativeStockPolicy
from kardex.kardex_config import KardexConfig
from kardex.repos.v1.app_settings import AppSettingInDb


def sync_negative_stock_flag(settings: AppSettingInDb | None) -> None:
    """Sincroniza el permiso de stock negativo en facturación.

    Copia `AppSettings.allowNegativeStock` a `KardexConfig.letInvoiceWithNegative`,
    que es la bandera que consulta la facturación para permitir o bloquear
    salidas sin existencias.
    """
    KardexConfig().letInvoiceWithNegative = NegativeStockPolicy(
        settings
    ).allows_invoice_negative
