from dataclasses import dataclass
from typing import Literal

from kardex.core.policies.inventory.purchase_entry_pricing_policy import (
    PurchaseEntryLineCalculation,
    PurchaseEntryPricingPolicy,
    PurchaseEntryTotalsCalculation,
    cost_decimal_to_cents,
    normalize_cost_decimal,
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
    5: "salePrice5",
    6: "salePrice6",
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


def _normalize_unit_factor(value: int | None) -> int:
    return max(int(value or 1), 1)


def resolve_unit_metadata(
    product: ProductInDb,
    conversion_factor: int,
) -> PurchaseEntryUnitMetadata:
    """Deriva las unidades del snapshot desde el producto, no del cliente.

    - `unitName` sale del `conversionFactor` ya validado (unidad base o el
      `extraUnit` cuyo factor coincide). El string que envíe el cliente se
      ignora a propósito para evitar snapshots con cantidades base rotuladas
      como una unidad superior.
    - `priceUnitName` sale del `extraUnit` cuyo factor coincide con
      `product.priceUnitFactor`; con factor 1 (o sin coincidencia) usa la
      unidad base.
    - `standardUnitName`/`standardUnitFactor` conservan el contrato actual: son
      la unidad por defecto del producto (`defaultUnitIndex`), que puede ser
      distinta de la unidad de precio.
    """

    safe_factor = _normalize_unit_factor(conversion_factor)
    extra_units = [
        (_normalize_unit_factor(unit.conversionFactor), unit.name)
        for unit in product.extraUnits
    ]
    allowed_factors = {1}
    allowed_factors.update(factor for factor, _ in extra_units)
    if safe_factor not in allowed_factors:
        raise InvalidOperation("INVALID_CONVERSION_FACTOR")

    def _name_for_factor(factor: int) -> str | None:
        for extra_factor, name in extra_units:
            if extra_factor == factor:
                return name
        return None

    unit_name = product.unitName
    if safe_factor != 1:
        unit_name = _name_for_factor(safe_factor) or product.unitName

    price_unit_factor = _normalize_unit_factor(product.priceUnitFactor)
    price_unit_name = product.unitName
    if price_unit_factor != 1:
        price_unit_name = (
            _name_for_factor(price_unit_factor) or product.unitName
        )

    standard_name = product.default_unit_name
    standard_factor = _normalize_unit_factor(product.default_unit_factor)

    return PurchaseEntryUnitMetadata(
        unitName=unit_name,
        baseUnitName=product.unitName,
        priceUnitName=price_unit_name,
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
    tax_rate: float = 0.0,
) -> tuple[list[PurchaseEntryItem], PurchaseEntryTotalsCalculation]:
    """Recalcula líneas y totales ignorando cualquier total del cliente.

    `invoice_basis_points`/`additional_basis_points` son los descuentos
    financieros reales; `cost_*_basis_points` deciden cuánto entra al costo de
    inventario cuando `applyGlobalDiscountsToCost` está desactivado.
    """

    tax_bp = to_basis_points(tax_rate)
    built: list[PurchaseEntryItem] = []
    for item in items:
        product = products_map.get(item.productId)
        if product is None:
            raise InvalidOperation("PRODUCT_NOT_FOUND")

        unit = resolve_unit_metadata(product, item.conversionFactor)
        apply_tax = bool(getattr(item, "applyTax", False))
        cost_decimal = normalize_cost_decimal(getattr(item, "costDecimal", None))
        resolved_cost = (
            cost_decimal_to_cents(cost_decimal)
            if cost_decimal is not None
            else item.cost
        )

        line: PurchaseEntryLineCalculation = (
            PurchaseEntryPricingPolicy.calculate_line(
                cost=resolved_cost,
                quantity=item.quantity,
                bonus_quantity=item.bonusQuantity,
                price_unit_factor=product.priceUnitFactor,
                discount_type=item.discountType,
                discount_value=item.discountValue,
                invoice_basis_points=cost_invoice_basis_points,
                additional_basis_points=cost_additional_basis_points,
                tax_basis_points=tax_bp if apply_tax else 0,
                cost_decimal=cost_decimal,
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
                cost=resolved_cost,
                costDecimal=cost_decimal,
                discountType=item.discountType,
                discountValue=item.discountValue,
                grossSubtotal=line.grossSubtotal,
                discountAmount=line.discountAmount,
                netLineTotal=line.netLineTotal,
                applyTax=apply_tax,
                taxAmount=line.taxAmount,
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
        apply_tax_flags=[item.applyTax for item in built],
        tax_basis_points=tax_bp,
    )
    return built, totals


def recalculate_purchase_items(
    items: list[PurchaseEntryItem],
    *,
    invoice_basis_points: int,
    additional_basis_points: int,
    cost_invoice_basis_points: int,
    cost_additional_basis_points: int,
    tax_rate: float = 0.0,
) -> tuple[list[PurchaseEntryItem], PurchaseEntryTotalsCalculation]:
    """Recalcula compras ya persistidas sin volver a consultar `Products`."""

    tax_bp = to_basis_points(tax_rate)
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
            tax_basis_points=tax_bp if item.applyTax else 0,
            cost_decimal=item.costDecimal,
        )
        rebuilt.append(
            item.model_copy(
                update={
                    "totalQuantity": line.totalQuantity,
                    "grossSubtotal": line.grossSubtotal,
                    "discountAmount": line.discountAmount,
                    "netLineTotal": line.netLineTotal,
                    "taxAmount": line.taxAmount,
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
        apply_tax_flags=[item.applyTax for item in rebuilt],
        tax_basis_points=tax_bp,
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
