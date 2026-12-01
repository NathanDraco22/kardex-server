from typing import Any
from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import app.api.v1.purchase_entries.purchase_entries_router as router_module
from app.api.v1.depends import get_branch_id
from app.api.v1.purchase_entries.purchase_entries_controller import (
    PurchaseEntriesController,
)
from kardex.repos.v1.common.models import UserInfo
from kardex.repos.v1.purchase_entries import PurchaseEntryInDb

PURCHASE_ENTRIES_URL = "/api/v1/purchase-entries"


def _purchase_entry() -> PurchaseEntryInDb:
    return PurchaseEntryInDb.model_validate(
        {
            "id": "pe1",
            "docNumber": "C-0001",
            "supplierId": "s1",
            "docDate": 1_700_000_000_000,
            "branchId": "b1",
            "items": [
                {
                    "productId": "p1",
                    "productName": "Producto",
                    "quantity": 1,
                    "cost": 1000,
                }
            ],
            "createdBy": {"id": "u1", "name": "juan"},
            "createdAt": 1_700_000_000_000,
        }
    )


def _repo() -> Any:
    return MagicMock(
        get_paginated_purchase_entries=AsyncMock(return_value=[]),
        get_purchase_entry_by_id=AsyncMock(return_value=None),
    )


def _client(
    monkeypatch,
    *,
    repo: Any,
    manager: Any | None = None,
    user_id: str | None = "u1",
    username: str | None = "juan",
) -> TestClient:
    controller = PurchaseEntriesController(
        purchase_entries_repo=repo,
        purchase_entry_manager=manager or MagicMock(),
        expiration_logs_repo=MagicMock(
            create_many_expiration_logs=AsyncMock(),
        ),
    )
    app = FastAPI()
    app.include_router(
        router_module.purchase_entries_router,
        prefix=PURCHASE_ENTRIES_URL,
    )

    def _fake_auth(req: Request) -> None:
        if user_id is not None:
            req.state.auth_user_id = user_id
        if username is not None:
            req.state.auth_username = username

    app.dependency_overrides[router_module.auth_middleware] = _fake_auth
    monkeypatch.setattr(
        router_module,
        "purchase_entries_controller",
        controller,
    )
    return TestClient(app)


def test_list_accepts_x_branch(monkeypatch):
    repo = _repo()
    client = _client(monkeypatch, repo=repo)

    response = client.get(
        PURCHASE_ENTRIES_URL,
        headers={"X-Branch": "b1"},
    )

    assert response.status_code == 200
    assert response.json() == {"count": 0, "data": []}
    sent_params = repo.get_paginated_purchase_entries.call_args.args[0]
    assert sent_params.branchId == "b1"


def test_list_accepts_legacy_branch_id_header(monkeypatch):
    client = _client(monkeypatch, repo=_repo())

    response = client.get(
        PURCHASE_ENTRIES_URL,
        headers={"branch-id": "b1"},
    )

    assert response.status_code == 200


def test_list_without_branch_header_returns_400(monkeypatch):
    client = _client(monkeypatch, repo=_repo())

    response = client.get(PURCHASE_ENTRIES_URL)

    assert response.status_code == 400
    assert "sucursal" in response.json()["detail"].lower()


def test_create_uses_actor_from_jwt_not_body(monkeypatch):
    manager = MagicMock(
        create_purchase_entry=AsyncMock(return_value=_purchase_entry()),
    )
    client = _client(monkeypatch, repo=_repo(), manager=manager)

    response = client.post(
        PURCHASE_ENTRIES_URL,
        headers={"X-Branch": "b1"},
        json={
            "supplierId": "s1",
            "supplierDocNumber": "F-001",
            "docDate": 1_700_000_000_000,
            "items": [
                {
                    "productId": "p1",
                    "quantity": 1,
                    "cost": 1000,
                }
            ],
            "createdBy": {"id": "body-user", "name": "Body"},
        },
    )

    assert response.status_code == 200
    kwargs = manager.create_purchase_entry.call_args.kwargs
    assert kwargs["branch_id"] == "b1"
    assert kwargs["created_by"] == UserInfo(id="u1", name="juan")
    body = manager.create_purchase_entry.call_args.args[0]
    assert "createdBy" not in body.model_dump()


def test_create_without_auth_returns_401(monkeypatch):
    manager = MagicMock()
    client = _client(
        monkeypatch,
        repo=_repo(),
        manager=manager,
        user_id=None,
        username=None,
    )

    response = client.post(
        PURCHASE_ENTRIES_URL,
        headers={"X-Branch": "b1"},
        json={
            "supplierId": "s1",
            "docDate": 1_700_000_000_000,
            "items": [
                {
                    "productId": "p1",
                    "quantity": 1,
                    "cost": 1000,
                }
            ],
        },
    )

    assert response.status_code == 401
    manager.create_purchase_entry.assert_not_called()


def _dependency_calls(dependant: Any) -> set[Any]:
    calls: set[Any] = set()
    for dependency in dependant.dependencies:
        calls.add(dependency.call)
        calls.update(_dependency_calls(dependency))
    return calls


def test_every_purchase_entry_route_depends_on_branch_header():
    app = FastAPI()
    app.include_router(
        router_module.purchase_entries_router,
        prefix=PURCHASE_ENTRIES_URL,
    )
    routes = [
        route
        for route in app.routes
        if getattr(route, "path", "").startswith(PURCHASE_ENTRIES_URL)
    ]

    assert len(routes) == 7
    for route in routes:
        assert get_branch_id in _dependency_calls(
            getattr(route, "dependant")
        )
