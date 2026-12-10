import pytest

from kardex.services.mongo_collections.v1.products_collection import ProductsCollection


@pytest.mark.asyncio
async def test_fetch_paginated_products_uses_deterministic_sort(monkeypatch) -> None:
    """El sort de paginación debe desempatar por `id` para evitar repeticiones entre páginas."""
    calls: dict[str, object] = {}

    class _FakeCursor:
        def sort(self, key_or_list, direction=None):
            calls["sort"] = key_or_list
            return self

        def skip(self, offset: int):
            calls["skip"] = offset
            return self

        def limit(self, limit: int):
            calls["limit"] = limit
            return self

        async def to_list(self, length=None):
            return [{"id": "p1", "name": "Producto"}]

        async def close(self) -> None:
            return None

    class _FakeCollection:
        def find(self, query):
            calls["query"] = query
            return _FakeCursor()

    col = ProductsCollection.__new__(ProductsCollection)
    monkeypatch.setattr(col, "_collection", _FakeCollection(), raising=False)

    result = await col.fetch_paginated_products(offset=50, limit=25)

    assert len(result) == 1
    assert calls["sort"] == [("name", 1), ("id", 1)]
    assert calls["skip"] == 50
    assert calls["limit"] == 25
