from pydantic import BaseModel, Field
from kardex.repos.v1.common.models.sale_item import ProductType

PROFILE_PRICE_KEYS = (
    "salePrice",
    "salePrice2",
    "salePrice3",
    "salePrice4",
    "salePrice5",
    "salePrice6",
)


class InventoryProduct(BaseModel):
    id: str
    name: str
    description: str | None = None
    code: str | None = None
    brandName: str = ""
    unitName: str
    categoryName: str | None = None
    tags: list[str]
    isActive: bool = True
    productType: ProductType = "item"
    priceUnitFactor: int = 1


class ProductAccount(BaseModel):
    currentStock: int
    averageCost: int
    lastCost: int
    maximumCost: int


class Discount(BaseModel):
    name: str
    percentValue: int = Field(..., ge=0, le=100)
    autoApply: bool = False
    isActive: bool


class BaseProductSaleProfile(BaseModel):
    branchId: str
    productId: str
    salePrice: int
    salePrice2: int = 0
    salePrice3: int = 0
    salePrice4: int = 0
    salePrice5: int = 0
    salePrice6: int = 0
    discounts: list[Discount] = []


class CreateProductSaleProfile(BaseProductSaleProfile):
    pass


class UpdateProductSaleProfile(BaseModel):
    salePrice: int | None = None
    salePrice2: int | None = None
    salePrice3: int | None = None
    salePrice4: int | None = None
    salePrice5: int | None = None
    salePrice6: int | None = None
    discounts: list[Discount] | None = None


class ProductSaleProfileInDb(BaseProductSaleProfile):
    updatedAt: int | None = None


class ProductSaleProfileInDbWithProduct(BaseProductSaleProfile):
    updatedAt: int | None = None
    product: InventoryProduct
    account: ProductAccount
