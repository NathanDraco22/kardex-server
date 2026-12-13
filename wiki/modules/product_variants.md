# Variantes de Producto (Producto Padre + Hijos reales)

Ficha del backend de **variantes de producto** (Fase 1). Un **padre** agrupa el modelo comercial y **no se vende ni tiene stock propio**; cada **hijo** es un `Product` real con su propio `id`, `code`, `ProductAccount`, `ProductSaleProfile`, `ProductStats` y movimientos de kárdex.

> Regla de oro: toda decisión pura vive en
> `packages/kardex-business/src/kardex/core/policies/products/product_variant_policy.py`.
> Los procesos solo orquestan IO.

---

## 1. Modelo de datos

### `Products` — padre

| Campo | Tipo | Regla |
| :--- | :--- | :--- |
| `isVariantParent` | `bool` | `True` en el padre. |
| `parentId` | `str \| None` | Siempre `None` en el padre. |
| `variantAxes` | `list[str]` | 1..2 ejes, sin duplicados case-insensitive. Inmutables con hijos. |
| `variantAttributes` | `dict[str, str]` | Siempre `{}` en el padre. |

### `Products` — hijo

| Campo | Tipo | Regla |
| :--- | :--- | :--- |
| `isVariantParent` | `bool` | `False`. |
| `parentId` | `str` | Id del padre. No se permiten nietos. |
| `variantAxes` | `list[str]` | Siempre `[]`. |
| `variantAttributes` | `dict[str, str]` | Exactamente las claves de `parent.variantAxes`, con valores de texto no vacíos. |

Los documentos legacy sin estos campos se leen con defaults (`False`, `None`, `[]`, `{}`).

### `AppSettings`

| Campo | Tipo | Default |
| :--- | :--- | :--- |
| `useProductVariants` | `bool` | `False` |
| `variantAttributes` | `list[VariantAttributeDefinition]` | `[]` |

`VariantAttributeDefinition` valida `name` (1..32, trim, sin duplicados) y `values` (trim, sin vacíos ni duplicados case-insensitive). Son **sugerencias de UI**: los hijos guardan su propio texto y editar los presets no altera productos existentes.

---

## 2. Endpoints

Todos cuelgan de `/api/v1/products`.

| Método | Ruta | Respuesta | Notas |
| :--- | :--- | :--- | :--- |
| `POST` | `/with-variants` | `ProductInDbInBranch` | Crea padre + hijos en una transacción. Requiere `useProductVariants=true`. |
| `GET` | `/{parent_id}/variants?branchId=...` | `ListResponse[ProductInDbInBranch]` | Hijos del padre (incluye inactivos) con cuenta/perfil de la sucursal. |
| `POST` | `/{parent_id}/variants` | `ProductInDbInBranch` | Agrega combinaciones nuevas. Rechaza duplicados incluso si el hijo está inactivo. |
| `PATCH` | `/{parent_id}/variants/bulk-prices` | `ListResponse[ProductInDbInBranch]` | Aplica `salePrice1..6` a todos los hijos o a `onlyVariantIds`. |
| `GET` | `/branch/{branch_id}/by-code/{code}` | `ProductInDbInBranch` | Escaneo exacto por `code` o `altCode`; excluye padres. `404` si no existe. |

### 2.1 `POST /with-variants`

```json
{
  "parent": {
    "name": "Camisa Polo Clásica",
    "code": "POLO01",
    "unitName": "Unidad",
    "tags": [],
    "productType": "item",
    "variantAxes": ["Talla", "Color"]
  },
  "variants": [
    {
      "variantAttributes": {"Talla": "M", "Color": "Azul"},
      "initialQuantity": 5,
      "initialCost": 12000,
      "initialPrice": 25000
    }
  ],
  "branchId": "b1",
  "defaultSalePrice1": 25000
}
```

Reglas:

- Solo `productType == "item"`.
- 1..2 ejes y mínimo 1 variante.
- Máximo **100 combinaciones por request** y **200 hijos por padre**.
- `defaultSalePrice1`, si viene, sobreescribe el precio 1 de todos los hijos.
- Si no llega `branchId` ni hay contexto (`X-Servin`) y algún hijo trae `initialQuantity`, `initialCost`, `initialPrice > 0` o `defaultSalePrice1`, se rechaza con `400`; no se elige una sucursal arbitraria.
- El padre recibe `ProductAccount` y `ProductSaleProfile` en **todas** las sucursales, en cero, para que los pipelines de sucursal (`$unwind` estricto) lo muestren sin alterar el comportamiento de productos normales sin cuenta/perfil.
- Cada hijo recibe cuenta/perfil en todas las sucursales, stock/costo/precio inicial solo en la sucursal objetivo, `ProductStats` **solo en la sucursal objetivo si es comercial** (igual que `process_create_product_with_data`) y `ProductTransaction` inicial si `initialQuantity > 0`.
- `code` se valida para no duplicarse dentro del mismo padre/solicitud (sin unicidad global sobre legacy: `CodeKeyIndex` y `AltCodeKeyIndex` son índices parciales no únicos). Los valores negativos se rechazan en Pydantic (`ge=0`).

### 2.2 `PATCH /{parent_id}/variants/bulk-prices`

```json
{
  "branchId": "b1",
  "salePrice1": 25000,
  "salePrice4": 23000,
  "onlyVariantIds": ["child-1", "child-2"]
}
```

- `salePrice1` se persiste como `salePrice`; `salePrice2..6` como `salePrice2..6`. Los precios negativos se rechazan en Pydantic.
- `onlyVariantIds: null` aplica a todos los hijos no borrados.
- Si algún id no pertenece al padre, responde `400`.
- Se actualiza en lote dentro de una transacción; si falta el perfil de una sucursal se hace upsert con defaults.

---

## 3. Flags de consulta (`ProductFilterParams`)

| Flag | Default | Efecto |
| :--- | :--- | :--- |
| `includeChildren` | `false` | Adjunta `children` a los padres en respuestas de sucursal. Exige `0 < limit <= 50`; fuera de ese rango responde `400`. Además, si la página supera **500 hijos en total** responde `400` y exige usar `GET /products/{parent_id}/variants`, sin truncar en silencio. En `/paginated`, `/search/{texto}` globales y en el stream de exportación se rechaza. |
| `onlyRootProducts` | `false` | Filtra `parentId: null` (simples + padres, incluidos legacy). |
| `excludeVariantParents` | `false` | Filtra `isVariantParent != true` (simples + hijos, incluidos legacy). |
| `parentId` | `null` | Filtra los hijos de un padre. |

Los defaults son `false` para no romper clientes existentes. `onlyRootProducts` + `parentId` se rechaza con `400`. Todo endpoint de sucursal valida que la sucursal exista (`BranchNotFound`), incluidos listados, búsquedas, detalle, `by-code`, variantes y precios masivos.

La carga de `children` es **en lote** (`fetch_variant_children_by_parent_ids`) y los lookups de cuenta/perfil corren **después** de `$sort`/`$skip`/`$limit`, no un `$lookup` anidado por padre ni sobre toda la colección. `fetch_products_in_branch_by_ids` aplica el mismo filtro de visibilidad de sucursal y `excludeVariantParents`, por lo que no devuelve servicios de otra sucursal con cuentas en cero.

---

## 4. Invariantes y guards

1. **Un solo nivel:** un hijo nunca es padre.
2. **Solo inventariables:** servicios y no inventariables no admiten variantes.
3. **Padre no transaccional:** `fetch_product_types_map`, `fetch_product_types_and_price_factors_map` y `ensure_inventory_products` rechazan padres con:
   `No se puede operar directamente sobre un producto padre; seleccione una variante.`
   Esto cubre facturas, órdenes, compras, entradas/salidas, transferencias, ajustes directos, notas de crédito, devoluciones y anulaciones. Además, `LoadProductsStep` del pipeline de **solicitudes de ajuste**, la **creación/edición de solicitudes de ajuste** (`_build_items`), los endpoints genéricos de **cuentas** (update/add/subtract) y de **perfiles de venta** aplican el mismo guard. Las **importaciones a sucursal** excluyen padres del lookup y fallan si llega uno por cualquier vía. La importación de inventario nuevo no puede crear padres.
4. **Edición:** cambiar `productType` de un padre/hijo está bloqueado. Los ejes son inmutables con hijos. En un PATCH, `variantAxes=[]` es error en un padre y no-op en hijo/simple; `variantAttributes={}` es error en un hijo y no-op en padre/simple; valores no vacíos en el rol equivocado se rechazan con mensaje claro. Los campos maestros (`categoryName`, `brandName`, `unitName`, `taxCategory`, `customTaxRate`, `fiscalProps`, `hasIva`) se propagan a los hijos; los campos no nullable ignoran `null` en el PATCH para no corromper el documento. Si cambia el nombre del padre se regeneran los nombres de los hijos. Desactivar el padre desactiva a los hijos; reactivarlo no los reactiva.
5. **Borrado:** el soft-delete de un padre arrastra a sus hijos en un `bulk_write` dentro de una transacción. Antes de borrar un padre se consultan en lote las cuentas de todos sus hijos en todas las sucursales y sus `ProductTransactions`: si hay `currentStock != 0`, `promiseStock > 0` o movimientos, se rechaza con `400` indicando ajustar/trasladar el stock. El borrado de un hijo individual conserva el comportamiento anterior.
6. **Códigos:** `Products` guarda `codeKey`/`altCodeKey` normalizados (`trim + upper`) en todas las escrituras de la colección. Si un update envía `code`/`altCode` vacío, se hace `$unset` de la clave normalizada para liberar el índice; si el campo no viene, es no-op. Hay índices únicos parciales `UniqueCodeKey` y `UniqueAltCodeKey` sobre esas claves; los índices no únicos de `code`/`altCode` se mantienen. `DuplicateKeyError` y `BulkWriteError` con código 11000 se traducen a `InvalidOperation`; los `BulkWriteError` no duplicados se propagan. La validación previa consulta claves normalizadas y también `code`/`altCode` legacy con regex exacta case-insensitive, y devuelve ambos tipos de identificadores. El escaneo exacto consulta primero `codeKey`/`altCodeKey` y solo cae al fallback regex legacy si no hay hit; prioriza `code` sobre `altCode`, filtra inactivos y excluye padres. `build_variant_code` resuelve colisiones con `-2`, `-3`, etc.
   - **Backfill:** no hay migración automática ni destructiva. Los documentos legacy sin claves siguen funcionando por el fallback y se normalizan cuando se actualizan/importan.
   - **Riesgo residual:** no se agregó índice único global de `code`/`altCode`; la unicidad fuerte vive en `codeKey`/`altCodeKey`. Una base con duplicados históricos de esos campos puede requerir limpieza antes de crear el índice.
7. **Cuentas/perfiles faltantes:** los lookups usan `preserveNullAndEmptyArrays` y fallback en cero; `createdAt`/`updatedAt` nulos se leen como `0` para no romper Pydantic.
8. **Cuentas/perfiles genéricos:** los endpoints de cuenta y perfil validan que el producto exista; un perfil de producto inexistente responde `ProductNotFound` (404) y un padre responde `InvalidOperation` (400).
9. **Concurrencia de cuentas/perfiles:** `ProductAccounts` y `ProductSaleProfiles` tienen índices no únicos `(productId, branchId)`. No se impone unicidad `(branchId, productId)` porque requeriría una migración segura de duplicados históricos; queda como riesgo residual de concurrencia.
10. **Pruebas:** los pipelines y transacciones se validan con tests estructurales/mocks. **Falta una prueba de integración con MongoDB real** para índices únicos parciales, regex case-insensitive y transacciones.

---

## 5. Archivos

| Capa | Archivo |
| :--- | :--- |
| Policy | `core/policies/products/product_variant_policy.py` |
| Creación/altas/precios | `core/product_register/process_create_product_with_variants.py` |
| Edición/borrado | `core/product_register/product_type_lifecycle.py`, `services/mongo_collections/v1/products_collection.py` |
| Modelos | `repos/v1/products/models/product_model.py`, `repos/v1/app_settings/models/app_setting_model.py` |
| Repositorio | `repos/v1/products/products_repository.py` |
| DataSource | `repos/v1/products/data/products_datasource.py` |
| Colección | `services/mongo_collections/v1/products_collection.py` |
| Endpoints | `app/api/v1/products/products_router.py` + `products_controller.py` |
| Guards | `core/inventory/product_type_guard.py`, `repos/v1/product_accounts/product_accounts_repository.py`, `repos/v1/product_sale_profiles/product_sale_profiles_repository.py`, `repos/v1/adjustment_requests/adjustment_requests_repository.py` |
| Tests | `test/test_product_variants.py`, `test/test_adjustment_request_pipeline.py`, `test/test_imports_branch_inventory.py` |
