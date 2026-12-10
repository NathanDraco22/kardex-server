"""Script de sincronización de ProductSaleProfiles hacia una sucursal origen.

Garantiza que todo producto que tenga un ProductSaleProfile en cualquier otra
sucursal (o en las sucursales indicadas con --source-ids) también tenga su
ProductSaleProfile en --origin-id, respetando sin sobrescribir los perfiles
que ya existan en --origin-id.

Modo de uso:
    uv run python tools/sync_origin_sale_profiles.py --origin-id <ID_ORIGEN> --dry-run
    uv run python tools/sync_origin_sale_profiles.py --origin-id <ID_ORIGEN>
    uv run python tools/sync_origin_sale_profiles.py --origin-id <ID_ORIGEN> --source-ids <ID_1> <ID_2>
"""

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Any, TypeVar

from dotenv import load_dotenv
from pymongo import UpdateOne

# Asegurar que el paquete kardex-business sea importable cuando se ejecuta directo
_ROOT_DIR = Path(__file__).resolve().parent.parent
_PKG_SRC = _ROOT_DIR / "packages" / "kardex-business" / "src"
if str(_PKG_SRC) not in sys.path:
    sys.path.insert(0, str(_PKG_SRC))

from kardex.repos.v1.product_sale_profiles.models.product_sale_profile_model import (  # noqa: E402
    Discount,
    ProductSaleProfileInDb,
)
from kardex.services import MongoService  # noqa: E402
from kardex.services.mongo_collections.v1 import (  # noqa: E402
    ProductSaleProfilesCollection,
    ProductsCollection,
)
from kardex.tools import BranchesTool, TimeTools  # noqa: E402

load_dotenv()

T = TypeVar("T")


def chunk_items(items: list[T], batch_size: int) -> list[list[T]]:
    """Divide una lista en sublistas de tamaño máximo `batch_size`."""
    if batch_size <= 0:
        raise ValueError("batch_size debe ser mayor a 0")
    return [items[i : i + batch_size] for i in range(0, len(items), batch_size)]


def select_source_profile(
    candidates: list[dict[str, Any]],
    source_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Elige de forma determinística el perfil fuente a copiar hacia origen.

    Si se especifican `source_ids`, prioriza el orden de esa lista.
    En caso contrario, prioriza perfiles con `salePrice > 0`, luego el mayor
    `updatedAt` y finalmente desempata por `branchId` ascendente.
    """
    if not candidates:
        raise ValueError("candidates no puede estar vacío")

    if source_ids:
        priority = {branch_id: idx for idx, branch_id in enumerate(source_ids)}
        return min(
            candidates,
            key=lambda prof: (
                priority.get(str(prof.get("branchId") or ""), len(priority)),
                -(int(prof.get("updatedAt") or 0)),
                str(prof.get("branchId") or ""),
            ),
        )

    return min(
        candidates,
        key=lambda prof: (
            0 if int(prof.get("salePrice") or 0) > 0 else 1,
            -(int(prof.get("updatedAt") or 0)),
            str(prof.get("branchId") or ""),
        ),
    )


def _normalize_discounts(raw_discounts: Any) -> list[Discount]:
    """Convierte descuentos crudos de MongoDB en modelos Discount válidos."""
    if not isinstance(raw_discounts, list):
        return []

    discounts: list[Discount] = []
    for item in raw_discounts:
        if isinstance(item, Discount):
            discounts.append(item)
        elif isinstance(item, dict):
            discounts.append(Discount.model_validate(item))
    return discounts


def build_missing_origin_profiles(
    origin_id: str,
    other_profiles: list[dict[str, Any]],
    existing_origin_product_ids: set[str],
    products_map: dict[str, dict[str, Any]],
    now_ms: int,
    source_ids: list[str] | None = None,
    include_deleted: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Construye los ProductSaleProfiles faltantes para `origin_id`.

    Nunca incluye productos que ya tengan perfil en `existing_origin_product_ids`.
    Retorna `(profiles_to_insert, skipped_records)`.
    """
    candidates_by_product: dict[str, list[dict[str, Any]]] = {}
    for prof in other_profiles:
        product_id = prof.get("productId")
        branch_id = prof.get("branchId")
        if not product_id or not branch_id or branch_id == origin_id:
            continue
        if product_id in existing_origin_product_ids:
            continue
        candidates_by_product.setdefault(product_id, []).append(prof)

    profiles_to_insert: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for product_id in sorted(candidates_by_product):
        product = products_map.get(product_id)
        if not product:
            skipped.append({"productId": product_id, "reason": "missing_product"})
            continue

        if not include_deleted and product.get("isDeleted"):
            skipped.append(
                {
                    "productId": product_id,
                    "name": product.get("name", ""),
                    "reason": "deleted_product",
                }
            )
            continue

        source_prof = select_source_profile(
            candidates=candidates_by_product[product_id],
            source_ids=source_ids,
        )

        new_profile = ProductSaleProfileInDb(
            branchId=origin_id,
            productId=product_id,
            salePrice=int(source_prof.get("salePrice") or 0),
            salePrice2=int(source_prof.get("salePrice2") or 0),
            salePrice3=int(source_prof.get("salePrice3") or 0),
            salePrice4=int(source_prof.get("salePrice4") or 0),
            salePrice5=int(source_prof.get("salePrice5") or 0),
            salePrice6=int(source_prof.get("salePrice6") or 0),
            discounts=_normalize_discounts(source_prof.get("discounts")),
            updatedAt=now_ms,
        )
        profiles_to_insert.append(new_profile.model_dump())

    return profiles_to_insert, skipped


async def run_sync(
    origin_id: str,
    source_ids: list[str] | None = None,
    mongo_url: str | None = None,
    db_name: str | None = None,
    batch_size: int = 500,
    include_deleted: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Sincroniza ProductSaleProfiles desde otras sucursales hacia `origin_id`."""
    if source_ids:
        filtered_sources = [sid for sid in source_ids if sid != origin_id]
        if not filtered_sources:
            raise ValueError(
                "Debe existir al menos una sucursal fuente distinta a --origin-id."
            )
        source_ids = filtered_sources

    if mongo_url:
        os.environ["MONGO_URL"] = mongo_url
    if db_name:
        os.environ["DB_NAME"] = db_name

    mongo_service = MongoService()
    await mongo_service.init_service()

    try:
        branches_tool = BranchesTool()
        await branches_tool.refresh_current_branches()

        origin_branch = branches_tool.get_branch_by_id(origin_id)
        if origin_branch is None:
            raise ValueError(f"Sucursal origen no encontrada: {origin_id}")

        if source_ids:
            for sid in source_ids:
                if branches_tool.get_branch_by_id(sid) is None:
                    raise ValueError(f"Sucursal fuente no encontrada: {sid}")

        print("=" * 65)
        print("Sincronización de ProductSaleProfiles hacia ORIGIN_BRANCH")
        print(f"Origen (destino): {origin_branch.name} ({origin_branch.id})")
        print(
            f"Fuentes         : {', '.join(source_ids) if source_ids else 'Todas las demás sucursales'}"
        )
        print(f"Base de datos   : {os.getenv('DB_NAME', 'LedgerDB')}")
        print(f"Tamaño lote     : {batch_size}")
        print(f"Incluir borrados: {'SÍ' if include_deleted else 'NO'}")
        print(
            f"Modo Dry Run    : {'ACTIVADO (No modificará datos)' if dry_run else 'DESACTIVADO'}"
        )
        print("=" * 65)

        profiles_col = mongo_service.get_collection(
            ProductSaleProfilesCollection.collection_name
        )
        products_col = mongo_service.get_collection(ProductsCollection.collection_name)

        origin_product_ids_raw = await profiles_col.distinct(
            "productId", {"branchId": origin_id}
        )
        existing_origin_product_ids = {
            str(pid) for pid in origin_product_ids_raw if pid
        }

        source_query: dict[str, Any] = (
            {"branchId": {"$in": source_ids}}
            if source_ids
            else {"branchId": {"$ne": origin_id}}
        )
        other_profiles = await profiles_col.find(source_query).to_list(length=None)

        candidate_product_ids = list(
            {
                prof["productId"]
                for prof in other_profiles
                if prof.get("productId")
                and prof["productId"] not in existing_origin_product_ids
            }
        )

        products_map: dict[str, dict[str, Any]] = {}
        if candidate_product_ids:
            products_docs = await products_col.find(
                {"id": {"$in": candidate_product_ids}}
            ).to_list(length=None)
            products_map = {doc["id"]: doc for doc in products_docs if "id" in doc}

        now_ms = TimeTools.get_now_in_milliseconds()
        profiles_to_insert, skipped = build_missing_origin_profiles(
            origin_id=origin_id,
            other_profiles=other_profiles,
            existing_origin_product_ids=existing_origin_product_ids,
            products_map=products_map,
            now_ms=now_ms,
            source_ids=source_ids,
            include_deleted=include_deleted,
        )

        print(f"Perfiles ya existentes en origen : {len(existing_origin_product_ids)}")
        print(f"Perfiles leídos en otras sucurs. : {len(other_profiles)}")
        print(f"Perfiles faltantes a crear       : {len(profiles_to_insert)}")
        print(f"Productos omitidos               : {len(skipped)}")

        if skipped:
            by_reason: dict[str, int] = {}
            for s in skipped:
                reason = s["reason"]
                by_reason[reason] = by_reason.get(reason, 0) + 1
            print(f"Detalle omitidos                 : {by_reason}")

        if not profiles_to_insert:
            print("No hay perfiles faltantes por crear en ORIGIN_BRANCH.")
            return {
                "existing_in_origin": len(existing_origin_product_ids),
                "created": 0,
                "skipped": len(skipped),
            }

        if dry_run:
            print("\n[DRY RUN] Primeros 10 perfiles a crear:")
            for prof in profiles_to_insert[:10]:
                pname = products_map.get(prof["productId"], {}).get("name", "")
                print(
                    f"  - {pname} (productId={prof['productId']}, p1={prof['salePrice']})"
                )
            print("[DRY RUN] Simulación completada sin cambios en la base de datos.")
            return {
                "existing_in_origin": len(existing_origin_product_ids),
                "to_create": len(profiles_to_insert),
                "created": 0,
                "skipped": len(skipped),
            }

        batches = chunk_items(profiles_to_insert, batch_size)
        inserted_count = 0

        for idx, batch in enumerate(batches, start=1):
            operations = [
                UpdateOne(
                    {
                        "branchId": prof["branchId"],
                        "productId": prof["productId"],
                    },
                    {"$setOnInsert": prof},
                    upsert=True,
                )
                for prof in batch
            ]
            result = await profiles_col.bulk_write(operations, ordered=False)
            inserted_count += result.upserted_count
            print(
                f"[Lote {idx}/{len(batches)}] Procesados={len(batch)}, "
                f"insertados={result.upserted_count}"
            )

        print("\n" + "=" * 65)
        print("Sincronización finalizada con éxito.")
        print(f"Perfiles creados en origen: {inserted_count}")
        print("=" * 65)

        return {
            "existing_in_origin": len(existing_origin_product_ids),
            "created": inserted_count,
            "skipped": len(skipped),
        }
    finally:
        await mongo_service.client.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Asegura que todo ProductSaleProfile existente en otras sucursales "
            "exista también en la sucursal origen (--origin-id)."
        )
    )
    parser.add_argument(
        "--origin-id",
        required=True,
        help="ID de la sucursal origen donde se crearán los perfiles faltantes",
    )
    parser.add_argument(
        "--source-ids",
        nargs="+",
        default=None,
        help="IDs de sucursales fuente opcionales (por defecto: todas las demás)",
    )
    parser.add_argument(
        "--mongo-url",
        default=None,
        help="URL de conexión a MongoDB (opcional, usa MONGO_URL del entorno)",
    )
    parser.add_argument(
        "--db-name",
        default=None,
        help="Nombre de la base de datos (opcional, usa DB_NAME del entorno o LedgerDB)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=500,
        help="Cantidad máxima de operaciones por lote (default: 500)",
    )
    parser.add_argument(
        "--include-deleted",
        action="store_true",
        help="Incluye también productos marcados como isDeleted=True",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simula la sincronización e imprime el resumen sin modificar la base de datos",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    asyncio.run(
        run_sync(
            origin_id=args.origin_id,
            source_ids=args.source_ids,
            mongo_url=args.mongo_url,
            db_name=args.db_name,
            batch_size=args.batch_size,
            include_deleted=args.include_deleted,
            dry_run=args.dry_run,
        )
    )
