from typing import Any

from kardex.repos.v1.common.models.fiscal_models import ProductTaxCategory
from kardex.repos.v1.common.models.sale_item import ProductType
from kardex.repos.v1.product_accounts import ProductAccountInDb
from kardex.repos.v1.product_sale_profiles import ProductSaleProfileInDb

from pydantic import BaseModel, Field, field_validator


class ExtraUnit(BaseModel):
    name: str = ""
    conversionFactor: int = 1


class PriceCondition(BaseModel):
    minQuantity: float = Field(gt=0)
    priceLevel: int = Field(ge=1, le=6)


def _normalize_price_conditions(
    conditions: list[PriceCondition],
) -> list[PriceCondition]:
    """Ordena las condiciones por minQuantity ascendente y rechaza duplicados."""
    sorted_conditions = sorted(conditions, key=lambda c: c.minQuantity)
    for idx in range(len(sorted_conditions) - 1):
        a = sorted_conditions[idx]
        b = sorted_conditions[idx + 1]
        if abs(a.minQuantity - b.minQuantity) <= 1e-9:
            raise ValueError(
                "No se permiten condiciones de precio con cantidades mínimas duplicadas"
            )
    return sorted_conditions


class BaseProduct(BaseModel):
    name: str
    name2: str = ""
    description: str | None = None
    code: str = ""
    altCode: str = ""
    image: str = ""
    brandName: str = ""
    unitName: str
    categoryName: str | None = None
    tags: list[str]
    hasIva: bool = False
    isActive: bool = True
    productType: ProductType = "item"
    branchId: str | None = None
    extraUnits: list[ExtraUnit] = []
    defaultUnitIndex: int = 0  # 0 = unidad base, 1 = extraUnits[0], 2 = extraUnits[1]
    wholesaleUnitIndex: int = 0  # 0 = no definida, fallback a defaultUnitIndex
    priceUnitFactor: int = Field(default=1, ge=1)
    showBasicUnit: bool = True
    trackExpirationAndBatchInInvoice: bool = False
    trackUniqueIdInSale: bool = False
    priceConditions: list[PriceCondition] = []
    taxCategory: ProductTaxCategory = "taxed"
    customTaxRate: float | None = Field(default=None, ge=0, le=100)
    fiscalProps: dict[str, Any] = Field(default_factory=dict)
    isVariantParent: bool = False
    parentId: str | None = None
    variantAxes: list[str] = Field(default_factory=list)
    variantAttributes: dict[str, str] = Field(default_factory=dict)

    @field_validator("priceConditions")
    @classmethod
    def validate_price_conditions(
        cls, v: list[PriceCondition]
    ) -> list[PriceCondition]:
        return _normalize_price_conditions(v)

    @property
    def tracks_inventory(self) -> bool:
        return self.productType == "item"

    @property
    def is_service(self) -> bool:
        return self.productType == "service"

    @property
    def default_unit_name(self) -> str:
        """Nombre de la unidad por defecto para display."""
        if self.defaultUnitIndex == 0 or not self.extraUnits:
            return self.unitName
        idx = self.defaultUnitIndex - 1
        if 0 <= idx < len(self.extraUnits):
            return self.extraUnits[idx].name
        return self.unitName   # fallback

    @property
    def default_unit_factor(self) -> int:
        """Factor de conversión de la unidad por defecto."""
        if self.defaultUnitIndex == 0 or not self.extraUnits:
            return 1
        idx = self.defaultUnitIndex - 1
        if 0 <= idx < len(self.extraUnits):
            return self.extraUnits[idx].conversionFactor
        return 1              # fallback


class CreateProduct(BaseProduct):
    pass


class UpdateProduct(BaseModel):
    name: str | None = None
    name2: str | None = None
    code: str | None = None
    altCode: str | None = None
    description: str | None = None
    brandName: str | None = None
    unitName: str | None = None
    categoryName: str | None = None
    tags: list[str] | None = None
    image: str | None = None
    hasIva: bool | None = None
    isActive: bool | None = None
    productType: ProductType | None = None
    # Solo se honra al convertir un artículo (global) en servicio/no inventariable.
    # Para cualquier otra actualización se ignora: la sucursal es inmutable.
    branchId: str | None = None
    extraUnits: list[ExtraUnit] | None = None
    defaultUnitIndex: int | None = None
    wholesaleUnitIndex: int | None = None
    priceUnitFactor: int | None = Field(default=None, ge=1)
    showBasicUnit: bool | None = None
    trackExpirationAndBatchInInvoice: bool | None = None
    trackUniqueIdInSale: bool | None = None
    priceConditions: list[PriceCondition] | None = None
    taxCategory: ProductTaxCategory | None = None
    customTaxRate: float | None = Field(default=None, ge=0, le=100)
    fiscalProps: dict[str, Any] | None = None
    # `isVariantParent` y `parentId` son inmutables: solo se definen mediante
    # los endpoints de variantes.
    variantAxes: list[str] | None = None
    variantAttributes: dict[str, str] | None = None

    @field_validator("priceConditions")
    @classmethod
    def validate_price_conditions(
        cls, v: list[PriceCondition] | None
    ) -> list[PriceCondition] | None:
        if v is None:
            return None
        return _normalize_price_conditions(v)



class ProductInDb(BaseProduct):
    id: str
    isDeleted: bool = False
    createdAt: int
    updatedAt: int | None = None


class ProductInDbWithAccounts(BaseProduct):
    id: str
    isDeleted: bool = False
    createdAt: int
    updatedAt: int | None = None
    accounts: list[ProductAccountInDb]


class ProductInDbInBranch(BaseProduct):
    id: str
    isDeleted: bool = False
    createdAt: int
    updatedAt: int | None = None
    account: ProductAccountInDb
    saleProfile: ProductSaleProfileInDb
    children: list["ProductInDbInBranch"] = Field(default_factory=list)


class GetProductsInBranchRequest(BaseModel):
    productIds: list[str]


class InventoryInfo(BaseModel):
    quantity: int
    cost: int
    price: int


class CreateProductWithData(BaseModel):
    createProduct: CreateProduct
    branchId: str
    inventoryInfo: InventoryInfo


class VariantChildInput(BaseModel):
    """Datos de una combinación hija dentro de las operaciones por lote."""

    code: str = ""
    altCode: str = ""
    variantAttributes: dict[str, str]
    image: str = ""
    isActive: bool = True
    initialQuantity: int = Field(default=0, ge=0)
    initialCost: int = Field(default=0, ge=0)
    initialPrice: int = Field(default=0, ge=0)


class CreateProductWithVariantsRequest(BaseModel):
    parent: CreateProduct
    variants: list[VariantChildInput]
    branchId: str | None = None
    defaultSalePrice1: int | None = Field(default=None, ge=0)


class AddVariantsToParentRequest(BaseModel):
    variants: list[VariantChildInput]
    branchId: str | None = None
    copyPricesFromSiblingId: str | None = None


class BulkUpdateVariantPricesRequest(BaseModel):
    branchId: str
    salePrice1: int | None = Field(default=None, ge=0)
    salePrice2: int | None = Field(default=None, ge=0)
    salePrice3: int | None = Field(default=None, ge=0)
    salePrice4: int | None = Field(default=None, ge=0)
    salePrice5: int | None = Field(default=None, ge=0)
    salePrice6: int | None = Field(default=None, ge=0)
    onlyVariantIds: list[str] | None = None


ProductInDbInBranch.model_rebuild()

