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
header legacy `branch-id` (`branch-id` tiene prioridad si ambos llegan). El
controller recibe `branch_id` como parámetro; ya no usa `kardexCtx.get().branchId`
ni el `multi_tenant_middleware`.

Motivo: el servidor real nunca publica `kardexCtx` (solo se registra
`CORSMiddleware`) y el middleware alternativo mapea `X-Servin` como sucursal,
lo que no coincide con el contrato del cliente Flutter. El resultado anterior
era `400 Branch context is required` en la primera petición del módulo.

### Resolución del actor y validación de sucursal

El patrón es el mismo de `entry_docs` (Entradas): el guard del router es
únicamente `auth_middleware` (JWT) y la sucursal llega por `get_branch_id`.

1. **Actor desde el JWT:** `POST`, `approve` y `cancel` construyen el
   `UserInfo` del actor con `req.state.auth_user_id` y
   `req.state.auth_username`. No se consulta `users_repo` ni se usan
   `user.branches`/`userRole`. Si falta el id o el username: `401`.
2. **Existencia de la sucursal en el manager:** `PurchaseEntryManager` valida
   `BranchesTool().get_branch_by_id(branch_id)` al crear, editar y aprobar. Si
   no existe, el error de negocio `BRANCH_NOT_FOUND` se traduce a `404`.
3. **Aislamiento por sucursal:** el controller sigue pasando `branch_id` al
   repositorio/manager en los siete endpoints; listar y consultar solo ven
   documentos de esa sucursal.

No existe una política de pertenencia a sucursales para compras: la decisión
aprobada elimina `PurchaseEntryBranchAccessPolicy` y el bypass de `Admin`/root.
Cualquier usuario autenticado puede operar la sucursal indicada siempre que
exista.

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

- `X-Branch` válido → `200`; el controller envía ese `branchId` al repo.
- Header legacy `branch-id` → `200`.
- Sin header de sucursal → `400`.
- `createdBy` sale del JWT (`id`/`username`) y no de un `createdBy` enviado en
  el body; sin estado de autenticación → `401`.
- Introspección: las 7 rutas declaran `get_branch_id`.

`test/test_purchase_entries.py` prueba el controller sin consultar la base para
el actor (`POST` arma `UserInfo` desde `req.state`, la lista fuerza el
`branchId` y el detalle devuelve `404` si el repo no encuentra la compra en la
sucursal), la lectura en bloque de perfiles y los flujos de negocio
(`pending → approved/cancelled`, gasto/CxP, precios y snapshots). La validación
de existencia de sucursal vive en `PurchaseEntryManager`.

`test/test_purchase_entry_unit_snapshots.py` cubre `defaultUnitIndex` distinto
de la unidad de precio, `priceUnitFactor` `30` y `1`, factor sin `extraUnit`
(fallback a la base), factor inválido y un `unitName` conflictivo enviado por
el cliente.
