"""Script de migración masiva de inventario entre bodegas/sucursales en lotes.

Crea transferencias oficiales (salida y recepción automática por defecto)
en lotes de N productos (100 por defecto) usando TransferManager, manteniendo
consistencia transaccional en ProductAccounts, ProductTransactions,
ProductSaleProfiles, ProductStats y Transfers.

Modo de uso:
    uv run python tools/migrate_branch_inventory.py --origin-id <ID_ORIGEN> --destination-id <ID_DESTINO> --dry-run
    uv run python tools/migrate_branch_inventory.py --origin-id <ID_ORIGEN> --destination-id <ID_DESTINO>
"""

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Any, TypeVar

from dotenv import load_dotenv

# Asegurar que el paquete kardex-business sea importable cuando se ejecuta directo
_ROOT_DIR = Path(__file__).resolve().parent.parent
_PKG_SRC = _ROOT_DIR / "packages" / "kardex-business" / "src"
if str(_PKG_SRC) not in sys.path:
    sys.path.insert(0, str(_PKG_SRC))

from kardex.core.inventory.product_type_guard import _normalize_product_type  # noqa: E402
from kardex.core.transfer_manager.transfer_manager import TransferManager  # noqa: E402
from kardex.repos.v1.common.models import TransferItem, UserInfo  # noqa: E402
from kardex.repos.v1.transfers import CreateTransfer, ReceiveTransferIntent  # noqa: E402
from kardex.services import MongoService  # noqa: E402
from kardex.services.mongo_collections.v1 import (  # noqa: E402
    ProductAccountsCollection,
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


def resolve_sale_prices(
    product_id: str,
    origin_profiles: dict[str, dict[str, Any]],
    dest_profiles: dict[str, dict[str, Any]],
    copy_origin_prices: bool = False,
) -> dict[str, int]:
    """Resuelve los precios de venta a enviar en el TransferItem.

    Por defecto preserva los precios existentes en destino (si ya existe perfil ahí),
    y usa los precios de origen como respaldo para productos nuevos en destino.
    Si `copy_origin_prices=True`, prioriza siempre los precios de origen.
    """
    primary = (
        origin_profiles.get(product_id)
        if copy_origin_prices
        else dest_profiles.get(product_id) or origin_profiles.get(product_id)
    )
    if not primary:
        return {"salePrice": 0, "salePrice2": 0, "salePrice3": 0, "salePrice4": 0}

    return {
        "salePrice": int(primary.get("salePrice") or 0),
        "salePrice2": int(primary.get("salePrice2") or 0),
        "salePrice3": int(primary.get("salePrice3") or 0),
        "salePrice4": int(primary.get("salePrice4") or 0),
    }


def build_transfer_items(
    accounts: list[dict[str, Any]],
    products_map: dict[str, dict[str, Any]],
    origin_profiles: dict[str, dict[str, Any]],
    dest_profiles: dict[str, dict[str, Any]],
    copy_origin_prices: bool = False,
) -> tuple[list[TransferItem], list[dict[str, Any]]]:
    """Construye los `TransferItem` transferibles y reporta los omitidos.

    Retorna `(transfer_items, skipped_records)`.
    """
    transfer_items: list[TransferItem] = []
    skipped: list[dict[str, Any]] = []

    for acc in accounts:
        product_id = acc.get("productId")
        if not product_id:
            continue

        product = products_map.get(product_id)
        if not product or product.get("isDeleted"):
            skipped.append(
                {
                    "productId": product_id,
                    "reason": "deleted_or_missing",
                }
            )
            continue

        product_type = _normalize_product_type(product.get("productType"))
        if product_type != "item":
            skipped.append(
                {
                    "productId": product_id,
                    "name": product.get("name", ""),
                    "reason": f"non_inventory:{product_type}",
                }
            )
            continue

        current_stock = int(acc.get("currentStock") or 0)
        promise_stock = int(acc.get("promiseStock") or 0)
        available_stock = current_stock - promise_stock

        if available_stock <= 0:
            skipped.append(
                {
                    "productId": product_id,
                    "name": product.get("name", ""),
                    "currentStock": current_stock,
                    "promiseStock": promise_stock,
                    "reason": "no_available_stock",
                }
            )
            continue

        prices = resolve_sale_prices(
            product_id=product_id,
            origin_profiles=origin_profiles,
            dest_profiles=dest_profiles,
            copy_origin_prices=copy_origin_prices,
        )

        price_unit_factor = max(int(product.get("priceUnitFactor") or 1), 1)
        avg_cost = int(acc.get("averageCost") or 0)

        transfer_items.append(
            TransferItem(
                id=product_id,
                name=product.get("name", ""),
                unitName=product.get("unitName", ""),
                brandName=product.get("brandName", ""),
                code=product.get("code") or None,
                categoryName=product.get("categoryName"),
                quantity=available_stock,
                cost=avg_cost,
                conversionFactor=1,
                priceUnitFactor=price_unit_factor,
                salePrice=prices["salePrice"],
                salePrice2=prices["salePrice2"],
                salePrice3=prices["salePrice3"],
                salePrice4=prices["salePrice4"],
            )
        )

    transfer_items.sort(key=lambda item: item.name.lower())
    return transfer_items, skipped


async def run_migration(
    origin_id: str,
    destination_id: str,
    mongo_url: str | None = None,
    db_name: str | None = None,
    batch_size: int = 100,
    user_id: str = "system-migration",
    user_name: str = "Migración Masiva",
    description: str = "Migración masiva de inventario entre bodegas",
    auto_receive: bool = True,
    copy_origin_prices: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Ejecuta la migración masiva de inventario en lotes de `batch_size`."""
    if origin_id == destination_id:
        raise ValueError("La sucursal origen y destino no pueden ser la misma.")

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

        dest_branch = branches_tool.get_branch_by_id(destination_id)
        if dest_branch is None:
            raise ValueError(f"Sucursal destino no encontrada: {destination_id}")

        print("=" * 65)
        print("Migración Masiva de Inventario entre Bodegas")
        print(f"Origen      : {origin_branch.name} ({origin_branch.id})")
        print(f"Destino     : {dest_branch.name} ({dest_branch.id})")
        print(f"Base de datos: {os.getenv('DB_NAME', 'LedgerDB')}")
        print(f"Tamaño lote : {batch_size} productos")
        print(f"Auto-recibir: {'SÍ' if auto_receive else 'NO (quedará en tránsito)'}")
        print(
            f"Precios     : {'Copiar desde origen' if copy_origin_prices else 'Preservar destino (fallback origen)'}"
        )
        print(
            f"Modo Dry Run: {'ACTIVADO (No modificará datos)' if dry_run else 'DESACTIVADO'}"
        )
        print("=" * 65)

        accounts_col = mongo_service.get_collection(
            ProductAccountsCollection.collection_name
        )
        products_col = mongo_service.get_collection(ProductsCollection.collection_name)
        profiles_col = mongo_service.get_collection(
            ProductSaleProfilesCollection.collection_name
        )

        accounts = await accounts_col.find(
            {"branchId": origin_id, "currentStock": {"$gt": 0}}
        ).to_list(length=None)

        if not accounts:
            print("No se encontraron productos con stock > 0 en la bodega origen.")
            return {"batches": 0, "items": 0, "units": 0, "skipped": 0}

        product_ids = [acc["productId"] for acc in accounts if acc.get("productId")]

        products_docs = await products_col.find(
            {"id": {"$in": product_ids}}
        ).to_list(length=None)
        products_map = {doc["id"]: doc for doc in products_docs if "id" in doc}

        profiles_docs = await profiles_col.find(
            {
                "branchId": {"$in": [origin_id, destination_id]},
                "productId": {"$in": product_ids},
            }
        ).to_list(length=None)

        origin_profiles: dict[str, dict[str, Any]] = {}
        dest_profiles: dict[str, dict[str, Any]] = {}
        for prof in profiles_docs:
            pid = prof.get("productId")
            if not pid:
                continue
            if prof.get("branchId") == origin_id:
                origin_profiles[pid] = prof
            elif prof.get("branchId") == destination_id:
                dest_profiles[pid] = prof

        transfer_items, skipped = build_transfer_items(
            accounts=accounts,
            products_map=products_map,
            origin_profiles=origin_profiles,
            dest_profiles=dest_profiles,
            copy_origin_prices=copy_origin_prices,
        )

        total_units = sum(item.quantity for item in transfer_items)
        batches = chunk_items(transfer_items, batch_size)

        print(f"Cuentas encontradas (>0) : {len(accounts)}")
        print(f"Productos transferibles  : {len(transfer_items)}")
        print(f"Unidades totales         : {total_units}")
        print(f"Productos omitidos       : {len(skipped)}")
        print(f"Lotes a generar          : {len(batches)}")

        if skipped:
            by_reason: dict[str, int] = {}
            for s in skipped:
                reason = s["reason"]
                by_reason[reason] = by_reason.get(reason, 0) + 1
            print(f"Detalle omitidos         : {by_reason}")

        if not transfer_items:
            print("No hay ítems transferibles después de filtrar.")
            return {
                "batches": 0,
                "items": 0,
                "units": 0,
                "skipped": len(skipped),
            }

        if dry_run:
            print("\n[DRY RUN] Primeros 5 productos del Lote 1:")
            for item in batches[0][:5]:
                print(
                    f"  - {item.name} (id={item.id}, qty={item.quantity}, cost={item.cost}, p1={item.salePrice})"
                )
            print("[DRY RUN] Simulación completada sin cambios en la base de datos.")
            return {
                "batches": len(batches),
                "items": len(transfer_items),
                "units": total_units,
                "skipped": len(skipped),
            }

        transfer_manager = TransferManager()
        actor = UserInfo(id=user_id, name=user_name)
        created_transfers: list[str] = []

        for idx, batch in enumerate(batches, start=1):
            batch_desc = f"{description} (Lote {idx}/{len(batches)})"
            create_payload = CreateTransfer(
                origin=origin_branch.id,
                originName=origin_branch.name,
                destination=dest_branch.id,
                destinationName=dest_branch.name,
                description=batch_desc,
                status="inTransit",
                items=batch,
                createdBy=actor,
            )

            created = await transfer_manager.regis_outgoing_transfer(create_payload)
            if auto_receive:
                receive_intent = ReceiveTransferIntent(
                    receivedAt=TimeTools.get_now_in_milliseconds(),
                    receivedBy=actor,
                    status="received",
                )
                created = await transfer_manager.regis_incoming_transfer(
                    created.id, receive_intent
                )

            created_transfers.append(created.docNumber or created.id)
            print(
                f"[Lote {idx}/{len(batches)}] Transferencia {created.docNumber} "
                f"(id={created.id}, items={len(batch)}, status={created.status}) completada."
            )

        print("\n" + "=" * 65)
        print("Migración finalizada con éxito.")
        print(f"Transferencias generadas ({len(created_transfers)}): {', '.join(created_transfers)}")
        print("=" * 65)

        return {
            "batches": len(batches),
            "items": len(transfer_items),
            "units": total_units,
            "skipped": len(skipped),
            "transfers": created_transfers,
        }
    finally:
        await mongo_service.client.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Migra todo el inventario disponible de una bodega/sucursal a otra en lotes."
    )
    parser.add_argument(
        "--origin-id",
        required=True,
        help="ID de la sucursal/bodega origen",
    )
    parser.add_argument(
        "--destination-id",
        required=True,
        help="ID de la sucursal/bodega destino",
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
        default=100,
        help="Cantidad máxima de productos por transferencia (default: 100)",
    )
    parser.add_argument(
        "--user-id",
        default="system-migration",
        help="ID del usuario registrado en createdBy/receivedBy",
    )
    parser.add_argument(
        "--user-name",
        default="Migración Masiva",
        help="Nombre del usuario registrado en createdBy/receivedBy",
    )
    parser.add_argument(
        "--description",
        default="Migración masiva de inventario entre bodegas",
        help="Descripción base de las transferencias generadas",
    )
    parser.add_argument(
        "--no-receive",
        action="store_true",
        help="Solo crea las transferencias en tránsito sin recibirlas automáticamente",
    )
    parser.add_argument(
        "--copy-origin-prices",
        action="store_true",
        help="Copia los precios de venta desde origen aunque ya exista perfil en destino",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simula la migración e imprime el resumen sin modificar la base de datos",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    asyncio.run(
        run_migration(
            origin_id=args.origin_id,
            destination_id=args.destination_id,
            mongo_url=args.mongo_url,
            db_name=args.db_name,
            batch_size=args.batch_size,
            user_id=args.user_id,
            user_name=args.user_name,
            description=args.description,
            auto_receive=not args.no_receive,
            copy_origin_prices=args.copy_origin_prices,
            dry_run=args.dry_run,
        )
    )
