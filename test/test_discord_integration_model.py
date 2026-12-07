"""Modelo Pydantic de la integración Discord: defaults, validación y UpdateIntegration."""

import pytest
from pydantic import ValidationError

from kardex.repos.v1.integrations import (
    DiscordIntegration,
    IntegrationInDb,
    UpdateIntegration,
)

VALID_WEBHOOK = "https://discord.com/api/webhooks/1234567890/token-abc"


def test_discord_defaults() -> None:
    discord = DiscordIntegration()

    assert discord.isActive is False
    assert discord.reportWebhookUrl == ""
    assert discord.adjustmentWebhookUrl == ""


def test_legacy_document_without_discord_gets_defaults() -> None:
    integration = IntegrationInDb.model_validate(
        {
            "id": "Default",
            "createdAt": 1_700_000_000_000,
        }
    )

    assert integration.discord == DiscordIntegration()
    assert integration.mattermost.isActive is False
    assert integration.telegram.isActive is False


@pytest.mark.parametrize(
    "webhook_url",
    [
        "https://discord.com/api/webhooks/1234567890/token-abc",
        "https://discordapp.com/api/webhooks/1234567890/token-abc",
        "https://ptb.discord.com/api/webhooks/1234567890/token-abc",
        "https://canary.discordapp.com/api/webhooks/1/token",
        "https://discord.com/api/webhooks/123/token/",
        "https://discord.com/api/webhooks/123/token?wait=true",
        "https://discord.com/api/webhooks/123/token/?thread_id=1",
    ],
)
def test_accepts_official_hosts_with_webhook_path(webhook_url: str) -> None:
    discord = DiscordIntegration(
        isActive=True,
        reportWebhookUrl=webhook_url,
        adjustmentWebhookUrl=webhook_url,
    )

    assert discord.reportWebhookUrl == webhook_url
    assert discord.adjustmentWebhookUrl == webhook_url


def test_webhook_keeps_query_string_after_normalization() -> None:
    webhook = "https://discord.com/api/webhooks/123/token?wait=true"

    discord = DiscordIntegration(reportWebhookUrl=f"  {webhook}  ")

    assert discord.reportWebhookUrl == webhook


def test_webhook_is_trimmed() -> None:
    discord = DiscordIntegration(reportWebhookUrl=f"  {VALID_WEBHOOK}  ")

    assert discord.reportWebhookUrl == VALID_WEBHOOK


def test_empty_and_blank_webhooks_are_allowed_as_empty() -> None:
    assert DiscordIntegration(reportWebhookUrl="").reportWebhookUrl == ""
    assert DiscordIntegration(reportWebhookUrl="    ").reportWebhookUrl == ""
    assert DiscordIntegration(adjustmentWebhookUrl="  ").adjustmentWebhookUrl == ""


@pytest.mark.parametrize(
    "invalid_url",
    [
        "http://discord.com/api/webhooks/1/token",
        "evil.com",
        "https://evil.com/api/webhooks/1/token",
        "https://discord.com.evil.com/api/webhooks/1/token",
        "https://discord.com/api/v4/posts",
        "https://discord.com",
        "https://discord.com/api/webhooks/",
        "https://discord.com/api/webhooks/123",
        "https://discord.com/api/webhooks/abc/token",
    ],
)
def test_invalid_webhooks_raise_validation_error(invalid_url: str) -> None:
    with pytest.raises(ValidationError):
        DiscordIntegration(reportWebhookUrl=invalid_url)


def test_invalid_webhook_in_adjustment_field_also_raises() -> None:
    with pytest.raises(ValidationError):
        DiscordIntegration(adjustmentWebhookUrl="https://evil.com/api/webhooks/1/x")


def test_update_integration_only_discord_and_exclude_unset() -> None:
    body = UpdateIntegration(
        discord=DiscordIntegration(
            isActive=True,
            reportWebhookUrl=VALID_WEBHOOK,
            adjustmentWebhookUrl="",
        )
    )

    dumped = body.model_dump(exclude_unset=True)

    assert set(dumped) == {"discord"}
    assert dumped["discord"] == {
        "isActive": True,
        "reportWebhookUrl": VALID_WEBHOOK,
        "adjustmentWebhookUrl": "",
    }
    assert body.telegram is None
    assert body.mattermost is None


def test_update_integration_empty_dump_has_no_keys() -> None:
    assert UpdateIntegration().model_dump(exclude_unset=True) == {}


def test_update_integration_rejects_invalid_discord_webhook() -> None:
    with pytest.raises(ValidationError):
        UpdateIntegration(discord=DiscordIntegration(reportWebhookUrl="http://x.com"))


def test_discord_roundtrip_model_dump_model_validate() -> None:
    integration = IntegrationInDb.model_validate(
        {
            "id": "Default",
            "createdAt": 1_700_000_000_000,
            "telegram": {"isActive": True, "reportId": "tg"},
            "discord": {
                "isActive": True,
                "reportWebhookUrl": VALID_WEBHOOK,
                "adjustmentWebhookUrl": "https://discordapp.com/api/webhooks/9/adj",
            },
        }
    )

    restored = IntegrationInDb.model_validate(integration.model_dump())

    assert restored == integration
    assert restored.discord.isActive is True
    assert restored.discord.reportWebhookUrl == VALID_WEBHOOK
    assert restored.discord.adjustmentWebhookUrl == (
        "https://discordapp.com/api/webhooks/9/adj"
    )
