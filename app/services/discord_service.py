import logging
from typing import Self

import httpx

logger = logging.getLogger(__name__)

DEFAULT_CHUNK_LIMIT = 1900


def split_message(text: str, limit: int = DEFAULT_CHUNK_LIMIT) -> list[str]:
    """Divide un mensaje en fragmentos que respeten el límite de Discord.

    Discord acepta hasta 2000 caracteres por mensaje; el default deja margen.
    Prioriza cortes por saltos de línea conservándolos; si una sola línea supera
    ``limit`` la corta en trozos de ese tamaño. No genera fragmentos vacíos.
    """
    if not text:
        return []

    if len(text) <= limit:
        return [text]

    chunks: list[str] = []
    current = ""

    for line in text.splitlines(keepends=True):
        if len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            for start in range(0, len(line), limit):
                piece = line[start : start + limit]
                if piece:
                    chunks.append(piece)
            continue

        if len(current) + len(line) > limit:
            if current:
                chunks.append(current)
            current = line
        else:
            current += line

    if current:
        chunks.append(current)

    return chunks


class DiscordService:
    _instance: Self | None = None

    def __new__(cls) -> Self:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    async def send_message(self, webhook_url: str, text: str) -> None:
        if not webhook_url or not text or not text.strip():
            return

        headers = {"Content-Type": "application/json"}

        try:
            async with httpx.AsyncClient() as client:
                for fragment in split_message(text):
                    payload = {
                        "content": fragment,
                        "username": "Neptuno App",
                        "avatar_url": "https://storage.googleapis.com/neptuno_bucket/avatar/neptuno_icon_desktop.png",
                        "allowed_mentions": {"parse": []},
                    }
                    response = await client.post(
                        webhook_url,
                        headers=headers,
                        json=payload,
                        timeout=2.0,
                    )
                    if response.status_code not in (200, 204):
                        logger.warning(
                            "Error al enviar mensaje a Discord: %s",
                            response.status_code,
                        )
        except (httpx.HTTPError, httpx.InvalidURL):
            # InvalidURL NO hereda de HTTPError: una URL malformada debe seguir
            # siendo fail-safe. Nunca se registra la URL ni el token.
            logger.warning("Fallo de red al enviar mensaje a Discord")
