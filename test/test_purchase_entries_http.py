from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import app.api.v1.purchase_entries.purchase_entries_router as router_module
from app.api.v1.depends import get_branch_id
from app.api.v1.purchase_entries.purchase_entries_controller import (
    PurchaseEntriesController,
)

PURCHASE_ENTRIES_URL = "/api/v1/purchase-entries"


def _user(
    *,
    branches: list[str] | None = None,
    role_name: str = "Vendedor",
    username: str = "juan",
    user_id: str = "u1",
) -> Any:
    return SimpleNamespace(
        id=user_id,
        username=username,
        branches=["b1"] if branches is None else branches,
        userRole=SimpleNamespace(name=role_name),
    )


def _repo() -> Any:
    return MagicMock(
        get_paginated_purchase_entries=AsyncMock(return_value=[]),
        get_purchase_entry_by_id=AsyncMock(return_value=None),
    )


def _branches_tool() -> Any:
    branches = {
        branch_id: SimpleNamespace(id=branch_id)
        for branch_id in ("b1", "b2")
    }
    return SimpleNamespace(
        get_branch_by_id=lambda branch_id: branches.get(branch_id),
    )


def _client(monkeypatch, *, user: Any, repo: Any) -> TestClient:
    controller = PurchaseEntriesController(
        purchase_entries_repo=repo,
        purchase_entry_manager=MagicMock(),
        expiration_logs_repo=MagicMock(
            create_many_expiration_logs=AsyncMock(),
        ),
        users_repo=MagicMock(
            get_user_by_id=AsyncMock(return_value=user),
        ),
        branches_tool=_branches_tool(),
    )
    app = FastAPI()
    app.include_router(
        router_module.purchase_entries_router,
        prefix=PURCHASE_ENTRIES_URL,
    )

    def _fake_auth(req: Request) -> None:
        req.state.auth_user_id = user.id
        req.state.auth_username = user.username

    app.dependency_overrides[router_module.auth_middleware] = _fake_auth
    monkeypatch.setattr(
        router_module,
        "purchase_entries_controller",
        controller,
    )
    return TestClient(app)


def test_list_accepts_x_branch_for_assigned_branch(monkeypatch):
    repo = _repo()
    client = _client(
        monkeypatch,
        user=_user(branches=["b1"]),
        repo=repo,
    )

    response = client.get(
        PURCHASE_ENTRIES_URL,
        headers={"X-Branch": "b1"},
    )

    assert response.status_code == 200
    assert response.json() == {"count": 0, "data": []}
    sent_params = repo.get_paginated_purchase_entries.call_args.args[0]
    assert sent_params.branchId == "b1"


def test_list_accepts_legacy_branch_id_header(monkeypatch):
    client = _client(
        monkeypatch,
        user=_user(branches=["b1"]),
        repo=_repo(),
    )

    response = client.get(
        PURCHASE_ENTRIES_URL,
        headers={"branch-id": "b1"},
    )

    assert response.status_code == 200


def test_list_without_branch_header_returns_400(monkeypatch):
    client = _client(
        monkeypatch,
        user=_user(branches=["b1"]),
        repo=_repo(),
    )

    response = client.get(PURCHASE_ENTRIES_URL)

    assert response.status_code == 400
    assert "sucursal" in response.json()["detail"].lower()


def test_list_rejects_branch_outside_user_branches(monkeypatch):
    client = _client(
        monkeypatch,
        user=_user(branches=["b1"]),
        repo=_repo(),
    )

    response = client.get(
        PURCHASE_ENTRIES_URL,
        headers={"X-Branch": "b2"},
    )

    assert response.status_code == 403


def test_list_rejects_unknown_branch(monkeypatch):
    client = _client(
        monkeypatch,
        user=_user(branches=["b1"]),
        repo=_repo(),
    )

    response = client.get(
        PURCHASE_ENTRIES_URL,
        headers={"X-Branch": "b404"},
    )

    assert response.status_code == 404


def test_list_rejects_user_without_assigned_branches(monkeypatch):
    client = _client(
        monkeypatch,
        user=_user(branches=[]),
        repo=_repo(),
    )

    response = client.get(
        PURCHASE_ENTRIES_URL,
        headers={"X-Branch": "b1"},
    )

    assert response.status_code == 403


def test_list_allows_admin_without_explicit_branches(monkeypatch):
    client = _client(
        monkeypatch,
        user=_user(branches=[], role_name="Admin"),
        repo=_repo(),
    )

    response = client.get(
        PURCHASE_ENTRIES_URL,
        headers={"X-Branch": "b2"},
    )

    assert response.status_code == 200


def test_list_allows_root_user_id_without_explicit_branches(monkeypatch):
    client = _client(
        monkeypatch,
        user=_user(branches=[], user_id="root", username="Neptuno"),
        repo=_repo(),
    )

    response = client.get(
        PURCHASE_ENTRIES_URL,
        headers={"X-Branch": "b2"},
    )

    assert response.status_code == 200


def test_list_rejects_non_root_user_with_username_root(monkeypatch):
    client = _client(
        monkeypatch,
        user=_user(branches=["b1"], user_id="u1", username="root"),
        repo=_repo(),
    )

    response = client.get(
        PURCHASE_ENTRIES_URL,
        headers={"X-Branch": "b2"},
    )

    assert response.status_code == 403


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
