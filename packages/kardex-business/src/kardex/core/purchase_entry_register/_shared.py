from dataclasses import dataclass
from typing import Literal

from kardex.core.policies.inventory.purchase_entry_pricing_policy import (
    PurchaseEntryLineCalculation,
    PurchaseEntryPricingPolicy,
    PurchaseEntryTotalsCalculation,
    to_basis_points,
)
from kardex.repos.v1.common.models import UserInfo
from kardex.repos.v1.expenses.models.expense_model import (
    CreateExpense,
    ExpensePayment,
)
from kardex.repos.v1.products.models.product_model import ProductInDb
from kardex.repos.v1.purchase_entries.models.purchase_entry_model import (
    CreatePurchaseEntryItem,
    PurchaseEntryItem,
)
from kardex.repos.v1.suppliers.models.supplier_model import SupplierInDb
from kardex.tools import InvalidOperation, TimeTools, UuidTool

SALE_PRICE_FIELDS: dict[int, str] = {
    1: "salePrice",
    2: "salePrice2",
    3: "salePrice3",
    4: "salePrice4",
}


@dataclass(frozen=True)
class PurchaseEntryUnitMetadata:
    unitName: str
    baseUnitName: str
    priceUnitName: str
    standardUnitName: str
    standardUnitFactor: int


def normalize_supplier_doc_number(value: str | None) -> str:
    return (value or "").strip()


def resolve_unit_metadata(
    product: ProductInDb,
    conversion_factor: int,
    requested_unit_name: str | None,
) -> PurchaseEntryUnitMetadata:
    safe_factor = max(int(conversion_factor or 1), 1)
    allowed_factors = {1}
    allowed_factors.update(
        max(int(unit.conversionFactor or 1), 1) for unit in product.extraUnits
    )
    if safe_factor not in allowed_factors:
        raise InvalidOperation("INVALID_CONVERSION_FACTOR")

    resolved_name = product.unitName
    if safe_factor != 1:
        for unit in product.extraUnits:
            if max(int(unit.conversionFactor or 1), 1) == safe_factor:
                resolved_name = unit.name
                break

    selected_name = (requested_unit_name or "").strip() or resolved_name
    standard_name = product.default_unit_name
    standard_factor = max(int(product.default_unit_factor or 1), 1)

    return PurchaseEntryUnitMetadata(
        unitName=selected_name,
        baseUnitName=product.unitName,
        priceUnitName=standard_name,
        standardUnitName=standard_name,
        standardUnitFactor=standard_factor,
    )


def build_purchase_items(
    items: list[CreatePurchaseEntryItem] | list[PurchaseEntryItem],
    products_map: dict[str, ProductInDb],
    *,
    invoice_basis_points: int,
    additional_basis_points: int,
    cost_invoice_basis_points: int,
    cost_additional_basis_points: int,
) -> tuple[list[PurchaseEntryItem], PurchaseEntryTotalsCalculation]:
    """Recalcula líneas y totales ignorando cualquier total del cliente.

    `invoice_basis_points`/`additional_basis_points` son los descuentos
    financieros reales; `cost_*_basis_points` deciden cuánto entra al costo de
    inventario cuando `applyGlobalDiscountsToCost` está desactivado.
    """

    built: list[PurchaseEntryItem] = []
    for item in items:
        product = products_map.get(item.productId)
        if product is None:
            raise InvalidOperation("PRODUCT_NOT_FOUND")

        unit = resolve_unit_metadata(
            product,
            item.conversionFactor,
            getattr(item, "unitName", None),
        )

        line: PurchaseEntryLineCalculation = (
            PurchaseEntryPricingPolicy.calculate_line(
                cost=item.cost,
                quantity=item.quantity,
                bonus_quantity=item.bonusQuantity,
                price_unit_factor=product.priceUnitFactor,
                discount_type=item.discountType,
                discount_value=item.discountValue,
                invoice_basis_points=cost_invoice_basis_points,
                additional_basis_points=cost_additional_basis_points,
            )
        )

        built.append(
            PurchaseEntryItem(
                productId=item.productId,
                productName=product.name,
                code=product.code or None,
                brandName=product.brandName or None,
                imageUrl=product.image or None,
                unitName=unit.unitName,
                baseUnitName=unit.baseUnitName,
                priceUnitName=unit.priceUnitName,
                conversionFactor=max(int(item.conversionFactor or 1), 1),
                priceUnitFactor=max(int(product.priceUnitFactor or 1), 1),
                standardUnitName=unit.standardUnitName,
                standardUnitFactor=unit.standardUnitFactor,
                quantity=item.quantity,
                bonusQuantity=item.bonusQuantity,
                totalQuantity=line.totalQuantity,
                cost=item.cost,
                discountType=item.discountType,
                discountValue=item.discountValue,
                grossSubtotal=line.grossSubtotal,
                discountAmount=line.discountAmount,
                netLineTotal=line.netLineTotal,
                finalLineTotal=line.finalLineTotal,
                effectiveBaseUnitCost=line.effectiveBaseUnitCost,
                effectivePriceUnitCost=line.effectivePriceUnitCost,
                selectedPriceLevel=item.selectedPriceLevel,
                previousSalePrice=getattr(item, "previousSalePrice", 0),
                updatedSalePrice=item.updatedSalePrice,
                expirationDate=item.expirationDate,
            )
        )

    totals = PurchaseEntryPricingPolicy.calculate_totals(
        [item.netLineTotal for item in built],
        invoice_basis_points=invoice_basis_points,
        additional_basis_points=additional_basis_points,
    )
    return built, totals


def recalculate_purchase_items(
    items: list[PurchaseEntryItem],
    *,
    invoice_basis_points: int,
    additional_basis_points: int,
    cost_invoice_basis_points: int,
    cost_additional_basis_points: int,
) -> tuple[list[PurchaseEntryItem], PurchaseEntryTotalsCalculation]:
    """Recalcula compras ya persistidas sin volver a consultar `Products`."""

    rebuilt: list[PurchaseEntryItem] = []
    for item in items:
        line = PurchaseEntryPricingPolicy.calculate_line(
            cost=item.cost,
            quantity=item.quantity,
            bonus_quantity=item.bonusQuantity,
            price_unit_factor=item.priceUnitFactor,
            discount_type=item.discountType,
            discount_value=item.discountValue,
            invoice_basis_points=cost_invoice_basis_points,
            additional_basis_points=cost_additional_basis_points,
        )
        rebuilt.append(
            item.model_copy(
                update={
                    "totalQuantity": line.totalQuantity,
                    "grossSubtotal": line.grossSubtotal,
                    "discountAmount": line.discountAmount,
                    "netLineTotal": line.netLineTotal,
                    "finalLineTotal": line.finalLineTotal,
                    "effectiveBaseUnitCost": line.effectiveBaseUnitCost,
                    "effectivePriceUnitCost": line.effectivePriceUnitCost,
                }
            )
        )

    totals = PurchaseEntryPricingPolicy.calculate_totals(
        [item.netLineTotal for item in rebuilt],
        invoice_basis_points=invoice_basis_points,
        additional_basis_points=additional_basis_points,
    )
    return rebuilt, totals


def resolve_discount_basis_points(
    invoice_discount_percent: float,
    additional_discount_percent: float,
    *,
    allows_invoice_discount: bool,
    allows_additional_discount: bool,
) -> tuple[int, int]:
    invoice_bp = (
        to_basis_points(invoice_discount_percent)
        if allows_invoice_discount
        else 0
    )
    additional_bp = (
        to_basis_points(additional_discount_percent)
        if allows_additional_discount
        else 0
    )
    return invoice_bp, additional_bp


def build_purchase_entry_expense(
    *,
    doc_number: str,
    supplier: SupplierInDb,
    branch_id: str,
    doc_date: int,
    total: int,
    payment_type: Literal["cash", "credit"],
    supplier_doc_number: str,
    observations: str,
    created_by: UserInfo,
) -> CreateExpense:
    if total <= 0:
        raise InvalidOperation("PURCHASE_TOTAL_MUST_BE_POSITIVE_FOR_EXPENSE")

    now = TimeTools.get_now_in_milliseconds()

    description_parts = [f"Compra {doc_number}"]
    if supplier_doc_number:
        description_parts.append(f"Factura proveedor: {supplier_doc_number}")
    if observations.strip():
        description_parts.append(observations.strip())

    payments: list[ExpensePayment] = []
    status: Literal["paid", "open"] = "open"
    amount_paid = 0
    paid_at: int | None = None
    expiration_date: int | None = None

    if payment_type == "cash":
        status = "paid"
        amount_paid = total
        paid_at = doc_date
        payments.append(
            ExpensePayment(
                id=UuidTool.generate_uuid(),
                amount=total,
                paymentMethod="cash",
                paidAt=doc_date,
                createdBy=created_by,
                createdAt=now,
            )
        )
    elif supplier.creditDays > 0:
        expiration_date = doc_date + supplier.creditDays * TimeTools.ms_day

    return CreateExpense(
        type="supplier",
        branchId=branch_id,
        docNumber="",
        amount=total,
        category="Compra a Proveedor",
        description=" - ".join(description_parts),
        date=doc_date,
        dateId=TimeTools.timestamp_to_date_id(doc_date),
        amountPaid=amount_paid,
        payments=payments,
        supplierId=supplier.id,
        supplierName=supplier.name,
        status=status,
        isActive=True,
        expirationDate=expiration_date,
        createdBy=created_by,
        paidAt=paid_at,
        shiftId=None,
    )
