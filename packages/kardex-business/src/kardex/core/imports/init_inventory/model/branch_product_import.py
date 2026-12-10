from pydantic import BaseModel, Field

from kardex.repos.v1.products import ProductInDb


class BranchProductImport(BaseModel):
    product: ProductInDb
    quantity: int = Field(ge=0)
    cost: int = Field(ge=0)
    price: int = Field(ge=0)
    price2: int = Field(default=0, ge=0)
    price3: int = Field(default=0, ge=0)
    price4: int = Field(default=0, ge=0)
