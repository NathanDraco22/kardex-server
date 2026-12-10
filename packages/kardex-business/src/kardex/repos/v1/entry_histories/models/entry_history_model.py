from typing import Literal

from pydantic import BaseModel
from kardex.repos.v1.common.models import UserInfo, EntryItem

EntryHistorySource = Literal["entry", "purchase"]


class Supplier(BaseModel):
    name: str


class BaseEntryHistory(BaseModel):
    supplierId: str
    supplier: Supplier
    docNumber: str
    docDate: int
    branchId: str
    description: str = ""
    items: list[EntryItem]
    createdBy: UserInfo


class EntryHistoryInDb(BaseEntryHistory):
    id: str
    createdAt: int
    source: EntryHistorySource = "entry"
