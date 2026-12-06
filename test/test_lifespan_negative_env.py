"""Regresión: el entorno no controla `KardexConfig.letInvoiceWithNegative`.

`LITE_MODE` sigue ajustando `followTransaction` y `createFullProductProfile`,
pero ni `LITE_MODE` ni `LET_NEGATIVE` deben escribir la bandera de stock
negativo. Esa bandera solo la sincroniza `sync_negative_stock_flag` desde
`AppSettings.allowNegativeStock`.
"""

from collections.abc import Iterator
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI

from app_lifespan import lifespan
from kardex.kardex_config import KardexConfig


@pytest.fixture(autouse=True)
def _restore_kardex_config() -> Iterator[None]:
    config = KardexConfig()
    original = (
        config.letInvoiceWithNegative,
        config.followTransaction,
        config.createFullProductProfile,
    )
    try:
        yield
    finally:
        (
            config.letInvoiceWithNegative,
            config.followTransaction,
            config.createFullProductProfile,
        ) = original


@pytest.mark.asyncio
async def test_lite_mode_does_not_change_negative_invoice_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = KardexConfig()
    config.letInvoiceWithNegative = False

    monkeypatch.setenv("LITE_MODE", "true")
    monkeypatch.setenv("LET_NEGATIVE", "true")
    monkeypatch.setenv("MODE", "DEV")

    init_services = AsyncMock()

    with (
        patch("app_lifespan.init_services", init_services),
        patch("app_lifespan.AppScheduler"),
    ):
        async with lifespan(FastAPI()):
            pass

    init_services.assert_awaited_once()
    # Ni LITE_MODE ni LET_NEGATIVE pueden tocar la bandera de negativos.
    assert config.letInvoiceWithNegative is False
    # LITE_MODE sigue controlando las otras dos banderas.
    assert config.followTransaction is False
    assert config.createFullProductProfile is True
