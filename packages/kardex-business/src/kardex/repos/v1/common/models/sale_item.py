import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from .fiscal_models import TaxCategory

PaymentType = Literal["cash", "credit", "transfer", "card", "check", "other", "mixed"]
ProductType = Literal["item", "nonInventory", "service"]
DiscountType = Literal["percentage", "amount"]


class ProductItem(BaseModel):
    id: str
    name: str
    unitName: str
    brandName: str = ""
    code: str | None = None
    categoryName: str | None = None
    tags: list[str] = []
    productType: ProductType = "item"
    priceUnitFactor: int = Field(default=1, ge=1)


class SaleItem(BaseModel):
    product: ProductItem
    selectedPrice: int = 1
    quantity: int
    bonQuantity: int = 0
    cost: int
    price: int
    subTotal: int
    discountType: DiscountType | None = None
    discountPercentage: int = 0
    totalDiscount: int = 0
    iva: int = 0
    total: int
    conversionFactor: int = 1
    priceUnitFactor: int = Field(default=1, ge=1)
    invoiceItemIndex: int | None = None
    selectedUnitName: str | None = None
    standardUnitName: str | None = None
    standardUnitFactor: int | None = None
    expirationDate: str = ""
    batchCode: str = ""
    uniqueId: str = ""
    taxCategory: TaxCategory = "taxed"
    taxRate: float = Field(default=0.0, ge=0, le=100)
    fiscalProps: dict[str, Any] = Field(default_factory=dict)

    @field_validator("expirationDate", "batchCode", "uniqueId")
    @classmethod
    def _strip_tracking_fields(cls, value: str) -> str:
        return value.strip()


def validate_sale_item_tracking(items: list[SaleItem]) -> None:
    """Valida las reglas de Vencimiento/Lote/UID antes de escribir.

    No se aplica a los modelos de lectura: los documentos históricos deben
    poder cargarse aunque hayan sido creados con reglas anteriores.
    """
    seen: set[str] = set()
    for item in items:
        if len(item.batchCode) > 64:
            raise ValueError("batchCode supera el máximo de 64 caracteres")

        if len(item.expirationDate) > 12:
            raise ValueError("expirationDate supera el máximo de 12 caracteres")
        if item.expirationDate and not re.fullmatch(
            r"(0[1-9]|1[0-2])/\d{2}(\d{2})?",
            item.expirationDate,
        ):
            raise ValueError("expirationDate debe tener formato MM/yy o MM/yyyy")

        if len(item.uniqueId) > 64:
            raise ValueError("uniqueId supera el máximo de 64 caracteres")

        if not item.uniqueId:
            continue

        if (
            item.quantity != 1
            or item.bonQuantity != 0
            or item.conversionFactor != 1
        ):
            raise ValueError(
                "Con UID, la cantidad debe ser 1 unidad base, sin bonificación "
                "y en la unidad base"
            )

        if item.uniqueId in seen:
            raise ValueError(
                f'El UID "{item.uniqueId}" está repetido en el documento'
            )
        seen.add(item.uniqueId)
