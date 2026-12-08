"""Despacho multi-proveedor de AppNotifier: Telegram original vs Mattermost Markdown."""

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import app.core.app_notifier.app_notifier as app_notifier_module
from app.core.app_notifier.app_notifier import AppNotifier
from kardex.repos.v1.integrations import IntegrationInDb

URL = "https://mattermost.example.com"
TOKEN = "token-mattermost"
DISCORD_REPORT = "https://discord.com/api/webhooks/111/report-token"
DISCORD_ADJUST = "https://discord.com/api/webhooks/222/adjust-token"


def _integration(
    telegram: dict | None = None,
    mattermost: dict | None = None,
    discord: dict | None = None,
) -> IntegrationInDb:
    document: dict = {"id": "Default", "createdAt": 1}
    if telegram is not None:
        document["telegram"] = telegram
    if mattermost is not None:
        document["mattermost"] = mattermost
    if discord is not None:
        document["discord"] = discord
    return IntegrationInDb.model_validate(document)


def _sender() -> MagicMock:
    sender = MagicMock()
    sender.send_message = AsyncMock()
    return sender


def _install(
    monkeypatch: pytest.MonkeyPatch,
    integration: IntegrationInDb,
) -> tuple[MagicMock, MagicMock, MagicMock]:
    telegram = _sender()
    mattermost = _sender()
    discord = _sender()
    get_current = AsyncMock(return_value=integration)
    monkeypatch.setattr(
        app_notifier_module,
        "IntegrationTool",
        lambda: SimpleNamespace(get_current_integration=get_current),
    )
    monkeypatch.setattr(app_notifier_module, "TelegramService", lambda: telegram)
    monkeypatch.setattr(
        app_notifier_module, "MattermostService", lambda: mattermost
    )
    monkeypatch.setattr(app_notifier_module, "DiscordService", lambda: discord)
    return telegram, mattermost, discord


@pytest.mark.asyncio
async def test_only_telegram_active_receives_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"}
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier()._dispatch("report", "Hola *mundo*")

    telegram.send_message.assert_awaited_once_with("tg-report", "Hola *mundo*")
    mattermost.send_message.assert_not_awaited()
    discord.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_only_telegram_active_receives_adjustment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"}
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier()._dispatch("adjustment", "*Ajuste*")

    telegram.send_message.assert_awaited_once_with("tg-adj", "*Ajuste*")
    mattermost.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_only_mattermost_active_receives_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        }
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier()._dispatch("report", "*Reporte*")

    mattermost.send_message.assert_awaited_once_with(
        URL, TOKEN, "mm-report", "**Reporte**"
    )
    telegram.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_only_mattermost_active_receives_adjustment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        }
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier()._dispatch("adjustment", "*Ajuste*")

    mattermost.send_message.assert_awaited_once_with(
        URL, TOKEN, "mm-adj", "**Ajuste**"
    )
    telegram.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_both_active_receive_telegram_original_and_mattermost_converted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"},
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        },
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier()._dispatch("report", "*Reporte Diario*")

    telegram.send_message.assert_awaited_once_with(
        "tg-report", "*Reporte Diario*"
    )
    mattermost.send_message.assert_awaited_once_with(
        URL, TOKEN, "mm-report", "**Reporte Diario**"
    )


@pytest.mark.asyncio
async def test_none_active_sends_to_nobody(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": False, "reportId": "tg-report"},
        mattermost={
            "isActive": False,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
        },
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier()._dispatch("report", "Hola")

    telegram.send_message.assert_not_awaited()
    mattermost.send_message.assert_not_awaited()
    discord.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_provider_without_channel_id_is_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "", "adjustmentId": ""},
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "",
            "adjustmentId": "",
        },
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier()._dispatch("report", "Hola")

    telegram.send_message.assert_not_awaited()
    mattermost.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_provider_without_channel_does_not_block_the_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "", "adjustmentId": ""},
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        },
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier()._dispatch("report", "Hola")

    telegram.send_message.assert_not_awaited()
    mattermost.send_message.assert_awaited_once_with(
        URL, TOKEN, "mm-report", "Hola"
    )


@pytest.mark.asyncio
async def test_notify_test_message_telegram_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"},
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        },
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier().notify_test_message("telegram")

    telegram.send_message.assert_awaited_once()
    assert telegram.send_message.await_args.args[0] == "tg-report"
    mattermost.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_notify_test_message_mattermost_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"},
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        },
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier().notify_test_message("mattermost")

    mattermost.send_message.assert_awaited_once()
    assert mattermost.send_message.await_args.args[2] == "mm-report"
    telegram.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_telegram_exception_does_not_block_mattermost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"},
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        },
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)
    telegram.send_message.side_effect = RuntimeError("telegram caido")

    await AppNotifier()._dispatch("report", "Hola")

    mattermost.send_message.assert_awaited_once_with(
        URL, TOKEN, "mm-report", "Hola"
    )


@pytest.mark.asyncio
async def test_exception_is_logged_without_leaking_token(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"},
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        },
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)
    telegram.send_message.side_effect = RuntimeError(f"fallo con token {TOKEN}")

    await AppNotifier()._dispatch("report", "Hola")

    mattermost.send_message.assert_awaited_once_with(
        URL, TOKEN, "mm-report", "Hola"
    )
    assert "Fallo al enviar notificación" in caplog.text
    assert "RuntimeError" in caplog.text
    assert TOKEN not in caplog.text


@pytest.mark.asyncio
async def test_mattermost_exception_does_not_block_telegram(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"},
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        },
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)
    mattermost.send_message.side_effect = RuntimeError("mattermost caido")

    await AppNotifier()._dispatch("report", "Hola")

    telegram.send_message.assert_awaited_once_with("tg-report", "Hola")


@pytest.mark.asyncio
async def test_notify_adjustments_uses_adjustment_channels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"},
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        },
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier().notify_adjustments(
        branch_name="Central",
        document="DOC-1",
        type="in",
        author="Juan",
    )

    assert telegram.send_message.await_args.args[0] == "tg-adj"
    assert mattermost.send_message.await_args.args[2] == "mm-adj"
    assert "*Ajuste de Inventario*" in telegram.send_message.await_args.args[1]
    assert "**Ajuste de Inventario**" in mattermost.send_message.await_args.args[3]


def _daily_summary() -> MagicMock:
    summary = MagicMock()
    summary.dateId = "2026-01-05"
    summary.total = 1_000_000
    summary.totalCost = 400_000
    summary.cashSales = 600_000
    summary.creditSales = 400_000
    summary.totalInvoices = 8
    summary.totalReceiptCash = 100_000
    summary.totalReceiptDevolutions = 20_000
    summary.totalOwed = 50_000
    return summary


@pytest.mark.asyncio
async def test_notify_daily_report_uses_report_channel_and_converted_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"},
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        },
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier().notify_daily_report(_daily_summary())

    assert telegram.send_message.await_args.args[0] == "tg-report"
    assert mattermost.send_message.await_args.args[2] == "mm-report"
    assert "*Reporte Diario*" in telegram.send_message.await_args.args[1]
    assert "**Reporte Diario**" in mattermost.send_message.await_args.args[3]


def _executive_summary() -> MagicMock:
    summary = MagicMock()
    summary.type = "weekly"
    summary.startDate = 1_767_225_600_000
    summary.endDate = 1_767_830_400_000
    summary.inventoryTotalCost = 900_000
    summary.totalPendingInvoices = 300_000
    summary.totalInvoices = 12
    summary.salesTotal = 2_000_000
    summary.cashSales = 1_200_000
    summary.creditSales = 800_000
    summary.salesTotalCost = 700_000
    summary.totalReceiptCash = 250_000
    summary.totalReceiptDevolutions = 30_000
    summary.expensesTotal = 150_000
    summary.expensesPaid = 100_000
    return summary


@pytest.mark.asyncio
async def test_notify_executive_report_uses_report_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        }
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier().notify_executive_report(_executive_summary())

    mattermost.send_message.assert_awaited_once()
    assert mattermost.send_message.await_args.args[2] == "mm-report"
    assert "**Reporte Semanal 📄**" in mattermost.send_message.await_args.args[3]
    telegram.send_message.assert_not_awaited()


# ---------------------------------------------------------------------------
# Discord
# ---------------------------------------------------------------------------


def _discord_active() -> dict:
    return {
        "isActive": True,
        "reportWebhookUrl": DISCORD_REPORT,
        "adjustmentWebhookUrl": DISCORD_ADJUST,
    }


@pytest.mark.asyncio
async def test_only_discord_active_receives_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(discord=_discord_active())
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier()._dispatch("report", "*Reporte Diario*")

    discord.send_message.assert_awaited_once_with(
        DISCORD_REPORT, "**Reporte Diario**"
    )
    telegram.send_message.assert_not_awaited()
    mattermost.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_only_discord_active_receives_adjustment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(discord=_discord_active())
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier()._dispatch("adjustment", "*Ajuste*")

    discord.send_message.assert_awaited_once_with(
        DISCORD_ADJUST, "**Ajuste**"
    )
    telegram.send_message.assert_not_awaited()
    mattermost.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_all_three_active_receive_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"},
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        },
        discord=_discord_active(),
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier()._dispatch("report", "*Reporte*")

    telegram.send_message.assert_awaited_once_with("tg-report", "*Reporte*")
    mattermost.send_message.assert_awaited_once_with(
        URL, TOKEN, "mm-report", "**Reporte**"
    )
    discord.send_message.assert_awaited_once_with(DISCORD_REPORT, "**Reporte**")


@pytest.mark.asyncio
async def test_telegram_keeps_original_text_while_others_are_converted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"},
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        },
        discord=_discord_active(),
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier()._dispatch("report", "*Linea uno*\ny *linea dos*")

    assert telegram.send_message.await_args.args[1] == "*Linea uno*\ny *linea dos*"
    assert mattermost.send_message.await_args.args[3] == (
        "**Linea uno**\ny **linea dos**"
    )
    assert discord.send_message.await_args.args[1] == (
        "**Linea uno**\ny **linea dos**"
    )


@pytest.mark.asyncio
async def test_discord_without_webhook_for_channel_is_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"},
        discord={
            "isActive": True,
            "reportWebhookUrl": "",
            "adjustmentWebhookUrl": "",
        },
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier()._dispatch("report", "Hola")

    discord.send_message.assert_not_awaited()
    telegram.send_message.assert_awaited_once_with("tg-report", "Hola")


@pytest.mark.asyncio
async def test_discord_active_with_only_adjustment_webhook_skips_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        discord={
            "isActive": True,
            "reportWebhookUrl": "",
            "adjustmentWebhookUrl": DISCORD_ADJUST,
        }
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier()._dispatch("report", "Hola")

    discord.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_notify_test_message_discord_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"},
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        },
        discord=_discord_active(),
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)

    await AppNotifier().notify_test_message("discord")

    discord.send_message.assert_awaited_once()
    assert discord.send_message.await_args.args[0] == DISCORD_REPORT
    telegram.send_message.assert_not_awaited()
    mattermost.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_discord_exception_does_not_block_telegram_and_mattermost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"},
        mattermost={
            "isActive": True,
            "url": URL,
            "botToken": TOKEN,
            "reportId": "mm-report",
            "adjustmentId": "mm-adj",
        },
        discord=_discord_active(),
    )
    telegram, mattermost, discord = _install(monkeypatch, integration)
    discord.send_message.side_effect = RuntimeError("discord caido")

    await AppNotifier()._dispatch("report", "Hola")

    telegram.send_message.assert_awaited_once_with("tg-report", "Hola")
    mattermost.send_message.assert_awaited_once_with(
        URL, TOKEN, "mm-report", "Hola"
    )


@pytest.mark.asyncio
async def test_discord_exception_logs_without_webhook(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    integration = _integration(
        telegram={"isActive": True, "reportId": "tg-report", "adjustmentId": "tg-adj"},
        discord=_discord_active(),
    )
    telegram, _, discord = _install(monkeypatch, integration)
    discord.send_message.side_effect = RuntimeError(f"fallo {DISCORD_REPORT}")

    await AppNotifier()._dispatch("report", "Hola")

    assert "Fallo al enviar notificación" in caplog.text
    assert "RuntimeError" in caplog.text
    assert DISCORD_REPORT not in caplog.text
    assert "report-token" not in caplog.text
    assert "adjust-token" not in caplog.text
    telegram.send_message.assert_awaited_once_with("tg-report", "Hola")
