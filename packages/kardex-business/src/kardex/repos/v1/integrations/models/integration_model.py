from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator


class TelegramIntegration(BaseModel):
    isActive: bool = False
    reportId: str = ""
    adjustmentId: str = ""


class MattermostIntegration(BaseModel):
    isActive: bool = False
    url: str = ""
    botToken: str = ""
    reportId: str = ""
    adjustmentId: str = ""

    @field_validator("url")
    @classmethod
    def normalize_url(cls, value: str) -> str:
        normalized = value.strip().rstrip("/")
        if not normalized:
            return normalized
        parsed = urlparse(normalized)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("url must be an absolute http(s) URL")
        return normalized

    @field_validator("botToken")
    @classmethod
    def normalize_bot_token(cls, value: str) -> str:
        return value.strip()


class BaseIntegration(BaseModel):
    telegram: TelegramIntegration = Field(default_factory=TelegramIntegration)
    mattermost: MattermostIntegration = Field(default_factory=MattermostIntegration)


class CreateIntegration(BaseIntegration):
    pass


class UpdateIntegration(BaseModel):
    telegram: TelegramIntegration | None = None
    mattermost: MattermostIntegration | None = None


class IntegrationInDb(BaseIntegration):
    id: str = "Default"
    createdAt: int
    updatedAt: int | None = None
