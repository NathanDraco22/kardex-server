import re
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator


_DISCORD_WEBHOOK_PATH = re.compile(r"^/api/webhooks/\d+/[A-Za-z0-9_-]+/?$")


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


def _normalize_discord_webhook(value: str) -> str:
    """Normaliza y valida una URL de webhook de Discord.

    Vacío está permitido (tipo de notificación deshabilitado). Si no está vacío,
    debe ser una URL absoluta ``https`` apuntando a un host oficial de Discord y
    cuya ruta tenga la forma ``/api/webhooks/<id>/<token>``.
    """
    normalized = value.strip()
    if not normalized:
        return ""

    parsed = urlparse(normalized)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("webhook URL must be an absolute https URL")

    host = (parsed.hostname or "").lower()
    is_official_host = (
        host in ("discord.com", "discordapp.com")
        or host.endswith(".discord.com")
        or host.endswith(".discordapp.com")
    )
    if not is_official_host:
        raise ValueError("webhook URL must point to an official Discord host")

    if not _DISCORD_WEBHOOK_PATH.match(parsed.path):
        raise ValueError("webhook URL path must match /api/webhooks/<id>/<token>")

    return normalized


class DiscordIntegration(BaseModel):
    isActive: bool = False
    reportWebhookUrl: str = ""
    adjustmentWebhookUrl: str = ""

    @field_validator("reportWebhookUrl", "adjustmentWebhookUrl")
    @classmethod
    def normalize_webhook_url(cls, value: str) -> str:
        return _normalize_discord_webhook(value)


class BaseIntegration(BaseModel):
    telegram: TelegramIntegration = Field(default_factory=TelegramIntegration)
    mattermost: MattermostIntegration = Field(default_factory=MattermostIntegration)
    discord: DiscordIntegration = Field(default_factory=DiscordIntegration)


class CreateIntegration(BaseIntegration):
    pass


class UpdateIntegration(BaseModel):
    telegram: TelegramIntegration | None = None
    mattermost: MattermostIntegration | None = None
    discord: DiscordIntegration | None = None


class IntegrationInDb(BaseIntegration):
    id: str = "Default"
    createdAt: int
    updatedAt: int | None = None
