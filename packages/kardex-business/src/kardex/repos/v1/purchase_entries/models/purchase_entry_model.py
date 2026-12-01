from pydantic import BaseModel


class BasePurchaseEntry(BaseModel):
    pass


class CreatePurchaseEntry(BasePurchaseEntry):
    pass


class UpdatePurchaseEntry(BaseModel):
    pass


class PurchaseEntryInDb(BasePurchaseEntry):
    id: str
    createdAt: int
    updatedAt: int | None = None
