from .data.entry_histories_datasource import EntryHistoriesDataSource
from .models.entry_history_model import EntryHistoryInDb, Supplier
from kardex.repos.v1.common.filter_params import EntryHistoryFilterParams
from kardex.repos.v1.common.models import EntryItem
from kardex.repos.v1.purchase_entries import (
    PurchaseEntriesDataSource,
    PurchaseEntryInDb,
)


def purchase_entry_to_entry_history(
    purchase: PurchaseEntryInDb,
) -> EntryHistoryInDb:
    """Mapea una compra aprobada al contrato del historial de entradas.

    El `cost` de cada ítem es por unidad de precio, igual que `EntryItem`, para
    que inventario y visores lo interpreten de la misma forma.
    """

    items = [
        EntryItem(
            productId=item.productId,
            productName=item.productName,
            code=item.code,
            brandName=item.brandName,
            unitName=item.unitName,
            cost=item.effectivePriceUnitCost,
            quantity=item.quantity + item.bonusQuantity,
            conversionFactor=item.conversionFactor,
            priceUnitFactor=item.priceUnitFactor,
            standardUnitName=item.standardUnitName,
            standardUnitFactor=item.standardUnitFactor,
            expirationDate=item.expirationDate,
        )
        for item in purchase.items
    ]

    return EntryHistoryInDb(
        id=purchase.id,
        supplierId=purchase.supplierId,
        supplier=Supplier(name=purchase.supplierName),
        docNumber=purchase.supplierDocNumber or purchase.docNumber,
        docDate=purchase.docDate,
        branchId=purchase.branchId,
        description=purchase.observations or "",
        items=items,
        createdBy=purchase.createdBy,
        createdAt=purchase.createdAt,
        source="purchase",
    )


class EntryHistoriesRepository:
    _instance: "EntryHistoriesRepository | None" = None

    def __init__(
        self,
        entry_histories_ds: EntryHistoriesDataSource,
        purchase_entries_ds: PurchaseEntriesDataSource | None = None,
    ):
        self.entry_histories_ds = entry_histories_ds
        self.purchase_entries_ds = (
            purchase_entries_ds or PurchaseEntriesDataSource()
        )

    @classmethod
    def get_instance(cls):
        if cls._instance is None:
            cls._instance = EntryHistoriesRepository(
                entry_histories_ds=EntryHistoriesDataSource()
            )
        return cls._instance

    async def get_entry_history(
        self, params: EntryHistoryFilterParams
    ) -> list[EntryHistoryInDb]:
        entry_histories_data = await self.entry_histories_ds.get_entry_history(
            **params.to_query_params()
        )

        entry_histories = [
            EntryHistoryInDb.model_validate(entry_history)
            for entry_history in entry_histories_data
        ]
        return entry_histories

    async def get_entry_history_by_id_with_supplier(
        self, entry_doc_id: str
    ) -> EntryHistoryInDb | None:
        res = await self.entry_histories_ds.get_entry_history_by_id_with_supplier(
            entry_doc_id
        )
        if res is None:
            return None

        return EntryHistoryInDb.model_validate(res)

    async def get_entry_docs_by_product_id(
        self, product_id: str
    ) -> list[EntryHistoryInDb]:
        entry_docs = await self.entry_histories_ds.get_entry_docs_by_product_id(
            product_id
        )
        purchase_entries_ds = self.purchase_entries_ds
        purchases = (
            await purchase_entries_ds.get_approved_purchase_entries_by_product_id(
                product_id
            )
        )

        histories = [EntryHistoryInDb.model_validate(doc) for doc in entry_docs]
        histories.extend(
            purchase_entry_to_entry_history(
                PurchaseEntryInDb.model_validate(purchase)
            )
            for purchase in purchases
        )
        histories.sort(key=lambda history: history.createdAt, reverse=True)
        return histories

    async def get_entry_history_by_doc_number_and_branch_id(
        self, doc_number: str, branch_id: str
    ) -> EntryHistoryInDb | None:
        res = (
            await self.entry_histories_ds.get_entry_history_by_doc_number_and_branch_id(
                doc_number, branch_id
            )
        )

        if res is None:
            return None

        return EntryHistoryInDb.model_validate(res)
