from typing import Literal

from pydantic import BaseModel, Field

from kardex.repos.v1.common.models import UserInfo

PurchasePaymentType = Literal["cash", "credit"]
PurchaseDiscountType = Literal["none", "percentage", "amount"]
PurchaseEntryStatus = Literal["pending", "approved", "cancelled"]


class PurchaseEntryItem(BaseModel):
    productId: str = Field(min_length=1)
    productName: str
    code: str | None = None
    brandName: str | None = None
    imageUrl: str | None = None
    unitName: str | None = None
    baseUnitName: str | None = None
    priceUnitName: str | None = None
    conversionFactor: int = Field(default=1, ge=1)
    priceUnitFactor: int = Field(default=1, ge=1)
    standardUnitName: str | None = None
    standardUnitFactor: int | None = None
    quantity: int = Field(gt=0)
    bonusQuantity: int = Field(default=0, ge=0)
    totalQuantity: int = 0
    cost: int = Field(ge=0)
    costDecimal: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    discountType: PurchaseDiscountType = "none"
    discountValue: int = Field(default=0, ge=0)
    grossSubtotal: int = 0
    discountAmount: int = 0
    netLineTotal: int = 0
    applyTax: bool = False
    taxAmount: int = 0
    finalLineTotal: int = 0
    effectiveBaseUnitCost: int = 0
    effectivePriceUnitCost: int = 0
    selectedPriceLevel: int = Field(default=1, ge=1, le=6)
    previousSalePrice: int = Field(default=0, ge=0)
    updatedSalePrice: int | None = Field(default=None, ge=0)
    expirationDate: int | None = None


class CreatePurchaseEntryItem(BaseModel):
    productId: str = Field(min_length=1)
    unitName: str | None = None
    conversionFactor: int = Field(default=1, ge=1)
    quantity: int = Field(gt=0)
    bonusQuantity: int = Field(default=0, ge=0)
    cost: int = Field(ge=0)
    costDecimal: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    discountType: PurchaseDiscountType = "none"
    discountValue: int = Field(default=0, ge=0)
    applyTax: bool = False
    selectedPriceLevel: int = Field(default=1, ge=1, le=6)
    updatedSalePrice: int | None = Field(default=None, ge=0)
    expirationDate: int | None = None


class BasePurchaseEntry(BaseModel):
    supplierId: str = Field(min_length=1)
    supplierName: str = ""
    docNumber: str
    supplierDocNumber: str = ""
    docDate: int = Field(gt=0)
    branchId: str = Field(min_length=1)
    paymentType: PurchasePaymentType = "cash"
    invoiceDiscountPercent: float = Field(default=0.0, ge=0, le=100)
    invoiceDiscountAmount: int = 0
    additionalDiscountPercent: float = Field(default=0.0, ge=0, le=100)
    additionalDiscountAmount: int = 0
    itemsSubtotal: int = 0
    taxName: str = "IVA"
    taxRate: float = 0.0
    taxAmount: int = 0
    total: int = 0
    useKardex: bool = True
    registerAsExpense: bool = False
    expenseId: str | None = None
    status: PurchaseEntryStatus = "pending"
    observations: str = ""
    items: list[PurchaseEntryItem]
    createdBy: UserInfo
    approvedBy: UserInfo | None = None
    approvedAt: int | None = None
    cancelledBy: UserInfo | None = None
    cancelledAt: int | None = None
    cancelReason: str | None = None
    isDeleted: bool = False
    deletedAt: int | None = None


class CreatePurchaseEntry(BaseModel):
    supplierId: str = Field(min_length=1)
    supplierDocNumber: str = ""
    docDate: int = Field(gt=0)
    paymentType: PurchasePaymentType = "cash"
    invoiceDiscountPercent: float = Field(default=0.0, ge=0, le=100)
    additionalDiscountPercent: float = Field(default=0.0, ge=0, le=100)
    useKardex: bool = True
    registerAsExpense: bool = False
    observations: str = ""
    items: list[CreatePurchaseEntryItem] = Field(min_length=1)


class UpdatePurchaseEntry(BaseModel):
    supplierId: str | None = Field(default=None, min_length=1)
    supplierDocNumber: str | None = None
    docDate: int | None = Field(default=None, gt=0)
    paymentType: PurchasePaymentType | None = None
    invoiceDiscountPercent: float | None = Field(default=None, ge=0, le=100)
    additionalDiscountPercent: float | None = Field(default=None, ge=0, le=100)
    useKardex: bool | None = None
    registerAsExpense: bool | None = None
    observations: str | None = None
    items: list[CreatePurchaseEntryItem] | None = Field(
        default=None,
        min_length=1,
    )


class ApprovePurchaseEntry(BaseModel):
    useKardex: bool | None = None
    registerAsExpense: bool | None = None


class CancelPurchaseEntry(BaseModel):
    reason: str = ""


class PurchaseEntryInDb(BasePurchaseEntry):
    id: str
    createdAt: int
    updatedAt: int | None = None


class PurchaseEntrySummaryInDb(BaseModel):
    id: str
    docNumber: str
    supplierDocNumber: str = ""
    supplierId: str
    supplierName: str = ""
    docDate: int
    branchId: str
    paymentType: PurchasePaymentType
    status: PurchaseEntryStatus
    useKardex: bool
    itemsSubtotal: int
    taxName: str = "IVA"
    taxRate: float = 0.0
    taxAmount: int = 0
    total: int
    registerAsExpense: bool = False
    expenseId: str | None = None
    itemsCount: int = 0
    createdAt: int
    approvedAt: int | None = None
    cancelledAt: int | None = None
