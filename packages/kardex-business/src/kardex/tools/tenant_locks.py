"""Locks de concurrencia con alcance por tenant.

En despliegues single-tenant (``kardexCtx`` sin nickname) todos los requests
comparten el lock ``__single_tenant__``, preservando el comportamiento previo
de un unico ``asyncio.Lock`` global por namespace. En despliegues multi-tenant
el middleware publica el nickname en ``kardexCtx`` y cada tenant obtiene su
propio lock, evitando bloquear a otros negocios.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from kardex.kardex_config import kardexCtx
from kardex.tools.kardex_exceptions import InvalidOperation

_SINGLE_TENANT_KEY = "__single_tenant__"

_locks: dict[tuple[str, str], asyncio.Lock] = {}


def _tenant_key() -> str:
    nickname = (kardexCtx.get().businessNickname or "").strip().lower()
    return nickname or _SINGLE_TENANT_KEY


def get_tenant_lock(namespace: str) -> asyncio.Lock:
    """Devuelve el lock del tenant activo para el namespace indicado."""

    key = (namespace, _tenant_key())
    lock = _locks.get(key)

    if lock is None:
        lock = asyncio.Lock()
        _locks[key] = lock

    return lock


@asynccontextmanager
async def acquire_tenant_lock(
    namespace: str, timeout: float = 7
) -> AsyncIterator[asyncio.Lock]:
    """Adquiere el lock del tenant, lo libera al salir y traduce el timeout.

    Si el lock no se obtiene dentro de ``timeout`` segundos se lanza
    ``InvalidOperation`` con el mismo mensaje que usan los flujos al agotar
    sus reintentos, en lugar de propagar un ``TimeoutError`` crudo.
    """

    lock = get_tenant_lock(namespace)

    try:
        await asyncio.wait_for(lock.acquire(), timeout=timeout)
    except TimeoutError as exc:
        raise InvalidOperation("Server is too busy, please try again later") from exc

    try:
        yield lock
    finally:
        lock.release()


def reset_tenant_locks() -> None:
    """Limpia el registro de locks (uso en pruebas)."""

    _locks.clear()
