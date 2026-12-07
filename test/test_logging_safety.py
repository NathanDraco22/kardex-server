"""Seguridad de logging: ``app.main`` degrada httpx/httpcore a WARNING (H1).

httpx registra a nivel INFO la URL completa de cada petición; los webhooks de
Discord y del bot de Telegram llevan tokens en la ruta. Importar ``app.main``
(lado del arranque real del servidor) debe dejar ambos loggers en WARNING para
que esas URLs con secretos nunca lleguen a los logs.

Importar ``app.main`` en pytest solo construye la ``FastAPI`` y registra
routers/handlers; no abre conexiones a MongoDB ni ejecuta el lifespan, por lo
que no hay efectos colaterales problemáticos.
"""

import importlib
import logging


def test_app_main_keeps_httpx_logger_at_warning() -> None:
    importlib.import_module("app.main")

    assert logging.getLogger("httpx").level == logging.WARNING


def test_app_main_keeps_httpcore_logger_at_warning() -> None:
    importlib.import_module("app.main")

    assert logging.getLogger("httpcore").level == logging.WARNING


def test_http_loggers_are_explicitly_configured_not_inherited() -> None:
    """El nivel debe estar fijado en el logger, no heredado del root (NOTSET)."""
    importlib.import_module("app.main")

    httpx_logger = logging.getLogger("httpx")
    httpcore_logger = logging.getLogger("httpcore")

    assert httpx_logger.level != logging.NOTSET
    assert httpcore_logger.level != logging.NOTSET
    assert logging.getLevelName(httpx_logger.level) == "WARNING"
    assert logging.getLevelName(httpcore_logger.level) == "WARNING"
