# Índice de Módulos del API (`wiki/modules/INDEX.md`)

Catálogo completo de los **51 módulos** montados en `app/api/v1/router.py`. Sirve para que un agente pase de una tarea de negocio al router, repositorio y colección correctos sin explorar el árbol a ciegas.

> **Cómo usar:** usa este documento cuando ya sepas el dominio (ventas, inventario, catálogos, finanzas, configuración) y necesites los archivos exactos. El detalle profundo solo existe hoy para 5 módulos; el resto se documenta aquí a nivel de mapa.
>
> Lectura previa: [`../INDEX.md`](../INDEX.md) (contexto general y estructura), [`../architecture.md`](../architecture.md) (capas y flujos) y [`../conventions.md`](../conventions.md) (reglas de código).

---

## Leyenda

| Símbolo | Significado |
| :--- | :--- |
| **JWT** | `dependencies=[Depends(auth_middleware)]` en el `APIRouter` |
| **API Key** | `dependencies=[Depends(api_key_middleware)]` |
| **Super** | `validate_super_token` (endpoints administrativos globales) |
| **⚠** | Sin guard declarado a nivel de router; verifica endpoint por endpoint |
| **—** | No aplica / el módulo reutiliza repos de otros módulos |

Rutas: todas cuelgan de `/api/v1`. La columna *Repo* es relativa a
`packages/kardex-business/src/kardex/repos/v1/`; *Proceso* a
`packages/kardex-business/src/kardex/core/`; *Colección* es el `collection_name`
real de `services/mongo_collections/v1/`.

---

## 1. Ventas y Cobranza (10 módulos)

| Módulo | Prefix | Repo | Colección | Proceso | Guard | Doc |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `invoices` | `/invoices` | `invoices` | `Invoices` | `invoice_register` | JWT | — |
| `invoice_cancellation_requests` | `/invoice-cancellation-requests` | `invoice_cancellation_requests` | `InvoiceCancellationRequests` | `invoice_cancellation_register` | JWT | — |
| `orders` | `/orders` | `orders` | `Orders` | `order_register` | JWT | — |
| `hold_sales` | `/hold-sales` | `hold_sales` | `HoldSales` | — | JWT | — |
| `receipts` | `/receipts` | `receipts` | `Receipts` | `receipt_register` | JWT | [receipts.md](./receipts.md) |
| `receipt_cancellation_requests` | `/receipt-cancellation-requests` | `receipt_cancellation_requests` | `ReceiptCancellationRequests` | `receipt_cancellation_register` | JWT | — |
| `devolutions` | `/devolutions` | `devolutions` | `Devolutions` | `devolution_register` | JWT | [devolutions.md](./devolutions.md) |
| `credit_notes` | `/credit-notes` | `credit_notes` | `CreditNotes` | `credit_note_register` | JWT | [credit_notes.md](./credit_notes.md) |
| `invoice_devolutions` | `/invoice-devolutions` | — (`invoices` + `devolutions`) | `Invoices` / `Devolutions` | — | JWT | — |
| `composite` | `/composite` | — (`invoices` + `devolutions` + `credit_notes`) | — (agrega) | — | JWT | [composite.md](./composite.md) |
| `product_prices` | `/product-prices` | `product_prices` | `ProductPrices` | — | ⚠ | — |
| `product_sale_profiles` | `/product-sale-profiles` | `product_sale_profiles` | `ProductSaleProfiles` | — | JWT | — |

**Endpoints clave**

- `POST /invoices`, `GET /invoices`, `GET /invoices/{id}`, `GET /invoices/pending/{client_id}`.
- `POST /orders`, `POST /orders/make-invoice/{order_id}`, `PATCH /orders/cancel/{order_id}`.
- `POST /receipts`, `GET /receipts/totals`, `GET /receipts/history`, `PATCH /receipts/{id}`.
- `POST /credit-notes`, `POST /credit-notes/{id}/approve`, `POST /credit-notes/{id}/reject`, `GET /credit-notes/all/active`.
- `POST /devolutions`, `PATCH /devolutions/confirm/{id}`, `PATCH /devolutions/cancel/{id}`, `GET /devolutions/all/active`.
- `GET /composite/client-pending-invoices` (`clientId` + `branchId`).
- `GET /composite/users-cash-arqueo` (`branchId` + `startDate` + `endDate` + `userIds` separados por coma).

**Notas de dominio**

- `credit_notes` sustituye progresivamente a `devolutions`; ambos conviven y `composite` consolida los tres saldos.
- `hold_sales` persiste ventas en espera por sucursal, no es un carrito local.
- `invoices` y `orders` comparten `InvoiceTotalsPolicy` para normalizar subtotales, descuentos y total: ver [`../invoice_totals_policy.md`](../invoice_totals_policy.md).

---

## 2. Inventario y Kárdex (15 módulos)

| Módulo | Prefix | Repo | Colección | Proceso | Guard | Doc |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `products` | `/products` | `products` | `Products` | `product_register` / `lite/core/product_register` | ⚠ | [product_variants.md](./product_variants.md) |
| `inventories` | `/inventories` | `inventories` | `ProductAccounts` | `inventory` | JWT | — |
| `entry_docs` | `/entry-docs` | `entry_docs` | `EntryDocs` | `product_ledger` | JWT | — |
| `purchase_entries` | `/purchase-entries` | `purchase_entries` | `PurchaseEntries` | `purchase_entry_register` | JWT | [purchase_entries.md](./purchase_entries.md) |
| `entry_histories` | `/entry-histories` | `entry_histories` | `EntryDocs` (+ `PurchaseEntries`) | — | JWT | — |
| `exit_docs` | `/exit-docs` | `exit_docs` | `ExitDocs` | `product_ledger` | JWT | — |
| `exit_histories` | `/exit-histories` | `exit_histories` | `ExitDocs` | — | JWT | — |
| `adjust_entries` | `/adjust-entries` | `adjust_entries` | `AdjustEntries` | `adjust_ledger` | JWT | — |
| `adjust_exits` | `/adjust-exits` | `adjust_exits` | `AdjustExits` | `adjust_ledger` | JWT | — |
| `adjustment_requests` | `/adjustment-requests` | `adjustment_requests` | `AdjustmentRequests` (+ `ProductAccounts`) | `adjustment_requests` | JWT | — |
| `transfers` | `/transfers` | `transfers` | `Transfers` | `transfer_manager` | JWT | — |
| `expiration_logs` | `/expiration-logs` | `expiration_logs` | `ExpirationLog` | — | JWT | — |
| `product_accounts` | `/product-accounts` | `product_accounts` | `ProductAccounts` | — | ⚠ | — |
| `product_transactions` | `/product-transactions` | `product_transactions` | `ProductTransactions` | — | ⚠ | — |
| `product_stats` | `/product-stats` | `product_stats` | `ProductStats` | — | ⚠ | — |

**Endpoints clave**

- `POST /entry-docs` (formal) y `POST /entry-docs/direct` (sin kárdex); ídem `exit-docs`.
- `POST /entry-docs` genera logs de vencimiento cuando el ítem trae `expirationDate`.
- `POST /purchase-entries` (queda en `pending`), `PATCH`/`DELETE`/`POST /cancel` solo en `pending`, `POST /purchase-entries/{id}/approve` ejecuta la transacción de inventario/gasto.
- `GET /products/branch/{branch_id}`, `GET /products/branch/{branch_id}/search/{texto}`, `PATCH /products/{id}`.
- Variantes: `POST /products/with-variants`, `GET /products/{parent_id}/variants`, `POST /products/{parent_id}/variants`, `PATCH /products/{parent_id}/variants/bulk-prices`, `GET /products/branch/{branch_id}/by-code/{code}`. Detalle en [`product_variants.md`](./product_variants.md).
- `GET /inventories?branchId=...`, `POST /inventories/reset-stock`.
- `POST /adjustment-requests`, `POST /adjustment-requests/{id}/approve`, `POST /adjustment-requests/{id}/cancel`.
- `POST /transfers`, `POST /transfers/{id}/receive`, `POST /transfers/{id}/cancel`.
- `GET /expiration-logs/near/{branch_id}/list`.
- `PATCH /product-accounts/products/{product_id}/branches/{branch_id}` (+ `/add`, `/substract`).

**Notas de dominio**

- **Doble flujo de inventario:** `product_ledger` (con `ProductTransaction` formal) vs. `*_direct` (movimiento atómico de alto rendimiento).
- El stock real vive en `ProductAccounts` por sucursal; `Products` es el maestro global.
- `inventory_engine.py` concentra la aritmética de existencias y validaciones de negocio.
- `adjustment_requests` usa un pipeline de pasos (`pipeline/steps/`) y al aprobar crea el documento de entrada/salida por ajuste.
- **Ojo:** `ExpirationLog` (clase) vs. `ExpirationLogs` (registro en `onion-config.toml`); verifica el nombre antes de consultar Mongo directamente.
- **Compras vs. entradas:** `purchase_entries` es la entrada formal de una factura de proveedor (crea `ProductTransaction` con `subtype="purchase"` al aprobar). `entry_docs` sigue existiendo para otras entradas, pero el manager de compras rechaza un `supplierDocNumber` que ya exista en `EntryDocs` para evitar doble registro. Al cancelar o eliminar una compra `pending` se libera su número de factura.
- **Historial por producto:** `GET /entry-histories/by-product/{product_id}` combina `EntryDocs` con compras `approved` y marca `source="purchase"`; las compras `pending`/`cancelled` no aparecen.

---

## 3. Catálogos (8 módulos)

| Módulo | Prefix | Repo | Colección | Proceso | Guard | Doc |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `product_categories` | `/product-categories` | `product_categories` | `ProductCategories` | — | ⚠ | — |
| `units` | `/units` | `units` | `Units` | — | JWT | — |
| `unit_scales` | `/unit-scales` | `unit_scales` | `UnitScales` | `default_values` (semilla) | JWT | [unit_scales.md](./unit_scales.md) |
| `clients` | `/clients` | `clients` | `Clients` | `client` | JWT | — |
| `client_groups` | `/client-groups` | `client_groups` | `ClientGroups` | — | JWT | — |
| `client_transactions` | `/client-transactions` | `client_transactions` | `ClientTransactions` | — (`finance` se usa desde facturas/clientes) | JWT | — |
| `suppliers` | `/suppliers` | `suppliers` | `Suppliers` | — | JWT | — |
| `branches` | `/branches` | `branches` | `Branches` | `default_values` | JWT | — |

**Endpoints clave**

- `POST /clients`, `GET /clients/balance`, `GET /clients/search/{texto}`, `POST /clients/initial-balance`.
- `GET /client-transactions`, `GET /client-transactions/{id}`.
- `POST /suppliers`, `GET /suppliers/search/{texto}`.
- `POST /branches`, `PATCH /branches/{id}` (incluye `isCommerce`).
- `POST /unit-scales`, `PATCH /unit-scales/{id}`.
- `GET /units`, `POST /product-categories`.

**Notas de dominio**

- `branches.isCommerce` decide si la sucursal vende (comercio) o solo almacena.
- Los límites de crédito del cliente se validan en facturación, no en el catálogo.
- `unit_scales` define la unidad base y factores enteros; es la fuente de verdad para conversiones de despacho.

---

## 4. Finanzas, Reportes y BI (10 módulos)

| Módulo | Prefix | Repo | Colección | Proceso | Guard | Doc |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `expenses` | `/expenses` | `expenses` | `Expenses` | — | ⚠ | — |
| `expense_categories` | `/expense-categories` | `expense_categories` | `ExpenseCategories` (+ `Expenses`) | — | ⚠ | — |
| `daily_summaries` | `/daily-summaries` | `daily_summaries` | `DailySummaries` | `report_manager` | JWT | — |
| `executive_summaries` | `/executive-summaries` | `executive_summaries` | `ExecutiveSummaries` | `report_manager` | JWT | — |
| `reports` | `/reports` | — (agrega) | — | `report_manager` | ⚠ | — |
| `exports` | `/exports` | `products` | — (Excel) | — | ⚠ | — |
| `bi` | `/bi` | `bi` | — (agrega) | — | **API Key** | — |
| `admin_panels` | `/admin-panels` | — (`invoices`) | — (agrega) | — | JWT | — |
| `shifts` | `/shifts` | `shifts` | `Shifts` | `shift_register` | JWT | — |
| `shift_cash_movements` | `/shift-cash-movements` | `shift_cash_movements` | `ShiftCashMovements` (+ `Expenses`) | `shift_cash_movement_register` | JWT | — |

**Endpoints clave**

- `GET /expenses`, `POST /expenses`, `POST /expenses/add-to-amount-paid`, `DELETE /expenses/{id}`.
- `GET /reports/general-report`, `GET /reports/total-results-by-date-range`.
- `GET /daily-summaries`, `POST /executive-summaries`.
- `GET /exports/price-list` (descarga Excel/CSV vía `app/services/excel_service.py`).
- `GET /bi/invoices`, `/bi/invoice-items`, `/bi/cash-flow`, `/bi/inventory`, `/bi/customers`.
- `GET /admin-panels/...` (gráficas de los últimos 7 días).
- `POST /shifts`, `GET /shifts`, `GET /shifts/active/{user_id}`, `GET /shifts/{id}`, `GET /shifts/{id}/preview`, `POST /shifts/{id}/close`, `PATCH /shifts/{id}`.
- `POST /shift-cash-movements`, `GET /shift-cash-movements`, `GET /shift-cash-movements/{id}`, `DELETE /shift-cash-movements/{id}`.

**Notas de dominio**

- `reports`, `exports`, `bi` y `admin_panels` son **agregadores de solo lectura**: no tienen colección propia.
- `bi` está pensado para Power BI y se autentica con API Key, no con JWT.
- El reporte de gastos usa `createdAt` como fecha de registro; `date` es la fecha del documento.
- **Turnos y Caja** (`shifts` + `shift-cash-movements`) es una funcionalidad **opcional** (`AppSettings.useShifts`, default `false`). Con la bandera apagada los documentos comerciales guardan `shiftId: null` y los movimientos de caja operan sin turno, anclados a `branchId` + `createdBy`.
- Un usuario solo puede tener **un turno `open`** a la vez; lo garantiza el índice único parcial `ux_open_shift_per_user`, no un check-then-insert.
- `Invoices`, `Receipts`, `Devolutions`, `CreditNotes` y `Expenses` aceptan `shiftId` opcional; el backend lo valida (turno existente, `open` y misma sucursal) cuando no es `None`.
- La conversión de órdenes/cotizaciones a factura respeta la cascada de `AppSettings`: `useShifts` solo no carga al turno; `chargeConvertedOrdersToShift` habilita la carga; `requireShiftForConvertedOrders` exige turno abierto. Ver [`app_settings.md`](./app_settings.md).
- `close_shift` calcula el consolidado con agregaciones de Mongo (`Invoices` pagadas/crédito, `Receipts` no borrados, `Devolutions` solo `confirmed`, `CreditNotes` aprobadas/aplicadas y movimientos manuales) y lo persiste de forma inmutable. `GET /shifts/{id}/preview` devuelve `ShiftPreview`, que no incluye datos de cierre.
- Una salida de caja (`type="out"`) con `registerAsExpense=true` crea un `Expense` operativo pagado en la misma transacción y lo vincula con `expenseId`. El borrado es lógico (`isDeleted`/`deletedAt`): con `shiftId` solo se permite mientras el turno siga `open`; sin turno solo lo puede anular el creador, `root` o un rol `Admin`.

---

## 5. Configuración, Seguridad e Importaciones (8 módulos)

| Módulo | Prefix | Repo | Colección | Proceso | Guard | Doc |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `auths` | `/auths` | `users` (vía core) | `Users` | `security` | ⚠ (login público) | — |
| `users` | `/users` | `users` | `Users` | `security` | JWT | — |
| `user_roles` | `/user-roles` | `user_roles` | `UserRoles` | `role_manager` | ⚠ | — |
| `api_keys` | `/api-keys` | `api_keys` | `ApiKeys` | — | JWT | — |
| `app_settings` | `/app-settings` | `app_settings` | `AppSettings` | `default_values` | JWT + settings | [app_settings.md](./app_settings.md) |
| `core_settings` | `/core-settings` | `core_settings` | `CoreSettings` | — | **Super** | — |
| `integrations` | `/integrations` | `integrations` | `Integrations` | — | JWT + settings | — |
| `imports` | `/imports` | — (escribe en otros repos) | `Products` / `Clients` / `Suppliers` / `ProductAccounts` | `imports` | JWT | — |

**Endpoints clave**

- `POST /auths/login`, `POST /auths/refresh-token`, `POST /auths/change-password`, `GET /auths/servin-status`.
- `POST /users`, `GET /users/active?branchId=...`, `PATCH /users/{id}`.
- `POST /user-roles`, `PATCH /user-roles/{id}`.
- `POST /api-keys`, `PATCH /api-keys/{id}/toggle`, `DELETE /api-keys/{id}`.
- `GET /app-settings/current` (público de arranque); `POST /app-settings`, `GET /app-settings`, `GET /app-settings/{id}`, `PATCH /app-settings/{id}` y `DELETE /app-settings/{id}` exigen JWT + módulo `settings`/Admin/root.
- `POST /imports/preview?type=...`, `POST /imports/init-inventory`, `/imports/inventory`, `/imports/clients`, `/imports/suppliers`.
- `POST /integrations/telegram/test`, `POST /integrations/mattermost/test`, `POST /integrations/discord/test`.

**Notas de dominio**

- `GET /app-settings/current` es la lectura canónica de parámetros globales y permanece público para el arranque de la app; se cachea en `AppSettingsTool`. El resto de endpoints de `app_settings` usa `require_settings_access`.
- `auths/login` debe ser público por diseño; no lo "arregles" agregando JWT al router.
- Las importaciones de inventario usan la sucursal virtual `0000-<branchId>` para el inventario inicial.
- `core_settings` exige super-token: es configuración de plataforma, no de negocio.
- `integrations` guarda un único documento por tenant con subdocumentos independientes `telegram`, `mattermost` y `discord` (cada uno con su `isActive`; Telegram y Mattermost usan canales `reportId`/`adjustmentId`, y, además, Mattermost guarda `url`/`botToken` y Discord dos webhooks `reportWebhookUrl`/`adjustmentWebhookUrl`). Los tres proveedores pueden estar activos a la vez y la configuración se edita desde la pantalla de Integraciones; **no** se usan variables de entorno para Mattermost ni Discord.
- Todo el router de `integrations` exige `require_settings_access` (módulo Configuraciones), porque devuelve el `botToken` de Mattermost y los webhooks completos de Discord. Tanto el token como los webhooks nunca se registran en logs ni en mensajes de error.

---

## 6. Módulos sin documentación dedicada

Estos módulos tienen documento propio en `wiki/modules/`:

- [`app_settings.md`](./app_settings.md)
- [`unit_scales.md`](./unit_scales.md)
- [`credit_notes.md`](./credit_notes.md)
- [`composite.md`](./composite.md)
- [`product_variants.md`](./product_variants.md)

Los otros **46** se cubren por ahora con este índice. Prioridad sugerida para futuras fichas (por impacto y complejidad):

| Prioridad | Módulos | Motivo |
| :--- | :--- | :--- |
| Alta | `invoices`, `receipts`, `adjustment_requests`, `transfers`, `imports` | Flujos atómicos, estados y efectos en stock/dinero. |
| Media | `entry_docs`, `exit_docs`, `products`, `orders`, `devolutions` | Núcleo operativo diario. |
| Media | `expenses`, `clients`, `client_transactions` | Impacto contable y de cartera. |
| Baja | `units`, `product_categories`, `api_keys`, `reports`, `bi` | CRUD o agregadores simples. |

---

## 7. Reglas de consistencia al crear un módulo nuevo

1. Genera el esqueleto con `onion crud <entidad> --version 1` (o `crud-mongo` si necesita colección).
2. Registra el router en `app/api/v1/router.py` con su prefijo.
3. Declara `collection_name` en `services/mongo_collections/v1/<entidad>_collection.py` y añádelo a `app/config/onion-config.toml`.
4. Añade el `APIRouter(..., dependencies=[Depends(auth_middleware)])` **desde el inicio**.
5. Crea el `filter_params` en `repos/v1/common/filter_params/` si el listado es paginado/filtrable.
6. Reutiliza `ListResponse[T]` para listados.
7. Documenta el módulo en `wiki/modules/` y enlázalo en este índice.
