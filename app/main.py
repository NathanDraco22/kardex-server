import logging
import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from api.v1.router import router_v1
from app_lifespan import lifespan
from regis_exception_handlers import register_exception_handlers
from scalar_fastapi import get_scalar_api_reference

load_dotenv()

# Las URLs de webhooks de Discord y del bot de Telegram contienen tokens secretos;
# forzamos a httpx/httpcore a WARNING para que no registren esas URLs a nivel INFO.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

current_mode = os.getenv("MODE")
open_api_url = "/openapi.json"
if current_mode == "PROD":
    open_api_url = None


app = FastAPI(
    title="Neptuno Server",
    openapi_url=open_api_url,
    lifespan=lifespan,
)


@app.get("/sdoc", include_in_schema=False)
async def get_sdoc():
    return get_scalar_api_reference(openapi_url=app.openapi_url)


register_exception_handlers(app)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router_v1, prefix="/api/v1")


@app.get("/scalar", include_in_schema=False)
async def scalar_html():
    return get_scalar_api_reference(
        openapi_url=app.openapi_url,
        scalar_proxy_url="https://proxy.scalar.com",
    )
