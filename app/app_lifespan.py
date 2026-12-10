import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from kardex.kardex_config import KardexConfig
from kardex.services import MongoService


@asynccontextmanager
async def lifespan(app: FastAPI):
    is_lite = os.getenv("LITE_MODE", "false").lower() == "true"

    if is_lite:
        KardexConfig().followTransaction = False
        KardexConfig().createFullProductProfile = True
    else:
        KardexConfig().followTransaction = True
        KardexConfig().createFullProductProfile = False

    # letInvoiceWithNegative ya no se define aquí: solo lo escribe
    # sync_negative_stock_flag() desde AppSettings.

    # Solo el cliente Mongo: indices y datos semilla son por tenant y se
    # aprovisionan con ``provision_tenant`` / ``migrate_tenants``.
    await MongoService().init_client()

    yield
