import asyncio

import pytest

from kardex.kardex_config import KardexContext, kardexCtx
from kardex.tools.kardex_exceptions import InvalidOperation
from kardex.tools.tenant_locks import (
    acquire_tenant_lock,
    get_tenant_lock,
    reset_tenant_locks,
)


@pytest.fixture(autouse=True)
def _reset_locks():
    reset_tenant_locks()
    yield
    reset_tenant_locks()


def test_default_context_uses_single_lock():
    token = kardexCtx.set(KardexContext())
    try:
        invoice_lock = get_tenant_lock("invoice")

        assert get_tenant_lock("invoice") is invoice_lock
        assert get_tenant_lock("adjust") is not invoice_lock
    finally:
        kardexCtx.reset(token)


def test_same_tenant_and_namespace_share_lock():
    token = kardexCtx.set(KardexContext(businessNickname="tienda-a"))
    try:
        invoice_lock = get_tenant_lock("invoice")

        assert get_tenant_lock("invoice") is invoice_lock
        assert get_tenant_lock("adjust") is not invoice_lock
    finally:
        kardexCtx.reset(token)


def test_locks_are_isolated_per_tenant():
    token_a = kardexCtx.set(KardexContext(businessNickname="tienda-a"))
    try:
        lock_a = get_tenant_lock("invoice")

        token_b = kardexCtx.set(KardexContext(businessNickname="tienda-b"))
        try:
            lock_b = get_tenant_lock("invoice")

            assert lock_b is not lock_a
            assert get_tenant_lock("adjust") is not lock_b
        finally:
            kardexCtx.reset(token_b)

        assert get_tenant_lock("invoice") is lock_a
    finally:
        kardexCtx.reset(token_a)


def test_tenant_nickname_is_normalized():
    token_a = kardexCtx.set(KardexContext(businessNickname="  Tienda-A  "))
    try:
        lock_a = get_tenant_lock("invoice")

        token_b = kardexCtx.set(KardexContext(businessNickname="tienda-a"))
        try:
            assert get_tenant_lock("invoice") is lock_a
        finally:
            kardexCtx.reset(token_b)
    finally:
        kardexCtx.reset(token_a)


@pytest.mark.asyncio
async def test_acquiring_one_tenant_does_not_block_another():
    token_a = kardexCtx.set(KardexContext(businessNickname="tienda-a"))
    try:
        async with acquire_tenant_lock("invoice", timeout=1):
            token_b = kardexCtx.set(KardexContext(businessNickname="tienda-b"))
            try:
                async with acquire_tenant_lock("invoice", timeout=0.5):
                    pass
            finally:
                kardexCtx.reset(token_b)
    finally:
        kardexCtx.reset(token_a)


@pytest.mark.asyncio
async def test_same_tenant_coroutines_serialize_and_timeout():
    token = kardexCtx.set(KardexContext(businessNickname="tienda-a"))
    entered = asyncio.Event()
    release = asyncio.Event()

    async def holder():
        async with acquire_tenant_lock("invoice", timeout=1):
            entered.set()
            await release.wait()

    async def waiter():
        await entered.wait()
        with pytest.raises(InvalidOperation, match="Server is too busy"):
            async with acquire_tenant_lock("invoice", timeout=0.05):
                pass

    holder_task = asyncio.create_task(holder())
    try:
        await waiter()
    finally:
        release.set()
        await holder_task
        kardexCtx.reset(token)
