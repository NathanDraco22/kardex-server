from typing import Literal

from .base_filter_params import BaseFilterParams

PurchasePaymentTypeFilter = Literal["cash", "credit"]
PurchaseEntryStatusFilter = Literal["pending", "approved", "cancelled"]


class PurchaseEntryFilterParams(BaseFilterParams):
    """Filtros de listado de entradas por compra.

    `branchId` llega en el contrato por compatibilidad con el cliente, pero el
    controller siempre lo sobrescribe con la sucursal resuelta del header
    `X-Branch`/`branch-id` (`Depends(get_branch_id)`).
    """

    branchId: str = ""
    supplierId: str | None = None
    docNumber: str | None = None
    supplierDocNumber: str | None = None
    paymentType: PurchasePaymentTypeFilter | None = None
    status: PurchaseEntryStatusFilter | None = None
    startDate: int | None = None
    endDate: int | None = None
