"""El formateador adapta el énfasis de Telegram a Markdown estándar (Mattermost/Discord)."""

from core.app_notifier.message_formatter import (
    to_mattermost_markdown,
    to_standard_markdown,
)


def test_converts_single_asterisk_emphasis_to_double() -> None:
    assert to_mattermost_markdown("*Ajuste*") == "**Ajuste**"


def test_leaves_existing_double_asterisk_untouched() -> None:
    assert to_mattermost_markdown("**ya**") == "**ya**"


def test_leaves_standard_markdown_without_changes() -> None:
    text = "**Reporte Diario** de *hoy*"
    assert to_mattermost_markdown(text) == "**Reporte Diario** de **hoy**"


def test_leaves_underscore_italics_untouched() -> None:
    assert to_mattermost_markdown("_cursiva_") == "_cursiva_"


def test_leaves_urls_untouched() -> None:
    text = "Ver https://example.com/reportes/2026 y listo"
    assert to_mattermost_markdown(text) == text


def test_leaves_urls_with_asterisks_untouched() -> None:
    text = "https://example.com/*Reporte*"
    assert to_mattermost_markdown(text) == text


def test_does_not_treat_word_adjacent_asterisks_as_emphasis() -> None:
    assert to_mattermost_markdown("foo*bar*") == "foo*bar*"


def test_leaves_line_breaks_untouched() -> None:
    text = "*Linea uno*\n*Linea dos*\n\n*Linea tres*"
    assert (
        to_mattermost_markdown(text)
        == "**Linea uno**\n**Linea dos**\n\n**Linea tres**"
    )


def test_leaves_single_isolated_asterisk_untouched() -> None:
    text = "2 * 3 = 6"
    assert to_mattermost_markdown(text) == text


def test_does_not_pair_isolated_asterisks_as_emphasis() -> None:
    text = "2 * 3 = 6 y esto * no es enfasis"
    assert to_mattermost_markdown(text) == text


def test_converts_multiple_emphasis_per_line() -> None:
    text = "Ajuste *entrada* en *sucursal* por *Juan*"
    assert (
        to_mattermost_markdown(text)
        == "Ajuste **entrada** en **sucursal** por **Juan**"
    )


def test_text_without_asterisks_is_identical() -> None:
    text = "Sin ningún asterisco, con emojis 📦 y saltos\nsegunda linea"
    assert to_mattermost_markdown(text) == text


def test_empty_string_stays_empty() -> None:
    assert to_mattermost_markdown("") == ""


# ---------------------------------------------------------------------------
# to_standard_markdown (nombre canónico) y alias de compatibilidad
# ---------------------------------------------------------------------------


def test_standard_markdown_converts_single_asterisk_emphasis() -> None:
    assert to_standard_markdown("*Ajuste*") == "**Ajuste**"


def test_standard_markdown_leaves_existing_double_asterisks() -> None:
    assert to_standard_markdown("**ya**") == "**ya**"


def test_standard_markdown_leaves_urls_and_underscores() -> None:
    text = "Ver https://example.com/*Reporte* y _cursiva_"
    assert to_standard_markdown(text) == (
        "Ver https://example.com/*Reporte* y _cursiva_"
    )


def test_standard_markdown_preserves_line_breaks() -> None:
    text = "*Linea uno*\n*Linea dos*"
    assert to_standard_markdown(text) == "**Linea uno**\n**Linea dos**"


def test_alias_points_to_the_same_formatter() -> None:
    assert to_mattermost_markdown is to_standard_markdown


def test_alias_output_matches_standard_formatter() -> None:
    text = "Ajuste *entrada* en *sucursal*"
    assert to_mattermost_markdown(text) == to_standard_markdown(text)
