"""Tests de autorización de sucursales.

`BranchPolicy` es pura: decide a partir del usuario autenticado y del valor
actual de `isCommerce`, sin IO. Las pruebas del repositorio usan un datasource
falso para verificar que la decisión se aplica antes de escribir.
"""

import ast
import inspect
from typing import Any

import pytest

from kardex.core.policies import BranchPolicy
from kardex.core.policies.branches import branch_policy as policy_module
from kardex.kardex_config import KardexContext, kardexCtx
from kardex.repos.v1.branches import (
    BranchesRepository,
    CreateBranch,
    UpdateBranch,
)
from kardex.repos.v1.branches.data.branches_datasource import BranchesDataSource
from kardex.tools import BranchOperationForbidden, EtagTool


@pytest.fixture(autouse=True)
def _tenant_context():
    token = kardexCtx.set(KardexContext(businessNickname="test_tenant"))
    try:
        yield
    finally:
        kardexCtx.reset(token)


def test_root_can_create_branch() -> None:
    decision = BranchPolicy().creation_decision(auth_user_id="root")

    assert decision.allowed is True


@pytest.mark.parametrize("auth_user_id", [None, "admin", "admin-root", "user-1"])
def test_non_root_cannot_create_branch(auth_user_id: str | None) -> None:
    decision = BranchPolicy().creation_decision(auth_user_id=auth_user_id)

    assert decision.allowed is False
    assert decision.reason


@pytest.mark.parametrize("current", [True, False])
@pytest.mark.parametrize("auth_user_id", ["admin", "root", None])
def test_sending_current_commerce_value_is_allowed(
    current: bool, auth_user_id: str | None
) -> None:
    decision = BranchPolicy().commerce_change_decision(
        auth_user_id=auth_user_id,
        current_is_commerce=current,
        requested_is_commerce=current,
    )

    assert decision.allowed is True


@pytest.mark.parametrize("auth_user_id", ["admin", "root", None])
def test_omitting_commerce_value_is_allowed(auth_user_id: str | None) -> None:
    decision = BranchPolicy().commerce_change_decision(
        auth_user_id=auth_user_id,
        current_is_commerce=True,
        requested_is_commerce=None,
    )

    assert decision.allowed is True


@pytest.mark.parametrize("current,requested", [(True, False), (False, True)])
def test_root_can_change_commerce_value(current: bool, requested: bool) -> None:
    decision = BranchPolicy().commerce_change_decision(
        auth_user_id="root",
        current_is_commerce=current,
        requested_is_commerce=requested,
    )

    assert decision.allowed is True


@pytest.mark.parametrize("current,requested", [(True, False), (False, True)])
@pytest.mark.parametrize("auth_user_id", [None, "admin", "user-1"])
def test_non_root_cannot_change_commerce_value(
    current: bool, requested: bool, auth_user_id: str | None
) -> None:
    decision = BranchPolicy().commerce_change_decision(
        auth_user_id=auth_user_id,
        current_is_commerce=current,
        requested_is_commerce=requested,
    )

    assert decision.allowed is False
    assert decision.reason


def test_policy_module_has_no_io_imports() -> None:
    tree = ast.parse(inspect.getsource(policy_module))
    imported_modules = set()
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


class _FakeBranchesDataSource(BranchesDataSource):
    def __init__(self, current: dict[str, Any] | None = None) -> None:
        self.current = current
        self.created: dict[str, Any] | None = None
        self.updated: dict[str, Any] | None = None
        self.get_calls = 0

    async def create_branch(self, branch: dict[str, Any]) -> dict[str, Any]:
        self.created = branch
        return branch

    async def get_branch_by_id(self, branch_id: str) -> dict[str, Any] | None:
        self.get_calls += 1
        return self.current

    async def update_branch_by_id(
        self, branch_id: str, branch: dict[str, Any]
    ) -> dict[str, Any] | None:
        if self.current is None:
            return None
        self.updated = branch
        return {**self.current, **branch}


def _current_branch(*, is_commerce: bool = True) -> dict[str, Any]:
    return {
        "id": "branch-1",
        "name": "Sucursal",
        "isCommerce": is_commerce,
        "createdAt": 1,
    }


@pytest.mark.asyncio
async def test_repository_blocks_non_root_creation() -> None:
    data_source = _FakeBranchesDataSource()
    repository = BranchesRepository(branches_ds=data_source)

    with pytest.raises(BranchOperationForbidden):
        await repository.create_branch(
            CreateBranch(name="Nueva"), auth_user_id="admin"
        )

    assert data_source.created is None


@pytest.mark.asyncio
async def test_repository_allows_root_creation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_source = _FakeBranchesDataSource()
    repository = BranchesRepository(branches_ds=data_source)

    async def _noop(self: EtagTool) -> None:
        return None

    monkeypatch.setattr(EtagTool, "update_branches_etags", _noop)

    branch = await repository.create_branch(
        CreateBranch(name="Nueva"), auth_user_id="root"
    )

    assert branch.name == "Nueva"
    assert data_source.created is not None


@pytest.mark.asyncio
async def test_repository_blocks_non_root_commerce_change() -> None:
    data_source = _FakeBranchesDataSource(current=_current_branch(is_commerce=True))
    repository = BranchesRepository(branches_ds=data_source)

    with pytest.raises(BranchOperationForbidden):
        await repository.update_branch_by_id(
            "branch-1", UpdateBranch(isCommerce=False), auth_user_id="admin"
        )

    assert data_source.updated is None


@pytest.mark.asyncio
async def test_repository_allows_root_commerce_change() -> None:
    data_source = _FakeBranchesDataSource(current=_current_branch(is_commerce=True))
    repository = BranchesRepository(branches_ds=data_source)

    branch = await repository.update_branch_by_id(
        "branch-1", UpdateBranch(isCommerce=False), auth_user_id="root"
    )

    assert branch is not None
    assert branch.isCommerce is False
    assert data_source.updated is not None


@pytest.mark.asyncio
async def test_repository_allows_non_root_edit_when_commerce_value_is_unchanged() -> None:
    data_source = _FakeBranchesDataSource(current=_current_branch(is_commerce=True))
    repository = BranchesRepository(branches_ds=data_source)

    branch = await repository.update_branch_by_id(
        "branch-1",
        UpdateBranch(name="Renombrada", isCommerce=True),
        auth_user_id="admin",
    )

    assert branch is not None
    assert branch.name == "Renombrada"
    assert data_source.updated is not None


@pytest.mark.asyncio
async def test_repository_does_not_read_branch_when_commerce_is_omitted() -> None:
    data_source = _FakeBranchesDataSource(current=_current_branch(is_commerce=True))
    repository = BranchesRepository(branches_ds=data_source)

    branch = await repository.update_branch_by_id(
        "branch-1", UpdateBranch(name="Renombrada"), auth_user_id="admin"
    )

    assert branch is not None
    assert data_source.get_calls == 0
    assert data_source.updated is not None
