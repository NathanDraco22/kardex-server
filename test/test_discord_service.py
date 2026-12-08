"""Contrato de DiscordService: no-op sin configuración, payload exacto, fragmentado."""

import logging
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from services.discord_service import DiscordService, split_message

WEBHOOK_URL = "https://discord.com/api/webhooks/1234567890"
WEBHOOK_TOKEN = "token-super-secreto-de-discord"
FULL_WEBHOOK = f"{WEBHOOK_URL}/{WEBHOOK_TOKEN}"
TEXT = "Hola *mundo*"
ASYNC_CLIENT = "services.discord_service.httpx.AsyncClient"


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
        if record.name == "services.discord_service"
        and record.levelno >= logging.WARNING
    ]


# ---------------------------------------------------------------------------
# send_message: no-op
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("webhook_url", "text"),
    [
        ("", TEXT),
        (FULL_WEBHOOK, ""),
        (FULL_WEBHOOK, "   "),
        (FULL_WEBHOOK, "\n\t  \n"),
    ],
)
async def test_no_op_when_webhook_or_text_is_missing(
    webhook_url: str, text: str
) -> None:
    factory, client = _client_factory()

    with patch(ASYNC_CLIENT, factory):
        await DiscordService().send_message(webhook_url, text)

    factory.assert_not_called()
    client.post.assert_not_awaited()


# ---------------------------------------------------------------------------
# send_message: payload y URL
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sends_exact_payload_to_exact_webhook() -> None:
    factory, client = _client_factory()

    with patch(ASYNC_CLIENT, factory):
        await DiscordService().send_message(FULL_WEBHOOK, TEXT)

    assert client.post.await_count == 1
    assert client.post.await_args.args[0] == FULL_WEBHOOK

    kwargs = client.post.await_args.kwargs
    assert kwargs["headers"] == {"Content-Type": "application/json"}
    assert kwargs["json"] == {
        "content": TEXT,
        "username": "Kardex",
        "allowed_mentions": {"parse": []},
    }
    assert kwargs["timeout"] == 2.0


# ---------------------------------------------------------------------------
# send_message: códigos de estado
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [200, 204])
async def test_success_statuses_do_not_log_warnings(
    status_code: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    factory, _ = _client_factory(status_code)

    with patch(ASYNC_CLIENT, factory):
        await DiscordService().send_message(FULL_WEBHOOK, TEXT)

    assert _warnings(caplog) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [400, 401, 404, 429, 500])
async def test_non_success_status_logs_status_without_raising(
    status_code: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    factory, _ = _client_factory(status_code)

    with patch(ASYNC_CLIENT, factory):
        await DiscordService().send_message(FULL_WEBHOOK, TEXT)

    warnings = _warnings(caplog)
    assert len(warnings) == 1
    assert str(status_code) in warnings[0].getMessage()


# ---------------------------------------------------------------------------
# send_message: errores absorbidos
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_http_error_is_absorbed_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    factory, client = _client_factory()
    client.post.side_effect = httpx.ConnectError("sin red")

    with patch(ASYNC_CLIENT, factory):
        await DiscordService().send_message(FULL_WEBHOOK, TEXT)

    assert len(_warnings(caplog)) == 1


@pytest.mark.asyncio
async def test_timeout_error_is_absorbed_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    factory, client = _client_factory()
    client.post.side_effect = httpx.TimeoutException("timeout")

    with patch(ASYNC_CLIENT, factory):
        await DiscordService().send_message(FULL_WEBHOOK, TEXT)

    assert len(_warnings(caplog)) == 1


@pytest.mark.asyncio
async def test_invalid_url_is_absorbed_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    factory, client = _client_factory()
    client.post.side_effect = httpx.InvalidURL("url invalida")

    with patch(ASYNC_CLIENT, factory):
        await DiscordService().send_message(FULL_WEBHOOK, TEXT)

    assert len(_warnings(caplog)) == 1


# ---------------------------------------------------------------------------
# send_message: secretos
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_webhook_and_token_never_appear_in_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    success_factory, _ = _client_factory(200)
    with patch(ASYNC_CLIENT, success_factory):
        await DiscordService().send_message(FULL_WEBHOOK, TEXT)

    error_factory, _ = _client_factory(500)
    with patch(ASYNC_CLIENT, error_factory):
        await DiscordService().send_message(FULL_WEBHOOK, TEXT)

    network_factory, network_client = _client_factory()
    network_client.post.side_effect = httpx.ConnectError("sin red")
    with patch(ASYNC_CLIENT, network_factory):
        await DiscordService().send_message(FULL_WEBHOOK, TEXT)

    invalid_factory, invalid_client = _client_factory()
    invalid_client.post.side_effect = httpx.InvalidURL("url invalida")
    with patch(ASYNC_CLIENT, invalid_factory):
        await DiscordService().send_message(FULL_WEBHOOK, TEXT)

    assert FULL_WEBHOOK not in caplog.text
    assert WEBHOOK_TOKEN not in caplog.text
    assert WEBHOOK_URL not in caplog.text


# ---------------------------------------------------------------------------
# split_message (puro)
# ---------------------------------------------------------------------------


def test_split_short_text_returns_single_fragment() -> None:
    assert split_message("hola mundo") == ["hola mundo"]


def test_split_empty_text_returns_empty_list() -> None:
    assert split_message("") == []


def test_split_text_exactly_at_limit_is_single_fragment() -> None:
    text = "x" * 1900

    assert split_message(text) == [text]


def test_split_multiline_respects_limit_and_preserves_newlines() -> None:
    text = "linea uno\nlinea dos\nlinea tres\n"
    limit = 12

    chunks = split_message(text, limit=limit)

    assert "".join(chunks) == text
    assert all(len(chunk) <= limit for chunk in chunks)
    assert all(chunk for chunk in chunks)
    assert "linea uno\n" in chunks


def test_split_single_line_longer_than_limit_is_cut() -> None:
    text = "x" * 4000

    chunks = split_message(text)

    assert len(chunks) == 3
    assert [len(chunk) for chunk in chunks] == [1900, 1900, 200]
    assert "".join(chunks) == text


def test_split_mixed_text_has_no_empty_fragments_and_respects_limit() -> None:
    text = ("a" * 50) + "\n" + ("b" * 70) + "\n" + ("c" * 30)
    limit = 80

    chunks = split_message(text, limit=limit)

    assert "".join(chunks) == text
    assert all(0 < len(chunk) <= limit for chunk in chunks)


def test_split_does_not_create_empty_fragment_for_trailing_newline() -> None:
    text = "a" * 10 + "\n" + "b" * 10 + "\n"

    chunks = split_message(text, limit=10)

    assert "".join(chunks) == text
    assert all(chunk for chunk in chunks)


# ---------------------------------------------------------------------------
# send_message: fragmentado
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_long_text_is_sent_in_ordered_fragments() -> None:
    factory, client = _client_factory()
    text = "x" * 2500

    with patch(ASYNC_CLIENT, factory):
        await DiscordService().send_message(FULL_WEBHOOK, text)

    assert client.post.await_count == 2
    contents = [
        call.kwargs["json"]["content"] for call in client.post.await_args_list
    ]
    assert contents == ["x" * 1900, "x" * 600]
    assert "".join(contents) == text
    assert all(
        call.kwargs["json"]["username"] == "Kardex"
        for call in client.post.await_args_list
    )
    assert all(
        call.args[0] == FULL_WEBHOOK for call in client.post.await_args_list
    )


@pytest.mark.asyncio
async def test_fragmented_send_continues_after_non_success_status() -> None:
    """Un status inválido no interrumpe el resto de fragmentos (fail-safe)."""
    factory, client = _client_factory(500)
    text = "x" * 2500

    with patch(ASYNC_CLIENT, factory):
        await DiscordService().send_message(FULL_WEBHOOK, text)

    assert client.post.await_count == 2
