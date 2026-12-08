import asyncio
import logging
from datetime import datetime

from typing import Self, Literal
from core.app_notifier.message_formatter import to_standard_markdown
from services import DiscordService, MattermostService, TelegramService

from kardex.tools.integration_tool import IntegrationTool
from kardex.repos.v1.daily_summaries import DailySummaryInDb
from kardex.repos.v1.executive_summaries import ExecutiveSummaryInDb


logger = logging.getLogger(__name__)

AdjusmentType = Literal["in", "out"]
ChannelKind = Literal["report", "adjustment"]
Provider = Literal["telegram", "mattermost", "discord"]

month_es = {
    1: "enero",
    2: "febrero",
    3: "marzo",
    4: "abril",
    5: "mayo",
    6: "junio",
    7: "julio",
    8: "agosto",
    9: "septiembre",
    10: "octubre",
    11: "noviembre",
    12: "diciembre",
}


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
        message = """Hola 👋, soy un bot 🤖
mi deber es enviarte mensajes, darte informacion y alertas
sera un placer trabajar contigo.
"""

        await self._dispatch("report", message, provider=provider)

    async def notify_adjustments(
        self, branch_name: str, document: str, type: AdjusmentType, author: str
    ) -> None:
        adjust_type_label: str

        match type:
            case "in":
                adjust_type_label = "Entrada ↙️"
            case "out":
                adjust_type_label = "Salida ↗️"

        message = f"⚠️ *Ajuste de Inventario* ⚠️\n\n📦 *{branch_name}* \n📄 documento: *{document}*\ntipo: *{adjust_type_label}*\nAutor: *{author}*"
        await self._dispatch("adjustment", message)

    async def notify_daily_report(self, daily_summary: DailySummaryInDb) -> None:
        utility = daily_summary.total - daily_summary.totalCost
        ingreso_caja = daily_summary.cashSales + daily_summary.totalReceiptCash

        datetime_obj = datetime.strptime(daily_summary.dateId, "%Y-%m-%d")

        formatted_datetime = (
            f"{datetime_obj.day} {month_es[datetime_obj.month]} {datetime_obj.year}"
        )

        message = f"""📊 *Reporte Diario* 📊
Resultados para {formatted_datetime}

📝 Facturas: {daily_summary.totalInvoices}
💲 Ventas Totales: {(daily_summary.total / 100):,.2f}
  ├ Contado: {(daily_summary.cashSales / 100):,.2f}
  └ Crédito: {(daily_summary.creditSales / 100):,.2f}
📈 Costo de Ventas: {(daily_summary.totalCost / 100):,.2f}
-----------------------------------------------
💰 Utilidad Bruta: {(utility / 100):,.2f}

📥 *RECAUDACIÓN DETALLADA* 📥
💵 Ingresos a Caja: {(ingreso_caja / 100):,.2f}
  ├ Contado: {(daily_summary.cashSales / 100):,.2f}
  └ Abonos: {(daily_summary.totalReceiptCash / 100):,.2f}

🔙 Devoluciones: {(daily_summary.totalReceiptDevolutions / 100):,.2f}

⚠️ Nuevas Cuentas por Cobrar: {(daily_summary.totalOwed / 100):,.2f}
"""

        await self._dispatch("report", message)

    async def notify_executive_report(
        self, executive_summary: ExecutiveSummaryInDb
    ) -> None:
        title_type: str

        match executive_summary.type:
            case "weekly":
                title_type = "Semanal 📄"
            case "monthly":
                title_type = "Mensual 📅"
            case "yearly":
                title_type = "Anual ⭐"
            case "custom":
                title_type = "Personalizado"

        start_date = datetime.fromtimestamp(executive_summary.startDate / 1000)
        end_date = datetime.fromtimestamp(executive_summary.endDate / 1000)

        date_range = f"{start_date.day}/{month_es[start_date.month]} - {end_date.day}/{month_es[end_date.month]}"

        utility = executive_summary.salesTotal - executive_summary.salesTotalCost
        ingreso_caja = executive_summary.cashSales + executive_summary.totalReceiptCash
        expenses_owed = executive_summary.expensesTotal - executive_summary.expensesPaid

        message = f"""*Reporte {title_type}*
Periodo: {date_range}

📦 Inventario: {(executive_summary.inventoryTotalCost / 100):,.2f}
⚠️ Cuentas por Cobrar: {(executive_summary.totalPendingInvoices / 100):,.2f}

📝 Facturas: {executive_summary.totalInvoices}
💲 Ventas Totales: {(executive_summary.salesTotal / 100):,.2f}
  ├ Contado: {(executive_summary.cashSales / 100):,.2f}
  └ Crédito: {(executive_summary.creditSales / 100):,.2f}
📈 Costo de Ventas: {(executive_summary.salesTotalCost / 100):,.2f}
---------------------------------------------
💰 Utilidad Bruta: {(utility / 100):,.2f}

📥 *RECAUDACIÓN DETALLADA* 📥
💵 Ingresos a Caja: {(ingreso_caja / 100):,.2f}
  ├ Contado: {(executive_summary.cashSales / 100):,.2f}
  └ Abonos: {(executive_summary.totalReceiptCash / 100):,.2f}

🔙 Devoluciones: {(executive_summary.totalReceiptDevolutions / 100):,.2f}

💸 *EGRESOS POR GASTOS* 💸
💵 Gastos Totales: {(executive_summary.expensesTotal / 100):,.2f}
  ├ Pagado: {(executive_summary.expensesPaid / 100):,.2f}
  └ Pendiente (Por Pagar): {(expenses_owed / 100):,.2f}
"""

        await self._dispatch("report", message)
