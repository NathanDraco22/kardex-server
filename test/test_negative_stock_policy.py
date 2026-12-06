"""Tests unitarios de `NegativeStockPolicy`.

La policy interpreta `AppSettings.allowNegativeStock` sin IO: no consulta Mongo,
`AppSettingsTool` ni FastAPI. `settings=None` es conservador (`False`).
"""

import ast
import inspect
from types import SimpleNamespace
from typing import cast

import pytest

from kardex.core.policies import NegativeStockPolicy
from kardex.core.policies.inventory import negative_stock_policy as policy_module
from kardex.repos.v1.app_settings import AppSettingInDb


def _settings(**overrides: object) -> AppSettingInDb:
    data: dict[str, object] = {"id": "Default", "createdAt": 0}
    data.update(overrides)
    return AppSettingInDb.model_validate(data)


def test_missing_settings_blocks_negative_stock() -> None:
    assert NegativeStockPolicy(None).allows_invoice_negative is False


@pytest.mark.parametrize("allow_negative", [True, False])
def test_policy_returns_allow_negative_stock(allow_negative: bool) -> None:
    policy = NegativeStockPolicy(
        _settings(allowNegativeStock=allow_negative)
    )

    assert policy.allows_invoice_negative is allow_negative


def test_policy_ignores_unrelated_settings() -> None:
    settings = _settings(
        allowNegativeStock=True,
        useOrders=False,
        useQuotations=False,
        useShifts=True,
        roundUpInvoiceTotals=True,
        followTransaction=False,
    )

    assert NegativeStockPolicy(settings).allows_invoice_negative is True


def test_policy_is_duck_typed_and_normalizes_truthiness() -> None:
    # No exige un AppSettingInDb completo: solo lee el atributo.
    settings = cast(
        AppSettingInDb, SimpleNamespace(allowNegativeStock=1)
    )

    assert NegativeStockPolicy(settings).allows_invoice_negative is True


def test_policy_module_has_no_io_imports() -> None:
    tree = ast.parse(inspect.getsource(policy_module))
    imported_modules = set()
    # Solo imports de nivel superior: el import de `AppSettingInDb` vive bajo
    # `TYPE_CHECKING` y no se ejecuta en runtime.
    for node in tree.body:
        if isinstance(node, ast.Import):
            imported_modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported_modules.add(node.module)

    for module_name in imported_modules:
        for forbidden in ("fastapi", "mongo", "kardex.tools", "kardex.repos"):
            assert not module_name.startswith(forbidden), module_name
        assert module_name != "session", module_name
        assert module_name != "requests", module_name
