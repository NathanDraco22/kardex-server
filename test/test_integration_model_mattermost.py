"""Modelo Pydantic de integraciones con soporte Mattermost y compatibilidad legada."""

import pytest
from pydantic import ValidationError

from kardex.repos.v1.integrations import (
    IntegrationInDb,
    MattermostIntegration,
    UpdateIntegration,
)


def test_mattermost_defaults() -> None:
    mattermost = MattermostIntegration()

    assert mattermost.isActive is False
    assert mattermost.url == ""
    assert mattermost.botToken == ""
    assert mattermost.reportId == ""
    assert mattermost.adjustmentId == ""


def test_legacy_document_without_mattermost_gets_defaults() -> None:
    integration = IntegrationInDb.model_validate(
        {
            "id": "Default",
            "createdAt": 1_700_000_000_000,
        }
    )

    assert integration.mattermost == MattermostIntegration()
    assert integration.telegram.isActive is False


def test_url_is_trimmed_and_trailing_slashes_removed() -> None:
    mattermost = MattermostIntegration(url="  https://mm.example.com///  ")

    assert mattermost.url == "https://mm.example.com"


def test_empty_and_blank_url_are_allowed_as_empty() -> None:
    assert MattermostIntegration(url="").url == ""
    assert MattermostIntegration(url="    ").url == ""


@pytest.mark.parametrize(
    "invalid_url",
    [
        "chat.example.com",
        "ftp://chat.example.com",
        "https://",
    ],
)
def test_invalid_urls_raise_validation_error(invalid_url: str) -> None:
    with pytest.raises(ValidationError):
        MattermostIntegration(url=invalid_url)


def test_bot_token_is_trimmed() -> None:
    mattermost = MattermostIntegration(botToken="  token-secreto  ")

    assert mattermost.botToken == "token-secreto"


def test_update_integration_only_mattermost_and_exclude_unset() -> None:
    body = UpdateIntegration(
        mattermost=MattermostIntegration(
            isActive=True,
            url="https://mm.example.com/",
            botToken=" token ",
            reportId="canal-reportes",
            adjustmentId="canal-ajustes",
        )
    )

    dumped = body.model_dump(exclude_unset=True)

    assert set(dumped) == {"mattermost"}
    assert dumped["mattermost"] == {
        "isActive": True,
        "url": "https://mm.example.com",
        "botToken": "token",
        "reportId": "canal-reportes",
        "adjustmentId": "canal-ajustes",
    }
    assert body.telegram is None


def test_update_integration_empty_dump_has_no_keys() -> None:
    assert UpdateIntegration().model_dump(exclude_unset=True) == {}


def test_mattermost_roundtrip_model_dump_model_validate() -> None:
    integration = IntegrationInDb.model_validate(
        {
            "id": "Default",
            "createdAt": 1_700_000_000_000,
            "telegram": {"isActive": True, "reportId": "tg"},
            "mattermost": {
                "isActive": True,
                "url": "https://mm.example.com",
                "botToken": "token",
                "reportId": "mm-report",
                "adjustmentId": "mm-adjust",
            },
        }
    )

    restored = IntegrationInDb.model_validate(integration.model_dump())

    assert restored == integration
    assert restored.mattermost.isActive is True
    assert restored.mattermost.reportId == "mm-report"
