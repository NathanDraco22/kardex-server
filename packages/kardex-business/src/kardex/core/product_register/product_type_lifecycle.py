from typing import Any

from kardex.core.counter_manager.counter_manager import CounterManager
from kardex.core.policies.products import ProductVariantPolicy
from kardex.kardex_config import kardexCtx
from kardex.repos.v1.product_accounts.models.product_account_model import (
    ProductAccountInDb,
)
from kardex.repos.v1.product_sale_profiles.models.product_sale_profile_model import (
    ProductSaleProfileInDb,
)
from kardex.repos.v1.products.models.product_model import (
    CreateProduct,
    ProductInDb,
    UpdateProduct,
)
from kardex.services import MongoService
from kardex.services.mongo_collections.v1 import (
    ProductAccountsCollection,
    ProductSaleProfilesCollection,
    ProductTransactionsCollection,
    ProductsCollection,
)
from kardex.tools import (
    BranchNotFound,
    BranchesTool,
    InvalidOperation,
    TimeTools,
    UuidTool,
    generate_prefixes,
)

# `UpdateProduct` acepta `None` en todos sus campos por ser un PATCH, pero
# varios campos de `BaseProduct` no son nullable. Un `null` explícito se trata
# como "no enviado" para no corromper el documento ni los hijos.
_NULLABLE_UPDATE_KEYS = frozenset(
    {
        "description",
        "categoryName",
        "customTaxRate",
        "branchId",
        "variantAxes",
        "variantAttributes",
    }
)
_NON_NULLABLE_SHARED_KEYS = frozenset(
    {
        "unitName",
        "brandName",
        "taxCategory",
        "hasIva",
        "fiscalProps",
    }
)


def resolve_required_branch_id(explicit_branch_id: str | None) -> str:
    branch_id = (explicit_branch_id or kardexCtx.get().branchId or "").strip()
    if not branch_id:
        raise InvalidOperation("BRANCH_ID_REQUIRED_FOR_NON_INVENTORY_PRODUCT")
    branch = BranchesTool().get_branch_by_id(branch_id)
    if branch is None:
        raise BranchNotFound("BRANCH_NOT_FOUND", branch_id=branch_id)
    return branch_id


async def create_branch_scoped_product(
    create_product: CreateProduct,
) -> ProductInDb:
    """Crea un producto no inventariable o servicio exclusivamente en la sucursal solicitada."""
    branch_id = resolve_required_branch_id(create_product.branchId)
    create_product.branchId = branch_id

    mongo_client = MongoService().client
    products_col = ProductsCollection.get_instance()
    accounts_col = ProductAccountsCollection.get_instance()
    profiles_col = ProductSaleProfilesCollection.get_instance()

    async with mongo_client.start_session() as session:
        async with await session.start_transaction():
            if not create_product.code:
                create_product.code = await CounterManager().next_product_number(
                    session
                )

            new_product_id = UuidTool.generate_uuid()
            now_ms = TimeTools.get_now_in_milliseconds()

            new_product = ProductInDb(
                id=new_product_id,
                createdAt=now_ms,
                **create_product.model_dump(),
            )
            new_product_data = new_product.model_dump()
            new_product_data["searchPrefixes"] = generate_prefixes(
                new_product_data["name"]
            )

            new_account = ProductAccountInDb(
                productId=new_product_id,
                branchId=branch_id,
                currentStock=0,
                promiseStock=0,
                averageCost=0,
                lastCost=0,
                maximumCost=0,
                createdAt=now_ms,
            )

            new_profile = ProductSaleProfileInDb(
                branchId=branch_id,
                productId=new_product_id,
                salePrice=0,
                salePrice2=0,
                salePrice3=0,
                salePrice4=0,
                discounts=[],
                updatedAt=now_ms,
            )

            await products_col.create_product_with_session(
                product=new_product_data, session=session
            )
            await accounts_col.create_new_product_account_with_session(
                product_account=new_account.model_dump(), session=session
            )
            await profiles_col.create_product_sale_profile_with_session(
                product_sale_profile=new_profile.model_dump(), session=session
            )

            return new_product


async def update_product_with_type_transition(
    product_id: str,
    product: UpdateProduct,
) -> ProductInDb | None:
    """Actualiza un producto gestionando las transiciones de `productType`.

    La sucursal de un producto no inventariable o servicio es inmutable: se define al
    crearlo y no puede modificarse mediante una actualización. Los productos que
    pertenecen a una jerarquía de variantes tienen reglas adicionales.
    """
    products_col = ProductsCollection.get_instance()
    existing = await products_col.fetch_product_by_id(product_id)
    if existing is None:
        return None

    updated_data = {
        key: value
        for key, value in product.model_dump(exclude_unset=True).items()
        if not (value is None and key not in _NULLABLE_UPDATE_KEYS)
    }
    updated_data["updatedAt"] = TimeTools.get_now_in_milliseconds()

    prev_type = existing.get("productType", "item")
    next_type = updated_data.get("productType", prev_type)
    is_variant_parent = bool(existing.get("isVariantParent"))
    existing_parent_id = existing.get("parentId")
    is_variant_child = existing_parent_id is not None

    if "variantAxes" in updated_data:
        axes_value = updated_data["variantAxes"]
        if axes_value is None:
            updated_data.pop("variantAxes")
        elif not axes_value:
            if is_variant_parent:
                raise InvalidOperation(
                    "Un producto padre no puede quedarse sin ejes de variante."
                )
            updated_data.pop("variantAxes")
        else:
            if not is_variant_parent:
                raise InvalidOperation(
                    "Solo un producto padre puede definir ejes de variante."
                )
            updated_data["variantAxes"] = (
                ProductVariantPolicy.normalize_variant_axes(axes_value)
            )

    if "variantAttributes" in updated_data:
        attributes_value = updated_data["variantAttributes"]
        if attributes_value is None:
            updated_data.pop("variantAttributes")
        elif not attributes_value:
            if is_variant_child:
                raise InvalidOperation(
                    "Los atributos de una variante no pueden quedar vacíos."
                )
            updated_data.pop("variantAttributes")
        elif not is_variant_child:
            raise InvalidOperation(
                "Solo las variantes pueden definir variantAttributes."
            )

    if "name" in updated_data and updated_data["name"] is not None:
        updated_data["searchPrefixes"] = generate_prefixes(updated_data["name"])

    if (
        (is_variant_parent or is_variant_child)
        and "productType" in updated_data
        and next_type != prev_type
    ):
        raise InvalidOperation(
            "No se puede cambiar el tipo de un producto que pertenece a una "
            "jerarquía de variantes."
        )

    if is_variant_child and (
        "variantAttributes" in updated_data or "name" in updated_data
    ):
        parent_doc = await products_col.fetch_product_by_id(
            str(existing_parent_id)
        )
        if parent_doc is None:
            raise InvalidOperation(
                "No se encontró el producto padre de esta variante."
            )
        parent_model = ProductInDb.model_validate(parent_doc)
        axes = ProductVariantPolicy.validate_variant_parent(parent_model)

        attributes = updated_data.get("variantAttributes")
        if attributes is None:
            attributes = existing.get("variantAttributes") or {}
        normalized_attributes = ProductVariantPolicy.validate_variant_child(
            axes, attributes
        )

        siblings = await products_col.fetch_products_by_parent_id(parent_model.id)
        combination = ProductVariantPolicy.combination_key(
            normalized_attributes
        )
        for sibling in siblings:
            if sibling.get("id") == product_id:
                continue
            sibling_combination = ProductVariantPolicy.combination_key(
                sibling.get("variantAttributes") or {}
            )
            if sibling_combination == combination:
                raise InvalidOperation(
                    "La combinación de atributos ya existe en otra variante del padre."
                )

        updated_data["variantAttributes"] = normalized_attributes
        regenerated_name = ProductVariantPolicy.build_variant_name(
            parent_model.name, axes, normalized_attributes
        )
        updated_data["name"] = regenerated_name
        updated_data["searchPrefixes"] = generate_prefixes(regenerated_name)

    child_updates: list[dict[str, Any]] = []
    if is_variant_parent:
        children = await products_col.fetch_products_by_parent_id(product_id)
        if (
            "variantAxes" in updated_data
            and children
            and updated_data["variantAxes"]
            != (existing.get("variantAxes") or [])
        ):
            raise InvalidOperation(
                "Los ejes de variantes son inmutables una vez que el producto "
                "padre tiene variantes."
            )
        if updated_data.get("variantAttributes"):
            raise InvalidOperation(
                "El producto padre no debe tener variantAttributes."
            )
        updated_data.pop("variantAttributes", None)

        if children:
            shared_keys = (
                "categoryName",
                "brandName",
                "unitName",
                "taxCategory",
                "customTaxRate",
                "fiscalProps",
                "hasIva",
            )
            existing_model = ProductInDb.model_validate(existing)
            parent_name = updated_data.get("name")
            new_parent_name = (
                parent_name if isinstance(parent_name, str) else None
            )
            effective_axes = ProductVariantPolicy.normalize_variant_axes(
                updated_data.get("variantAxes", existing.get("variantAxes") or [])
            )
            deactivate_children = updated_data.get("isActive") is False

            for child in children:
                child_data: dict[str, Any] = {
                    key: getattr(existing_model, key) for key in shared_keys
                }
                for key in shared_keys:
                    if key not in updated_data:
                        continue
                    value = updated_data[key]
                    if value is None and key in _NON_NULLABLE_SHARED_KEYS:
                        continue
                    child_data[key] = value
                if new_parent_name is not None:
                    child_name = ProductVariantPolicy.build_variant_name(
                        new_parent_name,
                        effective_axes,
                        child.get("variantAttributes") or {},
                    )
                    child_data["name"] = child_name
                    child_data["searchPrefixes"] = generate_prefixes(child_name)
                if deactivate_children:
                    child_data["isActive"] = False
                if child_data:
                    child_data["id"] = child["id"]
                    child_data["updatedAt"] = updated_data["updatedAt"]
                    child_updates.append(child_data)

    is_leaving_inventory = prev_type == "item" and next_type != "item"

    prev_price_unit_factor = max(int(existing.get("priceUnitFactor") or 1), 1)
    next_price_unit_factor = max(
        int(updated_data.get("priceUnitFactor", prev_price_unit_factor) or 1), 1
    )
    if next_price_unit_factor != prev_price_unit_factor and not is_leaving_inventory:
        accounts_col = ProductAccountsCollection.get_instance()
        accounts = await accounts_col.get_product_accounts_by_product(product_id)
        if any(
            int(acc.get("currentStock") or 0) != 0
            or int(acc.get("promiseStock") or 0) > 0
            for acc in accounts
        ):
            raise InvalidOperation(
                "No se puede cambiar el factor de precio (priceUnitFactor) de un producto con stock o stock comprometido."
            )
        tx_col = ProductTransactionsCollection.get_instance()
        if await tx_col.has_transactions_for_product(product_id):
            raise InvalidOperation(
                "No se puede cambiar el factor de precio (priceUnitFactor) de un producto que ya tiene movimientos registrados."
            )

    if prev_type == next_type:
        # La sucursal no se actualiza: el producto permanece donde fue creado.
        updated_data.pop("branchId", None)
        if child_updates:
            mongo_client = MongoService().client
            async with mongo_client.start_session() as session:
                async with await session.start_transaction():
                    await products_col.bulk_update_products_by_id(
                        child_updates, session=session
                    )
                    result = await products_col.update_product_by_id(
                        product_id, updated_data, session=session
                    )
            return (
                ProductInDb.model_validate(result)
                if result is not None
                else None
            )

        result = await products_col.update_product_by_id(product_id, updated_data)
        return ProductInDb.model_validate(result) if result is not None else None

    now_ms = updated_data["updatedAt"]

    # Transición de servicio / no inventariable -> item (pasa al catálogo global).
    # No se aprovisionan cuentas ni perfiles en otras sucursales: cada una los
    # crea cuando opera el producto.
    if prev_type != "item" and next_type == "item":
        mongo_client = MongoService().client
        accounts_col = ProductAccountsCollection.get_instance()

        async with mongo_client.start_session() as session:
            async with await session.start_transaction():
                await accounts_col.reset_product_accounts_stock_and_cost_with_session(
                    product_id, session=session
                )
                updated_data["branchId"] = None
                result = await products_col.update_product_by_id(
                    product_id, updated_data, session=session
                )

        if result is None:
            return None
        return ProductInDb.model_validate(result)

    # Transición item -> nonInventory / service. Solo se permite sin existencias
    # ni stock comprometido en ninguna sucursal, porque el artículo es global.
    target_branch_id = resolve_required_branch_id(
        updated_data.pop("branchId", None) or existing.get("branchId")
    )
    updated_data["branchId"] = target_branch_id

    mongo_client = MongoService().client
    accounts_col = ProductAccountsCollection.get_instance()
    profiles_col = ProductSaleProfilesCollection.get_instance()

    async with mongo_client.start_session() as session:
        async with await session.start_transaction():
            accounts = await accounts_col.get_product_accounts_by_product(
                product_id, session=session
            )

            for acc in accounts:
                stock = acc.get("currentStock") or 0
                promise = acc.get("promiseStock") or 0
                if stock != 0 or promise > 0:
                    raise InvalidOperation(
                        "No se puede convertir a servicio o no inventariable porque "
                        "tiene existencias o stock comprometido "
                        f"(stock: {stock}, comprometido: {promise}). Registra una "
                        "salida o ajuste de inventario antes de continuar."
                    )

            await accounts_col.reset_product_accounts_stock_and_cost_with_session(
                product_id, session=session
            )

            await accounts_col.create_product_account_if_not_exist_with_session(
                branch_id=target_branch_id,
                product_id=product_id,
                product_account=ProductAccountInDb(
                    productId=product_id,
                    branchId=target_branch_id,
                    currentStock=0,
                    promiseStock=0,
                    averageCost=0,
                    lastCost=0,
                    maximumCost=0,
                    createdAt=now_ms,
                ).model_dump(),
                session=session,
            )

            await profiles_col.create_product_sale_profile_if_not_exist_with_session(
                branch_id=target_branch_id,
                product_id=product_id,
                product_sale_profile=ProductSaleProfileInDb(
                    branchId=target_branch_id,
                    productId=product_id,
                    salePrice=0,
                    salePrice2=0,
                    salePrice3=0,
                    salePrice4=0,
                    discounts=[],
                    updatedAt=now_ms,
                ).model_dump(),
                session=session,
            )

            result = await products_col.update_product_by_id(
                product_id, updated_data, session=session
            )
            if result is None:
                return None
            return ProductInDb.model_validate(result)
