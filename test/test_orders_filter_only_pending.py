from unittest.mock import MagicMock

import pytest

from kardex.repos.v1.common.filter_params import OrderFilterParams
from kardex.services.mongo_collections.v1.orders_collection import OrdersCollection


class _FakeCursor:
    def __init__(self, docs):
        self._docs = docs

    def sort(self, *args, **kwargs):
        return self

    def skip(self, *args, **kwargs):
        return self

    def limit(self, *args, **kwargs):
        return self

    async def to_list(self, length=None):
        return self._docs

    async def close(self):
        return None


@pytest.mark.asyncio
async def test_fetch_paginated_orders_with_only_pending():
    col = OrdersCollection.__new__(OrdersCollection)
    fake_collection = MagicMock()
    fake_collection.find.return_value = _FakeCursor([])
    col._collection = fake_collection  # type: ignore[attr-defined]

    params = OrderFilterParams(branchId="b1", onlyPending=True)
    await col.fetch_paginated_orders(**params.model_dump(exclude_none=True))

    fake_collection.find.assert_called_once_with(
        {
            "branchId": "b1",
            "status": {"$in": ["draft", "open"]},
        }
    )


@pytest.mark.asyncio
async def test_fetch_paginated_orders_status_overrides_only_pending():
    col = OrdersCollection.__new__(OrdersCollection)
    fake_collection = MagicMock()
    fake_collection.find.return_value = _FakeCursor([])
    col._collection = fake_collection  # type: ignore[attr-defined]

    params = OrderFilterParams(branchId="b1", status="completed", onlyPending=True)
    await col.fetch_paginated_orders(**params.model_dump(exclude_none=True))

    fake_collection.find.assert_called_once_with(
        {
            "branchId": "b1",
            "status": "completed",
        }
    )
