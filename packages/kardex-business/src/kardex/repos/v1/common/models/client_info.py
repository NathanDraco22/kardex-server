from typing import Any

from pydantic import BaseModel, Field


class ClientInfo(BaseModel):
    name: str
    group: str = ""
    cardId: str | None = None
    phone: str | None = None
    address: str | None = None
    location: str | None = None
    email: str | None = None
    fiscalProps: dict[str, Any] = Field(default_factory=dict)
