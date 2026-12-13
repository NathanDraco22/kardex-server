from typing import Literal
from pydantic import BaseModel

TransactionType = Literal[
    "entry",
    "exit",
]
TransactionSubType = Literal[
    "entry",
    "exit",
    "invoice",
    "devolution",
    "transfer",
    "adjustment",
    "loss",
    "credit_note",
    "invoice_cancellation",
    "purchase",
]


class BaseProductTransaction(BaseModel):
    documentId: str
    docNumber: str
    hasDocument: bool = True
    type: TransactionType
    subtype: TransactionSubType
    productId: str
    branchId: str
    quantity: int
    averageCost: int
    resultStock: int


class ProductTransactionInDb(BaseProductTransaction):
    id: str
    createdAt: int
