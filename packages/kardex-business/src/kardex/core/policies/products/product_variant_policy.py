"""Reglas puras de producto padre/hijos para variantes.

La policy no consulta Mongo ni conoce FastAPI: recibe modelos o diccionarios
de dominio y devuelve valores normalizados o lanza `InvalidOperation`.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

from kardex.tools import InvalidOperation

MAX_VARIANT_AXES = 2
MAX_VARIANTS_PER_REQUEST = 100
MAX_CHILDREN_PER_PARENT = 200

PARENT_VARIANT_OPERATION_MESSAGE = (
    "No se puede operar directamente sobre un producto padre; "
    "seleccione una variante."
)


def _get_value(source: Any, key: str, default: Any = None) -> Any:
    if isinstance(source, Mapping):
        return source.get(key, default)
    return getattr(source, key, default)


def _slug_ascii(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9]+", "-", ascii_value).strip("-").upper()


def _short_axis_segment(value: str, max_length: int = 3) -> str:
    slug = _slug_ascii(value).replace("-", "")
    return slug[:max_length]


class ProductVariantPolicy:
    """Invariantes y helpers deterministas para variantes de producto."""

    @classmethod
    def normalize_variant_axes(cls, axes: Iterable[str] | None) -> list[str]:
        """Normaliza y valida entre 1 y 2 ejes sin duplicados."""
        if axes is None:
            axes = []

        normalized: list[str] = []
        seen: set[str] = set()
        for raw_axis in axes:
            if not isinstance(raw_axis, str):
                raise InvalidOperation(
                    "Los ejes de variante deben ser nombres de texto."
                )
            axis = raw_axis.strip()
            if not axis:
                raise InvalidOperation("Los ejes de variante no pueden estar vacíos.")
            if len(axis) > 32:
                raise InvalidOperation(
                    "Cada eje de variante puede tener como máximo 32 caracteres."
                )
            key = axis.casefold()
            if key in seen:
                raise InvalidOperation(
                    f"El eje de variante '{axis}' está duplicado."
                )
            seen.add(key)
            normalized.append(axis)

        if not normalized:
            raise InvalidOperation(
                "El producto padre debe definir al menos un eje de variante."
            )
        if len(normalized) > MAX_VARIANT_AXES:
            raise InvalidOperation(
                f"Solo se permiten hasta {MAX_VARIANT_AXES} ejes de variante."
            )
        return normalized

    @classmethod
    def validate_variant_parent(cls, product: Any) -> list[str]:
        """Valida las invariantes del padre y devuelve sus ejes normalizados."""
        product_type = _get_value(product, "productType", "item")
        if product_type != "item":
            raise InvalidOperation(
                "Solo los productos inventariables (item) pueden tener variantes."
            )

        if not bool(_get_value(product, "isVariantParent", False)):
            raise InvalidOperation(
                "El producto padre debe tener isVariantParent en true."
            )

        if _get_value(product, "parentId") is not None:
            raise InvalidOperation(
                "Un producto padre no puede tener parentId: no se permiten nietos."
            )

        attributes = _get_value(product, "variantAttributes", {}) or {}
        if attributes:
            raise InvalidOperation(
                "El producto padre no debe tener variantAttributes."
            )

        return cls.normalize_variant_axes(_get_value(product, "variantAxes", []))

    @classmethod
    def validate_variant_child(
        cls,
        parent_axes: Iterable[str],
        attributes: Mapping[str, str],
    ) -> dict[str, str]:
        """Valida que los atributos del hijo cubran exactamente los ejes del padre."""
        axes = cls.normalize_variant_axes(parent_axes)
        if not isinstance(attributes, Mapping):
            raise InvalidOperation(
                "Los atributos de la variante deben ser un objeto clave/valor."
            )

        axis_by_key = {axis.casefold(): axis for axis in axes}
        normalized: dict[str, str] = {}
        unknown_keys: list[str] = []

        for raw_key, raw_value in attributes.items():
            if not isinstance(raw_key, str) or not isinstance(raw_value, str):
                raise InvalidOperation(
                    "Los atributos de la variante deben ser texto."
                )
            key = raw_key.strip()
            if key.casefold() in {axis.casefold() for axis in normalized}:
                raise InvalidOperation(
                    f"El atributo '{key}' está duplicado en la variante."
                )
            canonical_axis = axis_by_key.get(key.casefold())
            if canonical_axis is None:
                unknown_keys.append(key)
                continue
            value = raw_value.strip()
            if not value:
                raise InvalidOperation(
                    f"El atributo '{canonical_axis}' no puede estar vacío."
                )
            normalized[canonical_axis] = value

        if unknown_keys:
            joined = ", ".join(unknown_keys)
            raise InvalidOperation(
                "Los atributos de la variante no coinciden con los ejes del "
                f"producto padre: {joined}."
            )

        missing_axes = [axis for axis in axes if axis not in normalized]
        if missing_axes:
            joined = ", ".join(missing_axes)
            raise InvalidOperation(
                f"Faltan atributos de la variante para los ejes: {joined}."
            )

        return {axis: normalized[axis] for axis in axes}

    @classmethod
    def combination_key(cls, attributes: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
        """Clave canónica e insensible a mayúsculas para una combinación."""
        normalized_parts: list[tuple[str, str]] = []
        for raw_key, raw_value in attributes.items():
            key = str(raw_key).strip().casefold()
            value = str(raw_value).strip().casefold()
            normalized_parts.append((key, value))
        return tuple(sorted(normalized_parts))

    @classmethod
    def validate_no_duplicate_combinations(cls, inputs: Iterable[Any]) -> None:
        """Rechaza combinaciones repetidas dentro de un lote de entrada."""
        seen: dict[tuple[tuple[str, str], ...], dict[str, Any]] = {}

        for item in inputs:
            attributes = _get_value(item, "variantAttributes", None)
            if attributes is None and isinstance(item, Mapping):
                attributes = item
            if not isinstance(attributes, Mapping):
                raise InvalidOperation(
                    "Cada variante debe incluir sus variantAttributes."
                )
            key = cls.combination_key(attributes)
            if key in seen:
                formatted = " / ".join(
                    f"{raw_key.strip()}: {str(raw_value).strip()}"
                    for raw_key, raw_value in attributes.items()
                )
                raise InvalidOperation(
                    f"La combinación de variantes está duplicada: {formatted}."
                )
            seen[key] = dict(attributes)

    @classmethod
    def build_variant_name(
        cls,
        parent_name: str,
        axes: Iterable[str],
        attributes: Mapping[str, str],
    ) -> str:
        """Genera `Padre - Valor1 / Valor2` respetando el orden de los ejes."""
        normalized_parent = parent_name.strip()
        normalized_axes = [axis.strip() for axis in axes if axis.strip()]
        if not normalized_axes or not attributes:
            return normalized_parent

        values: list[str] = []
        for axis in normalized_axes:
            raw_value = attributes.get(axis)
            if raw_value is None:
                for raw_key, candidate_value in attributes.items():
                    if raw_key.strip().casefold() == axis.casefold():
                        raw_value = candidate_value
                        break
            if raw_value is not None and str(raw_value).strip():
                values.append(str(raw_value).strip())

        if not values:
            return normalized_parent
        if not normalized_parent:
            return " / ".join(values)
        return f"{normalized_parent} - {' / '.join(values)}"

    @classmethod
    def build_variant_code(
        cls,
        parent_code: str,
        axes: Iterable[str],
        attributes: Mapping[str, str],
        existing_codes: Iterable[str] | None = None,
        parent_name: str = "",
    ) -> str:
        """Genera un código sugerido ASCII en mayúsculas y libre de colisiones."""
        base_source = (parent_code or "").strip() or (parent_name or "").strip()
        base = _slug_ascii(base_source) or "VAR"

        normalized_axes = [axis.strip() for axis in axes if axis.strip()]
        segments: list[str] = []
        for axis in normalized_axes:
            raw_value: Any = attributes.get(axis)
            if raw_value is None:
                for raw_key, candidate_value in attributes.items():
                    if raw_key.strip().casefold() == axis.casefold():
                        raw_value = candidate_value
                        break
            if raw_value is None:
                continue
            segment = _short_axis_segment(str(raw_value))
            if segment:
                segments.append(segment)

        candidate = "-".join([base, *segments])
        used_codes = {
            str(code).strip().upper()
            for code in (existing_codes or [])
            if str(code).strip()
        }
        if candidate not in used_codes:
            return candidate

        suffix = 2
        while f"{candidate}-{suffix}" in used_codes:
            suffix += 1
        return f"{candidate}-{suffix}"

    @classmethod
    def compute_parent_total_stock(cls, children: Iterable[Any]) -> int:
        """Suma el stock disponible de hijos activos y no borrados."""
        total = 0
        for child in children:
            if not bool(_get_value(child, "isActive", True)):
                continue
            if bool(_get_value(child, "isDeleted", False)):
                continue

            account = _get_value(child, "account", None)
            if account is None:
                continue

            available_stock = _get_value(account, "availableStock", None)
            if available_stock is None:
                current_stock = int(_get_value(account, "currentStock", 0) or 0)
                promise_stock = int(_get_value(account, "promiseStock", 0) or 0)
                available_stock = current_stock - promise_stock
            total += int(available_stock or 0)
        return total

    @classmethod
    def compute_parent_price_range(
        cls,
        children: Iterable[Any],
        price_level: int = 1,
    ) -> tuple[int, int] | None:
        """Retorna `(min, max)` de precios positivos o `None` si no hay."""
        if price_level < 1 or price_level > 6:
            raise InvalidOperation("El nivel de precio debe estar entre 1 y 6.")

        price_key = "salePrice" if price_level == 1 else f"salePrice{price_level}"
        prices: list[int] = []
        for child in children:
            if not bool(_get_value(child, "isActive", True)):
                continue
            if bool(_get_value(child, "isDeleted", False)):
                continue

            sale_profile = _get_value(child, "saleProfile", None)
            if sale_profile is None:
                continue
            price = int(_get_value(sale_profile, price_key, 0) or 0)
            if price > 0:
                prices.append(price)

        if not prices:
            return None
        return min(prices), max(prices)

    @classmethod
    def ensure_not_variant_parent(cls, product: Any) -> None:
        """Bloquea cualquier operación transaccional sobre un producto padre."""
        if product is None:
            return
        if bool(_get_value(product, "isVariantParent", False)):
            raise InvalidOperation(PARENT_VARIANT_OPERATION_MESSAGE)

