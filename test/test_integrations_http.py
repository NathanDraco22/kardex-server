"""Endpoints HTTP de integraciones: lectura, PATCH y pruebas de proveedor."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import app.api.v1.integrations.integrations_controller as controller_module
import app.api.v1.integrations.integrations_router as router_module
from app.api.v1.integrations.integrations_controller import (
    IntegrationsController,
)
from app_middleware import require_settings_access
from kardex.repos.v1.integrations import IntegrationInDb

INTEGRATIONS_URL = "/api/v1/integrations"
MATTERMOST_DEFAULTS = {
    "isActive": False,
    "url": "",
    "botToken": "",
    "reportId": "",
    "adjustmentId": "",
}
DISCORD_DEFAULTS = {
    "isActive": False,
    "reportWebhookUrl": "",
    "adjustmentWebhookUrl": "",
}
DISCORD_REPORT = "https://discord.com/api/webhooks/123/report-token"
DISCORD_ADJUST = "https://discord.com/api/webhooks/456/adjust-token"


def _integration(
    discord: dict | None = None, **mattermost: Any
) -> IntegrationInDb:
    document: dict = {
        "id": "Default",
        "createdAt": 1_700_000_000_000,
        "telegram": {"isActive": True, "reportId": "tg"},
        "mattermost": mattermost,
    }
    if discord is not None:
        document["discord"] = discord
    return IntegrationInDb.model_validate(document)


def _repo() -> MagicMock:
    return MagicMock(
        get_all_integrations=AsyncMock(return_value=[]),
        get_integration_by_id=AsyncMock(return_value=None),
        update_integration_by_id=AsyncMock(return_value=None),
    )


def _client(
    monkeypatch,
    repo: MagicMock,
    *,
    override_security: bool = True,
) -> TestClient:
    controller = IntegrationsController(integrations_repo=repo)
    app = FastAPI()
    app.include_router(
        router_module.integrations_router,
        prefix=INTEGRATIONS_URL,
    )
    if override_security:
        app.dependency_overrides[require_settings_access] = lambda: None
    monkeypatch.setattr(router_module, "integrations_controller", controller)
    return TestClient(app)


def _refresh_tool() -> SimpleNamespace:
    return SimpleNamespace(refresh_current_integration=AsyncMock())


def _dependency_calls(dependant: Any) -> set[Any]:
    calls: set[Any] = set()
    for dependency in dependant.dependencies:
        calls.add(dependency.call)
        calls.update(_dependency_calls(dependency))
    return calls


def test_router_declares_settings_access_dependency() -> None:
    declared = [
        dependency.dependency
        for dependency in router_module.integrations_router.dependencies
    ]
    assert require_settings_access in declared

    app = FastAPI()
    app.include_router(
        router_module.integrations_router,
        prefix=INTEGRATIONS_URL,
    )
    routes = [
        route
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.path.startswith(INTEGRATIONS_URL)
    ]

    assert routes
    for route in routes:
        assert require_settings_access in _dependency_calls(route.dependant)

    discord_test_routes = [
        route for route in routes if route.path.endswith("/discord/test")
    ]
    assert len(discord_test_routes) == 1


def test_request_without_auth_returns_401() -> None:
    # Sin override no se toca la BD: auth_middleware falla antes del lookup.
    app = FastAPI()
    app.include_router(
        router_module.integrations_router,
        prefix=INTEGRATIONS_URL,
    )
    client = TestClient(app)

    response = client.get(INTEGRATIONS_URL)

    assert response.status_code == 401


def test_get_all_returns_mattermost_defaults(monkeypatch) -> None:
    repo = _repo()
    repo.get_all_integrations.return_value = [
        IntegrationInDb.model_validate(
            {"id": "Default", "createdAt": 1_700_000_000_000}
        )
    ]
    client = _client(monkeypatch, repo)

    response = client.get(INTEGRATIONS_URL)

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1
    assert body["data"][0]["mattermost"] == MATTERMOST_DEFAULTS


def test_get_all_returns_discord_defaults(monkeypatch) -> None:
    repo = _repo()
    repo.get_all_integrations.return_value = [
        IntegrationInDb.model_validate(
            {"id": "Default", "createdAt": 1_700_000_000_000}
        )
    ]
    client = _client(monkeypatch, repo)

    response = client.get(INTEGRATIONS_URL)

    assert response.status_code == 200
    assert response.json()["data"][0]["discord"] == DISCORD_DEFAULTS


def test_patch_accepts_mattermost_and_returns_updated_model(
    monkeypatch,
) -> None:
    repo = _repo()
    repo.update_integration_by_id.return_value = _integration(
        isActive=True,
        url="https://mm.example.com",
        botToken="token",
        reportId="canal-reportes",
        adjustmentId="canal-ajustes",
    )
    refresh = _refresh_tool()
    monkeypatch.setattr(controller_module, "IntegrationTool", lambda: refresh)
    client = _client(monkeypatch, repo)

    response = client.patch(
        f"{INTEGRATIONS_URL}/Default",
        json={
            "mattermost": {
                "isActive": True,
                "url": "  https://mm.example.com/  ",
                "botToken": "  token  ",
                "reportId": "canal-reportes",
                "adjustmentId": "canal-ajustes",
            }
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["mattermost"]["isActive"] is True
    assert body["mattermost"]["url"] == "https://mm.example.com"
    assert body["mattermost"]["botToken"] == "token"
    assert body["mattermost"]["reportId"] == "canal-reportes"
    assert body["mattermost"]["adjustmentId"] == "canal-ajustes"

    repo.update_integration_by_id.assert_awaited_once()
    integration_id, sent_body = repo.update_integration_by_id.await_args.args
    assert integration_id == "Default"
    assert sent_body.mattermost.url == "https://mm.example.com"
    assert sent_body.mattermost.botToken == "token"
    assert sent_body.telegram is None
    refresh.refresh_current_integration.assert_awaited_once()


def test_patch_without_changes_returns_404(monkeypatch) -> None:
    repo = _repo()
    repo.update_integration_by_id.return_value = None
    refresh = _refresh_tool()
    monkeypatch.setattr(controller_module, "IntegrationTool", lambda: refresh)
    client = _client(monkeypatch, repo)

    response = client.patch(f"{INTEGRATIONS_URL}/Default", json={})

    assert response.status_code == 404
    refresh.refresh_current_integration.assert_not_awaited()


def test_patch_accepts_discord_and_returns_updated_model(monkeypatch) -> None:
    repo = _repo()
    repo.update_integration_by_id.return_value = _integration(
        discord={
            "isActive": True,
            "reportWebhookUrl": DISCORD_REPORT,
            "adjustmentWebhookUrl": DISCORD_ADJUST,
        }
    )
    refresh = _refresh_tool()
    monkeypatch.setattr(controller_module, "IntegrationTool", lambda: refresh)
    client = _client(monkeypatch, repo)

    response = client.patch(
        f"{INTEGRATIONS_URL}/Default",
        json={
            "discord": {
                "isActive": True,
                "reportWebhookUrl": f"  {DISCORD_REPORT}  ",
                "adjustmentWebhookUrl": DISCORD_ADJUST,
            }
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["discord"]["isActive"] is True
    assert body["discord"]["reportWebhookUrl"] == DISCORD_REPORT
    assert body["discord"]["adjustmentWebhookUrl"] == DISCORD_ADJUST

    repo.update_integration_by_id.assert_awaited_once()
    _, sent_body = repo.update_integration_by_id.await_args.args
    assert sent_body.discord.reportWebhookUrl == DISCORD_REPORT
    assert sent_body.discord.adjustmentWebhookUrl == DISCORD_ADJUST
    assert sent_body.telegram is None
    assert sent_body.mattermost is None
    refresh.refresh_current_integration.assert_awaited_once()


def test_patch_with_invalid_discord_webhook_returns_422(monkeypatch) -> None:
    repo = _repo()
    client = _client(monkeypatch, repo)

    response = client.patch(
        f"{INTEGRATIONS_URL}/Default",
        json={
            "discord": {
                "isActive": True,
                "reportWebhookUrl": "http://evil.com/api/webhooks/1/token",
            }
        },
    )

    assert response.status_code == 422
    repo.update_integration_by_id.assert_not_awaited()


def test_patch_discord_webhook_with_unofficial_host_returns_422(
    monkeypatch,
) -> None:
    repo = _repo()
    client = _client(monkeypatch, repo)

    response = client.patch(
        f"{INTEGRATIONS_URL}/Default",
        json={
            "discord": {
                "reportWebhookUrl": "https://discord.com.evil.com/api/webhooks/1/x",
            }
        },
    )

    assert response.status_code == 422
    repo.update_integration_by_id.assert_not_awaited()


def test_post_discord_test_returns_ok(monkeypatch) -> None:
    notifier = SimpleNamespace(notify_test_message=AsyncMock())
    monkeypatch.setattr(controller_module, "AppNotifier", lambda: notifier)
    client = _client(monkeypatch, _repo())

    response = client.post(f"{INTEGRATIONS_URL}/discord/test")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    notifier.notify_test_message.assert_awaited_once_with("discord")


def test_post_mattermost_test_returns_ok(monkeypatch) -> None:
    notifier = SimpleNamespace(notify_test_message=AsyncMock())
    monkeypatch.setattr(controller_module, "AppNotifier", lambda: notifier)
    client = _client(monkeypatch, _repo())

    response = client.post(f"{INTEGRATIONS_URL}/mattermost/test")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    notifier.notify_test_message.assert_awaited_once_with("mattermost")


def test_post_telegram_test_returns_ok(monkeypatch) -> None:
    notifier = SimpleNamespace(notify_test_message=AsyncMock())
    monkeypatch.setattr(controller_module, "AppNotifier", lambda: notifier)
    client = _client(monkeypatch, _repo())

    response = client.post(f"{INTEGRATIONS_URL}/telegram/test")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    notifier.notify_test_message.assert_awaited_once_with()
