import re

_TELEGRAM_EMPHASIS = re.compile(r"(?<![\w*/])\*(?!\s)([^*\n]*[^*\s])\*(?![\w*])")


def to_mattermost_markdown(text: str) -> str:
    """Adapta el énfasis simple de Telegram (``*texto*``) a Markdown estándar (``**texto**``).

    Los mensajes se redactan una sola vez para Telegram, donde un asterisco marca negrita.
    Mattermost interpreta un asterisco único como cursiva, así que el texto se normaliza
    justo antes de enviarlo, sin tocar ``**...**``, URLs, cursivas con ``_`` ni saltos de línea.
    """
    return _TELEGRAM_EMPHASIS.sub(r"**\1**", text)
