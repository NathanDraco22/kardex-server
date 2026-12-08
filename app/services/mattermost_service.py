import logging
from typing import Self

import httpx

logger = logging.getLogger(__name__)


class MattermostService:
    _instance: Self | None = None

    def __new__(cls) -> Self:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    async def send_message(
        self, base_url: str, bot_token: str, channel_id: str, text: str
    ) -> None:
        if not base_url or not bot_token or not channel_id:
            return

        url = f"{base_url.rstrip('/')}/api/v4/posts"
        headers = {
            "Authorization": f"Bearer {bot_token}",
            "Content-Type": "application/json",
        }
        payload = {"channel_id": channel_id, "message": text}

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    url, headers=headers, json=payload, timeout=2.0
                )
                if response.status_code not in (200, 201):
                    logger.warning(
                        "Error al enviar mensaje a Mattermost: %s",
                        response.status_code,
                    )
        except (httpx.HTTPError, httpx.InvalidURL):
            logger.warning("Fallo de red al enviar mensaje a Mattermost")
