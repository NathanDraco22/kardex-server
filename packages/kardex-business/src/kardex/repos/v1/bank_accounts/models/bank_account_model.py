from pydantic import BaseModel, Field


class BaseBankAccount(BaseModel):
    bankCode: str = Field(min_length=1, max_length=32)
    bankName: str = Field(min_length=1, max_length=80)
    countryCode: str = Field(default="", max_length=8)
    accountName: str = Field(min_length=1, max_length=64)
    holderName: str = Field(default="", max_length=100)
    accountNumber: str = Field(default="", max_length=40)
    isActive: bool = True


class CreateBankAccount(BaseBankAccount):
    pass


class UpdateBankAccount(BaseModel):
    bankCode: str | None = Field(default=None, min_length=1, max_length=32)
    bankName: str | None = Field(default=None, min_length=1, max_length=80)
    countryCode: str | None = Field(default=None, max_length=8)
    accountName: str | None = Field(default=None, min_length=1, max_length=64)
    holderName: str | None = Field(default=None, max_length=100)
    accountNumber: str | None = Field(default=None, max_length=40)
    isActive: bool | None = None


class BankAccountInDb(BaseBankAccount):
    id: str
    isDeleted: bool = False
    createdAt: int
    updatedAt: int | None = None


class BankAccountSnapshot(BaseModel):
    """Snapshot inmutable incrustado en facturas, recibos y pagos mixtos."""

    id: str
    bankCode: str
    bankName: str
    accountName: str
    holderName: str
    accountNumber: str = ""
