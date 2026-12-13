import random

from .model.branch_product_import import BranchProductImport
from .model.product_import import ProductImport

from kardex.core.policies.products import ProductVariantPolicy
from kardex.kardex_config import KardexConfig
from kardex.tools import UuidTool, TimeTools
from kardex.tools.search_tools import generate_prefixes

from kardex.repos.v1.branches import BranchesDataSource, BranchesRepository
from kardex.repos.v1.product_accounts import ProductAccountInDb
from kardex.repos.v1.product_transactions import ProductTransactionInDb
from kardex.repos.v1.product_sale_profiles import ProductSaleProfileInDb
from kardex.repos.v1.product_stats import CreateProductStat
from kardex.repos.v1.products import ProductInDb
from kardex.repos.v1.adjust_entries import AdjustEntryInDb
from kardex.repos.v1.common.models import UserInfo, EntryItem

from kardex.services import MongoService


from kardex.services.mongo_collections.v1 import (
    ProductsCollection,
    ProductAccountsCollection,
    ProductSaleProfilesCollection,
    ProductStatsCollection,
    ProductTransactionsCollection,
    AdjustEntriesCollection,
)


async def _process_product_import(
    branch_id: str,
    products: list[ProductImport],
    *,
    doc_id: str,
    doc_number: str,
    description: str,
) -> None:
    """Persiste productos importados y sus cuentas iniciales en la sucursal destino.

    En modo LITE (`createFullProductProfile=True`), crea también cuentas y
    perfiles de venta en 0 para todas las demás sucursales.
    """
    product_col: ProductsCollection = ProductsCollection.get_instance()
    adjust_entry_doc_col: AdjustEntriesCollection = (
        AdjustEntriesCollection.get_instance()
    )
    account_col: ProductAccountsCollection = ProductAccountsCollection.get_instance()
    profile_col: ProductSaleProfilesCollection = (
        ProductSaleProfilesCollection.get_instance()
    )
    stats_col: ProductStatsCollection = ProductStatsCollection.get_instance()
    transaction_col: ProductTransactionsCollection = (
        ProductTransactionsCollection.get_instance()
    )

    other_branch_ids: list[str] = []
    if KardexConfig().createFullProductProfile:
        branches_repo = BranchesRepository(BranchesDataSource())
        all_branches = await branches_repo.get_all_branches()
        other_branch_ids = [
            branch.id for branch in all_branches if branch.id != branch_id
        ]

    now_milliseconds = TimeTools.get_now_in_milliseconds()

    new_products: list[ProductInDb] = []
    new_product_accounts: list[ProductAccountInDb] = []
    new_product_sale_profiles: list[ProductSaleProfileInDb] = []
    new_product_stats: list[CreateProductStat] = []
    new_product_transactions: list[ProductTransactionInDb] = []
    new_product_entry_items: list[EntryItem] = []

    for import_product in products:
        import_product.id = UuidTool.generate_uuid()
        product = ProductInDb(
            **import_product.model_dump(),
            createdAt=now_milliseconds,
        )

        new_products.append(product)

        product_account = ProductAccountInDb(
            productId=product.id,
            branchId=branch_id,
            currentStock=import_product.quantity,
            averageCost=import_product.cost,
            lastCost=import_product.cost,
            maximumCost=import_product.cost,
            createdAt=now_milliseconds,
        )
        new_product_accounts.append(product_account)

        product_sale_profile = ProductSaleProfileInDb(
            productId=product.id,
            branchId=branch_id,
            salePrice=import_product.price,
            salePrice2=import_product.price2,
            salePrice3=import_product.price3,
            salePrice4=import_product.price4,
            updatedAt=now_milliseconds,
        )
        new_product_sale_profiles.append(product_sale_profile)

        for other_branch_id in other_branch_ids:
            new_product_accounts.append(
                ProductAccountInDb(
                    productId=product.id,
                    branchId=other_branch_id,
                    currentStock=0,
                    promiseStock=0,
                    averageCost=0,
                    lastCost=0,
                    maximumCost=0,
                    createdAt=now_milliseconds,
                )
            )
            new_product_sale_profiles.append(
                ProductSaleProfileInDb(
                    productId=product.id,
                    branchId=other_branch_id,
                    salePrice=0,
                    salePrice2=0,
                    salePrice3=0,
                    salePrice4=0,
                    discounts=[],
                    updatedAt=now_milliseconds,
                )
            )

        product_stat = CreateProductStat(
            productId=product.id,
            branchId=branch_id,
            startDate=now_milliseconds,
            endDate=now_milliseconds,
            totalUnits=0,
            totalTransactions=0,
            daysAnalyzed=0,
            lastEstimation=now_milliseconds,
        )
        new_product_stats.append(product_stat)

        product_transaction = ProductTransactionInDb(
            id=UuidTool.generate_uuid(),
            type="entry",
            subtype="adjustment",
            docNumber=doc_number,
            documentId=doc_id,
            quantity=import_product.quantity,
            averageCost=import_product.cost,
            resultStock=import_product.quantity,
            productId=product.id,
            branchId=branch_id,
            createdAt=now_milliseconds,
        )
        new_product_transactions.append(product_transaction)

        entry_item = EntryItem(
            productId=product.id,
            productName=product.name,
            code=product.code,
            brandName=product.brandName,
            unitName=product.default_unit_name,
            cost=import_product.cost,
            quantity=import_product.quantity,
            conversionFactor=product.default_unit_factor,
            priceUnitFactor=product.priceUnitFactor,
            standardUnitName=product.default_unit_name,
            standardUnitFactor=product.default_unit_factor,
            expirationDate=None,
        )
        new_product_entry_items.append(entry_item)

    client = MongoService().client

    new_product_data = []
    for product in new_products:
        data = product.model_dump()
        data["searchPrefixes"] = generate_prefixes(product.name)
        new_product_data.append(data)

    new_product_accounts_data = [
        product_account.model_dump() for product_account in new_product_accounts
    ]
    new_product_sale_profiles_data = [
        product_sale_profile.model_dump()
        for product_sale_profile in new_product_sale_profiles
    ]
    new_product_stats_data = [
        product_stat.model_dump() for product_stat in new_product_stats
    ]
    new_product_transactions_data = [
        product_transaction.model_dump()
        for product_transaction in new_product_transactions
    ]

    new_init_entry_doc = AdjustEntryInDb(
        id=doc_id,
        branchId=branch_id,
        docNumber=doc_number,
        description=description,
        createdAt=now_milliseconds,
        items=new_product_entry_items,
        createdBy=UserInfo(
            id="S0000",
            name="Inventario inicial",
        ),
    )
    entry_doc_data = new_init_entry_doc.model_dump()

    async with client.start_session() as session:
        async with await session.start_transaction():
            await adjust_entry_doc_col.create_adjust_entry_with_session(
                entry_doc_data,
                session=session,
            )
            await product_col.create_many_products(
                new_product_data,
                session=session,
            )
            await account_col.create_many_product_accounts(
                new_product_accounts_data,
                session=session,
            )
            await profile_col.bulk_create_product_sale_profiles(
                new_product_sale_profiles_data, session=session
            )
            await stats_col.bulk_create_product_stats_if_not_exist(
                new_product_stats_data, session=session
            )
            await transaction_col.create_many_product_transactions_with_session(
                new_product_transactions_data, session=session
            )


async def process_init_import(branch_id: str, products: list[ProductImport]) -> None:
    init_doc_id = f"0000-{branch_id}"
    await _process_product_import(
        branch_id,
        products,
        doc_id=init_doc_id,
        doc_number="0000",
        description="Inventario inicial",
    )


async def process_inventory_import(
    branch_id: str, products: list[ProductImport]
) -> None:
    number = random.randint(1, 100000)
    adjust_doc_id = "I" + str(number).zfill(6)
    await _process_product_import(
        branch_id,
        products,
        doc_id=adjust_doc_id,
        doc_number=adjust_doc_id,
        description="Importación de inventario",
    )


async def process_branch_inventory_import(
    branch_id: str, items: list[BranchProductImport]
) -> None:
    """Carga existencias, costos y precios en una sucursal para productos existentes.

    No crea ni modifica documentos en `Products`, y no altera cuentas o perfiles
    de venta de otras sucursales.
    """
    if not items:
        return

    adjust_entry_doc_col: AdjustEntriesCollection = (
        AdjustEntriesCollection.get_instance()
    )
    account_col: ProductAccountsCollection = ProductAccountsCollection.get_instance()
    profile_col: ProductSaleProfilesCollection = (
        ProductSaleProfilesCollection.get_instance()
    )
    stats_col: ProductStatsCollection = ProductStatsCollection.get_instance()
    transaction_col: ProductTransactionsCollection = (
        ProductTransactionsCollection.get_instance()
    )

    other_branch_ids: list[str] = []
    if KardexConfig().createFullProductProfile:
        branches_repo = BranchesRepository(BranchesDataSource())
        all_branches = await branches_repo.get_all_branches()
        other_branch_ids = [
            branch.id for branch in all_branches if branch.id != branch_id
        ]

    number = random.randint(1, 100000)
    adjust_doc_id = "I" + str(number).zfill(6)
    now_milliseconds = TimeTools.get_now_in_milliseconds()

    target_accounts: list[ProductAccountInDb] = []
    target_profiles: list[ProductSaleProfileInDb] = []
    other_accounts: list[ProductAccountInDb] = []
    other_profiles: list[ProductSaleProfileInDb] = []
    new_product_stats: list[CreateProductStat] = []
    new_product_transactions: list[ProductTransactionInDb] = []
    new_product_entry_items: list[EntryItem] = []

    for item in items:
        product = item.product
        ProductVariantPolicy.ensure_not_variant_parent(product)
        target_accounts.append(
            ProductAccountInDb(
                productId=product.id,
                branchId=branch_id,
                currentStock=item.quantity,
                promiseStock=0,
                averageCost=item.cost,
                lastCost=item.cost,
                maximumCost=item.cost,
                createdAt=now_milliseconds,
                updatedAt=now_milliseconds,
            )
        )
        target_profiles.append(
            ProductSaleProfileInDb(
                productId=product.id,
                branchId=branch_id,
                salePrice=item.price,
                salePrice2=item.price2,
                salePrice3=item.price3,
                salePrice4=item.price4,
                updatedAt=now_milliseconds,
            )
        )

        for other_branch_id in other_branch_ids:
            other_accounts.append(
                ProductAccountInDb(
                    productId=product.id,
                    branchId=other_branch_id,
                    currentStock=0,
                    promiseStock=0,
                    averageCost=0,
                    lastCost=0,
                    maximumCost=0,
                    createdAt=now_milliseconds,
                )
            )
            other_profiles.append(
                ProductSaleProfileInDb(
                    productId=product.id,
                    branchId=other_branch_id,
                    salePrice=0,
                    salePrice2=0,
                    salePrice3=0,
                    salePrice4=0,
                    discounts=[],
                    updatedAt=now_milliseconds,
                )
            )

        new_product_stats.append(
            CreateProductStat(
                productId=product.id,
                branchId=branch_id,
                startDate=now_milliseconds,
                endDate=now_milliseconds,
                totalUnits=0,
                totalTransactions=0,
                daysAnalyzed=0,
                lastEstimation=now_milliseconds,
            )
        )
        new_product_transactions.append(
            ProductTransactionInDb(
                id=UuidTool.generate_uuid(),
                type="entry",
                subtype="adjustment",
                docNumber=adjust_doc_id,
                documentId=adjust_doc_id,
                quantity=item.quantity,
                averageCost=item.cost,
                resultStock=item.quantity,
                productId=product.id,
                branchId=branch_id,
                createdAt=now_milliseconds,
            )
        )
        new_product_entry_items.append(
            EntryItem(
                productId=product.id,
                productName=product.name,
                code=product.code or "",
                brandName=product.brandName,
                unitName=product.default_unit_name,
                cost=item.cost,
                quantity=item.quantity,
                conversionFactor=product.default_unit_factor,
                priceUnitFactor=product.priceUnitFactor,
                standardUnitName=product.default_unit_name,
                standardUnitFactor=product.default_unit_factor,
                expirationDate=None,
            )
        )

    target_accounts_data = [acc.model_dump() for acc in target_accounts]
    target_profiles_data = [prof.model_dump() for prof in target_profiles]
    other_accounts_data = [acc.model_dump() for acc in other_accounts]
    other_profiles_data = [prof.model_dump() for prof in other_profiles]
    new_product_stats_data = [stat.model_dump() for stat in new_product_stats]
    new_product_transactions_data = [tx.model_dump() for tx in new_product_transactions]

    new_entry_doc = AdjustEntryInDb(
        id=adjust_doc_id,
        branchId=branch_id,
        docNumber=adjust_doc_id,
        description="Importación de inventario a sucursal",
        createdAt=now_milliseconds,
        items=new_product_entry_items,
        createdBy=UserInfo(
            id="S0000",
            name="Importación a sucursal",
        ),
    )
    entry_doc_data = new_entry_doc.model_dump()
    product_ids = [item.product.id for item in items]

    client = MongoService().client
    async with client.start_session() as session:
        async with await session.start_transaction():
            existing_accounts = await account_col.get_accounts_by_branch_id(
                branch_id, product_ids, session=session
            )
            for account in existing_accounts:
                if (
                    account.get("currentStock", 0) != 0
                    or account.get("promiseStock", 0) != 0
                ):
                    raise ValueError(
                        f"El producto '{account.get('productId')}' ya tiene existencias en esta sucursal"
                    )

            await adjust_entry_doc_col.create_adjust_entry_with_session(
                entry_doc_data,
                session=session,
            )
            await account_col.bulk_upsert_product_accounts(
                target_accounts_data,
                session=session,
            )
            await profile_col.bulk_upsert_product_sale_profiles(
                target_profiles_data,
                session=session,
            )
            if other_accounts_data:
                await account_col.bulk_create_product_accounts_if_not_exist(
                    other_accounts_data,
                    session=session,
                )
            if other_profiles_data:
                await profile_col.bulk_create_product_sale_profiles(
                    other_profiles_data,
                    session=session,
                )
            await stats_col.bulk_create_product_stats_if_not_exist(
                new_product_stats_data,
                session=session,
            )
            await transaction_col.create_many_product_transactions_with_session(
                new_product_transactions_data,
                session=session,
            )
