from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from kardex.repos.v1.common.models.sale_item import ProductType
from kardex.repos.v1.products.models.product_model import ExtraUnit


class JsonInventoryPrices(BaseModel):
    """Precios de venta 1..6 expresados en centavos."""

    salePrice: int = Field(default=0, ge=0)
    salePrice2: int = Field(default=0, ge=0)
    salePrice3: int = Field(default=0, ge=0)
    salePrice4: int = Field(default=0, ge=0)
    salePrice5: int = Field(default=0, ge=0)
    salePrice6: int = Field(default=0, ge=0)


class JsonInventoryVariant(BaseModel):
    """Variante hija dentro de un producto padre en el documento JSON."""

    code: str = ""
    altCode: str = ""
    variantAttributes: dict[str, str]
    image: str = ""
    isActive: bool = True
    stock: int = Field(default=0, ge=0)
    cost: int = Field(default=0, ge=0)
    prices: JsonInventoryPrices = Field(default_factory=JsonInventoryPrices)


class JsonInventoryProduct(BaseModel):
    """Producto simple o padre con variantes dentro del documento JSON."""

    name: str
    name2: str = ""
    code: str = ""
    altCode: str = ""
    brandName: str = ""
    categoryName: str = ""
    unitName: str = "Unidad"
    productType: ProductType = "item"
    image: str = ""
    tags: list[str] = Field(default_factory=list)
    hasIva: bool = True
    customTaxRate: float | None = Field(default=None, ge=0, le=100)
    isActive: bool = True
    extraUnits: list[ExtraUnit] = Field(default_factory=list)
    defaultUnitIndex: int = Field(default=0, ge=0)
    wholesaleUnitIndex: int = Field(default=0, ge=0)
    priceUnitFactor: int = Field(default=1, ge=1)
    showBasicUnit: bool = True
    isVariantParent: bool = False
    variantAxes: list[str] = Field(default_factory=list)
    variants: list[JsonInventoryVariant] = Field(default_factory=list)
    stock: int = Field(default=0, ge=0)
    cost: int = Field(default=0, ge=0)
    prices: JsonInventoryPrices = Field(default_factory=JsonInventoryPrices)

    @field_validator("productType", mode="before")
    @classmethod
    def normalize_product_type(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "non_inventory":
            return "nonInventory"
        return value

    @field_validator("name")
    @classmethod
    def validate_name_not_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("El nombre del producto no puede estar vacío.")
        return cleaned


class JsonInventoryDocument(BaseModel):
    """Documento raíz de importación/exportación de inventario en JSON."""

    schemaVersion: int = 1
    exportedAt: int = 0
    branchId: str = ""
    products: list[JsonInventoryProduct]
