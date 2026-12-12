from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from kardex.core.counter_manager.counter_manager import CounterManager
from kardex.core.policies.app_settings import AppSettingsPolicy
from kardex.core.policies.products import (
    MAX_CHILDREN_PER_PARENT,
    MAX_VARIANTS_PER_REQUEST,
    ProductVariantPolicy,
)
from kardex.kardex_config import kardexCtx
from kardex.repos.v1.branches import (
    BranchInDb,
    BranchesDataSource,
    BranchesRepository,
)
from kardex.repos.v1.product_accounts.models.product_account_model import (
    ProductAccountInDb,
)
from kardex.repos.v1.product_sale_profiles.models.product_sale_profile_model import (
    PROFILE_PRICE_KEYS,
    Discount,
    ProductSaleProfileInDb,
)
from kardex.repos.v1.product_stats.models.product_stat_model import (
    CreateProductStat,
)
from kardex.repos.v1.product_transactions.models.product_transaction_model import (
    ProductTransactionInDb,
)
from kardex.repos.v1.products.models.product_model import (
    AddVariantsToParentRequest,
    CreateProductWithVariantsRequest,
    ProductInDb,
    ProductInDbInBranch,
    VariantChildInput,
)
from kardex.services import MongoService
from kardex.services.mongo_collections.v1 import (
    ProductAccountsCollection,
    ProductSaleProfilesCollection,
    ProductStatsCollection,
    ProductTransactionsCollection,
    ProductsCollection,
)
from kardex.tools import (
    BranchNotFound,
    InvalidOperation,
    ProductNotFound,
    TimeTools,
    UuidTool,
    generate_prefixes,
)
from kardex.tools.app_settings_tool import AppSettingsTool

@dataclass
class _ChildPlan:
    product_data: dict[str, Any]
    quantity: int
    cost: int
    price: int
    profile_prices: dict[str, int]
    discounts: list[dict[str, Any]]
    target_account: ProductAccountInDb
    target_profile: ProductSaleProfileInDb


async def _ensure_variants_enabled() -> None:
    settings = await AppSettingsTool().get_current_app_settings()
    if not AppSettingsPolicy(settings).use_product_variants:
        raise InvalidOperation(
            "La funcionalidad de variantes de producto no está habilitada en la configuración."
        )


async def _get_all_branches() -> list[BranchInDb]:
    branches_repo = BranchesRepository(BranchesDataSource())
    return await branches_repo.get_all_branches()


def _resolve_target_branch_id(
    requested_branch_id: str | None,
    branches: list[BranchInDb],
    *,
    require_branch: bool = False,
) -> str:
    branch_id = (requested_branch_id or kardexCtx.get().branchId or "").strip()
    if not branch_id:
        if require_branch:
            raise InvalidOperation(
                "Debes indicar la sucursal (branchId o X-Servin) para cargar "
                "stock, costos o precios iniciales de variantes."
            )
        if not branches:
            raise InvalidOperation(
                "No hay sucursales configuradas para crear productos con variantes."
            )
        return branches[0].id

    if all(branch.id != branch_id for branch in branches):
        raise BranchNotFound("BRANCH_NOT_FOUND", branch_id=branch_id)
    return branch_id


def _normalize_code(value: str) -> str:
    return value.strip().upper()


def _validate_request_identifiers(
    identifiers: list[str],
) -> None:
    seen: set[str] = set()
    for identifier in identifiers:
        normalized = _normalize_code(identifier)
        if not normalized:
            continue
        if normalized in seen:
            raise InvalidOperation(
                f"El código/altCode '{normalized}' está duplicado en la solicitud."
            )
        seen.add(normalized)


async def _ensure_parent_code_available(
    products_col: ProductsCollection,
    code: str,
    alt_code: str = "",
    session: Any = None,
) -> None:
    _ = (products_col, code, alt_code, session)


async def _resolve_child_codes(
    products_col: ProductsCollection,
    parent_code: str,
    parent_name: str,
    axes: list[str],
    children: list[tuple[VariantChildInput, dict[str, str]]],
    known_existing_codes: set[str] | None = None,
    session: Any = None,
    parent_alt_code: str = "",
) -> list[str]:
    _ = (products_col, session, parent_alt_code)
    request_codes = [
        child.code
        for child, _ in children
        if child.code.strip()
    ]
    _validate_request_identifiers(request_codes)

    used_codes = {
        code.strip().upper()
        for code in (known_existing_codes or set())
        if code and code.strip()
    }
    if parent_code.strip():
        used_codes.add(_normalize_code(parent_code))

    resolved_codes: list[str] = []
    for child, attributes in children:
        code = _normalize_code(child.code)
        if code:
            if code in used_codes:
                raise InvalidOperation(
                    f"El código {code} ya está en uso en este producto."
                )
        else:
            code = ProductVariantPolicy.build_variant_code(
                parent_code=parent_code,
                axes=axes,
                attributes=attributes,
                existing_codes=used_codes,
                parent_name=parent_name,
            )
        used_codes.add(code)
        resolved_codes.append(code)

    return resolved_codes


def _price_values(
    primary_price: int,
    copied_profile: dict[str, Any] | None = None,
) -> dict[str, int]:
    values = {key: 0 for key in PROFILE_PRICE_KEYS}
    values["salePrice"] = primary_price
    if copied_profile:
        for key in PROFILE_PRICE_KEYS:
            copied_value = copied_profile.get(key)
            if copied_value is not None:
                values[key] = int(copied_value)
    return values


def _build_branch_records(
    product_id: str,
    branches: list[BranchInDb],
    target_branch_id: str,
    now: int,
    quantity: int,
    cost: int,
    prices: dict[str, int],
    discounts: list[dict[str, Any]] | None = None,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    ProductAccountInDb,
    ProductSaleProfileInDb,
]:
    accounts: list[dict[str, Any]] = []
    profiles: list[dict[str, Any]] = []
    target_account: ProductAccountInDb | None = None
    target_profile: ProductSaleProfileInDb | None = None
    discount_models = [
        Discount.model_validate(discount) for discount in (discounts or [])
    ]

    for branch in branches:
        is_target = branch.id == target_branch_id
        account = ProductAccountInDb(
            productId=product_id,
            branchId=branch.id,
            currentStock=quantity if is_target else 0,
            promiseStock=0,
            averageCost=cost if is_target else 0,
            lastCost=cost if is_target else 0,
            maximumCost=cost if is_target else 0,
            createdAt=now,
        )
        profile = ProductSaleProfileInDb(
            branchId=branch.id,
            productId=product_id,
            salePrice=prices["salePrice"] if is_target else 0,
            salePrice2=prices["salePrice2"] if is_target else 0,
            salePrice3=prices["salePrice3"] if is_target else 0,
            salePrice4=prices["salePrice4"] if is_target else 0,
            salePrice5=prices["salePrice5"] if is_target else 0,
            salePrice6=prices["salePrice6"] if is_target else 0,
            discounts=discount_models if is_target else [],
            updatedAt=now,
        )
        accounts.append(account.model_dump())
        profiles.append(profile.model_dump())
        if is_target:
            target_account = account
            target_profile = profile

    if target_account is None or target_profile is None:
        # La sucursal objetivo existe en `branches`, pero se evita romper si
        # llegara vacía por una inconsistencia de configuración.
        raise InvalidOperation(
            "No se pudo preparar la cuenta y el perfil de la sucursal objetivo."
        )

    return accounts, profiles, target_account, target_profile


def _build_child_product_data(
    parent: ProductInDb,
    child_id: str,
    name: str,
    code: str,
    child_input: VariantChildInput,
    attributes: dict[str, str],
    now: int,
) -> dict[str, Any]:
    data = parent.model_dump()
    data.update(
        {
            "id": child_id,
            "name": name,
            "code": code,
            "altCode": child_input.altCode.strip(),
            "image": child_input.image.strip() or parent.image,
            "isActive": child_input.isActive,
            "isVariantParent": False,
            "parentId": parent.id,
            "variantAxes": [],
            "variantAttributes": attributes,
            "branchId": parent.branchId,
            "createdAt": now,
            "updatedAt": None,
            "isDeleted": False,
        }
    )
    data["searchPrefixes"] = generate_prefixes(name)
    return data


def _build_stats(
    product_ids: list[str],
    branches: list[BranchInDb],
    target_branch_id: str,
    now: int,
) -> list[dict[str, Any]]:
    target_branch = next(
        (branch for branch in branches if branch.id == target_branch_id),
        None,
    )
    if target_branch is None or not target_branch.isCommerce:
        return []

    return [
        CreateProductStat(
            branchId=target_branch_id,
            productId=product_id,
            startDate=now,
            endDate=now,
            totalUnits=0,
            totalTransactions=0,
            daysAnalyzed=0,
            lastEstimation=now,
        ).model_dump()
        for product_id in product_ids
    ]


def _build_initial_transactions(
    plans: list[_ChildPlan],
    branch_id: str,
    now: int,
) -> list[dict[str, Any]]:
    transactions: list[dict[str, Any]] = []
    for plan in plans:
        if plan.quantity <= 0:
            continue
        transactions.append(
            ProductTransactionInDb(
                id=UuidTool.generate_uuid(),
                documentId="0000",
                docNumber="0000",
                type="entry",
                subtype="adjustment",
                productId=plan.product_data["id"],
                branchId=branch_id,
                quantity=plan.quantity,
                averageCost=plan.cost,
                resultStock=plan.quantity,
                createdAt=now,
            ).model_dump()
        )
    return transactions


async def _persist_variant_tree(
    parent_data: dict[str, Any],
    plans: list[_ChildPlan],
    parent_accounts: list[dict[str, Any]],
    parent_profiles: list[dict[str, Any]],
    child_accounts: list[dict[str, Any]],
    child_profiles: list[dict[str, Any]],
    stats: list[dict[str, Any]],
    transactions: list[dict[str, Any]],
    session: Any,
) -> None:
    products_col = ProductsCollection.get_instance()
    accounts_col = ProductAccountsCollection.get_instance()
    profiles_col = ProductSaleProfilesCollection.get_instance()
    stats_col = ProductStatsCollection.get_instance()
    transactions_col = ProductTransactionsCollection.get_instance()

    products_to_insert = [plan.product_data for plan in plans]
    if parent_data:
        products_to_insert.insert(0, parent_data)
    await products_col.create_many_products(
        products_to_insert,
        session=session,
    )
    await accounts_col.create_many_product_accounts(
        product_accounts=[*parent_accounts, *child_accounts],
        session=session,
    )
    await profiles_col.bulk_create_product_sale_profiles(
        product_sale_profiles=[*parent_profiles, *child_profiles],
        session=session,
    )
    if stats:
        await stats_col.bulk_create_product_stats_if_not_exist(stats, session=session)
    if transactions:
        await transactions_col.create_many_product_transactions_with_session(
            transactions, session=session
        )


async def process_create_product_with_variants(
    data: CreateProductWithVariantsRequest,
) -> ProductInDbInBranch:
    await _ensure_variants_enabled()

    parent = data.parent
    if parent.parentId is not None:
        raise InvalidOperation(
            "Un producto padre no puede tener parentId: no se permiten nietos."
        )
    if parent.variantAttributes:
        raise InvalidOperation(
            "El producto padre no debe tener variantAttributes."
        )

    parent.isVariantParent = True
    parent.parentId = None
    parent.variantAttributes = {}
    axes = ProductVariantPolicy.validate_variant_parent(parent)
    parent.variantAxes = axes

    if not data.variants:
        raise InvalidOperation(
            "Debe registrar al menos una variante para el producto padre."
        )
    if len(data.variants) > MAX_VARIANTS_PER_REQUEST:
        raise InvalidOperation(
            f"No se pueden crear más de {MAX_VARIANTS_PER_REQUEST} variantes por solicitud."
        )

    ProductVariantPolicy.validate_no_duplicate_combinations(data.variants)
    normalized_children: list[tuple[VariantChildInput, dict[str, str]]] = []
    for child in data.variants:
        attributes = ProductVariantPolicy.validate_variant_child(
            axes, child.variantAttributes
        )
        normalized_children.append((child, attributes))

    branches = await _get_all_branches()
    requires_branch = data.defaultSalePrice1 is not None or any(
        variant.initialQuantity > 0
        or variant.initialCost > 0
        or variant.initialPrice > 0
        for variant in data.variants
    )
    target_branch_id = _resolve_target_branch_id(
        data.branchId,
        branches,
        require_branch=requires_branch,
    )
    parent.branchId = None

    mongo_client = MongoService().client
    products_col = ProductsCollection.get_instance()

    async with mongo_client.start_session() as session:
        async with await session.start_transaction():
            if not parent.code.strip():
                parent.code = await CounterManager().next_product_number(session)
            parent.code = _normalize_code(parent.code)
            await _ensure_parent_code_available(
                products_col,
                parent.code,
                alt_code=parent.altCode,
                session=session,
            )

            child_codes = await _resolve_child_codes(
                products_col=products_col,
                parent_code=parent.code,
                parent_name=parent.name,
                axes=axes,
                children=normalized_children,
                session=session,
                parent_alt_code=parent.altCode,
            )

            now = TimeTools.get_now_in_milliseconds()
            parent_id = UuidTool.generate_uuid()
            parent_model = ProductInDb(
                id=parent_id,
                createdAt=now,
                **parent.model_dump(),
            )
            parent_data = parent_model.model_dump()
            parent_data["searchPrefixes"] = generate_prefixes(parent_model.name)

            plans: list[_ChildPlan] = []
            child_accounts: list[dict[str, Any]] = []
            child_profiles: list[dict[str, Any]] = []

            for (child_input, attributes), code in zip(
                normalized_children, child_codes, strict=True
            ):
                child_name = ProductVariantPolicy.build_variant_name(
                    parent_model.name, axes, attributes
                )
                child_id = UuidTool.generate_uuid()
                child_data = _build_child_product_data(
                    parent=parent_model,
                    child_id=child_id,
                    name=child_name,
                    code=code,
                    child_input=child_input,
                    attributes=attributes,
                    now=now,
                )
                primary_price = (
                    data.defaultSalePrice1
                    if data.defaultSalePrice1 is not None
                    else child_input.initialPrice
                )
                prices = _price_values(primary_price)
                (
                    accounts,
                    profiles,
                    target_account,
                    target_profile,
                ) = _build_branch_records(
                    product_id=child_id,
                    branches=branches,
                    target_branch_id=target_branch_id,
                    now=now,
                    quantity=child_input.initialQuantity,
                    cost=child_input.initialCost,
                    prices=prices,
                )
                plans.append(
                    _ChildPlan(
                        product_data=child_data,
                        quantity=child_input.initialQuantity,
                        cost=child_input.initialCost,
                        price=primary_price,
                        profile_prices=prices,
                        discounts=[],
                        target_account=target_account,
                        target_profile=target_profile,
                    )
                )
                child_accounts.extend(accounts)
                child_profiles.extend(profiles)

            (
                parent_accounts,
                parent_profiles,
                target_parent_account,
                target_parent_profile,
            ) = _build_branch_records(
                product_id=parent_id,
                branches=branches,
                target_branch_id=target_branch_id,
                now=now,
                quantity=0,
                cost=0,
                prices=_price_values(0),
            )

            stats = _build_stats(
                [plan.product_data["id"] for plan in plans],
                branches,
                target_branch_id,
                now,
            )
            transactions = _build_initial_transactions(
                plans, target_branch_id, now
            )

            await _persist_variant_tree(
                parent_data=parent_data,
                plans=plans,
                parent_accounts=parent_accounts,
                parent_profiles=parent_profiles,
                child_accounts=child_accounts,
                child_profiles=child_profiles,
                stats=stats,
                transactions=transactions,
                session=session,
            )

    children = [
        ProductInDbInBranch(
            **plan.product_data,
            account=plan.target_account,
            saleProfile=plan.target_profile,
        )
        for plan in sorted(plans, key=lambda item: item.product_data["name"])
    ]

    return ProductInDbInBranch(
        **parent_data,
        account=target_parent_account,
        saleProfile=target_parent_profile,
        children=children,
    )


async def process_add_variants_to_parent(
    parent_id: str,
    data: AddVariantsToParentRequest,
) -> ProductInDbInBranch:
    await _ensure_variants_enabled()

    products_col = ProductsCollection.get_instance()
    parent_doc = await products_col.fetch_product_by_id(parent_id)
    if parent_doc is None:
        raise ProductNotFound("Producto padre no encontrado", product_id=parent_id)

    if not parent_doc.get("isVariantParent"):
        raise InvalidOperation(
            "El producto indicado no es un producto padre de variantes."
        )
    if not parent_doc.get("isActive", True):
        raise InvalidOperation(
            "No se pueden agregar variantes a un producto padre inactivo."
        )

    parent_model = ProductInDb.model_validate(parent_doc)
    axes = ProductVariantPolicy.validate_variant_parent(parent_model)

    if not data.variants:
        raise InvalidOperation(
            "Debe registrar al menos una variante para el producto padre."
        )
    if len(data.variants) > MAX_VARIANTS_PER_REQUEST:
        raise InvalidOperation(
            f"No se pueden agregar más de {MAX_VARIANTS_PER_REQUEST} variantes por solicitud."
        )

    ProductVariantPolicy.validate_no_duplicate_combinations(data.variants)
    normalized_children: list[tuple[VariantChildInput, dict[str, str]]] = []
    for child in data.variants:
        attributes = ProductVariantPolicy.validate_variant_child(
            axes, child.variantAttributes
        )
        normalized_children.append((child, attributes))

    branches = await _get_all_branches()
    requires_branch = data.copyPricesFromSiblingId is not None or any(
        variant.initialQuantity > 0
        or variant.initialCost > 0
        or variant.initialPrice > 0
        for variant in data.variants
    )
    target_branch_id = _resolve_target_branch_id(
        data.branchId,
        branches,
        require_branch=requires_branch,
    )

    existing_children = await products_col.fetch_variant_children_by_parent_ids(
        parent_ids=[parent_id],
        branch_id=target_branch_id,
        include_inactive=True,
    )
    if len(existing_children) + len(normalized_children) > MAX_CHILDREN_PER_PARENT:
        raise InvalidOperation(
            f"Un producto padre no puede superar {MAX_CHILDREN_PER_PARENT} variantes."
        )

    existing_combinations = {
        ProductVariantPolicy.combination_key(
            child.get("variantAttributes") or {}
        )
        for child in existing_children
    }
    for _, attributes in normalized_children:
        combination = ProductVariantPolicy.combination_key(attributes)
        if combination in existing_combinations:
            formatted = " / ".join(
                f"{axis}: {attributes[axis]}" for axis in axes
            )
            raise InvalidOperation(
                f"La combinación de variantes ya existe: {formatted}."
            )

    copied_profile: dict[str, Any] | None = None
    if data.copyPricesFromSiblingId:
        sibling = next(
            (
                child
                for child in existing_children
                if child.get("id") == data.copyPricesFromSiblingId
            ),
            None,
        )
        if sibling is None:
            raise InvalidOperation(
                "La variante de la que se intentan copiar precios no pertenece al producto padre."
            )
        copied_profile = sibling.get("saleProfile") or None

    mongo_client = MongoService().client

    async with mongo_client.start_session() as session:
        async with await session.start_transaction():
            child_codes = await _resolve_child_codes(
                products_col=products_col,
                parent_code=parent_model.code,
                parent_name=parent_model.name,
                axes=axes,
                children=normalized_children,
                known_existing_codes={
                    identifier
                    for child in existing_children
                    for identifier in (
                        str(child.get("code", "")),
                        str(child.get("altCode", "")),
                    )
                    if identifier
                },
                session=session,
                parent_alt_code=parent_model.altCode,
            )

            now = TimeTools.get_now_in_milliseconds()
            plans: list[_ChildPlan] = []
            child_accounts: list[dict[str, Any]] = []
            child_profiles: list[dict[str, Any]] = []

            for (child_input, attributes), code in zip(
                normalized_children, child_codes, strict=True
            ):
                child_name = ProductVariantPolicy.build_variant_name(
                    parent_model.name, axes, attributes
                )
                child_id = UuidTool.generate_uuid()
                child_data = _build_child_product_data(
                    parent=parent_model,
                    child_id=child_id,
                    name=child_name,
                    code=code,
                    child_input=child_input,
                    attributes=attributes,
                    now=now,
                )
                prices = _price_values(
                    child_input.initialPrice,
                    copied_profile,
                )
                discounts = (
                    copied_profile.get("discounts", [])
                    if copied_profile
                    else []
                )
                (
                    accounts,
                    profiles,
                    target_account,
                    target_profile,
                ) = _build_branch_records(
                    product_id=child_id,
                    branches=branches,
                    target_branch_id=target_branch_id,
                    now=now,
                    quantity=child_input.initialQuantity,
                    cost=child_input.initialCost,
                    prices=prices,
                    discounts=discounts,
                )
                plans.append(
                    _ChildPlan(
                        product_data=child_data,
                        quantity=child_input.initialQuantity,
                        cost=child_input.initialCost,
                        price=child_input.initialPrice,
                        profile_prices=prices,
                        discounts=discounts,
                        target_account=target_account,
                        target_profile=target_profile,
                    )
                )
                child_accounts.extend(accounts)
                child_profiles.extend(profiles)

            stats = _build_stats(
                [plan.product_data["id"] for plan in plans],
                branches,
                target_branch_id,
                now,
            )
            transactions = _build_initial_transactions(
                plans, target_branch_id, now
            )

            await _persist_variant_tree(
                parent_data={},
                plans=plans,
                parent_accounts=[],
                parent_profiles=[],
                child_accounts=child_accounts,
                child_profiles=child_profiles,
                stats=stats,
                transactions=transactions,
                session=session,
            )

    parent_in_branch = await products_col.get_product_in_branch_by_id(
        product_id=parent_id,
        branch_id=target_branch_id,
        include_children=True,
        include_inactive_children=True,
    )
    if parent_in_branch is None:
        raise InvalidOperation(
            "El producto padre no se pudo cargar después de agregar las variantes."
        )
    return ProductInDbInBranch.model_validate(parent_in_branch)


async def process_bulk_update_variant_prices(
    branch_id: str,
    variant_ids: list[str],
    price_updates: dict[str, int],
) -> None:
    if not variant_ids or not price_updates:
        return

    mongo_client = MongoService().client
    profiles_col = ProductSaleProfilesCollection.get_instance()

    async with mongo_client.start_session() as session:
        async with await session.start_transaction():
            existing_profiles = (
                await profiles_col.fetch_product_sale_profiles_by_branch_products_with_session(
                    branch_id=branch_id,
                    product_ids=variant_ids,
                    session=session,
                )
            )
            profiles_by_product = {
                profile["productId"]: profile for profile in existing_profiles
            }
            now = TimeTools.get_now_in_milliseconds()

            profiles_to_upsert: list[dict[str, Any]] = []
            for product_id in variant_ids:
                existing = profiles_by_product.get(product_id)
                if existing is not None:
                    profile_data = {
                        key: value
                        for key, value in existing.items()
                        if key != "_id"
                    }
                else:
                    profile_data = ProductSaleProfileInDb(
                        branchId=branch_id,
                        productId=product_id,
                        salePrice=0,
                        discounts=[],
                        updatedAt=now,
                    ).model_dump()
                profile_data.update(price_updates)
                profile_data["updatedAt"] = now
                profiles_to_upsert.append(profile_data)

            await profiles_col.bulk_upsert_product_sale_profiles(
                product_sale_profiles=profiles_to_upsert,
                session=session,
            )


__all__ = [
    "process_add_variants_to_parent",
    "process_bulk_update_variant_prices",
    "process_create_product_with_variants",
]
