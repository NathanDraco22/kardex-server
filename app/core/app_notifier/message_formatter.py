import re

_TELEGRAM_EMPHASIS = re.compile(r"(?<![\w*/])\*(?!\s)([^*\n]*[^*\s])\*(?![\w*])")


def to_standard_markdown(text: str) -> str:
    """Adapta el énfasis simple de Telegram (``*texto*``) a Markdown estándar (``**texto**``).

    Los mensajes se redactan una sola vez para Telegram, donde un asterisco marca negrita.
    Mattermost y Discord interpretan un asterisco único como cursiva, así que el texto se
    normaliza justo antes de enviarlo, sin tocar ``**...**``, URLs, cursivas con ``_`` ni
    saltos de línea.
    """
    return _TELEGRAM_EMPHASIS.sub(r"**\1**", text)


# Compatibilidad: el nombre anterior se mantiene para no romper consumidores.
to_mattermost_markdown = to_standard_markdown
