from pydantic import BaseModel, Field


class TransferItem(BaseModel):
    id: str
    name: str
    unitName: str
    brandName: str
    code: str | None = None
    categoryName: str | None = None
    quantity: int
    cost: int
    conversionFactor: int = 1
    priceUnitFactor: int = Field(default=1, ge=1)
    selectedUnitName: str | None = None
    standardUnitName: str | None = None
    standardUnitFactor: int | None = None
    expirationDate: int | None = None
    salePrice: int = 0
    salePrice2: int = 0
    salePrice3: int = 0
    salePrice4: int = 0
    salePrice5: int = 0
    salePrice6: int = 0
