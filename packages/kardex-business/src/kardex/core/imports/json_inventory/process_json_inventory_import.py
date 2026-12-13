from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from kardex.core.counter_manager.counter_manager import CounterManager
from kardex.core.inventory import calculate_line_amount
from kardex.core.policies.products import MAX_CHILDREN_PER_PARENT, ProductVariantPolicy
from kardex.repos.v1.branches import BranchInDb, BranchesDataSource, BranchesRepository
from kardex.repos.v1.common.filter_params import ProductFilterParams
from kardex.repos.v1.product_accounts.models.product_account_model import (
    ProductAccountInDb,
)
from kardex.repos.v1.product_sale_profiles.models.product_sale_profile_model import (
    ProductSaleProfileInDb,
)
from kardex.repos.v1.product_stats.models.product_stat_model import CreateProductStat
from kardex.repos.v1.product_transactions.models.product_transaction_model import (
    ProductTransactionInDb,
)
from kardex.repos.v1.products import (
    ProductInDb,
    ProductInDbInBranch,
    ProductsDataSource,
    ProductsRepository,
)
from kardex.services import MongoService
from kardex.services.mongo_collections.v1 import (
    ProductAccountsCollection,
    ProductSaleProfilesCollection,
    ProductsCollection,
    ProductStatsCollection,
    ProductTransactionsCollection,
)
from kardex.tools import BranchNotFound, InvalidOperation, TimeTools, UuidTool
from kardex.tools.branches_tool import BranchesTool
from kardex.tools.search_tools import generate_prefixes

from .model.json_inventory_import import (
    JsonInventoryDocument,
    JsonInventoryPrices,
    JsonInventoryProduct,
    JsonInventoryVariant,
)


@dataclass
class JsonInventoryValidationError:
    index: int
    field: str | None
    message: str


@dataclass
class JsonInventoryValidationSummary:
    is_valid: bool
    total_products: int
    simple_count: int
    parent_count: int
    variant_count: int
    total_stock: int
    total_cost_value: int
    total_price_value: int
    errors: list[JsonInventoryValidationError] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class JsonInventoryImportResult:
    imported_count: int
    simple_count: int
    parent_count: int
    variant_count: int


def _normalize_code(value: str) -> str:
    return value.strip().upper()


def validate_json_inventory_document(
    doc: JsonInventoryDocument,
) -> JsonInventoryValidationSummary:
    """Valida estructura, reglas de variantes y calcula totales de un JSON de inventario."""
    errors: list[JsonInventoryValidationError] = []
    warnings: list[str] = []
    simple_count = 0
    parent_count = 0
    variant_count = 0
    total_stock = 0
    total_cost_value = 0
    total_price_value = 0

    if doc.schemaVersion != 1:
        errors.append(
            JsonInventoryValidationError(
                index=0,
                field="schemaVersion",
                message=(
                    f"Versión de esquema no soportada ({doc.schemaVersion}). "
                    "Se esperaba schemaVersion=1."
                ),
            )
        )

    if not doc.products:
        errors.append(
            JsonInventoryValidationError(
                index=0,
                field="products",
                message="El documento JSON debe contener al menos un producto.",
            )
        )

    for idx, product in enumerate(doc.products, start=1):
        is_parent = product.isVariantParent or len(product.variants) > 0

        if is_parent:
            parent_count += 1
            if product.productType != "item":
                errors.append(
                    JsonInventoryValidationError(
                        index=idx,
                        field="productType",
                        message=(
                            f"Producto #{idx} ('{product.name}'): solo los productos "
                            "inventariables ('item') pueden tener variantes."
                        ),
                    )
                )

            axes: list[str] | None = None
            try:
                axes = ProductVariantPolicy.normalize_variant_axes(product.variantAxes)
            except InvalidOperation as ex:
                errors.append(
                    JsonInventoryValidationError(
                        index=idx,
                        field="variantAxes",
                        message=f"Producto #{idx} ('{product.name}'): {ex}",
                    )
                )

            if not product.variants:
                errors.append(
                    JsonInventoryValidationError(
                        index=idx,
                        field="variants",
                        message=(
                            f"Producto #{idx} ('{product.name}'): un producto padre "
                            "debe incluir al menos una variante."
                        ),
                    )
                )
            elif len(product.variants) > MAX_CHILDREN_PER_PARENT:
                errors.append(
                    JsonInventoryValidationError(
                        index=idx,
                        field="variants",
                        message=(
                            f"Producto #{idx} ('{product.name}'): supera el máximo "
                            f"de {MAX_CHILDREN_PER_PARENT} variantes por padre."
                        ),
                    )
                )

            if axes is not None and product.variants:
                for v_idx, variant in enumerate(product.variants, start=1):
                    try:
                        ProductVariantPolicy.validate_variant_child(
                            axes, variant.variantAttributes
                        )
                    except InvalidOperation as ex:
                        errors.append(
                            JsonInventoryValidationError(
                                index=idx,
                                field=f"variants[{v_idx - 1}].variantAttributes",
                                message=(
                                    f"Producto #{idx} ('{product.name}'), "
                                    f"variante #{v_idx}: {ex}"
                                ),
                            )
                        )

                try:
                    ProductVariantPolicy.validate_no_duplicate_combinations(
                        product.variants
                    )
                except InvalidOperation as ex:
                    errors.append(
                        JsonInventoryValidationError(
                            index=idx,
                            field="variants",
                            message=f"Producto #{idx} ('{product.name}'): {ex}",
                        )
                    )

            # Validar códigos repetidos dentro del mismo padre (incluyendo el código del padre)
            seen_codes: set[str] = set()
            parent_code = _normalize_code(product.code)
            if parent_code:
                seen_codes.add(parent_code)
            for v_idx, variant in enumerate(product.variants, start=1):
                v_code = _normalize_code(variant.code)
                if v_code:
                    if v_code in seen_codes:
                        errors.append(
                            JsonInventoryValidationError(
                                index=idx,
                                field=f"variants[{v_idx - 1}].code",
                                message=(
                                    f"Producto #{idx} ('{product.name}'): código de "
                                    f"variante duplicado '{v_code}' dentro del mismo padre."
                                ),
                            )
                        )
                    else:
                        seen_codes.add(v_code)

            variant_count += len(product.variants)
            for variant in product.variants:
                total_stock += variant.stock
                total_cost_value += calculate_line_amount(
                    variant.cost, variant.stock, product.priceUnitFactor
                )
                total_price_value += calculate_line_amount(
                    variant.prices.salePrice, variant.stock, product.priceUnitFactor
                )
        else:
            simple_count += 1
            if product.variantAxes:
                errors.append(
                    JsonInventoryValidationError(
                        index=idx,
                        field="variantAxes",
                        message=(
                            f"Producto #{idx} ('{product.name}'): un producto simple "
                            "no debe definir variantAxes."
                        ),
                    )
                )

            total_stock += product.stock
            total_cost_value += calculate_line_amount(
                product.cost, product.stock, product.priceUnitFactor
            )
            total_price_value += calculate_line_amount(
                product.prices.salePrice, product.stock, product.priceUnitFactor
            )

    return JsonInventoryValidationSummary(
        is_valid=len(errors) == 0,
        total_products=len(doc.products),
        simple_count=simple_count,
        parent_count=parent_count,
        variant_count=variant_count,
        total_stock=total_stock,
        total_cost_value=total_cost_value,
        total_price_value=total_price_value,
        errors=errors,
        warnings=warnings,
    )


def _build_branch_records(
    *,
    product_id: str,
    branches: list[BranchInDb],
    target_branch_id: str,
    now: int,
    stock: int,
    cost: int,
    prices: JsonInventoryPrices,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    accounts: list[dict[str, Any]] = []
    profiles: list[dict[str, Any]] = []

    for branch in branches:
        is_target = branch.id == target_branch_id
        account = ProductAccountInDb(
            productId=product_id,
            branchId=branch.id,
            currentStock=stock if is_target else 0,
            promiseStock=0,
            averageCost=cost if is_target else 0,
            lastCost=cost if is_target else 0,
            maximumCost=cost if is_target else 0,
            createdAt=now,
        )
        profile = ProductSaleProfileInDb(
            branchId=branch.id,
            productId=product_id,
            salePrice=prices.salePrice if is_target else 0,
            salePrice2=prices.salePrice2 if is_target else 0,
            salePrice3=prices.salePrice3 if is_target else 0,
            salePrice4=prices.salePrice4 if is_target else 0,
            salePrice5=prices.salePrice5 if is_target else 0,
            salePrice6=prices.salePrice6 if is_target else 0,
            discounts=[],
            updatedAt=now,
        )
        accounts.append(account.model_dump())
        profiles.append(profile.model_dump())

    return accounts, profiles


def _build_initial_transaction(
    *,
    product_id: str,
    branch_id: str,
    doc_id: str,
    stock: int,
    cost: int,
    now: int,
) -> dict[str, Any]:
    return ProductTransactionInDb(
        id=UuidTool.generate_uuid(),
        documentId=doc_id,
        docNumber=doc_id,
        hasDocument=False,
        type="entry",
        subtype="adjustment",
        productId=product_id,
        branchId=branch_id,
        quantity=stock,
        averageCost=cost,
        resultStock=stock,
        createdAt=now,
    ).model_dump()


def _build_product_doc_dict(
    *,
    product_id: str,
    name: str,
    code: str,
    alt_code: str,
    image: str,
    is_active: bool,
    source: JsonInventoryProduct,
    branch_id: str | None,
    is_variant_parent: bool,
    parent_id: str | None,
    variant_axes: list[str],
    variant_attributes: dict[str, str],
    now: int,
) -> dict[str, Any]:
    product_model = ProductInDb(
        id=product_id,
        name=name,
        name2=source.name2.strip(),
        code=code,
        altCode=alt_code,
        brandName=source.brandName.strip(),
        categoryName=source.categoryName.strip() or None,
        unitName=source.unitName.strip() or "Unidad",
        productType=source.productType,
        image=image,
        tags=[tag.strip() for tag in source.tags if tag.strip()],
        hasIva=source.hasIva,
        customTaxRate=source.customTaxRate,
        isActive=is_active,
        branchId=branch_id,
        extraUnits=list(source.extraUnits),
        defaultUnitIndex=source.defaultUnitIndex,
        wholesaleUnitIndex=source.wholesaleUnitIndex,
        priceUnitFactor=source.priceUnitFactor,
        showBasicUnit=source.showBasicUnit,
        isVariantParent=is_variant_parent,
        parentId=parent_id,
        variantAxes=variant_axes,
        variantAttributes=variant_attributes,
        createdAt=now,
    )
    data = product_model.model_dump()
    data["searchPrefixes"] = generate_prefixes(product_model.name)
    return data


async def process_json_inventory_import(
    branch_id: str,
    doc: JsonInventoryDocument,
) -> JsonInventoryImportResult:
    """Importa productos simples, padres y variantes desde un JsonInventoryDocument."""
    target_branch = BranchesTool().get_branch_by_id(branch_id)
    if target_branch is None:
        raise BranchNotFound("BRANCH_NOT_FOUND", branch_id=branch_id)

    summary = validate_json_inventory_document(doc)
    if not summary.is_valid:
        raise InvalidOperation(summary.errors[0].message)

    branches_repo = BranchesRepository(BranchesDataSource())
    branches = await branches_repo.get_all_branches()
    if all(branch.id != branch_id for branch in branches):
        branches = [*branches, target_branch]

    mongo_client = MongoService().client
    products_col = ProductsCollection.get_instance()
    accounts_col = ProductAccountsCollection.get_instance()
    profiles_col = ProductSaleProfilesCollection.get_instance()
    stats_col = ProductStatsCollection.get_instance()
    transactions_col = ProductTransactionsCollection.get_instance()
    counter_manager = CounterManager()

    now = TimeTools.get_now_in_milliseconds()
    import_doc_id = f"JI-{UuidTool.generate_uuid()[:8].upper()}"

    products_data: list[dict[str, Any]] = []
    accounts_data: list[dict[str, Any]] = []
    profiles_data: list[dict[str, Any]] = []
    stats_data: list[dict[str, Any]] = []
    transactions_data: list[dict[str, Any]] = []

    simple_count = 0
    parent_count = 0
    variant_count = 0

    async with mongo_client.start_session() as session:
        async with await session.start_transaction():
            for item in doc.products:
                is_parent = item.isVariantParent or len(item.variants) > 0

                if not is_parent:
                    simple_count += 1
                    product_id = UuidTool.generate_uuid()
                    code = _normalize_code(item.code)
                    if not code:
                        code = _normalize_code(
                            await counter_manager.next_product_number(session)
                        )

                    product_branch_id = (
                        None if item.productType == "item" else branch_id
                    )
                    products_data.append(
                        _build_product_doc_dict(
                            product_id=product_id,
                            name=item.name.strip(),
                            code=code,
                            alt_code=item.altCode.strip(),
                            image=item.image.strip(),
                            is_active=item.isActive,
                            source=item,
                            branch_id=product_branch_id,
                            is_variant_parent=False,
                            parent_id=None,
                            variant_axes=[],
                            variant_attributes={},
                            now=now,
                        )
                    )

                    accs, profs = _build_branch_records(
                        product_id=product_id,
                        branches=branches,
                        target_branch_id=branch_id,
                        now=now,
                        stock=item.stock,
                        cost=item.cost,
                        prices=item.prices,
                    )
                    accounts_data.extend(accs)
                    profiles_data.extend(profs)

                    if target_branch.isCommerce:
                        stats_data.append(
                            CreateProductStat(
                                branchId=branch_id,
                                productId=product_id,
                                startDate=now,
                                endDate=now,
                                totalUnits=0,
                                totalTransactions=0,
                                daysAnalyzed=0,
                                lastEstimation=now,
                            ).model_dump()
                        )

                    if item.stock > 0:
                        transactions_data.append(
                            _build_initial_transaction(
                                product_id=product_id,
                                branch_id=branch_id,
                                doc_id=import_doc_id,
                                stock=item.stock,
                                cost=item.cost,
                                now=now,
                            )
                        )
                else:
                    parent_count += 1
                    axes = ProductVariantPolicy.normalize_variant_axes(item.variantAxes)
                    parent_id = UuidTool.generate_uuid()
                    parent_code = _normalize_code(item.code)
                    if not parent_code:
                        parent_code = _normalize_code(
                            await counter_manager.next_product_number(session)
                        )

                    products_data.append(
                        _build_product_doc_dict(
                            product_id=parent_id,
                            name=item.name.strip(),
                            code=parent_code,
                            alt_code=item.altCode.strip(),
                            image=item.image.strip(),
                            is_active=item.isActive,
                            source=item,
                            branch_id=None,
                            is_variant_parent=True,
                            parent_id=None,
                            variant_axes=axes,
                            variant_attributes={},
                            now=now,
                        )
                    )

                    parent_accs, parent_profs = _build_branch_records(
                        product_id=parent_id,
                        branches=branches,
                        target_branch_id=branch_id,
                        now=now,
                        stock=0,
                        cost=0,
                        prices=JsonInventoryPrices(),
                    )
                    accounts_data.extend(parent_accs)
                    profiles_data.extend(parent_profs)

                    used_codes: set[str] = {parent_code}
                    for variant in item.variants:
                        variant_count += 1
                        attributes = ProductVariantPolicy.validate_variant_child(
                            axes, variant.variantAttributes
                        )
                        child_code = _normalize_code(variant.code)
                        if not child_code:
                            child_code = ProductVariantPolicy.build_variant_code(
                                parent_code=parent_code,
                                axes=axes,
                                attributes=attributes,
                                existing_codes=used_codes,
                                parent_name=item.name,
                            )
                        used_codes.add(child_code)

                        child_id = UuidTool.generate_uuid()
                        child_name = ProductVariantPolicy.build_variant_name(
                            item.name, axes, attributes
                        )
                        child_image = variant.image.strip() or item.image.strip()

                        products_data.append(
                            _build_product_doc_dict(
                                product_id=child_id,
                                name=child_name,
                                code=child_code,
                                alt_code=variant.altCode.strip(),
                                image=child_image,
                                is_active=variant.isActive,
                                source=item,
                                branch_id=None,
                                is_variant_parent=False,
                                parent_id=parent_id,
                                variant_axes=[],
                                variant_attributes=attributes,
                                now=now,
                            )
                        )

                        child_accs, child_profs = _build_branch_records(
                            product_id=child_id,
                            branches=branches,
                            target_branch_id=branch_id,
                            now=now,
                            stock=variant.stock,
                            cost=variant.cost,
                            prices=variant.prices,
                        )
                        accounts_data.extend(child_accs)
                        profiles_data.extend(child_profs)

                        if target_branch.isCommerce:
                            stats_data.append(
                                CreateProductStat(
                                    branchId=branch_id,
                                    productId=child_id,
                                    startDate=now,
                                    endDate=now,
                                    totalUnits=0,
                                    totalTransactions=0,
                                    daysAnalyzed=0,
                                    lastEstimation=now,
                                ).model_dump()
                            )

                        if variant.stock > 0:
                            transactions_data.append(
                                _build_initial_transaction(
                                    product_id=child_id,
                                    branch_id=branch_id,
                                    doc_id=import_doc_id,
                                    stock=variant.stock,
                                    cost=variant.cost,
                                    now=now,
                                )
                            )

            await products_col.create_many_products(products_data, session=session)
            await accounts_col.create_many_product_accounts(
                accounts_data, session=session
            )
            await profiles_col.bulk_create_product_sale_profiles(
                profiles_data, session=session
            )
            if stats_data:
                await stats_col.bulk_create_product_stats_if_not_exist(
                    stats_data, session=session
                )
            if transactions_data:
                await transactions_col.create_many_product_transactions_with_session(
                    transactions_data, session=session
                )

    return JsonInventoryImportResult(
        imported_count=simple_count + variant_count,
        simple_count=simple_count,
        parent_count=parent_count,
        variant_count=variant_count,
    )


def _prices_from_product(product: ProductInDbInBranch) -> JsonInventoryPrices:
    profile = product.saleProfile
    return JsonInventoryPrices(
        salePrice=max(profile.salePrice, 0),
        salePrice2=max(profile.salePrice2, 0),
        salePrice3=max(profile.salePrice3, 0),
        salePrice4=max(profile.salePrice4, 0),
        salePrice5=max(profile.salePrice5, 0),
        salePrice6=max(profile.salePrice6, 0),
    )


def _to_json_simple_product(product: ProductInDbInBranch) -> JsonInventoryProduct:
    return JsonInventoryProduct(
        name=product.name,
        name2=product.name2,
        code=product.code,
        altCode=product.altCode,
        brandName=product.brandName,
        categoryName=product.categoryName or "",
        unitName=product.unitName,
        productType=product.productType,
        image=product.image,
        tags=list(product.tags),
        hasIva=product.hasIva,
        customTaxRate=product.customTaxRate,
        isActive=product.isActive,
        extraUnits=list(product.extraUnits),
        defaultUnitIndex=product.defaultUnitIndex,
        wholesaleUnitIndex=product.wholesaleUnitIndex,
        priceUnitFactor=product.priceUnitFactor,
        showBasicUnit=product.showBasicUnit,
        isVariantParent=False,
        variantAxes=[],
        variants=[],
        stock=max(product.account.currentStock, 0),
        cost=max(product.account.averageCost, 0),
        prices=_prices_from_product(product),
    )


def _to_json_variant(child: ProductInDbInBranch) -> JsonInventoryVariant:
    return JsonInventoryVariant(
        code=child.code,
        altCode=child.altCode,
        variantAttributes=dict(child.variantAttributes),
        image=child.image,
        isActive=child.isActive,
        stock=max(child.account.currentStock, 0),
        cost=max(child.account.averageCost, 0),
        prices=_prices_from_product(child),
    )


async def build_json_inventory_export_document(
    branch_id: str,
) -> JsonInventoryDocument:
    """Construye un JsonInventoryDocument con todos los productos de la sucursal.

    Agrupa las variantes hijas dentro de `variants` de su producto padre. Si un
    hijo tiene un `parentId` cuyo padre no está presente en la sucursal, se incluye
    como producto simple para evitar pérdida de inventario en la exportación.
    """
    if BranchesTool().get_branch_by_id(branch_id) is None:
        raise BranchNotFound("BRANCH_NOT_FOUND", branch_id=branch_id)

    products_repo = ProductsRepository(ProductsDataSource())
    all_products: list[ProductInDbInBranch] = []
    async for product in products_repo.get_all_product_in_branch_streamed(
        ProductFilterParams(branchId=branch_id)
    ):
        all_products.append(product)

    parents_by_id: dict[str, ProductInDbInBranch] = {}
    children_by_parent_id: dict[str, list[ProductInDbInBranch]] = {}
    simples: list[ProductInDbInBranch] = []

    for product in all_products:
        if product.isVariantParent:
            parents_by_id[product.id] = product
        elif product.parentId:
            children_by_parent_id.setdefault(product.parentId, []).append(product)
        else:
            simples.append(product)

    exported_products: list[JsonInventoryProduct] = []

    for parent_id, parent in parents_by_id.items():
        children = sorted(
            children_by_parent_id.pop(parent_id, []),
            key=lambda c: (c.name.casefold(), c.code.casefold()),
        )
        exported_products.append(
            JsonInventoryProduct(
                name=parent.name,
                name2=parent.name2,
                code=parent.code,
                altCode=parent.altCode,
                brandName=parent.brandName,
                categoryName=parent.categoryName or "",
                unitName=parent.unitName,
                productType=parent.productType,
                image=parent.image,
                tags=list(parent.tags),
                hasIva=parent.hasIva,
                customTaxRate=parent.customTaxRate,
                isActive=parent.isActive,
                extraUnits=list(parent.extraUnits),
                defaultUnitIndex=parent.defaultUnitIndex,
                wholesaleUnitIndex=parent.wholesaleUnitIndex,
                priceUnitFactor=parent.priceUnitFactor,
                showBasicUnit=parent.showBasicUnit,
                isVariantParent=True,
                variantAxes=list(parent.variantAxes),
                variants=[_to_json_variant(child) for child in children],
                stock=0,
                cost=0,
                prices=JsonInventoryPrices(),
            )
        )

    # Hijos huérfanos cuyo padre no está en esta sucursal se exportan como simples.
    for orphan_children in children_by_parent_id.values():
        simples.extend(orphan_children)

    for simple in simples:
        exported_products.append(_to_json_simple_product(simple))

    exported_products.sort(key=lambda p: (p.name.casefold(), p.code.casefold()))

    return JsonInventoryDocument(
        schemaVersion=1,
        exportedAt=TimeTools.get_now_in_milliseconds(),
        branchId=branch_id,
        products=exported_products,
    )
