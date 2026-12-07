"""Contrato de MattermostService: no-op sin configuración y envío HTTP aislado."""

import logging
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from services.mattermost_service import MattermostService

BASE_URL = "https://mattermost.example.com"
BOT_TOKEN = "token-secreto-1234"
CHANNEL_ID = "canal-1"
TEXT = "Hola *mundo*"
ASYNC_CLIENT = "services.mattermost_service.httpx.AsyncClient"


def _client_factory(status_code: int = 200):
    response = MagicMock()
    response.status_code = status_code

    client = MagicMock()
    client.post = AsyncMock(return_value=response)

    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=client)
    context.__aexit__ = AsyncMock(return_value=False)

    factory = MagicMock(return_value=context)
    return factory, client


def _warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if record.name == "services.mattermost_service"
        and record.levelno >= logging.WARNING
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("base_url", "bot_token", "channel_id"),
    [
        ("", BOT_TOKEN, CHANNEL_ID),
        (BASE_URL, "", CHANNEL_ID),
        (BASE_URL, BOT_TOKEN, ""),
    ],
)
async def test_no_op_when_configuration_is_missing(
    base_url: str, bot_token: str, channel_id: str
) -> None:
    factory, client = _client_factory()

    with patch(ASYNC_CLIENT, factory):
        await MattermostService().send_message(
            base_url, bot_token, channel_id, TEXT
        )

    factory.assert_not_called()
    client.post.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("base_url", "expected_url"),
    [
        (BASE_URL, f"{BASE_URL}/api/v4/posts"),
        (f"{BASE_URL}/", f"{BASE_URL}/api/v4/posts"),
    ],
)
async def test_builds_url_with_and_without_trailing_slash(
    base_url: str, expected_url: str
) -> None:
    factory, client = _client_factory()

    with patch(ASYNC_CLIENT, factory):
        await MattermostService().send_message(
            base_url, BOT_TOKEN, CHANNEL_ID, TEXT
        )

    assert client.post.await_count == 1
    assert client.post.await_args.args[0] == expected_url


@pytest.mark.asyncio
async def test_sends_bearer_headers_and_exact_payload() -> None:
    factory, client = _client_factory()

    with patch(ASYNC_CLIENT, factory):
        await MattermostService().send_message(
            BASE_URL, BOT_TOKEN, CHANNEL_ID, TEXT
        )

    kwargs = client.post.await_args.kwargs
    assert kwargs["headers"] == {
        "Authorization": f"Bearer {BOT_TOKEN}",
        "Content-Type": "application/json",
    }
    assert kwargs["json"] == {"channel_id": CHANNEL_ID, "message": TEXT}
    assert kwargs["timeout"] == 2.0


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [200, 201])
async def test_success_statuses_do_not_log_warnings(
    status_code: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    factory, _ = _client_factory(status_code)

    with patch(ASYNC_CLIENT, factory):
        await MattermostService().send_message(
            BASE_URL, BOT_TOKEN, CHANNEL_ID, TEXT
        )

    assert _warnings(caplog) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [400, 401, 403, 404, 500])
async def test_non_2xx_status_logs_warning_without_raising(
    status_code: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    factory, _ = _client_factory(status_code)

    with patch(ASYNC_CLIENT, factory):
        await MattermostService().send_message(
            BASE_URL, BOT_TOKEN, CHANNEL_ID, TEXT
        )

    warnings = _warnings(caplog)
    assert len(warnings) == 1
    assert str(status_code) in warnings[0].getMessage()


@pytest.mark.asyncio
async def test_http_error_is_absorbed_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    factory, client = _client_factory()
    client.post.side_effect = httpx.ConnectError("sin red")

    with patch(ASYNC_CLIENT, factory):
        await MattermostService().send_message(
            BASE_URL, BOT_TOKEN, CHANNEL_ID, TEXT
        )

    assert len(_warnings(caplog)) == 1


@pytest.mark.asyncio
async def test_invalid_url_is_absorbed_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    factory, client = _client_factory()
    client.post.side_effect = httpx.InvalidURL("url invalida")

    with patch(ASYNC_CLIENT, factory):
        await MattermostService().send_message(
            BASE_URL, BOT_TOKEN, CHANNEL_ID, TEXT
        )

    warnings = _warnings(caplog)
    assert len(warnings) == 1
    assert BOT_TOKEN not in caplog.text


@pytest.mark.asyncio
async def test_bot_token_never_appears_in_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    success_factory, _ = _client_factory(200)
    with patch(ASYNC_CLIENT, success_factory):
        await MattermostService().send_message(
            BASE_URL, BOT_TOKEN, CHANNEL_ID, TEXT
        )

    error_factory, _ = _client_factory(500)
    with patch(ASYNC_CLIENT, error_factory):
        await MattermostService().send_message(
            BASE_URL, BOT_TOKEN, CHANNEL_ID, TEXT
        )

    network_factory, network_client = _client_factory()
    network_client.post.side_effect = httpx.TimeoutException("timeout")
    with patch(ASYNC_CLIENT, network_factory):
        await MattermostService().send_message(
            BASE_URL, BOT_TOKEN, CHANNEL_ID, TEXT
        )

    assert BOT_TOKEN not in caplog.text
