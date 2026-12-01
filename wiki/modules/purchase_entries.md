# Módulo `purchase_entries` — Ingreso por Compra a Proveedor

- **Ruta:** `/api/v1/purchase-entries`
- **Repo:** `packages/kardex-business/src/kardex/repos/v1/purchase_entries/`
- **Proceso:** `packages/kardex-business/src/kardex/core/purchase_entry_register/`
- **Colección:** `PurchaseEntries`
- **Guard:** JWT (`auth_middleware`)

## Endpoints

| Método | Ruta | Uso |
| :--- | :--- | :--- |
| `POST` | `/purchase-entries` | Crea una compra en `pending` sin tocar stock ni gastos. |
| `GET` | `/purchase-entries` | Lista paginada por sucursal. |
| `GET` | `/purchase-entries/{id}` | Detalle. |
| `PATCH` | `/purchase-entries/{id}` | Edita una compra `pending`. |
| `DELETE` | `/purchase-entries/{id}` | Elimina lógicamente una compra `pending`. |
| `POST` | `/purchase-entries/{id}/approve` | Aprueba y ejecuta la transacción de inventario/gasto. |
| `POST` | `/purchase-entries/{id}/cancel` | Cancela una compra `pending`. |

## Sucursal: `Depends(get_branch_id)`, no `kardexCtx`

**Decisión (2026-12-01):** todos los endpoints resuelven la sucursal con
`Depends(get_branch_id)` de `app/api/v1/depends.py`, que lee `X-Branch` y el
header legacy `branch-id`. El controller recibe `branch_id` como parámetro; ya
no usa `kardexCtx.get().branchId` ni el `multi_tenant_middleware`.

Motivo: el servidor real nunca publica `kardexCtx` (solo se registra
`CORSMiddleware`) y el middleware alternativo mapea `X-Servin` como sucursal,
lo que no coincide con el contrato del cliente Flutter. El resultado anterior
era `400 Branch context is required` en la primera petición del módulo.

### Validación de acceso

El controller valida, en este orden:

1. Que exista un usuario autenticado (`req.state.auth_user_id`) y lo carga con
   `users_repo.get_user_by_id`. Sin usuario: `401`.
2. Que la sucursal exista en `BranchesTool().get_branch_by_id(branch_id)`. Si
   no existe: `404 Branch not found`.
3. Que el usuario pueda operar esa sucursal con
   `PurchaseEntryBranchAccessPolicy` (`core/policies/purchase_entries/`). Si no:
   `403`.

La política se aplica igual en `POST`, `GET`, `PATCH`, `DELETE`, `approve` y
`cancel`; no hay endpoints de compras exentos.

### Semántica de `branches=[]`

`branches=[]` significa **ninguna sucursal asignada**, no "todas". Es la
semántica que ya usa el frontend:

- El diálogo de creación de usuarios exige seleccionar al menos una sucursal.
- Las pantallas de selección filtran por `user.branches.contains(branch.id)`.
- Un usuario con rol `Admin` (o el usuario `root`, identificado por
  `id="root"`, no por su `username`) sí puede operar cualquier sucursal, igual
  que el selector multi-sucursal del frontend. Por eso la política permite
  explícitamente ese caso aunque `branches` esté vacío. Una cuenta no-root con
  username `root` no hereda ese bypass.

## Snapshots de unidad

`resolve_unit_metadata` (`core/purchase_entry_register/_shared.py`) deriva los
snapshots desde el producto y el `conversionFactor` validado:

- `unitName`: unidad base si el factor es `1`; si no, el `extraUnit` cuyo
  `conversionFactor` coincide. El `unitName` que envíe el cliente se ignora.
- `priceUnitName`: el `extraUnit` cuyo factor coincide con
  `product.priceUnitFactor`; si el factor es `1` o no hay coincidencia, la
  unidad base.
- `standardUnitName`/`standardUnitFactor`: conservan el contrato existente y
  siguen siendo la unidad por defecto (`defaultUnitIndex`), que puede diferir
  de la unidad de precio.

Un `conversionFactor` que no sea la base ni un `extraUnit` del producto sigue
rechazándose con `INVALID_CONVERSION_FACTOR`.

## Aprobación: lectura en bloque de perfiles de venta

`process_purchase_entry_approval` recalcula las líneas y, si la función de
actualización de precio de venta está habilitada, filtra los ítems con
`updatedSalePrice > 0` y lee sus perfiles en **una sola** consulta
`ProductSaleProfiles` por `branchId` + `productId: {$in: [...]}`, usando la
sesión de la transacción. El mapa se indexa por `(branchId, productId)` y de
ahí salen `previousSalePrice` y el plan de actualización. Los ítems sin precio
editado no generan lecturas.

Método de colección:
`ProductSaleProfilesCollection.fetch_product_sale_profiles_by_branch_products_with_session`.

## Settings: PATCH con `null`

`AppSettingsRepository._flatten_update` omite los `None` de `purchaseEntries` y
de todas sus banderas (`purchaseEntries.enabled`, `useBonus`, etc.) antes de
construir el `$set`. El objeto y sus campos no son nullable en
`AppSettingInDb`, así que un PATCH con `null` explícito ya no puede dejar la
configuración inválida:

- `{"purchaseEntries": null}` o solo banderas `null` → no se escribe nada; el
  repositorio devuelve la configuración actual.
- Un PATCH mixto escribe únicamente las banderas no nulas y conserva las
  hermanas.
- El resto de settings nullable mantiene su comportamiento anterior (por
  ejemplo `companyLogoUrl: null` se sigue escribiendo).

## Pruebas

`test/test_purchase_entries_http.py` monta el router con overrides de
autenticación y del repositorio, y cubre:

- `X-Branch` válido + usuario asignado → `200`.
- Header legacy `branch-id` → `200`.
- Sin header de sucursal → `400`.
- Sucursal fuera de `user.branches` → `403`.
- Sucursal inexistente → `404`.
- Usuario sin sucursales → `403`; `Admin` sin lista explícita → `200`.
- `id="root"` sin sucursales → `200`; usuario no-root con username `root` y
  otra sucursal → `403`.
- Introspección: las 7 rutas declaran `get_branch_id`.

La política pura `PurchaseEntryBranchAccessPolicy` se prueba en
`test/test_purchase_entry_branch_access_policy.py`: root por `id`, usuario
no-root llamado `root`, `Admin`, `branches=[]` y coincidencia case-sensitive.

`test/test_purchase_entries.py` prueba también la validación a nivel de
controller (`403`/`404`), conserva la aislación por sucursal en repos y cubre
la lectura en bloque de perfiles: N ítems con un solo precio editado hacen una
sola llamada con el subconjunto editado, y una compra sin ediciones no consulta
perfiles.

`test/test_purchase_entry_unit_snapshots.py` cubre `defaultUnitIndex` distinto
de la unidad de precio, `priceUnitFactor` `30` y `1`, factor sin `extraUnit`
(fallback a la base), factor inválido y un `unitName` conflictivo enviado por
el cliente.
