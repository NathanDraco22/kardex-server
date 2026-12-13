from .data.product_accounts_datasource import ProductAccountsDataSource
from .models.product_account_model import (
    ProductAccountInDb,
)
from kardex.core.policies.products import ProductVariantPolicy
from kardex.kardex_config import KardexConfig
from kardex.repos.v1.product_transactions import (
    ProductTransactionInDb,
    TransactionType,
)
from kardex.services.mongo_collections.v1 import (
    ProductTransactionsCollection,
    ProductsCollection,
)
from kardex.tools import (
    DirectStockAdjustmentBlocked,
    InvalidOperation,
    TimeTools,
    UuidTool,
)

class ProductAccountsRepository:
    _instance: "ProductAccountsRepository | None" = None

    def __init__(self, product_accounts_ds: ProductAccountsDataSource):
        self.product_accounts_ds = product_accounts_ds

    @classmethod
    def get_instance(cls):
        if cls._instance is None:
            cls._instance = ProductAccountsRepository(
                product_accounts_ds=ProductAccountsDataSource()
            )
        return cls._instance

    async def create_product_account(
        self, product_account: ProductAccountInDb
    ) -> ProductAccountInDb:
        await self.product_accounts_ds.create_product_account(
            product_account.model_dump()
        )
        return product_account

    async def get_product_account_by_product_and_branch_id(
        self, product_id: str, branch_id: str
    ) -> ProductAccountInDb | None:
        result = (
            await self.product_accounts_ds.get_product_account_by_product_and_branch_id(
                product_id, branch_id
            )
        )

        if result is None:
            return None

        return ProductAccountInDb.model_validate(result)

    async def _record_direct_stock_transaction(
        self,
        *,
        account: ProductAccountInDb,
        tx_type: TransactionType,
        quantity: int,
    ) -> None:
        if quantity <= 0:
            return

        transaction = ProductTransactionInDb(
            id=UuidTool.generate_uuid(),
            documentId="0000",
            docNumber="0000",
            hasDocument=False,
            type=tx_type,
            subtype=tx_type,
            productId=account.productId,
            branchId=account.branchId,
            quantity=quantity,
            averageCost=account.averageCost,
            resultStock=account.currentStock,
            createdAt=TimeTools.get_now_in_milliseconds(),
        )
        await ProductTransactionsCollection.get_instance().create_product_transaction(
            transaction.model_dump()
        )

    async def update_product_account_stock_and_cost(
        self, product_id: str, branch_id: str, **kwargs
    ) -> ProductAccountInDb | None:
        product = await ProductsCollection.get_instance().fetch_product_by_id(
            product_id
        )
        if product is not None:
            ProductVariantPolicy.ensure_not_variant_parent(product)

        if KardexConfig().followTransaction:
            if "currentStock" in kwargs:
                raise DirectStockAdjustmentBlocked(
                    "Direct stock updates are not allowed when followTransaction is active."
                )
            if product is None or product.get("productType", "item") == "item":
                raise DirectStockAdjustmentBlocked(
                    "Direct stock updates are not allowed when followTransaction is active."
                )
            if "averageCost" in kwargs:
                kwargs.setdefault("lastCost", kwargs["averageCost"])
                kwargs.setdefault("maximumCost", kwargs["averageCost"])

        previous_stock: int | None = None
        is_inventory_item = product is None or product.get("productType", "item") == "item"
        if "currentStock" in kwargs and is_inventory_item:
            previous_account = (
                await self.product_accounts_ds.get_product_account_by_product_and_branch_id(
                    product_id, branch_id
                )
            )
            if previous_account is not None:
                previous_stock = int(previous_account.get("currentStock") or 0)

        result = await self.product_accounts_ds.update_product_account_stock_and_cost(
            product_id, branch_id, **kwargs
        )
        if result is None:
            return None
        account = ProductAccountInDb.model_validate(result)

        if previous_stock is not None and is_inventory_item:
            delta = account.currentStock - previous_stock
            if delta != 0:
                await self._record_direct_stock_transaction(
                    account=account,
                    tx_type="entry" if delta > 0 else "exit",
                    quantity=abs(delta),
                )

        return account

    async def add_product_account_stock(
        self, product_id: str, branch_id: str, **kwargs
    ) -> ProductAccountInDb | None:
        if KardexConfig().followTransaction:
            raise DirectStockAdjustmentBlocked(
                "Direct stock adjustments are not allowed when followTransaction is active."
            )
        product = await ProductsCollection.get_instance().fetch_product_by_id(
            product_id
        )
        if product is not None:
            ProductVariantPolicy.ensure_not_variant_parent(product)
            if product.get("productType", "item") != "item":
                raise InvalidOperation(
                    "Los servicios y productos no inventariables no manejan existencias."
                )
        added_quantity = int(kwargs.get("currentStock") or 0)
        result = await self.product_accounts_ds.add_product_account_stock(
            product_id, branch_id, **kwargs
        )
        if result is None:
            return None
        account = ProductAccountInDb.model_validate(result)
        await self._record_direct_stock_transaction(
            account=account,
            tx_type="entry",
            quantity=added_quantity,
        )
        return account

    async def substract_product_account_stock(
        self, product_id: str, branch_id: str, **kwargs
    ) -> ProductAccountInDb | None:
        if KardexConfig().followTransaction:
            raise DirectStockAdjustmentBlocked(
                "Direct stock adjustments are not allowed when followTransaction is active."
            )
        product = await ProductsCollection.get_instance().fetch_product_by_id(
            product_id
        )
        if product is not None:
            ProductVariantPolicy.ensure_not_variant_parent(product)
            if product.get("productType", "item") != "item":
                raise InvalidOperation(
                    "Los servicios y productos no inventariables no manejan existencias."
                )
        subtracted_quantity = abs(int(kwargs.get("currentStock") or 0))
        result = await self.product_accounts_ds.substract_product_account_stock(
            product_id, branch_id, **kwargs
        )
        if result is None:
            return None
        account = ProductAccountInDb.model_validate(result)
        await self._record_direct_stock_transaction(
            account=account,
            tx_type="exit",
            quantity=subtracted_quantity,
        )
        return account

    async def get_product_accounts_by_product(
        self, product_id: str
    ) -> list[ProductAccountInDb]:
        result = await self.product_accounts_ds.get_product_accounts_by_product(
            product_id
        )

        return [ProductAccountInDb.model_validate(account) for account in result]
