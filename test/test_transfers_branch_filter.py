import asyncio
from unittest.mock import MagicMock

from kardex.repos.v1.common.filter_params.transfer_filter_params import (
    TransferFilterParams,
)
from kardex.services.mongo_collections.v1.transfers_collection import (
    TransfersCollection,
)


class _FakeCursor:
    def __init__(self, docs: list[dict]):
        self._docs = docs

    def sort(self, *_args, **_kwargs):
        return self

    def skip(self, *_args, **_kwargs):
        return self

    def limit(self, *_args, **_kwargs):
        return self

    async def to_list(self, length=None):
        return self._docs

    async def close(self):
        return None


def test_transfer_filter_params_accepts_branch_id():
    params = TransferFilterParams(branchId="b1", status="inTransit")
    dumped = params.model_dump(exclude_none=True)
    assert dumped["branchId"] == "b1"
    assert dumped["status"] == "inTransit"


def test_fetch_all_transfers_uses_or_when_branch_id_without_origin_or_destination():
    collection_instance = TransfersCollection.__new__(TransfersCollection)
    fake_mongo = MagicMock()
    fake_mongo.find.return_value = _FakeCursor([])
    collection_instance._collection = fake_mongo

    asyncio.run(
        collection_instance.fetch_all_transfers(
            branchId="branch-1", status="inTransit", offset=0, limit=50
        )
    )

    fake_mongo.find.assert_called_once_with(
        {
            "status": "inTransit",
            "$or": [{"origin": "branch-1"}, {"destination": "branch-1"}],
        }
    )


def test_fetch_all_transfers_prefers_explicit_origin_over_branch_id():
    collection_instance = TransfersCollection.__new__(TransfersCollection)
    fake_mongo = MagicMock()
    fake_mongo.find.return_value = _FakeCursor([])
    collection_instance._collection = fake_mongo

    asyncio.run(
        collection_instance.fetch_all_transfers(
            branchId="branch-1", origin="branch-1", offset=0, limit=50
        )
    )

    fake_mongo.find.assert_called_once_with({"origin": "branch-1"})


def test_fetch_all_transfers_prefers_explicit_destination_over_branch_id():
    collection_instance = TransfersCollection.__new__(TransfersCollection)
    fake_mongo = MagicMock()
    fake_mongo.find.return_value = _FakeCursor([])
    collection_instance._collection = fake_mongo

    asyncio.run(
        collection_instance.fetch_all_transfers(
            branchId="branch-1", destination="branch-2", offset=0, limit=50
        )
    )

    fake_mongo.find.assert_called_once_with({"destination": "branch-2"})


def test_fetch_all_transfers_without_branch_filters():
    collection_instance = TransfersCollection.__new__(TransfersCollection)
    fake_mongo = MagicMock()
    fake_mongo.find.return_value = _FakeCursor([])
    collection_instance._collection = fake_mongo

    asyncio.run(collection_instance.fetch_all_transfers(offset=0, limit=50))

    fake_mongo.find.assert_called_once_with({})
