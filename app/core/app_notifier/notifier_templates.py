from datetime import datetime
from typing import Literal

from kardex.repos.v1.daily_summaries import DailySummaryInDb
from kardex.repos.v1.executive_summaries import ExecutiveSummaryInDb
from kardex.repos.v1.shifts import ShiftInDb

AdjusmentType = Literal["in", "out"]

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


def _money(cents: int) -> str:
    return f"{(cents / 100):,.2f}"


def _format_timestamp(timestamp_ms: int) -> str:
    dt = datetime.fromtimestamp(timestamp_ms / 1000)
    return f"{dt.day} {month_es[dt.month]} {dt.year} {dt.strftime('%H:%M')}"


def build_test_message_template() -> str:
    return """Hola 👋, soy un bot 🤖
mi deber es enviarte mensajes, darte informacion y alertas
sera un placer trabajar contigo.
"""


def adjustment_template(
    branch_name: str,
    document: str,
    adjust_type: AdjusmentType,
    author: str,
) -> str:
    adjust_type_label: str
    match adjust_type:
        case "in":
            adjust_type_label = "Entrada ↙️"
        case "out":
            adjust_type_label = "Salida ↗️"

    return (
        f"⚠️ *Ajuste de Inventario* ⚠️\n\n"
        f"📦 *{branch_name}* \n"
        f"📄 documento: *{document}*\n"
        f"tipo: *{adjust_type_label}*\n"
        f"Autor: *{author}*"
    )


def daily_report_template(daily_summary: DailySummaryInDb) -> str:
    utility = daily_summary.total - daily_summary.totalCost
    ingreso_caja = daily_summary.cashSales + daily_summary.totalReceiptCash

    datetime_obj = datetime.strptime(daily_summary.dateId, "%Y-%m-%d")
    formatted_datetime = (
        f"{datetime_obj.day} {month_es[datetime_obj.month]} {datetime_obj.year}"
    )

    return f"""📊 *Reporte Diario* 📊
Resultados para {formatted_datetime}

📝 Facturas: {daily_summary.totalInvoices}
💲 Ventas Totales: {_money(daily_summary.total)}
  ├ Contado: {_money(daily_summary.cashSales)}
  └ Crédito: {_money(daily_summary.creditSales)}
📈 Costo de Ventas: {_money(daily_summary.totalCost)}
-----------------------------------------------
💰 Utilidad Bruta: {_money(utility)}

📥 *RECAUDACIÓN DETALLADA* 📥
💵 Ingresos a Caja: {_money(ingreso_caja)}
  ├ Contado: {_money(daily_summary.cashSales)}
  └ Abonos: {_money(daily_summary.totalReceiptCash)}

🔙 Devoluciones: {_money(daily_summary.totalReceiptDevolutions)}

⚠️ Nuevas Cuentas por Cobrar: {_money(daily_summary.totalOwed)}
"""


def executive_report_template(executive_summary: ExecutiveSummaryInDb) -> str:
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
    date_range = (
        f"{start_date.day}/{month_es[start_date.month]} - "
        f"{end_date.day}/{month_es[end_date.month]}"
    )

    utility = executive_summary.salesTotal - executive_summary.salesTotalCost
    ingreso_caja = executive_summary.cashSales + executive_summary.totalReceiptCash
    expenses_owed = executive_summary.expensesTotal - executive_summary.expensesPaid

    return f"""*Reporte {title_type}*
Periodo: {date_range}

📦 Inventario: {_money(executive_summary.inventoryTotalCost)}
⚠️ Cuentas por Cobrar: {_money(executive_summary.totalPendingInvoices)}

📝 Facturas: {executive_summary.totalInvoices}
💲 Ventas Totales: {_money(executive_summary.salesTotal)}
  ├ Contado: {_money(executive_summary.cashSales)}
  └ Crédito: {_money(executive_summary.creditSales)}
📈 Costo de Ventas: {_money(executive_summary.salesTotalCost)}
---------------------------------------------
💰 Utilidad Bruta: {_money(utility)}

📥 *RECAUDACIÓN DETALLADA* 📥
💵 Ingresos a Caja: {_money(ingreso_caja)}
  ├ Contado: {_money(executive_summary.cashSales)}
  └ Abonos: {_money(executive_summary.totalReceiptCash)}

🔙 Devoluciones: {_money(executive_summary.totalReceiptDevolutions)}

💸 *EGRESOS POR GASTOS* 💸
💵 Gastos Totales: {_money(executive_summary.expensesTotal)}
  ├ Pagado: {_money(executive_summary.expensesPaid)}
  └ Pendiente (Por Pagar): {_money(expenses_owed)}
"""


def shift_closed_template(shift: ShiftInDb) -> str:
    branch_label = shift.branchName or shift.branchId
    doc_label = shift.docNumber or shift.id
    closed_by_name = shift.closedBy.name if shift.closedBy is not None else "—"
    opened_str = _format_timestamp(shift.openedAt)
    closed_str = (
        _format_timestamp(shift.closedAt) if shift.closedAt is not None else "—"
    )

    if shift.cashDifference == 0:
        diff_label = "0.00 (Cuadrado ✅)"
    elif shift.cashDifference > 0:
        diff_label = f"+{_money(shift.cashDifference)} (Sobrante)"
    else:
        diff_label = f"-{_money(abs(shift.cashDifference))} (Faltante ⚠️)"

    lines = [
        f"🔐 *Cierre de Turno* ({doc_label})",
        f"📦 Sucursal: *{branch_label}*",
        f"👤 Abierto por: {shift.openedBy.name} ({opened_str})",
        f"👤 Cerrado por: {closed_by_name} ({closed_str})",
        "",
        f"📝 Facturas ({shift.invoiceCount}): {_money(shift.invoiceTotal)}",
        f"  ├ Contado: {_money(shift.invoiceCashSalesTotal)}",
        f"  │  ├ Efectivo: {_money(shift.invoiceCashTotal)}",
        f"  │  ├ Transferencia: {_money(shift.invoiceTransferTotal)}",
        f"  │  ├ Tarjeta: {_money(shift.invoiceCardTotal)}",
        f"  │  └ Otros: {_money(shift.invoiceOtherTotal)}",
        f"  └ Crédito: {_money(shift.invoiceCreditTotal)}",
        "",
        f"🧾 Recibos / Abonos ({shift.receiptCount}): {_money(shift.receiptTotal)}",
        f"  ├ Efectivo: {_money(shift.receiptCashTotal)}",
        f"  ├ Transferencia: {_money(shift.receiptTransferTotal)}",
        f"  ├ Tarjeta: {_money(shift.receiptCardTotal)}",
        f"  └ Otros: {_money(shift.receiptOtherTotal)}",
        "",
        "💵 *MOVIMIENTOS DE CAJA* 💵",
        f"  ├ Fondo inicial: {_money(shift.initialCash)}",
        f"  ├ Ingresos: {_money(shift.cashInTotal)}",
        f"  ├ Egresos: {_money(shift.cashOutTotal)}",
        f"  ├ Devoluciones ({shift.devolutionCount}): {_money(shift.devolutionTotal)}",
        f"  └ Notas de Crédito ({shift.creditNoteCount}): {_money(shift.creditNoteTotal)}",
        "",
        "🧮 *ARQUEO Y TOTALES* 🧮",
        f"  ├ Efectivo esperado: {_money(shift.expectedCash)}",
        f"  ├ Efectivo contado: {_money(shift.countedCash)}",
        f"  ├ Diferencia: *{diff_label}*",
        f"  ├ Total transferencias: {_money(shift.totalTransfers)}",
        f"  └ Tarjetas y otros: {_money(shift.totalCardsAndOthers)}",
        "-----------------------------------------------",
        f"💰 *Total General del Turno:* *{_money(shift.grandTotal)}*",
    ]

    if shift.closingNotes.strip():
        lines.extend(["", f"🗒️ Notas: {shift.closingNotes.strip()}"])

    return "\n".join(lines) + "\n"
