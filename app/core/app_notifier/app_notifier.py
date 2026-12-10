import asyncio
import logging

from typing import Self, Literal
from core.app_notifier.message_formatter import to_standard_markdown
from core.app_notifier.notifier_templates import (
    AdjusmentType,
    adjustment_template,
    daily_report_template,
    executive_report_template,
    shift_closed_template,
    build_test_message_template,
)
from services import DiscordService, MattermostService, TelegramService

from kardex.tools.integration_tool import IntegrationTool
from kardex.repos.v1.daily_summaries import DailySummaryInDb
from kardex.repos.v1.executive_summaries import ExecutiveSummaryInDb
from kardex.repos.v1.shifts import ShiftInDb


logger = logging.getLogger(__name__)

ChannelKind = Literal["report", "adjustment"]
Provider = Literal["telegram", "mattermost", "discord"]


class AppNotifier:
    _instance: Self | None = None

    def __new__(cls) -> Self:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    async def _dispatch(
        self,
        channel_kind: ChannelKind,
        message: str,
        provider: Provider | None = None,
    ) -> None:
        """Envía un mensaje ya construido a los proveedores activos que correspondan."""
        current_integration = await IntegrationTool().get_current_integration()
        pending_sends = []

        telegram = current_integration.telegram
        if provider in (None, "telegram") and telegram.isActive:
            telegram_channel = (
                telegram.reportId
                if channel_kind == "report"
                else telegram.adjustmentId
            )
            if telegram_channel:
                pending_sends.append(
                    TelegramService().send_message(telegram_channel, message)
                )

        mattermost = current_integration.mattermost
        if provider in (None, "mattermost") and mattermost is not None:
            if mattermost.isActive:
                mattermost_channel = (
                    mattermost.reportId
                    if channel_kind == "report"
                    else mattermost.adjustmentId
                )
                if mattermost_channel:
                    pending_sends.append(
                        MattermostService().send_message(
                            mattermost.url,
                            mattermost.botToken,
                            mattermost_channel,
                            to_standard_markdown(message),
                        )
                    )

        discord = current_integration.discord
        if provider in (None, "discord") and discord is not None:
            if discord.isActive:
                discord_channel = (
                    discord.reportWebhookUrl
                    if channel_kind == "report"
                    else discord.adjustmentWebhookUrl
                )
                if discord_channel:
                    pending_sends.append(
                        DiscordService().send_message(
                            discord_channel,
                            to_standard_markdown(message),
                        )
                    )

        if not pending_sends:
            return

        results = await asyncio.gather(*pending_sends, return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                logger.warning(
                    "Fallo al enviar notificación: %s", type(result).__name__
                )

    async def notify_test_message(
        self, provider: Provider = "telegram"
    ) -> None:
        await self._dispatch("report", build_test_message_template(), provider=provider)

    async def notify_adjustments(
        self, branch_name: str, document: str, type: AdjusmentType, author: str
    ) -> None:
        message = adjustment_template(branch_name, document, type, author)
        await self._dispatch("adjustment", message)

    async def notify_daily_report(self, daily_summary: DailySummaryInDb) -> None:
        await self._dispatch("report", daily_report_template(daily_summary))

    async def notify_executive_report(
        self, executive_summary: ExecutiveSummaryInDb
    ) -> None:
        await self._dispatch("report", executive_report_template(executive_summary))

    async def notify_shift_closed(self, shift: ShiftInDb) -> None:
        await self._dispatch("report", shift_closed_template(shift))
