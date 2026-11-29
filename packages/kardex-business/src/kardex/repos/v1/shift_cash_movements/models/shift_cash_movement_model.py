from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field

from kardex.repos.v1.common.models import UserInfo

CashMovementType = Literal["in", "out"]


def _normalize_shift_id(value: object) -> object:
    if isinstance(value, str) and not value.strip():
        return None
    return value


OptionalShiftId = Annotated[str | None, BeforeValidator(_normalize_shift_id)]


class BaseShiftCashMovement(BaseModel):
    branchId: str
    shiftId: OptionalShiftId = None
    docNumber: str = ""
    type: CashMovementType
    amount: int = Field(gt=0)
    reason: str = Field(min_length=1)
    registerAsExpense: bool = False
    expenseCategory: str | None = None
    expenseId: str | None = None
    createdBy: UserInfo
    isDeleted: bool = False
    deletedAt: int | None = None


class CreateShiftCashMovement(BaseModel):
    branchId: str
    shiftId: OptionalShiftId = None
    type: CashMovementType
    amount: int = Field(gt=0)
    reason: str = Field(min_length=1)
    registerAsExpense: bool = False
    expenseCategory: str | None = None
    createdBy: UserInfo


class UpdateShiftCashMovement(BaseModel):
    reason: str | None = Field(default=None, min_length=1)


class ShiftCashMovementInDb(BaseShiftCashMovement):
    id: str
    createdAt: int
    updatedAt: int | None = None
