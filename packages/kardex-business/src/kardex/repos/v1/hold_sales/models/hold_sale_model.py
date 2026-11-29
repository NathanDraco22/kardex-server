import re

from pydantic import BaseModel, Field, field_validator, model_validator
from kardex.repos.v1.common.models import DiscountType, PaymentType, UserInfo
from kardex.repos.v1.clients.models.client_model import ClientInDb
from kardex.repos.v1.products.models.product_model import ProductInDbInBranch
from kardex.repos.v1.product_sale_profiles.models.product_sale_profile_model import Discount


class HoldSaleItem(BaseModel):
    product: ProductInDbInBranch
    newPrice: int
    selectedPriceLevel: int = 1
    quantity: int
    selectedUnitIndex: int = 0
    conversionFactor: int = 1
    selectedUnitName: str = ""
    selectedDiscount: Discount | None = None
    manualDiscountType: DiscountType | None = None
    manualDiscountValue: int = 0
    expirationDate: str = ""
    batchCode: str = ""
    uniqueId: str = ""

    @field_validator("expirationDate", "batchCode", "uniqueId")
    @classmethod
    def _strip_tracking_fields(cls, value: str) -> str:
        return value.strip()


def validate_hold_sale_item_tracking(items: list[HoldSaleItem]) -> None:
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
            or item.selectedUnitIndex != 0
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


class BaseHoldSale(BaseModel):
    branchId: str
    client: ClientInDb | None = None
    selectedPriceLevel: int = 1
    isWholesale: bool = False
    description: str = ""
    selectedPaymentType: PaymentType = "cash"
    items: list[HoldSaleItem] = Field(default_factory=list)
    discountType: DiscountType | None = None
    discountValue: int = 0
    totalQuantity: int = 0
    totalAmount: int = 0
    createdBy: UserInfo | None = None


class CreateHoldSale(BaseHoldSale):
    @model_validator(mode="after")
    def _validate_tracking(self) -> "CreateHoldSale":
        validate_hold_sale_item_tracking(self.items)
        return self


class UpdateHoldSale(BaseModel):
    description: str | None = None
    client: ClientInDb | None = None
    selectedPriceLevel: int | None = None
    isWholesale: bool | None = None
    selectedPaymentType: PaymentType | None = None
    items: list[HoldSaleItem] | None = None
    discountType: DiscountType | None = None
    discountValue: int | None = None
    totalQuantity: int | None = None
    totalAmount: int | None = None

    @model_validator(mode="after")
    def _validate_tracking(self) -> "UpdateHoldSale":
        if self.items is not None:
            validate_hold_sale_item_tracking(self.items)
        return self


class HoldSaleInDb(BaseHoldSale):
    id: str
    createdAt: int
    updatedAt: int | None = None
