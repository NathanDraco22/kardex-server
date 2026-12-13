# Contexto de Conversación - Code Review Transfer Optimization

## Fecha: 2026-12-13 (Variantes de Producto: ajustes de seguridad pre-despliegue y fix de `product_sale_profiles`)

### Objetivo
Mitigar riesgos operativos sobre datos legacy antes de subir la rama `main` de `kardex-server` con `useProductVariants=false` y corregir el `404 Product not found` al actualizar precios en `product_sale_profiles`.

### Resumen Técnico
- **`products_collection.py`:** reemplazados `UniqueCodeKey` y `UniqueAltCodeKey` por índices parciales no únicos (`CodeKeyIndex`, `AltCodeKeyIndex`); restaurado el `$unwind` estricto de `account` y `saleProfile` en `_branch_account_and_profile_stages` moviendo `$skip`/`$limit` después de los lookups; eliminados `fetch_existing_product_codes` (código muerto) y actualizado el mensaje de `_duplicate_code_operation`.
- **`process_create_product_with_variants.py`:** eliminada la validación global contra legacy (`_ensure_parent_code_available`), manteniendo únicamente la unicidad de `code` dentro del mismo padre/solicitud.
- **`product_sale_profiles_repository.py`:** corregido el orden de parámetros en `update_product_sale_profile_by_id(branch_id, product_id, ...)` que antes recibía `(product_id, branch_id)` invertidos y consultaba `fetch_product_by_id` con el `branch_id`.
- **`test/test_product_variants.py` y `wiki/modules/product_variants.md`:** actualizados acorde a los índices no únicos y al `$unwind` estricto.

### Verificación
- `ruff check packages/kardex-business/src/kardex/ app/`: `All checks passed!`
- `ty check`: `All checks passed!`
- `pytest test/test_product_variants.py test/test_imports_branch_inventory.py test/test_adjustment_request_pipeline.py -q`: `79 passed`

## Fecha: 2026-12-11 (BranchPolicy: solo root crea sucursales y cambia isCommerce)

### Objetivo
Formalizar como policy pura las dos reglas de autorización del usuario `root` sobre sucursales y aplicarlas en el backend, que hasta ahora solo exigía token.

### Resumen Técnico
- **`packages/kardex-business/src/kardex/core/policies/branches/branch_policy.py`** (nuevo): `BranchPolicy.creation_decision` (solo `root`) y `commerce_change_decision` (solo `root` cuando `isCommerce` cambia; enviar el mismo valor actual no cuenta como cambio).
- **`core/policies/__init__.py`**: exporta `BranchPolicy`.
- **`tools/kardex_exceptions.py`, `tools/__init__.py` y `app/regis_exception_handlers.py`**: nueva `BranchOperationForbidden` mapeada a `403 Forbidden`.
- **`repos/v1/branches/branches_repository.py`**: aplica la policy antes de crear y antes de actualizar; en el update lee la sucursal actual solo si llega `isCommerce` booleano. La importación de la policy usa el submódulo directo para evitar el ciclo `tools → branches_tool → branches_repository → core.policies`.
- **`app/api/v1/branches/branches_router.py` y `branches_controller.py`**: propagan `auth_user_id` desde `req.state`.
- **`test/test_branch_policy.py`** (nuevo) y `test/test_policies_public_api.py`: tabla de decisión, enforcement con datasource falso y export público.

### Verificación
- `ruff check` (paquete, app y tests tocados): `All checks passed!`
- `ty check` (global): `All checks passed!`
- `pytest test/test_branch_policy.py test/test_policies_public_api.py`: `30 passed`
- `pytest -q` (suite completa): `968 passed, 2 failed`; los 2 fallos son de `test_discord_service.py` por configuración local (`Neptuno App` vs `Kardex`), ajenos a este cambio.
- Sin commit. Rama `main`.

## Fecha: 2026-12-11 (Documentación wiki de InvoiceTotalsPolicy)

### Objetivo
Documentar en `wiki/` la policy `InvoiceTotalsPolicy` del backend, su contrato, algoritmo, integración y paridad con el frontend, únicamente en la rama `main` y sin tocar código ni la edición `lite`.

### Resumen Técnico
- **Nueva página `wiki/invoice_totals_policy.md`:** problema, contrato de entradas/salidas, invariantes, modo normal en micro-centavos, reparto por mayor remainder, modo legado `round_up`, integración en facturas/pedidos, alcance, pruebas y mantenimiento.
- **Enlaces actualizados:** `wiki/INDEX.md`, `wiki/project_index.md`, `wiki/conventions.md`, `wiki/architecture.md`, `wiki/modules/app_settings.md`, `wiki/modules/INDEX.md` y `wiki/fiscal.md`.
- **Aclaraciones:** la policy es previa a impuestos y no reparte IVA; el proveedor fiscal lo calcula después. `round_up=False` significa modo normal, no ausencia de policy. `InvoiceRoundingPolicy` queda como helper legado.
- **Sin cambios de código, tests, contratos ni datos.**

### Verificación
- `git diff --check` sin errores de whitespace.
- Enlaces relativos nuevos revisados contra los archivos existentes.
- Sin commit.

## Fecha: 2026-12-11 (InvoiceTotalsPolicy backend: reparto de centavos en facturas)
### Objetivo
Evitar la pérdida de centavos al redondear cada línea de factura por separado. Los totales de líneas, descuentos e IVA deben cuadrar con la cabecera, manteniendo todos los importes como `int` en centavos y conservando el modo legado `roundUpInvoiceTotals`.

### Resumen Técnico
- **`packages/kardex-business/src/kardex/core/policies/invoices/invoice_totals_policy.py`** (nuevo): policy pura con dataclasses inmutables `InvoiceLineInput`, `InvoiceTotalsInput`, `InvoiceLineResult` e `InvoiceTotalsResult`. Modo normal en micro-centavos (1 centavo = 1_000_000 micros): redondea subtotal, descuentos de línea y descuento global una sola vez, y reparte los centavos residuales por mayor remainder (desempate por menor índice). Modo legado `round_up=True`: subtotales hacia arriba y descuentos hacia abajo a unidades enteras.
- **`core/policies/invoices/__init__.py` y `core/policies/__init__.py`**: exportadas la policy, sus dataclasses y el alias `InvoiceDiscountType`.
- **`core/invoice_register/process_invoice.py`**: `normalize_invoice_discounts` construye el input desde cada `SaleItem`, delega en `InvoiceTotalsPolicy` y asigna `subTotal`, `totalDiscount`, `total`, `discountType`, `discountPercentage`, `itemDiscounts`, `invoiceDiscount` y `total`. Si la línea no tiene precio o cantidad válidos (`price <= 0` o `quantity <= 0`), conserva `max(item.subTotal, 0)` como monto base (fallback histórico) y le aplica los descuentos. No toca `totalCost`, `iva` ni pagos/saldos/caja; la firma pública y el flujo fiscal no cambian.
- **`test/test_invoice_totals_policy.py`** (nuevo): casos compartidos de la especificación, invariantes y modo legado.
- **`test/test_invoice_discounts.py`**: cubierto el fallback de subtotal cuando falta precio o cantidad.
- **`test/test_policies_public_api.py`**: actualizado el inventario de exports públicos.

### Verificación
- `ruff check` (paquete, app y tests tocados): `All checks passed!`
- `ty check` (global): `All checks passed!`
- `pytest` (facturación, pedidos, fiscal y policy): `224 passed`
- `pytest -q` (suite completa): `935 passed, 2 failed`; los 2 fallos son de `test_discord_service.py` (username/avatar esperado "Kardex" vs configuración local "Neptuno App"), ajenos a este cambio.
- Sin commit. Cambios locales en la rama `main`.

## Fecha: 2026-12-10 (Descuento global de factura en Cotizaciones y Órdenes)
### Objetivo
Sincronizar `discountType`, `discountValue` e `invoiceDiscount` en órdenes/cotizaciones desde su creación, permitir agregar, modificar o borrar el descuento global en borradores (`PATCH /orders/{order_id}`) y propagarlo al convertir a factura (`POST /orders/make-invoice/{order_id}`).

### Resumen Técnico
- **`packages/kardex-business/src/kardex/repos/v1/orders/models/order_model.py`**: Agregados `discountType`, `discountValue` e `invoiceDiscount` en `BaseOrder` y `UpdateOrder`.
- **`packages/kardex-business/src/kardex/core/order_register/process_order.py`**: Agregado `compute_order_global_discount` e integrado en `normalize_order_totals`.
- **`app/api/v1/orders/orders_router.py` & `orders_controller.py`**: Normalización de `draft` en `create_order`; recálculo en servidor en `update_order_draft_by_id` usando `model_fields_set` (incluyendo borrado con `discountType: null`); soporte de herencia y override parcial/total en `ConvertOrderToInvoiceRequest` y `OrdersController.convert_order_to_invoice`.
- **`packages/kardex-business/src/kardex/core/invoice_register/process_invoice.py`**: Sincronizados `discountType`, `discountValue`, `invoiceDiscount` y `total` al marcar la orden como `completed`.
- **`test/test_order_global_discount.py`**: Pruebas unitarias de cálculo, actualización y conversión a factura.

### Verificación
- `ruff check` (archivos tocados): `All checks passed!`
- `ty check` (global): `All checks passed!`
- `pytest test/test_order_global_discount.py test/test_app_settings_invoice_display.py -q`: `12 passed`

## Fecha: 2026-12-10 (Sincronización `main` → `lite-multi-tenant`)
### Objetivo
Integrar en la rama `lite-multi-tenant` los 91 commits acumulados en `main` (`040157b`) preservando todas las invariantes multi-tenant (database-per-tenant, caché aislado por tenant, eliminación del scheduler y `services_initializer.py`, índices versionados y contexto de tenant en tareas de fondo).

### Resumen Técnico
- **Resolución de 18 conflictos:**
  - Mantenidos eliminados `app/core/scheduler/daily_report_maker.py` y `app/core/services_initializer.py`.
  - Integrados `require_settings_access` en `app_settings_router.py` e `integrations_router.py`, `AppNotifier` multi-proveedor (Telegram/Mattermost/Discord + cierre de turno), `onion-config.toml`, `regis_exception_handlers.py`, `tools/__init__.py`, `app_settings_tool.py` (con retorno `AppSettingInDb | None` en `refresh_current_app_settings`), `process_credit_note.py` y documentación (`GEMINI.md`, `wiki/INDEX.md`, `wiki/operations.md`, `wiki/security.md`).
  - Actualizado `mongo_indexes.py` a `CURRENT_INDEX_VERSION = 3` incorporando `PurchaseEntriesCollection`, `InvoiceCancellationRequestsCollection`, `ReceiptCancellationRequestsCollection`, `ShiftsCollection`, `ShiftCashMovementsCollection` y `BankAccountsCollection`.
- **Ajustes de compatibilidad multi-tenant:**
  - `app/api/v1/shifts/shifts_controller.py`: envuelto `AppNotifier().notify_shift_closed` en `run_with_tenant_context` dentro de `BackgroundTasks`.
  - `app/core/runtime_flags.py` y `purchase_entry_manager.py`: soporte seguro para `AppSettingInDb | None`.
  - `BaseMongoCollection`: agregados `@_collection.setter` y `@_collection.deleter` (`_collection_override`) para compatibilidad con mocks de tests sin alterar la resolución dinámica por tenant en producción.
  - Tests ajustados a multi-tenant: `test_migrate_runner.py`, `test_lifespan_negative_env.py`, `test_negative_stock_sync.py`, `test_receipt_application_integration.py`.

### Verificación
- `ruff check packages/kardex-business/src/kardex/ app/`: `All checks passed!`
- `ty check`: exit code 0 (0 errores).
- `pytest -q`: **1004 passed**, 18 skipped (solo 2 fallos preexistentes en `test_discord_service.py` provenientes de `main` por cambio de `username`/`avatar_url` en `DiscordService`).

## Fecha: 2026-12-09 (Separación de Templates en `AppNotifier` y Notificación de Cierre de Turno)
### Objetivo
Extraer los templates de mensajes de `app/core/app_notifier/app_notifier.py` a `app/core/app_notifier/notifier_templates.py` y agregar una notificación automática con los resultados consolidados al cerrar un turno.

### Resumen Técnico
- **`app/core/app_notifier/notifier_templates.py`**:
  - Movidos `month_es`, `build_test_message_template`, `adjustment_template`, `daily_report_template` y `executive_report_template`.
  - Agregado `shift_closed_template(shift: ShiftInDb)` con encabezado de sucursal/documento/responsables, desglose de facturas, recibos, movimientos de caja, devoluciones/notas de crédito, arqueo de efectivo (esperado, contado, diferencia) y `grandTotal`.
- **`app/core/app_notifier/app_notifier.py`**:
  - Delegación de armado de mensajes a `notifier_templates.py` y nuevo método `AppNotifier.notify_shift_closed(shift)` despachado por el canal `"report"`.
- **`app/api/v1/shifts/shifts_router.py` & `shifts_controller.py`**:
  - Inyectado `BackgroundTasks` en `POST /api/v1/shifts/{shift_id}/close` (`bg_tasks: BackgroundTasks | None = None` en `ShiftsController.close_shift`) para encolar `AppNotifier().notify_shift_closed(result)` en segundo plano.
- **`test/test_app_notifier_channels.py`**:
  - Agregadas pruebas unitarias para renderizado de templates, formato de `shift_closed_template` (cuadrado, sobrante, faltante, notas) y despacho multi-proveedor de `notify_shift_closed`.

### Verificación
- `ruff check packages/kardex-business/src/kardex/ app/ test/test_app_notifier_channels.py`: `All checks passed!`
- `ty check`: `All checks passed!`
- `pytest test/test_app_notifier_channels.py test/test_shifts.py -q`: `48 passed in 1.95s`

## Fecha: 2026-12-08 (Reporte de Ventas y Flujos Multisucursal en `/reports/total-results-by-date-range`)
### Objetivo
Extender `GET /api/v1/reports/total-results-by-date-range` para soportar consultas multisucursal (`branchIds` o todas las sucursales cuando se omite `branchId`) y devolver opcionalmente el desglose resumido por sucursal (`branchBreakdown`) manteniendo retrocompatibilidad con `branchId`.

### Resumen Técnico
- **`packages/kardex-business/src/kardex/repos/v1/common/filter_params/`**:
  - `report_filter_params.py`: `TotalsFilterParams.branchId` pasa a `str | None = None` y se agregan `branchIds: str | None = None` e `includeBranchBreakdown: bool = False`.
  - `invoice_filter_params.py`, `receipt_filter_params.py`, `shift_cash_movement_filter_params.py`: agregado `branchIds: list[str] | None = None`.
- **Colecciones, DataSources y Repositorios**:
  - `query_builder.py`, `invoices_collection.py`, `receipts_collection.py`, `shift_cash_movements_collection.py`: soporte para `branchIds` (`{"$in": ...}`).
  - `expenses`, `devolutions`, `credit_notes` (collection/datasource/repository): `branch_id: str | list[str] | None = None`.
- **`app/api/v1/reports/responses.py` & `reports_controller.py`**:
  - Nuevo modelo `BranchTotalsSummary` y `TotalsResult.branchBreakdown` (`TotalsResult.branchId: str | None = None`).
  - `ReportsController._resolve_branch_target` y `_build_branch_breakdown` calculan en paralelo los totales por sucursal (ventas contado/crédito, abonos, gastos, movimientos de caja, devoluciones, notas de crédito y flujo neto de caja).
- **`test/test_reports_multi_branch.py`**:
  - Pruebas unitarias para `branchId` único, `branchIds` múltiples con `includeBranchBreakdown=True` y consulta global sin filtro de sucursal.

### Verificación
- Rama `main`.
- `ruff check packages/kardex-business/src/kardex/ app/ test/test_reports_multi_branch.py`: `All checks passed!`
- `ty check`: `All checks passed!`
- `pytest test/test_reports_multi_branch.py -q`: `3 passed`.

## Fecha: 2026-12-07 (Fix Error 500 en preview de cierre de turno por `$regexReplace`)
### Objetivo
Resolver el error 500 (`pymongo.errors.OperationFailure: Unrecognized expression '$regexReplace'`, código 168) al consultar `GET /api/v1/shifts/{shift_id}/preview` en servidores con versiones de MongoDB anteriores a 4.4.

### Resumen Técnico
- **`packages/kardex-business/src/kardex/services/mongo_collections/v1/shift_cash_movements_collection.py`**:
  - Se eliminó `_opening_balance_expression()` (que dependía de `$regexReplace`, `$trim` y `$toLower` en MongoDB) y la constante duplicada `OPENING_BALANCE_REASON`.
  - `get_type_totals_by_shift` y `get_type_totals_by_users_and_date` ahora agrupan en MongoDB únicamente por `type` y `reason` (y `userId` en el reporte por usuario).
  - Se agregó `_regroup_movement_totals(..., include_user_id=...)` reutilizando `is_opening_balance_reason` de `kardex.core.shift_register.shift_totals` en Python, manteniendo exactamente el mismo formato de salida y tolerando `reason` nulo o no-string.
- **`test/test_shifts.py`**:
  - Agregado `test_shift_cash_movements_collection_avoids_regex_replace_and_regroups` para verificar que los pipelines no usen `$regexReplace`/`$addFields` y reagrupen correctamente variantes de `"Saldo Inicial"`.

### Verificación
- Rama `main`.
- `ruff check packages/kardex-business/src/kardex/ app/ test/test_shifts.py`: `All checks passed!`
- `ty check`: `All checks passed!`
- `import main`: OK.
- `pytest test/test_shifts.py test/test_composite_users_cash_arqueo.py -q`: `24 passed in 2.60s`.

## Fecha: 2026-12-07 (Integración Discord por webhook como proveedor de notificaciones)
### Objetivo
Agregar Discord como tercera integración de notificaciones, independiente de Telegram y Mattermost, con la misma lógica de reportes diarios/ejecutivos y ajustes de inventario. Discord usa **webhooks** (no bot ni token de entorno): uno para reportes y otro para ajustes, configurables desde la pantalla de Integraciones y persistidos en el documento `Integrations`.

### Resumen Técnico
- **Modelo de dominio** (`kardex/repos/v1/integrations/models/integration_model.py`): nuevo `DiscordIntegration` (`isActive`, `reportWebhookUrl`, `adjustmentWebhookUrl`) con `field_validator` compartido `_normalize_discord_webhook`. `BaseIntegration` agrega `discord` con `Field(default_factory=DiscordIntegration)` y `UpdateIntegration` lo expone opcional. Telegram y Mattermost no se tocaron.
- **Validación de webhooks:** `strip`; vacío permitido; si no, `urlparse` exige `https`, host oficial (`discord.com`, `discordapp.com` o subdominios `.discord.com`/`.discordapp.com`) y ruta estricta `/api/webhooks/<id>/<token>` (ver corrección H4). Se rechazan `http://`, otros hosts y rutas incompletas.
- **Barrel** (`kardex/repos/v1/integrations/__init__.py`): exporta `DiscordIntegration`.
- **`app/services/discord_service.py`** (nuevo): singleton con patrón `__new__`, sin estado ni variables de entorno. `send_message(webhook_url, text)` hace `POST` directo con `Content-Type: application/json`, payload `{"content", "username": "Kardex", "allowed_mentions": {"parse": []}}`, timeout `2.0s`, acepta `200/204`, captura `(httpx.HTTPError, httpx.InvalidURL)` y registra `logger.warning` **solo con el status o un texto genérico**, sin URL ni token; nunca lanza.
- **Chunking:** función pura de módulo `split_message(text, limit=1900)` (exportada para QA): `[text]` si cabe; cortes preferentes por saltos de línea conservándolos; líneas individuales mayores al límite se parten en trozos de `limit`; sin fragmentos vacíos. `send_message` envía los fragmentos en orden con `await` secuencial. Texto vacío devuelve `[]`.
- **`app/services/__init__.py`**: exporta `DiscordService`.
- **`message_formatter.py`**: la función pública pasa a `to_standard_markdown()` (misma regex y docstring, ahora menciona Mattermost y Discord); se mantiene `to_mattermost_markdown = to_standard_markdown` por compatibilidad.
- **`AppNotifier`**: `Provider = Literal["telegram", "mattermost", "discord"]`. `_dispatch` agrega Discord de forma independiente: si `discord.isActive`, elige `reportWebhookUrl` para reportes o `adjustmentWebhookUrl` para ajustes y envía `to_standard_markdown(message)`. Telegram sigue con texto original y Mattermost con `to_standard_markdown`; se conserva `asyncio.gather(..., return_exceptions=True)` y el log de `type(result).__name__`. `notify_test_message("discord")` usa `reportWebhookUrl`.
- **API**: `POST /integrations/discord/test` (`IntegrationsController.send_discord_test_message`) junto a los endpoints de Telegram/Mattermost. Todo el router mantiene `require_settings_access`.
- **Documentación:** `wiki/modules/INDEX.md`, `wiki/security.md`, `packages/kardex-business/README.md` y `README_ES.md` actualizados. OKF: nuevo `backend/python_fastapi/patterns/discord_service.md`, `patterns/INDEX.md`, `README.md` (conteo 26 → 27), referencia cruzada desde `mattermost_service.md` y `log.md`.

### Correcciones post-revisión (H1/H4)
- **H1 (fuga de secreto):** `app/main.py` fija `logging.getLogger("httpx")` y `logging.getLogger("httpcore")` en `WARNING` para que no registren a nivel INFO las URLs de webhooks de Discord ni del bot de Telegram, que contienen tokens.
- **H4 (validación):** `_normalize_discord_webhook` exige la ruta estricta `/api/webhooks/<id>/<token>` con regex `^/api/webhooks/\d+/[A-Za-z0-9_-]+/?$`; rechaza `/api/webhooks/`, `/api/webhooks/123` y `/api/webhooks/abc/token`. Hosts oficiales y contrato sin cambios.

### Verificación
- Rama `main`.
- `ruff check packages/kardex-business/src/kardex/ app/`: `All checks passed!`
- `ty check`: `All checks passed!`
- Tests: propiedad del QA; el implementador **no** ejecutó `pytest`.
- Comprobaciones manuales (sin pytest): `split_message` devuelve `['hola mundo']`, `[]` para vacío, `[1900, 1900, 200]` para una línea de 4000 y respeta el límite en mensajes multilínea; la validación acepta hosts oficiales `https` con `/api/webhooks/<id>/<token>` (incluye `?wait=true` y slash final) y rechaza `http://`, hosts ajenos y rutas incompletas. `logging.getLogger("httpx").level == logging.WARNING` tras importar `app.main`.
- Sin dependencias nuevas (`httpx` ya estaba). Sin commit.

## Fecha: 2026-12-07 (Integración Mattermost como proveedor de notificaciones)
### Objetivo
Agregar Mattermost como proveedor de notificaciones independiente de Telegram, con la misma lógica de envío (reportes diarios, reportes ejecutivos y ajustes de inventario), pero con `url`, `botToken` y canales configurables desde la pantalla de Integraciones y persistidos en el documento `Integrations`. Ambos proveedores pueden estar activos a la vez, cada uno con su propio `isActive`, `reportId` y `adjustmentId`.

### Resumen Técnico
- **Modelo de dominio** (`kardex/repos/v1/integrations/models/integration_model.py`): nuevo `MattermostIntegration` (`isActive`, `url`, `botToken`, `reportId`, `adjustmentId`) con `field_validator` que normaliza `url` (`strip` + `rstrip("/")`) y `botToken` (`strip`). `BaseIntegration` agrega `mattermost` y `UpdateIntegration` lo expone como opcional. `telegram` y `mattermost` usan `Field(default_factory=...)` para evitar defaults mutables compartidos. `IntegrationInDb` no cambió: los documentos antiguos reciben el subdocumento por default.
- **Barrel** (`kardex/repos/v1/integrations/__init__.py`): exporta `MattermostIntegration` y `TelegramIntegration`.
- **`app/services/mattermost_service.py`** (nuevo): singleton con patrón `__new__` (sin leer entorno), `send_message(base_url, bot_token, channel_id, text)` → `POST {base_url}/api/v4/posts` con `Authorization: Bearer`, timeout `2.0s`, acepta `200/201`, captura `(httpx.HTTPError, httpx.InvalidURL)` y registra `logger.warning` **sin token ni body**.
- **`app/core/app_notifier/message_formatter.py`** (nuevo): `to_mattermost_markdown()` convierte énfasis simple `*texto*` a `**texto**` con regex conservadora, sin tocar `**...**`, `_cursiva_`, URLs ni saltos de línea.
- **`AppNotifier`**: se eliminó el early-return global por `telegram.isActive`; un helper privado `_dispatch(channel_kind, message, provider)` construye el mensaje una sola vez y despacha a cada proveedor activo con canal configurado, usando `asyncio.gather(..., return_exceptions=True)` para que el fallo de uno no bloquee al otro. `notify_daily_report`/`notify_executive_report` usan `reportId`; `notify_adjustments` usa `adjustmentId`. `notify_test_message(provider="telegram")` conserva el texto y comportamiento previos y agrega el envío exclusivo a Mattermost con el texto convertido.
- **API**: `POST /integrations/mattermost/test` (`IntegrationsController.send_mattermost_test_message`) junto al ya existente `/integrations/telegram/test`.
- **Documentación**: `wiki/modules/INDEX.md`, `wiki/security.md`, `wiki/operations.md` aclaran que la configuración de Mattermost vive en Integrations y **no** usa variables de entorno; `packages/kardex-business/README.md` y `README_ES.md` actualizados. OKF: nuevo `backend/python_fastapi/patterns/mattermost_service.md`, indice y bitácora del repo `okf_tec`.
- **Sin dependencias nuevas** (`httpx` ya estaba). Sin cambios en `IntegrationInDb` ni en el flujo de repositorios/datasources.

### Correcciones post-revisión (H1/H4/H7)
- **H1 (seguridad):** todo el router de `integrations` declara `dependencies=[Depends(require_settings_access)]` (módulo Configuraciones), igual que `app_settings`, porque `GET /integrations` expone el `botToken`. La wiki (`security.md`, `modules/INDEX.md`, `INDEX.md`) ya no lista el módulo como "sin guard".
- **H4 (validación):** `MattermostIntegration.url` valida con `urlparse` que una URL no vacía sea absoluta `http(s)` (`scheme` + `netloc`) y lanza `ValueError` en caso contrario; `MattermostService` captura `(httpx.HTTPError, httpx.InvalidURL)` porque `InvalidURL` no hereda de `HTTPError`.
- **H7 (trazabilidad):** `AppNotifier._dispatch` inspecciona los resultados de `asyncio.gather(..., return_exceptions=True)` y registra `logger.warning(..., type(result).__name__)`, sin tokens, URLs ni contenido del mensaje.
- **Suite:** creada y ejecutada por QA; quedó en **817 passed**.

### Verificación
- Rama `main`.
- `ruff check packages/kardex-business/src/kardex/ app/`: `All checks passed!`
- `ty check`: `All checks passed!`
- Tests: propiedad del QA; suite completa en **817 passed** (el implementador no ejecuta `pytest`).

## Fecha: 2026-12-05 (`allowNegativeStock` de AppSettings como única fuente)
### Objetivo
Convertir `AppSettings.allowNegativeStock` en la única fuente de verdad para permitir stock negativo en facturas, sin alterar el flujo actual de facturación: la salida sigue leyendo `KardexConfig.letInvoiceWithNegative`, pero ese valor ahora se sincroniza desde AppSettings al arrancar y tras cada POST/PATCH/DELETE de app-settings. **Se eliminó por completo el impacto de `LITE_MODE` y `LET_NEGATIVE` sobre los negativos**; esta entrada supersede las menciones históricas de esta bitácora que decían que el entorno decidía el stock negativo.

### Resumen Técnico
- **`NegativeStockPolicy` (`core/policies/inventory/negative_stock_policy.py`):** policy pura; `settings=None` → `False`, en caso contrario `bool(settings.allowNegativeStock)`. Exportada en el barrel de `inventory` y en `core/policies/__init__.py`.
- **`app/core/runtime_flags.py`:** `sync_negative_stock_flag(settings)` copia la decisión de la policy a `KardexConfig.letInvoiceWithNegative`.
- **`AppSettingsTool.refresh_current_app_settings()`:** ahora devuelve el `AppSettingInDb` recargado (antes `None`), sin cambiar el cacheo.
- **`app/core/services_initializer.py`:** al final del arranque captura el settings recargado y sincroniza la bandera. Es la única escritura durante el arranque.
- **`app/app_lifespan.py`:** se eliminaron las asignaciones de `letInvoiceWithNegative` de las ramas `LITE_MODE` y se eliminó el bloque `LET_NEGATIVE`. `LITE_MODE` solo conserva `followTransaction` y `createFullProductProfile`.
- **`app_settings_controller.py`:** POST, PATCH y DELETE refrescan el caché y ejecutan `sync_negative_stock_flag`; firmas y respuestas intactas.
- **Sin cambios** en `process_invoice.py`, `inventory_batch_transformer.py` ni `kardex_config.py`. Órdenes, traslados, devoluciones, notas de crédito y ajustes conservan su comportamiento.
- **Tests:** nuevos `test/test_negative_stock_policy.py`, `test/test_negative_stock_sync.py` y `test/test_lifespan_negative_env.py`; `test/test_policies_public_api.py` actualizado para el nuevo export.
- **Riesgo aceptado (MEDIO):** un tenant Lite con `allowNegativeStock=false` persistido (default) deja de permitir negativos al desplegar; no hay migración, el admin debe activar el switch. Además, la sincronización es por proceso (in-memory), igual que `AppSettingsTool`; con `--workers N` un PATCH solo actualiza al worker que lo atendió.
- **Observación (MEDIO):** si el refresh falla tras un POST ya persistido, la respuesta puede ser 500; mismo patrón preexistente en PATCH/DELETE. No se modificó para mantener el alcance mínimo.
- **Observación (BAJO):** el test de regresión del lifespan parte de `letInvoiceWithNegative=False`; podría añadirse el caso complementario con valor inicial `True` para cubrir una futura asignación incondicional a `False`.

### Verificación
- Rama `main`; stash `allowNegativeStock AppSettings source + env cleanup` aplicado limpiamente.
- `ruff check packages/kardex-business/src/kardex/ app/` + tests nuevos: `All checks passed!`
- `ty check`: `All checks passed!`
- `PYTHONPATH=app python -c "import main; print('OK')"`: **OK**
- Tests impactados: `42 passed` (lifespan + policies + sync + app-settings policy), `107 passed` (app-settings + facturación) y `111 passed` (cash movements, receipts, credit notes, devolutions). Sin fallos.
- Regresión del lifespan comprobada contra el código anterior: el test falla con `HEAD` y pasa con el cambio.

## Fecha: 2026-12-04 (Script de sincronización de `ProductSaleProfiles` hacia `ORIGIN_BRANCH`)
### Objetivo
Asegurar mediante un script CLI que todo producto que tenga un `ProductSaleProfile` en cualquier otra sucursal también exista en `ORIGIN_BRANCH`, respetando sin sobrescribir los perfiles que ya existan en `ORIGIN_BRANCH`.

### Resumen Técnico
- **Script (`tools/sync_origin_sale_profiles.py`):** consulta `ProductSaleProfiles` de las demás sucursales (o las indicadas con `--source-ids`), excluye los `productId` ya presentes en `--origin-id`, omite productos eliminados/inexistentes en `Products` (salvo `--include-deleted`), elige de forma determinística el perfil fuente (`salePrice > 0`, mayor `updatedAt`, `branchId`) e inserta en lotes mediante `bulk_write` con `UpdateOne(..., {"$setOnInsert": ...}, upsert=True)`. Soporta `--dry-run`.
- **Tests:** agregado `test/test_sync_origin_sale_profiles.py` (`4 passed`).

### Verificación
- `ruff check tools/sync_origin_sale_profiles.py test/test_sync_origin_sale_profiles.py packages/kardex-business/src/kardex/ app/`: `All checks passed!`
- `ty check`: `All checks passed!`
- `pytest test/test_sync_origin_sale_profiles.py -q`: **4 passed**

## Fecha: 2026-12-02 (Cuentas y perfiles por defecto en `create_product` con módulo de compras activo)
### Objetivo
Cuando el módulo de compras (`purchaseEntries.enabled`) está activo en `AppSettings`, asegurar que `create_product` (`POST /api/v1/products`) cree automáticamente `ProductAccountInDb` y `ProductSaleProfileInDb` con valores por defecto (`0`) en todas las sucursales.

### Resumen Técnico
- **`ProductsRepository.create_product` (`packages/kardex-business/src/kardex/repos/v1/products/products_repository.py`):** consulta `AppSettingsTool().get_current_app_settings()` y evalúa `AppSettingsPolicy(app_settings).use_purchase_entries`. Si `createFullProductProfile` o `use_purchase_entries` es `True`, delega en `process_create_product(create_product)`.
- **`process_create_product` (`packages/kardex-business/src/kardex/lite/core/product_register/process_create_product.py`):** completado `salePrice5=0`, `salePrice6=0` y `updatedAt=now_in_milliseconds` en `ProductSaleProfileInDb`.
- **Tests:** agregado `test/test_create_product_purchase_module.py`.

### Verificación
- `ruff check packages/kardex-business/src/kardex/ app/ test/test_create_product_purchase_module.py`: `All checks passed!`
- `ty check`: `All checks passed!`
- `pytest test/test_create_product_purchase_module.py test/test_product_types.py test/test_purchase_entries.py -q`: **82 passed**

## Fecha: 2026-12-02 (Precios extra 5/6 y etiquetas visuales `priceLabels`)
### Objetivo
Agregar `useExtraPrices` y `priceLabels` en `AppSettings`, extender perfiles de venta y transferencias con `salePrice5`/`salePrice6`, y permitir niveles de precio hasta 6 en condiciones y compras. Los backends no aplican reglas de negocio de precios: solo persisten y propagan los datos.

### Resumen Técnico
- **`AppSettings`:** `useExtraPrices: bool = False`; submodelos `PriceLabelsSettings` (`price1..price6`, defaults `"Precio N"`) y `UpdatePriceLabelsSettings`. `priceLabels` es solo visual: no hay `max_length` ni validadores en backend; el límite de 8 caracteres vive en el frontend.
- **Flatten (`app_settings_repository.py`):** `_NON_NULLABLE_NESTED_KEYS = ("purchaseEntries", "priceLabels")`; `_is_protected_nested_path` evita escribir `None` en objetos anidados no nullable.
- **Perfiles y transferencias:** `salePrice5`/`salePrice6` en `BaseProductSaleProfile`, `UpdateProductSaleProfile` y `TransferItem`; `process_incoming_transfer` copia ambos al perfil destino.
- **Condiciones y compras:** `PriceCondition.priceLevel` y `selectedPriceLevel` de `CreatePurchaseEntryItem`/`PurchaseEntryItem` aceptan hasta 6; `SALE_PRICE_FIELDS` incluye 5/6 y la aprobación de compras inicializa ambos en 0 al crear un perfil.
- **Tests:** nuevo `test/test_extra_prices_and_labels.py`; `test_price_conditions.py` actualizado para aceptar 5/6 y rechazar 7.
- **Riesgo aceptado (ALTO-2):** no se modificó `process_incoming_transfer` para distinguir claves ausentes; una transferencia legacy o de `lite` sin `salePrice5/6` puede escribir 0 en el destino si este ya tiene valores configurados. Se asume que no habrá esos documentos después de configurar 5/6; si se habilita `lite`, corregir con `item.model_fields_set`.

### Verificación
- `ruff check packages/kardex-business/src/kardex/ app/` + archivos tocados: `All checks passed!`
- `ruff check packages/kardex-business/src/kardex/ app/ test/`: 3 E402 preexistentes en `test/test_user_roles.py` (archivo no modificado).
- `ty check`: `All checks passed!`
- `pytest -q`: **660 passed**

## Fecha: 2026-12-01 (Impuesto global en `AppSettings` e integración en Entradas por Compra)
### Objetivo
Agregar la configuración global del impuesto (`taxName`, por defecto `"IVA"`, y `taxRate`, por defecto `15.0`) en `AppSettings` y aplicarlo en el cálculo de costos efectivos y totales de **Entradas por Compra (`purchase_entries`)**.

### Resumen Técnico
- **`AppSettings` (`app_setting_model.py`):** agregados `taxName: str = Field(default="IVA", min_length=1, max_length=24)` y `taxRate: float = Field(default=15.0, ge=0, le=100)` en `BaseAppSetting` y `UpdateAppSetting`.
- **`PurchaseEntryPricingPolicy` (`core/policies/inventory/purchase_entry_pricing_policy.py`):** extendidos `PurchaseEntryLineCalculation` y `PurchaseEntryTotalsCalculation` con `taxAmount: int`; `calculate_line` y `calculate_totals` aplican `tax_basis_points` (half-up) después de descuentos globales para sumarlo al costo efectivo de inventario (`finalLineTotal`, `effectiveBaseUnitCost`, `effectivePriceUnitCost`) y al `total` del documento.
- **Modelos y Manager (`purchase_entry_model.py`, `_shared.py`, `purchase_entry_manager.py`, `process_purchase_entry_approval.py`):** agregados `applyTax`, `taxAmount`, `taxName` y `taxRate` con snapshot al crear/editar compras y recálculo en aprobación usando la tasa almacenada en el documento.

### Verificación
- `ruff check packages/kardex-business/src/kardex/ app/ test/test_purchase_entries.py`: `All checks passed!`
- `ty check`: `All checks passed!`
- `pytest -q test/test_purchase_entries.py test/test_purchase_entry_unit_snapshots.py`: **66 passed**

## Fecha: 2026-12-01 (Módulo Ingreso por Compras — alineación de sucursal con Entradas)
### Objetivo
Simplificar la resolución de sucursal de `purchase_entries` al patrón de `entry_docs`, por decisión del usuario: `auth_middleware` + `Depends(get_branch_id)` (`X-Branch`/`branch-id`) + actor desde el JWT; la existencia de la sucursal se valida solo en el manager. Sin tocar frontend, sin merge/push y manteniendo la rama `feat/purchase-entries`.

### Resumen Técnico
- **Controller:** eliminados `PurchaseEntryBranchAccessPolicy`, `BranchesTool`, `UsersRepository`, `UsersDataSource`, `UserInDbWithRole`, `_resolve_user`, `_validate_branch` y `_authorize_branch`. `_resolve_actor(req)` ahora es síncrono y arma `UserInfo` con `req.state.auth_user_id`/`auth_username`; si falta cualquiera responde `401`, sin consultar la base. `get_paginated`, `get_by_id`, `update` y `delete` ya no reciben `req`; `create`, `approve` y `cancel` lo conservan para el actor. El singleton ya no inyecta `users_repo`.
- **Router:** se mantienen `Depends(get_branch_id)` y `branch_id` en los 7 endpoints; `Request` solo queda en `POST ""`, `POST /approve` y `POST /cancel`.
- **Policies:** eliminado `core/policies/purchase_entries/` (`branch_access_policy.py` y `__init__.py`), su export en `core/policies/__init__.py` y su entrada en `test/test_policies_public_api.py`. `PurchaseEntryFeaturePolicy` y `PurchaseEntryPricingPolicy` siguen en `core/policies/inventory/` sin cambios.
- **Tests:** eliminado `test/test_purchase_entry_branch_access_policy.py`. `test/test_purchase_entries_http.py` conserva `X-Branch`/`branch-id` (`200`), sin header (`400`) e introspección de las 7 rutas, agrega `createdBy` desde el JWT (ignorando un `createdBy` del body) y `401` sin auth, y ya no prueba ownership/Admin/root. `test/test_purchase_entries.py` ajusta firmas del controller y elimina los `403`/`404` por `user.branches`/Admin/root; los flujos de negocio y la validación de sucursal del manager quedan intactos. Ningún test usa `kardexCtx` ni la policy eliminada.
- **Docs:** `wiki/modules/purchase_entries.md` documenta el modelo simplificado (JWT + `get_branch_id`, existencia validada en el manager, sin `user.branches`).

### Verificación
- `ruff check packages/kardex-business/src/kardex/ app/`: `All checks passed!`
- `ty check`: `All checks passed!`
- `python -c "import main"`: OK (sin salida, exit 0)
- `pytest test/ -q`: **628 passed**

### Notas
- Un commit en `feat/purchase-entries`: `refactor(server): align purchase branch resolution with entry docs`.
- Sin merge, push, rebase ni reset; el checkout original y el frontend no se tocaron.

## Fecha: 2026-12-01 (Módulo Ingreso por Compras — corrección A-02)
### Objetivo
Corregir el hallazgo **A-02 (ALTO)**: el bypass de sucursal de `root` se resolvía por `username`, permitiendo que una cuenta no-root llamada `root` operara cualquier sucursal. Sin tocar frontend, sin merge/push y manteniendo la rama `feat/purchase-entries`.

### Resumen Técnico
- **Política:** `PurchaseEntryBranchAccessPolicy.evaluate` recibe `user_id: str | None = None` en lugar de `username`; el bypass usa `(user_id or "").strip() == "root"` (exacto, case-sensitive) y se conserva el bypass de `role_name == "Admin"`. El docstring aclara que el root real se identifica por `id="root"` y usa `username="Neptuno"`.
- **Controller:** `PurchaseEntriesController._validate_branch` pasa `user_id=user.id`; `user.username` sigue usándose solo como nombre visible del actor.
- **Tests:** nuevo `test/test_purchase_entry_branch_access_policy.py` cubre root por ID sin sucursales, usuario no-root con username `root`, `Admin` sin lista, `Vendedor` con `branches=[]` y coincidencia case-sensitive. `test/test_purchase_entries_http.py` agrega root por ID (`200`) y usuario autenticado con username `root` e id distinto (`403`); el override de auth usa el mismo usuario que devuelve el repo.
- **Docs:** `wiki/modules/purchase_entries.md` documenta que el bypass de root se resuelve por `id`, no por username, y lista los nuevos casos de prueba.

### Verificación
- `ruff check packages/kardex-business/src/kardex/ app/`: `All checks passed!`
- `ruff check` sobre los tests tocados: `All checks passed!`
- `ty check`: `All checks passed!`
- `python -c "import main"`: OK (sin salida, exit 0)
- `pytest test/ -q`: **640 passed**

### Notas
- Un commit en `feat/purchase-entries`: `fix(server): identify root by user id in purchase branch policy`.
- Sin merge, push, rebase ni reset; el checkout original y el frontend no se tocaron.

## Fecha: 2026-12-01 (Módulo Ingreso por Compras — corrección de revisión backend)
### Objetivo
Corregir los hallazgos aprobados **C-01, A-01, M-03 y M-04** del reporte de revisión del módulo, sin tocar frontend, sin merge/push y manteniendo la rama `feat/purchase-entries`.

### Resumen Técnico
- **C-01 (sucursal):** los 7 endpoints de `/purchase-entries` resuelven la sucursal con `Depends(get_branch_id)` (`X-Branch`/`branch-id`) y la pasan al controller. Se eliminó `_resolve_branch_id` y el uso de `kardexCtx`; no se registró `multi_tenant_middleware`. El controller valida usuario autenticado (`401`), existencia de la sucursal con `BranchesTool` (`404`) y pertenencia con `PurchaseEntryBranchAccessPolicy` (`403`). La política vive en `core/policies/purchase_entries/branch_access_policy.py`.
- **A-01 (perfiles):** nueva lectura en bloque `ProductSaleProfilesCollection.fetch_product_sale_profiles_by_branch_products_with_session(branchId, productIds, session)` con `$in` y deduplicación. La aprobación filtra primero los ítems con `updatedSalePrice > 0`, hace una sola consulta y arma el mapa `(branchId, productId) -> perfil` usado para `previousSalePrice` y el plan de actualización.
- **M-03 (snapshots):** `resolve_unit_metadata` deriva `unitName` del `conversionFactor` validado (base o `extraUnit` coincidente) e ignora el `unitName` del cliente; `priceUnitName` sale del `extraUnit` cuyo factor coincide con `priceUnitFactor` (factor 1 o sin coincidencia → unidad base). `standardUnitName`/`standardUnitFactor` conservan la unidad por defecto del producto.
- **M-04 (settings):** `_flatten_update` omite los `None` de `purchaseEntries` y sus banderas. Un PATCH solo con `null` no escribe nada; un PATCH mixto escribe solo las banderas no nulas y conserva las hermanas. El resto de settings nullable mantiene el comportamiento previo.

### Decisión sobre `branches=[]`
`branches=[]` significa **ninguna sucursal asignada**, no "todas": el frontend exige al menos una al crear usuarios y filtra por `user.branches.contains(...)`. Los roles `Admin` y el usuario `root` pueden operar cualquier sucursal existente, igual que el selector multi-sucursal del frontend. La semántica quedó documentada en `wiki/modules/purchase_entries.md`.

### Tests
- Nuevo `test/test_purchase_entries_http.py`: `X-Branch` válido, `branch-id` legacy, sin header (`400`), sucursal ajena (`403`), inexistente (`404`), usuario sin sucursales (`403`), admin sin lista (`200`) e introspección de las 7 rutas con `get_branch_id`.
- `test/test_purchase_entries.py`: validación de controller (`403`/`404`), lectura en bloque de perfiles solo para ítems editados, cero lecturas sin ediciones y `$in` deduplicado en la colección.
- Nuevo `test/test_purchase_entry_unit_snapshots.py`: `defaultUnitIndex != priceUnitIndex`, `priceUnitFactor` `30`/`1`, factor sin `extraUnit` y `unitName` conflictivo del cliente.
- Nuevo `test/test_app_settings_purchase_entries_null.py`: `purchaseEntries`/banderas `null`, banderas hermanas, `AppSettingInDb` válido y `None` en otros settings.

### Verificación
- `ruff check packages/kardex-business/src/kardex/ app/`: `All checks passed!`
- `ty check`: `All checks passed!`
- `python -c "import main"`: `IMPORT_OK`
- `pytest test/ -q`: **633 passed**

### Notas
- Sin merge, push, rebase ni reset; el checkout original y el frontend no se tocaron.
- Wiki del módulo: `wiki/modules/purchase_entries.md` (enlazada desde `wiki/modules/INDEX.md`).

## Fecha: 2026-12-01 (Módulo Ingreso por Compras — Fase 1 backend)
### Objetivo
Implementar el backend del módulo "Entrada por Compra a Proveedor": settings anidados, políticas puras de precio/features, colección `PurchaseEntries`, flujo `pending → approved/cancelled` con aprobación transaccional, gasto/CxP opcional e integración con historial por producto.

### Resumen Técnico
- **Settings:** `PurchaseEntrySettings`/`UpdatePurchaseEntrySettings` dentro de `AppSettingInDb`; `AppSettingsRepository` aplana actualizaciones anidadas a claves con punto (`purchaseEntries.useBonus`) para no borrar banderas hermanas. `AppSettingsPolicy` expone `purchaseEntries`/`usePurchaseEntries`.
- **Policies:** `core/policies/inventory/purchase_entry_pricing_policy.py` (half-up, `effectiveBaseUnitCost` y `effectivePriceUnitCost` independientes, `calculate_totals` sobre `netLineTotal`) y `purchase_entry_feature_policy.py` (enforcement de módulo/bonificación/descuentos/precio de venta). Exportadas en `core/policies/__init__.py`.
- **Datos:** `PurchaseEntry`, `PurchaseEntryItem` embebido, DTOs, `PurchaseEntryFilterParams`, `PurchaseEntriesCollection` con índices (incluye único parcial de `supplierDocNumber`), datasource perezoso y repository.
- **Proceso:** `core/purchase_entry_register/` con manager, `_shared.py` y `process_purchase_entry_approval.py`. Crear deja la compra en `pending` sin tocar stock/gastos; aprobar confirma `useKardex`/`registerAsExpense` dentro de una transacción y usa actualización condicional `status == "pending"` (`modified_count == 1`) para impedir doble aprobación. Retry de `OperationFailure` 112 y traducción de 11000 a duplicado.
- **Inventario:** Kárdex usa `InventoryBatchTransformer`/`InventoryEngine` con `subtype="purchase"`; modo Directo usa `bulk_add_product_accounts_direct` (sobrescribe `averageCost`/`lastCost`, no genera `ProductTransaction`; limitación documentada).
- **Gasto/CxP:** se crea dentro de la misma transacción con `docNumber=""` para que `ExpensesRepository` genere el número; contado crea pago y estado `paid`; crédito usa `status="open"` y vencimiento por `supplier.creditDays`.
- **API:** `POST/GET/GET id/PATCH/DELETE/POST approve/POST cancel` en `/purchase-entries`, con `auth_middleware`, `branchId` desde `kardexCtx`, `createdBy`/`approvedBy`/`cancelledBy` desde JWT y rechazo de lecturas de otra sucursal.
- **Historial:** `EntryHistoryInDb.source` (`entry`/`purchase`) y `GET /entry-histories/by-product/{product_id}` combina `EntryDocs` con compras `approved` (`isDeleted=False`), mapeando `cost` como `effectivePriceUnitCost`.
- **Coexistencia con `EntryDocs`:** el manager rechaza un `supplierDocNumber` ya registrado en `EntryDocs` para evitar doble entrada; cancelar/eliminar una compra `pending` libera el número por el índice parcial.
- **Tests:** nuevo `test/test_purchase_entries.py` con vectores de precio, feature policy, settings parciales, contador, ciclo de vida, duplicados, aislamiento por sucursal, gasto contado/crédito, perfiles de venta, concurrencia, modo Directo y mapper de historial.

### Verificación
- `ruff check packages/kardex-business/src/kardex/ app/`: limpio.
- `ty check`: limpio.
- `python -c "import main"`: OK.
- `pytest test/test_purchase_entries.py test/test_app_settings_policy.py test/test_policies_public_api.py`: **70 passed**.

### Notas
- **Sincronización `main` → `lite` pendiente** para esta entrega del backend de compras.
- Sin merge ni push; cambios locales en la rama `feat/purchase-entries` del worktree.
- `onion crud-mongo` generó el scaffold; se movió la capa de dominio a `packages/kardex-business` y se eliminaron los residuos `app/repos`, `app/services/mongo_collections`, `mongo_service.py` y `base_mongo_collection.py`.

## Fecha: 2026-12-01 (Ventas con tarjeta y crédito informativas en Arqueo de Usuarios)
### Objetivo
Incluir los totales y conteos informativos de ventas con tarjeta (`card`) y ventas a crédito (`credit`) en el endpoint composite de arqueo de usuarios (`GET /api/v1/composite/users-cash-arqueo`), sin afectar los montos de efectivo.

### Resumen Técnico
- **`InvoicesCollection` / `InvoicesDataSource` / `InvoicesRepository`:** agregado `get_payment_totals_by_users_and_date` para agrupar por `(createdBy.id, paymentType)` (`cash`, `card`, `credit`) en una sola consulta usando el índice existente `(branchId, createdAt)`.
- **`composite_models.py` / `composite_controller.py`:** agregados `cardInvoicesTotal`, `cardInvoicesCount`, `creditInvoicesTotal` y `creditInvoicesCount` a `UserCashArqueoSummaryResponse` y mapeados en `CompositeController.get_users_cash_arqueo`.
- **`wiki/modules/composite.md`:** documentados los nuevos campos en la respuesta.
- **Tests:** actualizado `test/test_composite_users_cash_arqueo.py` (`4 passed`).

### Verificación
- `ruff check`: limpio.
- `ty check`: limpio.
- `pytest test/test_composite_users_cash_arqueo.py`: `4 passed`.

## Fecha: 2026-11-30 (Cuentas en 0 para otras sucursales al importar en LITE)
### Objetivo
Al importar inventario inicial (`init-inventory`) o inventario (`inventory`) en modo LITE (`KardexConfig().createFullProductProfile == True`), crear las cuentas (`ProductAccounts`) y perfiles de venta (`ProductSaleProfiles`) en `0` para todas las demás sucursales, manteniendo las existencias, costos, precios, estadísticas, kárdex y documento de ajuste únicamente en la sucursal de importación.

### Resumen Técnico
- **`process_init_import.py`:** unificados `process_init_import` y `process_inventory_import` mediante el helper `_process_product_import`. Cuando `KardexConfig().createFullProductProfile` es `True`, consulta `BranchesRepository.get_all_branches()` y genera `ProductAccountInDb` (stock/costos en `0`) y `ProductSaleProfileInDb` (precios en `0`, `discounts=[]`) para cada sucursal distinta de `branch_id`.
- **Tests:** nuevo `test/test_imports_lite_accounts.py` (`3 passed`) cubriendo `process_init_import` y `process_inventory_import` en modo LITE y estándar.

### Verificación
- `ruff check`: limpio.
- `ty check`: limpio.
- `pytest test/test_imports_lite_accounts.py test/test_imports_preview.py test/test_imports_unit_scale.py test/test_imports_accounts_payable.py`: `15 passed`.

## Fecha: 2026-11-29 (Vencimiento/Lote en Facturas e Identificador Único en Ventas)
### Objetivo
Permitir configurar en `AppSettings` si se capturan Fecha de Vencimiento/Lote en facturas e Identificador Único (UID) en ventas con alcance `none`, `all` o `some` (por producto), además de personalizar la etiqueta del identificador único. Vencimiento/Lote son informativos; el UID exige una unidad base y es único por documento.

### Resumen Técnico
- **AppSettings (`app_setting_model.py`):** `ProductFeatureScope = Literal["none", "all", "some"]` para `invoiceExpirationAndBatchMode` y `saleUniqueIdMode` (default `"none"`), más `saleUniqueIdLabel` (default `"UID"`, 1..32 chars) en `BaseAppSetting` y `UpdateAppSetting`.
- **Product (`product_model.py`):** `trackExpirationAndBatchInInvoice: bool = False` y `trackUniqueIdInSale: bool = False` en `BaseProduct` y `UpdateProduct`.
- **SaleItem (`sale_item.py`):** `expirationDate: str = ""` (máx. 12), `batchCode: str = ""` (máx. 64), `uniqueId: str = ""` (máx. 64). Las reglas estrictas viven en `validate_sale_item_tracking`, invocado por `CreateInvoice`, `CreateOrder`, `UpdateOrder`, `CreateCreditNote` y `CreateDevolution`; los modelos `*InDb` quedan tolerantes para documentos históricos.
- **HoldSale:** `HoldSaleItem` guarda los tres campos y `validate_hold_sale_item_tracking` valida unidad base, formato y duplicados en `CreateHoldSale`/`UpdateHoldSale`.
- **Sin índice:** se eliminó `IndexModel([("saleItems.uniqueId", 1)])`; la unicidad es por documento y no requiere índice. Vencimiento/Lote tampoco se indexan.
- **Tests:** `test/test_invoice_item_tracking.py` (`8 passed`), incluidos `0+1`, `2-1`, factor 6, formato/longitudes y lectura de datos legacy.

### Verificación
- `ruff check`: limpio.
- `ty check`: limpio.
- `pytest`: `522 passed`, con 1 fallo preexistente ajeno en `test_policies_public_api.py` (`CashMovementPolicy`).

## Fecha: 2026-11-29 (Bandera de auto-agregado por código en Terminal de Venta)
### Objetivo
Persistir la bandera global `autoAddProductByCodeInTerminal` que el frontend usa para decidir si la Terminal de Venta agrega el producto al carrito cuando el texto escrito o escaneado coincide exactamente con su código, conservando el comportamiento actual por defecto (`True`) para los clientes existentes y los documentos legacy.

### Resumen Técnico
- **Setting:** `autoAddProductByCodeInTerminal` (bool, `True` por defecto) en `BaseAppSetting` y `UpdateAppSetting` (`bool | None = None`); los documentos legacy sin el campo se normalizan a `True`. No requiere migración.
- **Alcance:** el backend solo persiste la bandera; la decisión de auto-agregado vive en `AppSettingsPolicy` del frontend y solo aplica a la Terminal de Venta. El flujo "Enter con un único resultado" no depende de esta bandera.
- **Tests:** nuevo `test/test_app_settings_terminal_auto_add.py` con default, documento legacy, PATCH parcial y serialización.
- **Wiki:** fila agregada en la tabla de campos de `wiki/modules/app_settings.md` junto a `useQuickProductSearch`.

### Verificación
- `ruff check`: limpio.
- `ty check`: limpio.
- `pytest test/test_app_settings_terminal_auto_add.py`: `4 passed`.

## Fecha: 2026-11-27 (Bandera de dinero recibido en abonos)
### Objetivo
Permitir que la app capture por separado el monto a abonar y el dinero recibido en el abono rápido, manteniendo el comportamiento histórico por defecto para los clientes existentes.

### Resumen Técnico
- **Setting:** `useAbonoReceivedAmount` (bool, `False` por defecto) en `BaseAppSetting` y `UpdateAppSetting`; los documentos legacy sin el campo se normalizan a `False`. No requiere migración.
- **Validación:** sin cambios en `ReceiptPaymentPolicy`; el backend sigue validando que el dinero recibido cubra el total del recibo y que el cambio coincida.
- **Tests:** nuevo `test/test_app_settings_abono_received.py` con default, documento legacy, PATCH parcial y serialización.

### Verificación
- `ruff check`: limpio.
- `ty check`: limpio.
- `pytest -q`: `465 passed` (warning preexistente de `pytest-asyncio`).

## Fecha: 2026-11-27 (Lote 5 — Reorganización de policies en subcarpetas)
### Objetivo
Centralizar todas las policies del dominio bajo `core/policies/<dominio>/`, con subcarpetas por dominio y un barrel público que reexporte policies y decisiones, sin cambiar comportamiento ni lógica.

### Resumen Técnico
- **Movimientos:** `AppSettingsPolicy` a `core/policies/app_settings/`; `CreditNotePolicy` a `core/policies/credit_notes/`; `DevolutionPolicy` a `core/policies/devolutions/`; `InvoiceCancellationPolicy` e `InvoiceRoundingPolicy` a `core/policies/invoices/`; `ReceiptApplicationPolicy`, `ReceiptCancellationPolicy` y `ReceiptPaymentPolicy` a `core/policies/receipts/`; `PolicyDecision` y `CancellationDecision` a `core/policies/decisions/`. Todos con `git mv`.
- **Barrel:** `core/policies/__init__.py` importa `decisions` primero y reexporta las 12 clases públicas; cada subcarpeta tiene su propio `__init__.py`.
- **Imports:** las policies importan decisiones y settings desde su módulo específico para evitar ciclos; los orquestadores (`credit_note_register`, `devolution_register`, `validate_*_cancellable`, `process_invoice`, `process_receipt`, `validate_receipt_payment` y las acciones de notas de crédito) y los tests usan el barrel.
- **Tests:** imports actualizados en las siete suites de policies y nuevo `test/test_policies_public_api.py` que valida `__all__` y la exposición de las 12 clases.
- **Wiki:** `conventions.md` §4.1, `modules/app_settings.md` §7, `modules/credit_notes.md`, `modules/devolutions.md` y `modules/receipts.md` actualizados con la nueva ubicación.
- **Convención transversal:** se fijó en el `AGENTS.md` del workspace, la wiki del frontend, estas wikis y el OKF que las policies viven en `core/policies/<dominio>/` en ambos stacks.

### Verificación
- `ruff check packages/kardex-business/src/kardex/ app/ test/`: 3 errores E402 preexistentes en `test/test_user_roles.py` (archivo no modificado); el resto limpio.
- `ty check`: limpio.
- `pytest -q`: `461 passed` (incluye el nuevo smoke test; warning preexistente de `pytest-asyncio` sobre `asyncio_default_fixture_loop_scope`).
- Búsqueda de imports viejos en `packages`, `app` y `test`: sin resultados.

## Fecha: 2026-11-27 (Lote 4 — Policy Object en aplicación de recibos)
### Objetivo
Extraer a una policy pura las reglas de aplicación de fondos de `process_receipt` (cuadratura, duplicados, notas de crédito, devoluciones y facturas), preservando exactamente el comportamiento, el orden de validación, los cortes tempranos y los mensajes de error existentes.

### Resumen Técnico
- **`ReceiptApplicationPolicy`:** nueva policy sin argumentos de constructor en `core/receipt_register/receipt_application_policy.py` con `funds_decision`, `credit_note_duplicate_decision`, `applied_credit_note_decision`, `devolution_duplicate_decision`, `applied_devolution_decision` y `applied_invoice_decision`. Es pura: sin FastAPI, Mongo, `AppSettingsTool`, `session` ni IO; los modelos se importan solo bajo `TYPE_CHECKING`.
- **`process_receipt.py`:** sustituye únicamente la lógica de decisión por llamadas a la policy y un helper `_ensure_allowed` que traduce el rechazo a `InvalidOperation`. Se mantienen el orden (fondos → notas de crédito → devoluciones → facturas), las consultas async, las escrituras, los estados y los movimientos financieros. Para facturas se conserva `pending_balance = total - amountPaid` (no `totalRemaining`).
- **Wiki:** nueva ficha `wiki/modules/receipts.md`, enlace desde la fila `receipts` de `wiki/modules/INDEX.md` y `ReceiptApplicationPolicy` agregada a los ejemplos de `wiki/conventions.md` §4.1.
- **Tests:** nuevo `test_receipt_application_policy.py` con tablas de decisión completas y nuevo `test_receipt_application_integration.py` con cortes tempranos, precedencia entre bloques y camino feliz mixto (pago + devolución + nota de crédito). Los documentos vacíos (`{}`) se tratan como no encontrados, igual que el `if not cn_data`/`if not dev_data` original.

### Revisión
- Revisor independiente: **APROBADO CON MENORES**. Se agregó el test de camino feliz con verificación de orden de escrituras y movimientos, el caso de factura inexistente, casos de precedencia entre reglas y bloques, bordes de claves ausentes, set de duplicados intacto y `amountApplied=0` con saldo pendiente positivo; también se precisó la wiki sobre `ReceiptPaymentPolicy`.

### Verificación
- `ruff check` sobre `receipt_register` y los tests nuevos: limpio.
- `ty check`: limpio.
- `pytest -q`: `460 passed` (único warning preexistente de `pytest-asyncio` sobre `asyncio_default_fixture_loop_scope`).

## Fecha: 2026-11-27 (Lote 3 — Policy Object en notas de crédito y devoluciones)
### Objetivo
Extraer a policies puras las reglas de cabecera, estados y transiciones de notas de crédito y devoluciones, además del redondeo de importes de factura, preservando exactamente el comportamiento y el orden de validación existentes.

### Resumen Técnico
- **`PolicyDecision`:** nueva decisión genérica `allowed`/`reason` en `core/policies/policy_decision.py`; un rechazo sin motivo lanza `ValueError`. Exportada desde `core/policies/__init__.py`.
- **`CreditNotePolicy`:** métodos `amount_request_decision`, `devolution_request_decision`, `devolution_invoice_decision`, `devolution_items_decision`, `approval_decision`, `rejection_decision`, `reversal_decision` y `recalculated_total_decision`. Integrada en `credit_note_register.py`, `approve_credit_note.py`, `reject_credit_note.py`, `reverse_credit_note.py` y `process_credit_note.py`; los rechazos se traducen a `InvalidOperation` (o `ValueError` en la reversión, como antes).
- **`DevolutionPolicy`:** métodos `items_decision`, `invoice_decision`, `confirmation_client_decision` y `status_decision`. Integrada en `devolution_register.py` con el mismo orden de validaciones y cortes tempranos.
- **`InvoiceRoundingPolicy`:** encapsula `_round_up_whole_unit` y `_round_down_whole_unit`; `normalize_invoice_discounts` la usa para subtotales, descuentos de línea y descuento global. Se conservaron los parámetros `round_up` y los algoritmos de prorrateo/cantidades sin cambios.
- **Wiki:** sección de políticas en `wiki/modules/credit_notes.md`, nueva ficha `wiki/modules/devolutions.md`, enlace desde `wiki/modules/INDEX.md` y ejemplos actualizados en `wiki/conventions.md` §4.1.
- **Tests:** nuevos `test_policy_decision.py`, `test_credit_note_decision_policy.py`, `test_devolution_decision_policy.py` y `test_invoice_rounding_policy.py` con tablas de decisión y modelos reales.

### Revisión
- Revisor independiente: **APROBADO CON MENORES**. Se agregaron casos de precedencia entre reglas, se usó la constante real `SALE_CLIENT_ID` en los tests, se eliminó la propiedad muerta `enabled` de `InvoiceRoundingPolicy` y se precisaron las fichas de notas de crédito y devoluciones.

### Verificación
- `ruff check` sobre las policies, registros de notas de crédito/devoluciones/invoice_register y tests nuevos: limpio.
- `ty check`: limpio.
- `pytest -q`: `402 passed` (único warning preexistente de `pytest-asyncio` sobre `asyncio_default_fixture_loop_scope`).

## Fecha: 2026-11-27 (Ventas de un Producto)
### Objetivo
Extender la consulta de facturas por producto para alimentar la pantalla **“Ventas de un Producto”** con filtros de fecha, cliente y usuario, resumen de totales y exclusión de facturas anuladas.

### Resumen Técnico
- **Colección `Invoices`:** `fetch_all_invoices_by_product` agrega `status: {"$ne": "cancelled"}` cuando no se envía estado; nueva `fetch_product_sales_summary` con `$unwind`, `$match` de `saleItems.product.id` y `$group` (`invoiceCount` vía `$addToSet`, `totalQuantity`, `totalBonQuantity`, `total`).
- **Modelo `ProductSalesSummary`:** nuevo modelo Pydantic camelCase exportado desde `repos/v1/invoices/__init__.py`.
- **Endpoint:** `GET /api/v1/invoices/byProduct/{product_id}/totals` en datasource, repositorio, controller y router, reutilizando `InvoiceFilterParams`.
- **Test:** `test/test_invoices_by_product.py` valida filtros, exclusión de anuladas, pipeline de agregación, respuesta en ceros y paginación por cursor.
- **Correcciones de auditoría:** `InvoiceFilterParams` incorpora `cursorDate`/`cursorId`; `fetch_all_invoices_by_product` ordena por `(createdAt, id)` descendente y aplica `$or` para cursor; índice compuesto `branchId + createdAt + id`; pruebas de cursor.
- **Verificación:** `ruff check`, `ty check` y suite completa (`192 passed`).
- **Sin sincronización a `lite`:** cambio pendiente de sincronización explícita por decisión del usuario.

## Fecha: 2026-11-27 (Tipado de tests)
### Objetivo
Eliminar los 35 diagnósticos de `ty check` en `test/` sin excluir los tests del chequeo de tipos.

### Resumen Técnico
- **Nuevo helper `test/mock_helpers.py`:** `fake(Tipo, **atributos)` envuelve `SimpleNamespace` con `typing.cast` para crear dobles de prueba tipados.
- **Tests refactorizados:** `test_app_settings_invoice_display.py`, `test_credit_note_vs_devolution.py` y `test_devolution_credit_audit_fixes.py` usan `fake(...)` en los 31 mocks que no eran asignables a sus tipos nominales.
- **Narrowing:** `test_credit_note_policy.py` valida `approvedBy` y `test_devolution_credit_audit_fixes.py` valida `await_args` antes de accederlos.
- **Test desactualizado corregido:** `test_user_roles.py` ahora compara el conjunto completo de 13 submódulos comerciales (incluye `approveInvoiceCancellation` y `approveReceiptCancellation`) en vez de un conteo fijo de 11.
- **Verificación:** `ty check` y `ruff check` limpios en el código de aplicación; 48 pruebas de los archivos afectados y suite completa (`172 passed`) en verde.

## Fecha: 2026-11-27
### Objetivo
Documentar las reglas de negocio de conversión de órdenes/cotizaciones a factura con turnos (`useShifts`, `chargeConvertedOrdersToShift`, `requireShiftForConvertedOrders`).

### Resumen Técnico
- **Wiki:** nueva sección **"Reglas de negocio: conversión de órdenes/cotizaciones a factura con turnos"** en `wiki/modules/app_settings.md` y resumen en `wiki/modules/INDEX.md`.
- **Reglas documentadas:** `useShifts` solo no carga al turno; `chargeConvertedOrdersToShift` habilita la carga; `requireShiftForConvertedOrders` exige turno abierto y bloquea la conversión con HTTP 400 si falta.
- **Sin cambios de código:** solo documentación.

## Fecha: 2026-11-26
### Objetivo
Implementar **Solicitudes de Anulación de Factura** (`invoice_cancellation_requests`), integración con **Turnos** (sección *"Facturas Anuladas"*) y permiso granular `approveInvoiceCancellation`.

### Resumen Técnico
- **Nuevo módulo `invoice_cancellation_requests`:** colección `InvoiceCancellationRequests` (índice único parcial `ux_pending_cancellation_per_invoice`), modelos, `FilterParams`, datasource, repositorio, core atómico (`validate_invoice_cancellable`, `create_cancellation_request`, `approve_cancellation_request`, `reject_cancellation_request`, `cancel_cancellation_request`) y router `/api/v1/invoice-cancellation-requests`.
- **Reglas de negocio:** facturas de contado reingresan stock (`quantity + bonQuantity`) + Kárdex (`invoice_cancellation`); facturas a crédito sin abonos (`status == "open"`, `amountPaid == 0`) reingresan stock y revierten saldo en `ClientFinanceEngine`; bloquea facturas con abonos, devoluciones/NC activas o turno cerrado.
- **Roles:** agregado `CommercialSubModules.APPROVE_INVOICE_CANCELLATION = "approveInvoiceCancellation"` en `role_manager.py` (por defecto en `Supervisor` y `Admin` vía `all`; control aplicado en frontend).
- **Turnos y consultas:** agregados 8 campos `cancelledInvoice*` en `ShiftTotals`/`BaseShift`/`ShiftArqueoTotals` sin doble resta en `expectedCash`; corregido `fetch_pending_to_paid_invoices` y excluidas facturas `cancelled` por defecto en totales y ventas por producto.
- **Verificación:** `ruff check`, `ty check` y `pytest test/test_invoice_cancellation_requests.py test/test_shifts.py` (`22 passed`).

## Fecha: 2026-11-26 (Parte 2)
### Objetivo
Agregar banderas `useInvoiceCancellations` y `useReceiptCancellations` (`false` por defecto) en `AppSettings` e implementar **Solicitudes de Anulación de Recibos** (`receipt_cancellation_requests`).

### Resumen Técnico
- **`AppSettings` y Roles:** agregados `useInvoiceCancellations: bool = False`, `useReceiptCancellations: bool = False` en `app_setting_model.py`; y `CommercialSubModules.APPROVE_RECEIPT_CANCELLATION = "approveReceiptCancellation"` en `role_manager.py` (asignado por defecto a `Supervisor` y `Admin` vía `all`).
- **Nuevo módulo `receipt_cancellation_requests`:** colección `ReceiptCancellationRequests` (índice único parcial `ux_pending_cancellation_per_receipt`), modelos, `FilterParams`, datasource, repository, core atómico (`validate_receipt_cancellable`, `create_receipt_cancellation_request`, `approve_receipt_cancellation_request`, `reject_receipt_cancellation_request`, `cancel_receipt_cancellation_request`) y router `/api/v1/receipt-cancellation-requests`.
- **Reglas de negocio de recibos:** permite anular recibos aunque hayan dejado la factura en estado `paid` (restando `amountApplied` en la factura), revierte devoluciones/NC aplicadas y restaura la deuda del cliente siempre que el turno siga `open`.
- **Turnos:** agregados `cancelledReceiptTotal` y `cancelledReceiptCount` en `ShiftTotals`/`BaseShift`/`ShiftArqueoTotals`.
- **Verificación:** `ruff check`, `ty check` y `pytest test/test_receipt_cancellation_requests.py test/test_invoice_cancellation_requests.py test/test_shifts.py` (`29 passed`).

## Fecha: 2026-02-02
### Objetivo
Optimización de `app\core\transfer_manager\transfer_manager.py` y `app\core\transfer_manager\process_out_transfer.py`.

### Mejoras Implementadas
1.  **Consolidación de Items**: Agrupación por `productId` para validar stock total y reducir redundancia en operaciones de base de datos.
2.  **Integridad de Costos**: Actualización automática del campo `cost` en los items del traslado usando el `averageCost` de la sucursal de origen.
3.  **Kardex Accuracy**: Mejora en el cálculo del `resultStock` para transacciones de salida con items duplicados en un mismo documento.
4.  **Clean Code**: Eliminación de código muerto (comentado) y simplificación del manejo de excepciones en el Manager.

### Estado
Finalizado y verificado mediante análisis estático.

## Fecha: 2026-02-27
### Objetivo
Code Review del endpoint `/product-sales` en `invoices_router.py`.

### Resumen de Revisión
1.  **Flujo Verificado**: Se trazó la ejecución desde el Router -> Controller -> Repo -> DataSource -> InvoicesCollection (MongoDB).
2.  **Consulta DB**: Se analizó el pipeline de agregación en `fetch_all_product_sales`. Utiliza `$match`, `$unwind`, `$group` y `$sort`.
3.  **Hallazgos**: 
    *   Uso correcto de índices en el `$match`.
    *   Manejo de dinero y cantidades mediante `int`.
    *   Se identificó que los parámetros `offset` y `limit` no se están aplicando en la agregación de ventas por producto (potencial de mejora en escalabilidad).

## Fecha: 2026-03-21
### Objetivo
Análisis profundo y optimización de los nuevos totales en `daily_report_maker.py`, la orquestación en `ReportManager` y Notificaciones de Telegram.

### Resumen de Revisión
1. **Reportes Diarios y Cajas**: Se revisó la recolección de métricas transaccionales (facturas y recibos) asegurando que todas las sucursales, incluso con cero ventas, queden mapeadas.
2. **Cálculo de Deuda (Owed)**: Se identificó teóricamente que sumar la cartera viva (`totalOwed`) de los días con `__add__` genera "datos fantasma". Se validó el "Snapshot en Vivo" usando una nueva consulta `get_pending_invoice_totals_by_branch`.
3. **App Notifier (Telegram)**: Se refactorizó la alerta ejecutiva, desglosando limpiamente "Ingresos a Caja (Contado + Abonos)" y utilizando el término inequívoco "Nuevas Cuentas por Cobrar".

## Fecha: 2026-03-22
### Objetivo
Revisión profunda del flujo del endpoint `/initial-balance` en `app\api\v1\clients\clients_router.py`.

### Resumen de Revisión
1. **Flujo Verificado**: Desde Router -> Controller -> Repository -> `process_create_client.py` -> `client_financial_movement.py`.
2. **Hallazgos**:
   - Validación robusta en el controller con `client.hasMovements` para evadir saldos iniciales dobles.
   - Atomicidad garantizada vía transacción de sesión en MongoDB.
   - Generación controlada de factura de saldo inicial sin afectación de inventario (usando etiqueta `INITIAL_BALANCE`).
   - El movimiento se registra adecuadamente como `debit` (cargo) en la cuenta del cliente para mantener coherencia financiera.

## Fecha: 2026-04-24
### Objetivo
Estandarización de reglas para Agentes AI y creación de `AGENTS.md`.

### Resumen de Sesión
1. **Manual para IAs**: Se generó el archivo `AGENTS.md` que centraliza la arquitectura (Onion), convenciones de nombrado (`camelCase` para campos de modelos) y tipos de datos (fechas y dinero como `int`).
2. **Consistencia de Tooling**: Se documentó el flujo obligatorio de uso de `onion-cli` para la creación de nuevos módulos, asegurando que cualquier agente mantenga la integridad estructural del proyecto.
3. **Protocolo de Contexto**: Se reafirmó el uso de `GEMINI.md` para el historial de sesiones y `AGENTS.md` como guía técnica permanente.

## Fecha: 2026-05-10
### Objetivo
Migración de endpoints de historiales de entradas de `entry_histories` hacia `entry_docs` para centralización.

### Resumen de Sesión
1. **Migración Controlada**: Se copiaron las funciones de consulta de historiales (con información de proveedores) desde `entry_histories` hacia las capas Datasource, Repository, Controller y Router de `entry_docs`.
2. **Uso de Kwargs**: Se implementó el uso de `**kwargs` para el endpoint paginado, facilitando el traspaso limpio de todos los query params (incluyendo `startDate`, `endDate`, `supplierId`) hacia la colección de MongoDB sin ensuciar las firmas.
3. **Prevención de Conflictos**: Los nuevos endpoints se expusieron bajo el prefijo `/history` dentro de `/entry-docs` para evitar colisiones. Se conservó el módulo `entry_histories` intacto para permitir una transición segura y retrocompatible desde el frontend.

## Fecha: 2026-05-10 (Parte 2)
### Objetivo
Migración de endpoints de historiales de salidas (`exit_histories`) hacia `exit_docs`.

### Resumen de Sesión
1. **Migración Exit Docs**: Se replicó el patrón para las salidas, moviendo las consultas de `exit_histories` hacia `exit_docs`.

## Fecha: 2026-05-14
### Objetivo
Implementación de endpoint de streaming para productos (`get_all_products_in_branch_streamed`).

### Resumen de Sesión
1. **Endpoint de Streaming**: Se implementó el flujo completo para el endpoint de obtención de productos mediante Server-Sent Events / NDJSON, permitiendo manejar grandes volúmenes de datos.
2. **Capas Actualizadas**:
    - **Router (`products_router.py`)**: Se corrigió el error del parámetro `query` faltante y se devolvió una instancia correcta de `StreamingResponse` con `media_type="application/x-ndjson"`.
    - **Controller (`products_controller.py`)**: Se implementó un generador asíncrono que retorna los objetos `ProductInDbInBranch` serializados como cadenas JSON.
    - **Repository y DataSource**: Se propagó el generador asíncrono respetando las validaciones del modelo Pydantic.
    - **Collection (`products_collection.py`)**: Se implementó la iteración sobre el cursor de la agregación de MongoDB (`async for document in cursor: yield document`), excluyendo los filtros de paginación limit/offset para volcar todo el inventario de la sucursal de manera eficiente.

## Fecha: 2026-05-14 (Parte 2)
### Objetivo
Creación de endpoint de exportación de lista de precios en Excel.

### Resumen de Sesión
1.  **Nuevo Módulo Exports**: Se crearon `exports_router.py` and `exports_controller.py` bajo `app/api/v1/exports/` para centralizar descargas de archivos.
2.  **Endpoint `/exports/price-list`**: Se implementó un endpoint `GET` que genera una lista de precios en formato `.xlsx`.
3.  **Consumo de Stream**: El controlador consume eficientemente el método `get_all_product_in_branch_streamed` (creado en la sesión anterior) para evitar cargar todo el inventario en memoria.
4.  **PriceListService**: Se agregó `PriceListService` y sus dataclasses (`PriceListRow`, `PriceListSheet`) en `excel_service.py` para abstraer la creación del Excel usando `openpyxl`. Los montos de dinero se dividen entre 100 para convertirlos de centavos a decimales.
5.  **Retorno**: El endpoint utiliza `FileResponse` de FastAPI para entregar el archivo directamente al cliente.

## Fecha: 2026-05-16
### Objetivo
Extracción de la capa de negocio (`repos`, `core`, `tools`, `services/mongo`) a un paquete Python instalable (`kardex-business`) en monorepo local.

### Resumen de Implementación
1. **Creación del Paquete**: Se creó `packages/kardex-business/` con `pyproject.toml` propio y namespace `kardex.business.*`.
2. **Archivos Movidos**: ~151 archivos de `repos/v1/`, 20+ módulos de `core/`, 9 herramientas de `tools/`, 33 colecciones de `services/mongo_collections/v1/` y `mongo_service.py`/`mongo_indexes.py` fueron copiados al paquete.
3. **Importaciones Actualizadas**: Todos los imports internos en el paquete se actualizaron de `repos.`, `core.`, `tools.`, `services.` a `kardex.business.repos.`, etc.
4. **Shims de Retrocompatibilidad**: Se crearon shims en `app/repos/__init__.py`, `app/tools/__init__.py` (con `sys.modules` redirect) y `app/core/__init__.py` (imports locales) para que los imports antiguos sigan funcionando durante la migración gradual.
5. **Servicios No-Mongo**: `excel_service.py`, `ml_service.py`, `telgram_service.py` se quedan en `app/services/` junto con sus dependencias (openpyxl, onnxruntime, httpx). `MongoService` y `create_indexes` se re-exportan desde el paquete vía `app/services/__init__.py`.
6. **Dependencias del Paquete**: `fastapi`, `motor`, `pydantic`, `pytz`, `argon2-cffi`, `pyjwt`.
7. **Dependencia Local**: `kardex-business` se agregó como dependencia path editable en `pyproject.toml`.
8. **Fix de Circularidad**: Se resolvió dependencia circular entre `clients_repository` ↔ `core.client.process_create_client` usando lazy imports (vía `from __future__ import annotations` e imports dentro de métodos).
9. **Verificación**: La app FastAPI se importa correctamente con 187 rutas, 34 repositorios, y todas las capas de `core`, `tools` y `services`.

### Estado
Completado y verificado. Los shims permiten migración gradual de imports de `repos.v1.*` → `kardex.business.repos.v1.*` (y аналогично para core, tools, services).

## Fecha: 2026-05-17
### Objetivo
Code Review y validación de la refactorización del módulo de control de stock y kardex `product_ledger` en `kardex-business`.

### Resumen de Revisión
1. **Estructura y Atomicidad**: Se verificó la excelente separación de responsabilidades y el flujo atómico basado en sesiones de MongoDB con reintentos transaccionales para conflictos concurrentes (código 112).
2. **Refactorización de Excepciones (Éxito)**: El usuario resolvió de forma magistral el bug de desalineación de `InsufficientBalanceError` centralizando las excepciones en `packages/kardex-business/src/kardex/tools/kardex_exceptions.py`.
3. **Desacoplamiento de FastAPI**: Se eliminó la dependencia de `fastapi.HTTPException` dentro del paquete de negocio `kardex-business`. Las excepciones se propagan de manera nativa y son mapeadas limpiamente a nivel global mediante Exception Handlers en `app/regis_exception_handlers.py`. Esto respeta perfectamente la Onion Architecture.
4. **Oportunidad Detectada**: Alinear la excepción de sucursal no encontrada en el flujo de entradas (`process_entry_doc.py`) usando la nueva excepción `BranchNotFound` para total consistencia.

## Fecha: 2026-05-20
### Objetivo
Estandarización de todas las Collection classes y Datasources al patrón `BaseMongoCollection` + `get_instance()`.

### Resumen de Implementación
1. **`BaseMongoCollection`**: Se corrigió el import de `from services` a `from kardex.services`.
2. **33 Collection classes**: Se refactorizaron para extender `BaseMongoCollection` en lugar de implementar su propio singleton via `__new__()`. Se eliminaron `_instance`, `__new__()`, y `__init__()` con `MongoService` de cada una. Se normalizó `self.__collection` → `self._collection`.
3. **33 Datasource classes**: Se cambió `CollectionName()` por `CollectionName.get_instance()` para usar el singleton correctamente.
4. **Auditoría Completa de Instanciaciones**: Se revisó todo el codebase y se eliminaron las referencias legacy a constructores directos `Collection()` en:
   - [process_create_product.py](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/lite/core/product_register/process_create_product.py)
   - [etag_tool.py](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/tools/etag_tool.py)
   - [mongo_indexes.py](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/services/mongo_indexes.py)
5. **Verificación**: `ty` typecheck pasó exitosamente a nivel global, certificando la validez del tipado estático del nuevo patrón Singleton.

## Fecha: 2026-05-21
### Objetivo
Actualizar `AGENTS.md` con la guía de uso completa y detallada de la herramienta `onion` CLI.

### Resumen de Implementación
1. **Guía Expandida**: Se reemplazó la sección simplificada "Onion CLI — Entity Generation" en `AGENTS.md` con una especificación detallada de la CLI Onion.
2. **Documentación Multitecnológica**: Se incluyeron todos los comandos de la CLI para FastAPI (Python) y Flutter/Dart (cubits, models, data sources, etc.), convenciones de nombres (singular), parámetros de directorios de salida (`--output-dir`), estructuras de directorios generadas y workflows típicos.

## Fecha: 2026-05-22
### Objetivo
Creación e integración del módulo de gastos (`expense`) en la arquitectura Onion (FastAPI + paquete de negocio `kardex-business`).

### Resumen de Implementación
1. **Generación con Onion CLI**: Se generó la estructura base usando la CLI con variables de entorno UTF-8 para Windows.
2. **Reubicación al Paquete de Negocio**: Se movió la capa de negocio (repositorios, modelos, datasource, colección de MongoDB) al paquete `kardex-business` de acuerdo a la arquitectura, manteniendo el enrutador y controlador en el servidor FastAPI (`app/`).
3. **Refinamiento de Requisitos**:
   - **`docNumber` único**: Se configuró un índice único en MongoDB sobre `docNumber`. Si no se especifica en la creación, se autogenera una secuencia con el contador incremental `"expenseNumber"`.
   - **Consistencia de Fechas**: Se integró `dateId` en `BaseExpense` y `UpdateExpense` para que sea provisto directamente desde el frontend en formato `"YYYY-MM-DD"`, removiendo la generación en el servidor.
   - **Dinero en Centavos**: Todos los campos financieros (`amount`) se almacenaron como enteros (`int`).
   - **Filtros Avanzados y Paginación**: Se creó `ExpensesFilterParams` en un nuevo subpaquete `common/filter_params/` que hereda de `HistoryParams` para soportar búsquedas complejas (rango de fechas de creación `createdAt`, rangos de montos, categoría, sucursal, etc.) y paginación (`limit`, `offset`) retornando un `ListResponse`.
   - **Índices en MongoDB**: Se indexó el campo `createdAt` en la colección `Expenses` para soportar consultas de rango ("mayor que" y "menor que") de forma eficiente.
4. **Verificación**: Las comprobaciones estáticas con `ruff` y el typechecking completo de `ty` pasaron con éxito de forma global.

## Fecha: 2026-05-22 (Parte 2)
### Objetivo
Creación de la clase `KardexConfig` en memoria para habilitar saldos negativos en existencias durante facturación.

### Resumen de Implementación
1. **Configuración en Memoria**: Creación de la clase `KardexConfig` estructurada como un Singleton en `packages/kardex-business/src/kardex/kardex_config.py`.
2. **Propiedad `letInvoiceWithNegative`**: Atributo booleano que permite omitir el error `InsufficientBalanceError` en salidas cuyo subtipo es `"invoice"` (facturas).
3. **Core Integración**: Modificación de `InventoryBatchTransformer.prepare_exit` para evaluar `KardexConfig().letInvoiceWithNegative` al validar límites de stock.
4. **Verificación**: Comprobaciones estáticas (`ruff` y `ty`) exitosas y validación dinámica de escenarios `True` y `False` mediante script en `scratch/test_negative_stock.py`.

## Fecha: 2026-05-22 (Parte 3)
### Objetivo
Persistencia de stock negativo a nivel de Base de Datos (MongoDB) al facturar.

### Resumen de Implementación
1. **Parámetro `allow_negative` en Colección**: Se añadió el parámetro opcional `allow_negative` a los métodos de sustracción `substract_product_account_data` y `bulk_substract_product_account_data` de [product_accounts_collection.py](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/services/mongo_collections/v1/product_accounts_collection.py).
2. **Evadir Filtro Restrictivo**: Si `allow_negative` es `True`, se omiten las cláusulas restrictivas de stock de MongoDB (ej. `$expr` que exige stock disponible >= qty), logrando que la operación `$inc` de decremento decremente a valores negativos sin arrojar `OperationFailure`.
3. **Propagación en Core**: Se modificó `execute_exit` en [inventory_engine.py](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/core/inventory/inventory_engine.py) para aceptar y propagar este parámetro.
4. **Acoplamiento con Facturación**: Se actualizó [process_invoice.py](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/core/invoice_register/process_invoice.py) para pasar `allow_negative=KardexConfig().letInvoiceWithNegative` a `InventoryEngine.execute_exit`.
5. **Verificación**: Comprobación estática (`ruff` y `ty`) y script de integración con DB `scratch/test_db_negative_stock.py`.

## Fecha: 2026-05-22 (Parte 4)
### Objetivo
Agregar la variable de configuración `followTransaction` a `KardexConfig`.

### Resumen de Implementación
1. **Propiedad `followTransaction`**: Se agregó a [kardex_config.py](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/kardex_config.py) la variable de clase `followTransaction: bool = True` por defecto, permitiendo que la lógica del negocio pueda acceder y conmutar el comportamiento del rastreo de transacciones del Kardex.
2. **Verificación**: Se ejecutó `ty check` de forma global con éxito rotundo.

## Fecha: 2026-05-23
### Objetivo
Implementación de endpoint `/byProduct/{product_id}` para obtener facturas asociadas a un producto.

### Resumen de Implementación
1. **Colección (`invoices_collection.py`)**: Implementado `fetch_all_invoices_by_product` utilizando `build_query` y aplicando la condición `{"saleItems.product.id": product_id}` sobre el índice de MongoDB existente `IndexModel([("saleItems.product.id", 1)])`.
2. **DataSource (`invoices_datasource.py`)**: Añadido método de delegación `get_all_invoices_by_product` a nivel de DataSource de facturas.
3. **Repository (`invoices_repository.py`)**: Añadido `get_all_invoices_by_product` que invoca al DataSource y valida/serializa los resultados usando `InvoiceInDb.model_validate`.
4. **Controller (`invoices_controller.py`)**: Añadido `get_invoices_by_product` que serializa los query parameters `InvoiceQueryParams` y encapsula el listado en un objeto `ListResponse`.
5. **Router (`invoices_router.py`)**: Registrado el endpoint `GET /byProduct/{product_id}` utilizando `Depends(InvoiceQueryParams)` para permitir el filtrado avanzado compatible con las búsquedas generales de facturas.
6. **Verificación**: Ejecutado type-checking estático global (`ty check`) con éxito rotundo.

## Fecha: 2026-05-23 (Parte 2)
### Objetivo
Implementación de lógica y endpoint de abonos (`add_to_amount_paid`) para Gastos (`Expenses`).

### Resumen de Implementación
1. **Modelos (`expense_model.py`)**: Se agregó `amountPaid: int = 0` a `BaseExpense` y `amountPaid: int | None = None` a `UpdateExpense`. También se creó la clase `AddToAmountRequest` para tipar las peticiones de abono con los campos `expenseId` y `amountPaid`.
2. **Exportación de Tipos (`__init__.py`)**: Se exportó `AddToAmountRequest` en el barrel de `expenses` para que esté disponible en la capa de la API de FastAPI.
3. **Colección (`expenses_collection.py`)**: Se implementó el método `add_to_amount_paid` mediante un pipeline de agregación atómico que acumula el pago usando `$add` y `$ifNull`, actualizando el estado a `"paid"` si se cubre el total (`amount`), o `"partiallyPaid"` en caso contrario, además de guardar la fecha `paidAt` al completarse el pago.
4. **Capas de Negocio**: Se añadieron las llamadas delegadas correspondientes en `ExpensesDataSource` y `ExpensesRepository`.
5. **FastAPI (Controller y Router)**: Se creó el método en `ExpensesController` y se expuso el endpoint `POST /add-to-amount-paid` en `expenses_router.py`.
6. **Optimización de Índices (Colección)**: Se actualizó `create_indexes` en `expenses_collection.py` para crear los índices en lote mediante una lista de `IndexModel`, añadiendo un índice único sobre `id` y optimizando el ordenamiento en `createdAt` a `-1` (descendente).
7. **Verificación**: Se ejecutó exitosamente un script de prueba de integración `test_expense_payment.py` y se pasaron los chequeos de tipos estáticos globales (`ty check`).

## Fecha: 2026-05-24
### Objetivo
Comparación y evaluación de viabilidad de la rama `lite` frente a `main`.

### Resumen de Revisión
1. **Diferencias Clave**: La rama `lite` hereda todo el historial de `main`, pero deshabilita activamente múltiples rutas de FastAPI (`entry_docs`, `exit_docs`, `expenses`, `suppliers`, `product_stats`, `product_transactions`, `imports`) y elimina servicios no esenciales como Machine Learning (`ml_service.py` y `product_classifier.py`).
2. **Duplicidad y Mantenimiento**: Mantener una rama Git divergente a largo plazo solo para deshabilitar módulos genera una alta carga de mantenimiento, obligando a continuos merges manuales para resolver conflictos.
3. **Recomendación**: Se sugiere eliminar la rama `lite` y controlar la activación de módulos mediante variables de entorno (ej. `LITE_MODE=true`) o flags de configuración en `onion-config.toml`.

## Fecha: 2026-05-25
### Objetivo
Bloqueo de ajuste directo de existencias en el repositorio de cuentas cuando `followTransaction` está activo.

### Resumen de Implementación
1. **Nueva Excepción**: Creación de `DirectStockAdjustmentBlocked` en `kardex_exceptions.py` y exportación en `tools/__init__.py`.
2. **Validación en Repositorio**: Se modificaron `update_product_account_stock_and_cost`, `add_product_account_stock` y `substract_product_account_stock` en `ProductAccountsRepository` para que lancen `DirectStockAdjustmentBlocked` si `KardexConfig().followTransaction` es `True`.
3. **Mapeo Global HTTP**: Se registró la excepción en `app/regis_exception_handlers.py` con el manejador `handle_forbidden` para devolver un código HTTP `403 Forbidden` al cliente.
4. **Imports limpios**: Se reestructuraron todos los imports de la unificación para ubicarse en la parte superior de cada archivo.

## Fecha: 2026-05-31
### Objetivo
Creación e integración del CRUD de Categorías de Gastos (`Expense Categories`) en la arquitectura Onion (FastAPI + paquete de negocio `kardex-business`).

### Resumen de Implementación
1. **Generación con Onion CLI**: Generación de la estructura base del módulo usando `onion crud-mongo expense-category --version 1` bajo entornos UTF-8 para Windows.
2. **Reubicación de Negocio**: Traslado de la capa de negocio (repositorios, modelos, datasource y colección MongoDB) al paquete `kardex-business`. Se eliminaron los duplicados redundantes generados localmente por la CLI en `app/services/`.
3. **Registro e Indexación**: Registro de `ExpenseCategoriesCollection` en el barrel de colecciones e inicialización automática de sus índices únicos en `mongo_indexes.py`.
4. **Estandarización de Tipos**: Ajuste de los modelos Pydantic a camelCase (`createdAt`, `updatedAt`) y fechas en entero (`int` Unix Timestamp). Se configuró el controlador y enrutador de FastAPI para retornar `ListResponse` en la obtención masiva.
5. **Verificación**: Validación estática con `ruff` y `ty check` exitosa a nivel global, y ejecución de pruebas de integración dinámicas directas a MongoDB pasando de forma exitosa.

## Fecha: 2026-06-04
### Objetivo
Migración de los parámetros de consulta (query/filter params) definidos en la capa API (`app/`) hacia el paquete de negocio `kardex-business` para tipado estático y desacoplamiento.

### Resumen de Implementación
1. **Modelos Centralizados**: Creación de las clases de filter params en `packages/kardex-business/src/kardex/repos/v1/common/filter_params/` (e.g. `ClientFilterParams`, `ProductFilterParams`, `InvoiceFilterParams`, `ProductTransactionFilterParams`, `ExecutiveSummaryFilterParams`, `ReceiptFilterParams`, etc.) heredando de una clase base común `BaseFilterParams`.
2. **Tipado de Repositorios**: Actualización de todos los métodos de búsqueda en los repositorios de `kardex-business` para que reciban la correspondiente instancia tipada de filter params, encargándose de desempaquetar las propiedades mediante `**params.model_dump(...)` al llamar a la capa DataSource, garantizando que DataSources y colecciones mantengan sus firmas de `**kwargs`.
3. **Inyección en Controladores y Routers**: Modificación de los controladores y routers de FastAPI en `app/` para inyectar estos filter params mediante `Depends(...)`, logrando deserializar directamente desde la URL.
4. **Remoción de Legacy**: Eliminación definitiva de todos los archivos obsoletos `query_params.py` and `transaction_query_params.py` de la capa API.
5. **Verificación**: Comprobación estática global y tipado exitosos mediante `ruff check` y `ty check` (todos los chequeos aprobados).
6. **Resolución de Importación Circular**: Se detectó una dependencia circular al cargar el barrel `filter_params` debido a la importación de tipos (como `TransactionType`, `DevolutionStatus`, `InvoiceStatus`, `OrderStatus`, `PaymentMethod`) desde los modelos de repositorios. Al ser tipos `Literal` puros (alias de strings), se redefinieron localmente en cada archivo de filter_params, eliminando cualquier importación externa de la capa de repositorios y convirtiendo a `common/filter_params` en un paquete hoja sin dependencias circulares. La importación de inicio del servidor con `import app.main` funciona perfectamente ahora.

## Fecha: 2026-06-06
### Objetivo
Explicación de flujo del endpoint `search_product_in_branch` e implementación del nuevo endpoint por lote de IDs en la sucursal.

### Resumen de Revisión e Implementación
1. **Flujo de Capas**: Se revisaron todas las capas que componen el endpoint `GET /branch/{branch_id}/search/{text_query}`.
2. **Implementación de Consulta por lote de IDs (`GET_PRODUCTS_BY_IDS`)**:
### Resumen de Sesión
1. **Migración Exit Docs**: Se replicó el patrón para las salidas, moviendo las consultas de `exit_histories` hacia `exit_docs`.

## Fecha: 2026-05-14
### Objetivo
Implementación de endpoint de streaming para productos (`get_all_products_in_branch_streamed`).

### Resumen de Sesión
1. **Endpoint de Streaming**: Se implementó el flujo completo para el endpoint de obtención de productos mediante Server-Sent Events / NDJSON, permitiendo manejar grandes volúmenes de datos.
2. **Capas Actualizadas**:
    - **Router (`products_router.py`)**: Se corrigió el error del parámetro `query` faltante y se devolvió una instancia correcta de `StreamingResponse` con `media_type="application/x-ndjson"`.
    - **Controller (`products_controller.py`)**: Se implementó un generador asíncrono que retorna los objetos `ProductInDbInBranch` serializados como cadenas JSON.
    - **Repository y DataSource**: Se propagó el generador asíncrono respetando las validaciones del modelo Pydantic.
    - **Collection (`products_collection.py`)**: Se implementó la iteración sobre el cursor de la agregación de MongoDB (`async for document in cursor: yield document`), excluyendo los filtros de paginación limit/offset para volcar todo el inventario de la sucursal de manera eficiente.

## Fecha: 2026-05-14 (Parte 2)
### Objetivo
Creación de endpoint de exportación de lista de precios en Excel.

### Resumen de Sesión
1.  **Nuevo Módulo Exports**: Se crearon `exports_router.py` and `exports_controller.py` bajo `app/api/v1/exports/` para centralizar descargas de archivos.
2.  **Endpoint `/exports/price-list`**: Se implementó un endpoint `GET` que genera una lista de precios en formato `.xlsx`.
3.  **Consumo de Stream**: El controlador consume eficientemente el método `get_all_product_in_branch_streamed` (creado en la sesión anterior) para evitar cargar todo el inventario en memoria.
4.  **PriceListService**: Se agregó `PriceListService` y sus dataclasses (`PriceListRow`, `PriceListSheet`) en `excel_service.py` para abstraer la creación del Excel usando `openpyxl`. Los montos de dinero se dividen entre 100 para convertirlos de centavos a decimales.
5.  **Retorno**: El endpoint utiliza `FileResponse` de FastAPI para entregar el archivo directamente al cliente.

## Fecha: 2026-05-16
### Objetivo
Extracción de la capa de negocio (`repos`, `core`, `tools`, `services/mongo`) a un paquete Python instalable (`kardex-business`) en monorepo local.

### Resumen de Implementación
1. **Creación del Paquete**: Se creó `packages/kardex-business/` con `pyproject.toml` propio y namespace `kardex.business.*`.
2. **Archivos Movidos**: ~151 archivos de `repos/v1/`, 20+ módulos de `core/`, 9 herramientas de `tools/`, 33 colecciones de `services/mongo_collections/v1/` y `mongo_service.py`/`mongo_indexes.py` fueron copiados al paquete.
3. **Importaciones Actualizadas**: Todos los imports internos en el paquete se actualizaron de `repos.`, `core.`, `tools.`, `services.` a `kardex.business.repos.`, etc.
4. **Shims de Retrocompatibilidad**: Se crearon shims en `app/repos/__init__.py`, `app/tools/__init__.py` (con `sys.modules` redirect) y `app/core/__init__.py` (imports locales) para que los imports antiguos sigan funcionando durante la migración gradual.
5. **Servicios No-Mongo**: `excel_service.py`, `ml_service.py`, `telgram_service.py` se quedan en `app/services/` junto con sus dependencias (openpyxl, onnxruntime, httpx). `MongoService` y `create_indexes` se re-exportan desde el paquete vía `app/services/__init__.py`.
6. **Dependencias del Paquete**: `fastapi`, `motor`, `pydantic`, `pytz`, `argon2-cffi`, `pyjwt`.
7. **Dependencia Local**: `kardex-business` se agregó como dependencia path editable en `pyproject.toml`.
8. **Fix de Circularidad**: Se resolvió dependencia circular entre `clients_repository` ↔ `core.client.process_create_client` usando lazy imports (vía `from __future__ import annotations` e imports dentro de métodos).
9. **Verificación**: La app FastAPI se importa correctamente con 187 rutas, 34 repositorios, y todas las capas de `core`, `tools` y `services`.

### Estado
Completado y verificado. Los shims permiten migración gradual de imports de `repos.v1.*` → `kardex.business.repos.v1.*` (y аналогично para core, tools, servicios).

## Fecha: 2026-05-17
### Objetivo
Code Review y validación de la refactorización del módulo de control de stock y kardex `product_ledger` en `kardex-business`.

### Resumen de Revisión
1. **Estructura y Atomicidad**: Se verificó la excelente separación de responsabilidades y el flujo atómico basado en sesiones de MongoDB con reintentos transaccionales para conflictos concurrentes (código 112).
2. **Refactorización de Excepciones (Éxito)**: El usuario resolvió de forma magistral el bug de desalineación de `InsufficientBalanceError` centralizando las excepciones en `packages/kardex-business/src/kardex/tools/kardex_exceptions.py`.
3. **Desacoplamiento de FastAPI**: Se eliminó la dependencia de `fastapi.HTTPException` dentro del paquete de negocio `kardex-business`. Las excepciones se propagan de manera nativa y son mapeadas limpiamente a nivel global mediante Exception Handlers en `app/regis_exception_handlers.py`. Esto respeta perfectamente la Onion Architecture.
4. **Oportunidad Detectada**: Alinear la excepción de sucursal no encontrada en el flujo de entradas (`process_entry_doc.py`) usando la nueva excepción `BranchNotFound` para total consistencia.

## Fecha: 2026-05-20
### Objetivo
Estandarización de todas las Collection classes y Datasources al patrón `BaseMongoCollection` + `get_instance()`.

### Resumen de Implementación
1. **`BaseMongoCollection`**: Se corrigió el import de `from services` a `from kardex.services`.
2. **33 Collection classes**: Se refactorizaron para extender `BaseMongoCollection` en lugar de implementar su propio singleton via `__new__()`. Se eliminaron `_instance`, `__new__()`, y `__init__()` con `MongoService` de cada una. Se normalizó `self.__collection` → `self._collection`.
3. **33 Datasource classes**: Se cambió `CollectionName()` por `CollectionName.get_instance()` para usar el singleton correctamente.
4. **Auditoría Completa de Instanciaciones**: Se revisó todo el codebase y se eliminaron las referencias legacy a constructores directos `Collection()` en:
   - [process_create_product.py](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/lite/core/product_register/process_create_product.py)
   - [etag_tool.py](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/tools/etag_tool.py)
   - [mongo_indexes.py](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/services/mongo_indexes.py)
5. **Verificación**: `ty` typecheck pasó exitosamente a nivel global, certificando la validez del tipado estático del nuevo patrón Singleton.

## Fecha: 2026-05-21
### Objetivo
Actualizar `AGENTS.md` con la guía de uso completa y detallada de la herramienta `onion` CLI.

### Resumen de Implementación
1. **Guía Expandida**: Se reemplazó la sección simplificada "Onion CLI — Entity Generation" en `AGENTS.md` con una especificación detallada de la CLI Onion.
2. **Documentación Multitecnológica**: Se incluyeron todos los comandos de la CLI para FastAPI (Python) y Flutter/Dart (cubits, models, data sources, etc.), convenciones de nombres (singular), parámetros de directorios de salida (`--output-dir`), estructuras de directorios generadas y workflows típicos.

## Fecha: 2026-05-22
### Objetivo
Creación e integración del módulo de gastos (`expense`) en la arquitectura Onion (FastAPI + paquete de negocio `kardex-business`).

### Resumen de Implementación
1. **Generación con Onion CLI**: Se generó la estructura base usando la CLI con variables de entorno UTF-8 para Windows.
2. **Reubicación al Paquete de Negocio**: Se movió la capa de negocio (repositorios, modelos, datasource, colección de MongoDB) al paquete `kardex-business` de acuerdo a la arquitectura, manteniendo el enrutador y controlador en el servidor FastAPI (`app/`).
3. **Refinamiento de Requisitos**:
   - **`docNumber` único**: Se configuró un índice único en MongoDB sobre `docNumber`. Si no se especifica en la creación, se autogenera una secuencia con el contador incremental `"expenseNumber"`.
   - **Consistencia de Fechas**: Se integró `dateId` en `BaseExpense` y `UpdateExpense` para que sea provisto directamente desde el frontend en formato `"YYYY-MM-DD"`, removiendo la generación en el servidor.
   - **Dinero en Centavos**: Todos los campos financieros (`amount`) se almacenaron como enteros (`int`).
   - **Filtros Avanzados y Paginación**: Se creó `ExpensesFilterParams` en un nuevo subpaquete `common/filter_params/` que hereda de `HistoryParams` para soportar búsquedas complejas (rango de fechas de creación `createdAt`, rangos de montos, categoría, sucursal, etc.) y paginación (`limit`, `offset`) retornando un `ListResponse`.
   - **Índices en MongoDB**: Se indexó el campo `createdAt` en la colección `Expenses` para soportar consultas de rango ("mayor que" y "menor que") de forma eficiente.
4. **Verificación**: Las comprobaciones estáticas con `ruff` y el typechecking completo de `ty` pasaron con éxito de forma global.

## Fecha: 2026-05-22 (Parte 2)
### Objetivo
Creación de la clase `KardexConfig` en memoria para habilitar saldos negativos en existencias durante facturación.

### Resumen de Implementación
1. **Configuración en Memoria**: Creación de la clase `KardexConfig` estructurada como un Singleton en `packages/kardex-business/src/kardex/kardex_config.py`.
2. **Propiedad `letInvoiceWithNegative`**: Atributo booleano que permite omitir el error `InsufficientBalanceError` en salidas cuyo subtipo es `"invoice"` (facturas).
3. **Core Integración**: Modificación de `InventoryBatchTransformer.prepare_exit` para evaluar `KardexConfig().letInvoiceWithNegative` al validar límites de stock.
4. **Verificación**: Comprobaciones estáticas (`ruff` y `ty`) exitosas y validación dinámica de escenarios `True` y `False` mediante script en `scratch/test_negative_stock.py`.

## Fecha: 2026-05-22 (Parte 3)
### Objetivo
Persistencia de stock negativo a nivel de Base de Datos (MongoDB) al facturar.

### Resumen de Implementación
1. **Parámetro `allow_negative` en Colección**: Se añadió el parámetro opcional `allow_negative` a los métodos de sustracción `substract_product_account_data` y `bulk_substract_product_account_data` de [product_accounts_collection.py](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/services/mongo_collections/v1/product_accounts_collection.py).
2. **Evadir Filtro Restrictivo**: Si `allow_negative` es `True`, se omiten las cláusulas restrictivas de stock de MongoDB (ej. `$expr` que exige stock disponible >= qty), logrando que la operación `$inc` de decremento decremente a valores negativos sin arrojar `OperationFailure`.
3. **Propagación en Core**: Se modificó `execute_exit` en [inventory_engine.py](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/core/inventory/inventory_engine.py) para aceptar y propagar este parámetro.
4. **Acoplamiento con Facturación**: Se actualizó [process_invoice.py](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/core/invoice_register/process_invoice.py) para pasar `allow_negative=KardexConfig().letInvoiceWithNegative` a `InventoryEngine.execute_exit`.
5. **Verificación**: Comprobación estática (`ruff` y `ty`) y script de integración con DB `scratch/test_db_negative_stock.py`.

## Fecha: 2026-05-22 (Parte 4)
### Objetivo
Agregar la variable de configuración `followTransaction` a `KardexConfig`.

### Resumen de Implementación
1. **Propiedad `followTransaction`**: Se agregó a [kardex_config.py](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/kardex_config.py) la variable de clase `followTransaction: bool = True` por defecto, permitiendo que la lógica del negocio pueda acceder y conmutar el comportamiento del rastreo de transacciones del Kardex.
2. **Verificación**: Se ejecutó `ty check` de forma global con éxito rotundo.

## Fecha: 2026-05-23
### Objetivo
Implementación de endpoint `/byProduct/{product_id}` para obtener facturas asociadas a un producto.

### Resumen de Implementación
1. **Colección (`invoices_collection.py`)**: Implementado `fetch_all_invoices_by_product` utilizando `build_query` y aplicando la condición `{"saleItems.product.id": product_id}` sobre el índice de MongoDB existente `IndexModel([("saleItems.product.id", 1)])`.
2. **DataSource (`invoices_datasource.py`)**: Añadido método de delegación `get_all_invoices_by_product` a nivel de DataSource de facturas.
3. **Repository (`invoices_repository.py`)**: Añadido `get_all_invoices_by_product` que invoca al DataSource y valida/serializa los resultados usando `InvoiceInDb.model_validate`.
4. **Controller (`invoices_controller.py`)**: Añadido `get_invoices_by_product` que serializa los query parameters `InvoiceQueryParams` y encapsula el listado en un objeto `ListResponse`.
5. **Router (`invoices_router.py`)**: Registrado el endpoint `GET /byProduct/{product_id}` utilizando `Depends(InvoiceQueryParams)` para permitir el filtrado avanzado compatible con las búsquedas generales de facturas.
6. **Verificación**: Ejecutado type-checking estático global (`ty check`) con éxito rotundo.

## Fecha: 2026-05-23 (Parte 2)
### Objetivo
Implementación de lógica y endpoint de abonos (`add_to_amount_paid`) para Gastos (`Expenses`).

### Resumen de Implementación
1. **Modelos (`expense_model.py`)**: Se agregó `amountPaid: int = 0` a `BaseExpense` y `amountPaid: int | None = None` a `UpdateExpense`. También se creó la clase `AddToAmountRequest` para tipar las peticiones de abono con los campos `expenseId` y `amountPaid`.
2. **Exportación de Tipos (`__init__.py`)**: Se exportó `AddToAmountRequest` en el barrel de `expenses` para que esté disponible en la capa de la API de FastAPI.
3. **Colección (`expenses_collection.py`)**: Se implementó el método `add_to_amount_paid` mediante un pipeline de agregación atómico que acumula el pago usando `$add` y `$ifNull`, actualizando el estado a `"paid"` si se cubre el total (`amount`), o `"partiallyPaid"` en caso contrario, además de guardar la fecha `paidAt` al completarse el pago.
4. **Capas de Negocio**: Se añadieron las llamadas delegadas correspondientes en `ExpensesDataSource` y `ExpensesRepository`.
5. **FastAPI (Controller y Router)**: Se creó el método en `ExpensesController` y se expuso el endpoint `POST /add-to-amount-paid` en `expenses_router.py`.
6. **Optimización de Índices (Colección)**: Se actualizó `create_indexes` en `expenses_collection.py` para crear los índices en lote mediante una lista de `IndexModel`, añadiendo un índice único sobre `id` y optimizando el ordenamiento en `createdAt` a `-1` (descendente).
7. **Verificación**: Se ejecutó exitosamente un script de prueba de integración `test_expense_payment.py` y se pasaron los chequeos de tipos estáticos globales (`ty check`).

## Fecha: 2026-05-24
### Objetivo
Comparación y evaluación de viabilidad de la rama `lite` frente a `main`.

### Resumen de Revisión
1. **Diferencias Clave**: La rama `lite` hereda todo el historial de `main`, pero deshabilita activamente múltiples rutas de FastAPI (`entry_docs`, `exit_docs`, `expenses`, `suppliers`, `product_stats`, `product_transactions`, `imports`) y elimina servicios no esenciales como Machine Learning (`ml_service.py` y `product_classifier.py`).
2. **Duplicidad y Mantenimiento**: Mantener una rama Git divergente a largo plazo solo para deshabilitar módulos genera una alta carga de mantenimiento, obligando a continuos merges manuales para resolver conflictos.
3. **Recomendación**: Se sugiere eliminar la rama `lite` y controlar la activación de módulos mediante variables de entorno (ej. `LITE_MODE=true`) o flags de configuración en `onion-config.toml`.

## Fecha: 2026-05-25
### Objetivo
Bloqueo de ajuste directo de existencias en el repositorio de cuentas cuando `followTransaction` está activo.

### Resumen de Implementación
1. **Nueva Excepción**: Creación de `DirectStockAdjustmentBlocked` en `kardex_exceptions.py` y exportación en `tools/__init__.py`.
2. **Validación en Repositorio**: Se modificaron `update_product_account_stock_and_cost`, `add_product_account_stock` y `substract_product_account_stock` en `ProductAccountsRepository` para que lancen `DirectStockAdjustmentBlocked` si `KardexConfig().followTransaction` es `True`.
3. **Mapeo Global HTTP**: Se registró la excepción en `app/regis_exception_handlers.py` con el manejador `handle_forbidden` para devolver un código HTTP `403 Forbidden` al cliente.
4. **Imports limpios**: Se reestructuraron todos los imports de la unificación para ubicarse en la parte superior de cada archivo.

## Fecha: 2026-05-31
### Objetivo
Creación e integración del CRUD de Categorías de Gastos (`Expense Categories`) en la arquitectura Onion (FastAPI + paquete de negocio `kardex-business`).

### Resumen de Implementación
1. **Generación con Onion CLI**: Generación de la estructura base del módulo usando `onion crud-mongo expense-category --version 1` bajo entornos UTF-8 para Windows.
2. **Reubicación de Negocio**: Traslado de la capa de negocio (repositorios, modelos, datasource y colección MongoDB) al paquete `kardex-business`. Se eliminaron los duplicados redundantes generados localmente por la CLI en `app/services/`.
3. **Registro e Indexación**: Registro de `ExpenseCategoriesCollection` en el barrel de colecciones e inicialización automática de sus índices únicos en `mongo_indexes.py`.
4. **Estandarización de Tipos**: Ajuste de los modelos Pydantic a camelCase (`createdAt`, `updatedAt`) y fechas en entero (`int` Unix Timestamp). Se configuró el controlador y enrutador de FastAPI para retornar `ListResponse` en la obtención masiva.
5. **Verificación**: Validación estática con `ruff` y `ty check` exitosa a nivel global, y ejecución de pruebas de integración dinámicas directas a MongoDB pasando de forma exitosa.

## Fecha: 2026-06-04
### Objetivo
Migración de los parámetros de consulta (query/filter params) definidos en la capa API (`app/`) hacia el paquete de negocio `kardex-business` para tipado estático y desacoplamiento.

### Resumen de Implementación
1. **Modelos Centralizados**: Creación de las clases de filter params en `packages/kardex-business/src/kardex/repos/v1/common/filter_params/` (e.g. `ClientFilterParams`, `ProductFilterParams`, `InvoiceFilterParams`, `ProductTransactionFilterParams`, `ExecutiveSummaryFilterParams`, `ReceiptFilterParams`, etc.) heredando de una clase base común `BaseFilterParams`.
2. **Tipado de Repositorios**: Actualización de todos los métodos de búsqueda en los repositorios de `kardex-business` para que reciban la correspondiente instancia tipada de filter params, encargándose de desempaquetar las propiedades mediante `**params.model_dump(...)` al llamar a la capa DataSource, garantizando que DataSources y colecciones mantengan sus firmas de `**kwargs`.
3. **Inyección en Controladores y Routers**: Modificación de los controladores y routers de FastAPI en `app/` para inyectar estos filter params mediante `Depends(...)`, logrando deserializar directamente desde la URL.
4. **Remoción de Legacy**: Eliminación definitiva de todos los archivos obsoletos `query_params.py` and `transaction_query_params.py` de la capa API.
5. **Verificación**: Comprobación estática global y tipado exitosos mediante `ruff check` y `ty check` (todos los chequeos aprobados).
6. **Resolución de Importación Circular**: Se detectó una dependencia circular al cargar el barrel `filter_params` debido a la importación de tipos (como `TransactionType`, `DevolutionStatus`, `InvoiceStatus`, `OrderStatus`, `PaymentMethod`) desde los modelos de repositorios. Al ser tipos `Literal` puros (alias de strings), se redefinieron localmente en cada archivo de filter_params, eliminando cualquier importación externa de la capa de repositorios y convirtiendo a `common/filter_params` en un paquete hoja sin dependencias circulares. La importación de inicio del servidor con `import app.main` funciona perfectamente ahora.

## Fecha: 2026-06-06
### Objetivo
Explicación de flujo del endpoint `search_product_in_branch` e implementación del nuevo endpoint por lote de IDs en la sucursal.

### Resumen de Revisión e Implementación
1. **Flujo de Capas**: Se revisaron todas las capas que componen el endpoint `GET /branch/{branch_id}/search/{text_query}`.
2. **Implementación de Consulta por lote de IDs (`GET_PRODUCTS_BY_IDS`)**:
   - **Modelo (`product_model.py`)**: Se creó y exportó la clase request `GetProductsInBranchRequest` que encapsula `productIds: list[str]`.
   - **Router (`products_router.py`)**: Se registró el endpoint `POST /branch/{branch_id}/by-ids` que recibe la lista de IDs en el body.
   - **Controller (`products_controller.py`)**: Se agregó `get_products_in_branch_by_ids` que llama al repositorio y retorna los elementos mapeados en un `ListResponse`.
   - **Repository (`products_repository.py`)**: Invoca la fuente de datos y valida cada diccionario resultante con `ProductInDbInBranch.model_validate`.
   - **DataSource (`products_datasource.py`)**: Delega la búsqueda hacia la colección.
   - **Collection (`products_collection.py`)**: Se implementó `fetch_products_in_branch_by_ids` ejecutando una agregación con `$match` usando `{"id": {"$in": product_ids}, "isDeleted": False}` y haciendo `$lookup` con `$unwind` de `ProductAccounts` y `ProductSaleProfiles` para la sucursal especificada.
3. **Verificación**: Tipado y consistencia estática aprobados por `ty check`.

## Fecha: 2026-06-07
### Objetivo
Code Review y optimización del flujo transaccional de categorías de gastos (`expense_categories`).

### Resumen de Revisión y Optimización
1. **Detección de Bug**: Se identificó un bug donde al renombrar una categoría de gastos, los gastos existentes no se actualizaban debido a que se buscaba por el nombre nuevo en lugar del anterior.
2. **Implementación Transaccional**:
   - Se modificó la colección de categorías para soportar lectura con sesión de MongoDB (`session`).
   - Se actualizó el DataSource para consultar el `old_name` en la base de datos antes de aplicar el cambio.
   - Se añadió un condicional para actualizar la colección de gastos (`Expenses`) únicamente si el nombre sufrió una modificación real (`old_name != new_name`).
3. **Verificación**: Todo el tipado estático pasó de forma exitosa mediante `ty check`.

## Fecha: 2026-06-07 (Parte 2)
### Objetivo
Integración de gastos registrados y pagados (`expensesTotal` y `expensesPaid`) únicamente en los Resúmenes Ejecutivos (semanales, mensuales y anuales) y notificaciones de Telegram.

### Resumen de Implementación
1. **Modelos Modificados**: Se agregaron los campos opcionales `expensesTotal` y `expensesPaid` (inicializados en `0`) en `BaseExecutiveSummary` de `executive_summary_model.py`.
2. **Consulta por Agregación**: Se implementó el método `get_expenses_summary_in_range` en `ExpensesCollection` de `expenses_collection.py` que calcula:
   - `expensesTotal` como la suma de `amount` de todos los gastos activos y no eliminados del rango del periodo.
   - `expensesPaid` como la suma de `amount` únicamente de los gastos que tienen `status == "paid"`.
3. **Poblado en Schedulers**: Se modificó `daily_report_maker.py` (`WeeklyReportMaker`, `MonthlyReportMaker`, `YearlyReportMaker`) para invocar el resumen de gastos a través de `ReportManager` y poblar el objeto `CreateExecutiveSummary`.
4. **Notificaciones de Telegram**: Se modificó `app_notifier.py` (`notify_executive_report`) para desglosar la sección `💸 EGRESOS POR GASTOS 💸` detallando Gastos Totales, Pagados y el saldo Pendiente (Por Pagar).
5. **Verificación**: Se creó y ejecutó con éxito un script de integración `scratch/test_report_expenses.py`, validando el correcto funcionamiento con MongoDB y los cálculos del periodo. Las pruebas estáticas con `ty check` y `ruff` pasaron exitosamente.
6. **Migración de Roles y Permisos**: Se implementó la lógica en `update_default_roles` dentro de `create_default_roles.py` para iterar de manera incremental sobre los roles existentes en MongoDB y añadirles cualquier permiso nuevo del código (como `"expenses"`) sin sobreescribir configuraciones personalizadas preexistentes.
7. **Categorías de Gastos Predeterminadas**: Se creó el archivo `create_default_expense_categories.py` en `default_values` e integración en el flujo de inicialización de FastAPI (`services_initializer.py`) para registrar de forma idempotente las categorías de gastos más comunes (como Electricidad, Agua, Impuestos, Renta, etc.), además de 9 categorías sugeridas adicionales para dar robustez corporativa al sistema.

## Fecha: 2026-06-08
### Objetivo
Creación de la guía unificada de arquitectura y estilo Onion Fullstack.

### Resumen de Sesión
1. **Creación de Guía**: Se generó el archivo `ONION_FULLSTACK_STYLE_GUIDE.md` en la raíz del repositorio.
2. **Consolidación de Estándares**:
   - Backend: flujo de capas, transaccionalidad atómica y manejo desacoplado de excepciones de negocio.
   - Frontend: separación de Cubits de lectura y escritura, enfoque estándar de sincronización y enfoque reactivo con `ReactiveRepository`.
   - Onion CLI: documentación de comandos clave y pasos manuales indispensables de ajuste.

## Fecha: 2026-06-12
### Objetivo
Explicación detallada de la migración del driver de base de datos a PyMongo Async (`AsyncMongoClient`) y el manejo de transacciones.

### Resumen de Sesión
1. **Investigación de Deprecación**: Se validó el estado de deprecación de `Motor` (EOL en mayo de 2026) en favor del nuevo soporte asíncrono nativo introducido oficialmente en `pymongo` (GA desde v4.13).
2. **Comparativa de Transacciones**:
   - Se analizó la sintaxis clásica de transacciones basada en el Driver Motor frente a la nueva API asíncrona de `pymongo`.
   - Se evaluó el uso de la API de Callback (`with_transaction`) que provee lógica robusta de reintento automático para errores de tipo `TransientTransactionError`.
   - Se introdujo el concepto de `AsyncClientSession.bind()` (incorporado en `pymongo>=4.17.0`, la versión actual del proyecto), el cual elimina la necesidad de pasar explícitamente el parámetro `session=session` a cada operación CRUD individual dentro de un bloque de código.

## Fecha: 2026-06-12 (Parte 2)
### Objetivo
Creación e integración de la excepción `MongoMigrationException`, su aplicación en la migración asíncrona de MongoDB y unificación de transacciones.

### Resumen de Sesión
1. **Definición de Excepción**: Se añadió `MongoMigrationException` heredando de `KardexException` en `kardex_exceptions.py` y se exportó en el barrel file de herramientas de negocio.
2. **Control de Errores en Upserts (`find_one_and_update`)**:
   - Se identificó que con la migración, los métodos `find_one_and_update` que retornan documentos tras realizar un upsert o una modificación atómica crítica (`ReturnDocument.AFTER`) podían devolver de forma imprevista `None` según el tipado estático del driver.
   - Se inyectó control con `MongoMigrationException` en los métodos de `AccountBalancesCollection`, `ClientsCollection`, `CountersCollection` y `ProductAccountsCollection`. Si el resultado de la operación es `None`, se lanza la excepción, garantizando firmas de retorno estrictas `dict[str, Any]` (sin el tipo opcional `| None`).
3. **Corrección de Await en Agregaciones**: Se restauraron y agregaron los keywords `await` faltantes en las llamadas a `collection.aggregate` dentro de `ProductAccountsCollection` (`get_product_account_with_product_data`, `get_all_product_accounts_with_product` y `get_total_current_stock`), solucionando los errores de tipo `CoroutineType` en el typechecker.
4. **Unificación de Transacciones**:
   - Se refactorizaron todas las transacciones del proyecto para seguir el patrón correcto del driver PyMongo Async en todo el codebase:
     ```python
     async with mongo_client.start_session() as session:
         async with await session.start_transaction():
     ```
     en lugar de colocar el `await` en el `start_session()`.
   - Se aplicó esta corrección en 18 módulos del core y del negocio, así como en los scripts del playground.
5. **Verificación de Tipado Estático y Runtime (¡Éxito Total!)**:
   - Se resolvió una discrepancia en el script `auto_code.py` agregando una aserción para asegurar que `current_counter` no sea `None`.
   - Tras corregir los bloques de transacciones, se ejecutó `ty check` de forma global obteniendo un **"All checks passed!"** rotundo, eliminando por completo todas las advertencias/diagnósticos remanentes. El sistema de tipos está 100% limpio y validado tanto estática como dinámicamente.

## Fecha: 2026-06-20
### Objetivo
Optimización de relevancia y ordenamiento de mayor a menor coincidencia en las consultas de búsqueda de productos de MongoDB (`ProductsCollection`).

### Resumen de Sesión
1. **Análisis Comparativo**: Se identificó que las búsquedas de productos no utilizaban la lógica de sanitización ni priorizaban las coincidencias por prefijo en nombre y código como se hacía en clientes con `positionBoost` y `finalScore`.
2. **Implementación de Position Boost**:
   - Se modificaron `search_product_by_text`, `searchProductWithAccount` y `searchProductInBranch` en `ProductsCollection` para usar un pipeline de agregación.
   - Se añadió sanitización de la query mediante `re.escape(text_query)`.
   - Se inyectaron boosts de relevancia (`nameBoost` y `codeBoost` con valor `100` si coinciden al inicio con el regex `^`).
3. **Búsqueda por Código de Barras Parcial**: Se introdujo una condición `$or` en el `$match` inicial de los buscadores para evaluar la consulta tanto en la búsqueda de texto `$text` tradicional de MongoDB como en el prefijo del campo `code` vía regex. Esto solventa la limitación de MongoDB donde consultas parciales de códigos no devolvían ningún resultado.
4. **Optimización en Sucursales**: Se trasladaron las etapas `$sort` por `finalScore` y `$limit` al final del pipeline de agregación en `searchProductInBranch`, evitando la pérdida silente de resultados provocada por el `$unwind` de registros no existentes en la sucursal sobre un conjunto limitado previamente.
5. **Verificación Estática y Dinámica**:
   - Se validó el correcto funcionamiento y ordenamiento mediante el script de integración `scratch/test_product_search_boost.py`.
   - Se corrieron los chequeos de calidad estáticos (`ruff check` y `ty check`) para el archivo modificado, superando todos los análisis sin advertencias ni errores.

## Fecha: 2026-06-27
### Objetivo
Code Review de la variable de entorno `LET_NEGATIVE` y el comportamiento de `letInvoiceWithNegative`.

### Resumen de Revisión
1. **Prioridad de `LET_NEGATIVE`**: Se verificó en `app/app_lifespan.py` que si la variable de entorno `LET_NEGATIVE` existe (no es `None`), su valor booleano (`true`/`false`) tiene la última palabra y sobrescribe el valor configurado automáticamente por `is_lite`.
2. **Comportamiento de `letInvoiceWithNegative`**: Se rastreó su uso a través de `inventory_batch_transformer.py` y `process_invoice.py` (para facturas directas y facturas anónimas). Cuando está habilitado, permite omitir la excepción `InsufficientBalanceError` en memoria durante salidas de tipo `"invoice"` y pasa `allow_negative=True` a `InventoryEngine.execute_exit`, lo que a su vez previene la restricción de stock disponible en MongoDB en `bulk_substract_product_account_data`.

## Fecha: 2026-07-04
### Objetivo
Discusión y análisis de diseño lógico para el manejo de variaciones de productos y presentaciones múltiples.

### Resumen de Discusión
1. **Alternativa A (Productos Hijos Independientes)**:
   - Se evaluó el uso de un campo opcional `variation: ProductVariation | None` en [BaseProduct](file:///c:/Users/sytru/Developer/Projects/kardex_app/kardex-server/packages/kardex-business/src/kardex/repos/v1/products/models/product_model.py#L7-L17) que apunta a un `parentId` y define un `conversionFactor`.
   - Se acordó que el stock físico residirá exclusivamente en el Padre para evitar redundancia y desincronización de datos.
   - Las agregaciones de MongoDB calcularán dinámicamente el stock y el costo promedio de las variaciones en tiempo de consulta.
   - El motor de inventario interceptará transacciones sobre productos hijos y redirigirá la afectación de stock físico al documento del padre en base al factor de conversión.
2. **Alternativa B (Arreglo de Presentaciones en el Padre)**:
   - Se analizó la viabilidad de agregar un arreglo de presentaciones directamente al producto padre. 
   - Aunque simplificaría el motor de inventario, se descartó debido a que añade alta complejidad a la UI (selección de presentación al vender) y a la asignación de perfiles de precios independientes por sucursal (`ProductSaleProfiles`).
3. **Estado**: Discusión teórica completada. Decisión en espera de definición final por el usuario debido a la gran escala de impacto en el sistema.

## Fecha: 2026-07-21
### Objetivo
Auditoría exhaustiva de código buscando posibles bugs, condiciones de carrera, errores de cálculo en costos o stock, inconsistencias en transacciones de MongoDB y casos borde en todo el core de inventario (`packages/kardex-business/src/kardex/core`).

### Resumen de Revisión
1. **Detección de Bugs Críticos**:
   - **`prepare_exit` / Kardex Result Stock**: Para documentos de salida con ítems duplicados del mismo producto, `new_tx.resultStock` muta el objeto en memoria en pasos intermedios irreales y genera transacciones redundantes no consolidadas.
   - **Devoluciones de Clientes (`process_devolution.py`)**: `process_devolution` promete acreditar la cuenta del cliente en la documentación/comentarios pero NO invoca `ClientFinanceEngine.process_movement`, dejando la deuda del cliente intacta tras una devolución. Además, no inicializa `ProductSaleProfile` si el producto devuelto no tenía cuenta en la sucursal.
   - **Despacho de Pedidos Facturados (`process_invoice.py`)**: Cuando `is_order_fulfillment=True`, se usa `bulk_dispatch_promise_stock` que exige estrictamente `promiseStock >= qty`, fallando si hay desajuste previo aun si `letInvoiceWithNegative=True`. No usa el motor unificado `InventoryEngine.execute_exit`.
   - **Cancelación de Pedidos (`cancel_order.py`)**: `bulk_substract_from_promise_stock` recibe tuplas sin consolidar. Si un producto aparece en 2 ítems del pedido, el segundo `UpdateOne` falla al exigir `promiseStock >= qty` individual tras la primera resta parcial.
   - **Mapeo y Enmascaramiento de Excepciones**: En varios managers (`ProductLedgerManager`, `AdjustLedgerManager`, `InvoiceRegister`) se capturan las excepciones de negocio (`InsufficientBalanceError`) para relanzar copias genéricas sin los atributos de contexto (`product_id`, `product_name`), o se capturan todos los `OperationFailure` reintentando errores ajenos a conflictos de escritura (código 112).
   - **Bloqueo Global de Mutex**: `AdjustLedgerManager` y `InvoiceRegister` usan `asyncio.Lock()` globales en memoria que bloquean operaciones concurrentes entre distintas sucursales y lanzan `asyncio.TimeoutError` sin capturar.

## Fecha: 2026-08-04
### Objetivo
Eliminación de la dependencia `onnxruntime` del backend `kardex-server` y reubicación del modelo `product_classifier.onnx` a la carpeta `ml_pending/` en la raíz del proyecto para su futura integración en Flutter.

### Resumen de Implementación
1. **Carpeta `ml_pending/`**: Se creó e integró la carpeta directamente en la raíz contenedora del monorepo (`kardex_app/ml_pending/`), compartida por `kardex-server` y `kardex_app_front`, conteniendo el modelo `product_classifier.onnx` junto a un `README.md` explicativo con las pautas para su posterior integración On-Device ML en Flutter. Se eliminó la carpeta `app/assets/` del servidor.
2. **Dependencias del Servidor**: Se eliminó `"onnxruntime>=1.26.0"` de `pyproject.toml` y se ejecutó `uv sync`, desinstalando con éxito `onnxruntime`, `numpy`, `protobuf` y `flatbuffers`, reduciendo significativamente el tamaño del proyecto y el uso de memoria RAM en **Railway**.
3. **Limpieza de Servicios**: Se eliminó `app/services/ml_service.py` y la subcarpeta `app/core/ml/`. Se removieron las importaciones e inicializaciones de `ProductClassifierService` y `ProductClassifier` en `app/services/__init__.py`, `app/core/services_initializer.py` y `app/core/__init__.py`.
4. **Endpoint de Estadísticas**: Se actualizó `estimate_product_stats` en `product_stats_controller.py` para calcular el procesamiento de estadísticas de transacciones y asignar un nivel de estimación por defecto `0` (que mapea a la etiqueta `"-"`), manteniendo la compatibilidad con clientes existentes sin arrojar errores `501`.
5. **Verificación Estática**: Se ejecutaron con éxito las verificaciones pre-commit requeridas (`ruff check` y `ty check`), pasando todos los chequeos sin errores ni advertencias.

## Fecha: 2026-08-16
### Objetivo
Soporte de filtro por rango de fechas en el listado paginado de órdenes/cotizaciones para el nuevo módulo frontend "Buscador de Cotizaciones/Órdenes".

### Resumen de Implementación
1. **Cambio mínimo en `orders_collection.py`**: En `fetch_paginated_orders` se capturan ahora los parámetros `startDate`/`endDate` del `**kwargs` y, si ambos están presentes, se agrega al query de MongoDB el filtro `query["createdAt"] = {"$gte": start_date, "$lte": end_date}`. Se replicó el mismo patrón que ya usaba `fetch_products_in_orders`.
2. **Sin cambios en capas superiores**: El repositorio, controller, datasource y filtros (`OrderFilterParams`) ya propagaban `startDate`/`endDate` de forma natural; la colección era la única capa que los ignoraba.
3. **Verificación Estática**: `ruff check` y `ty check` pasaron sin errores.

## Fecha: 2026-11-08
### Objetivo
Endurecimiento de los endpoints de importaciones CSV y soporte del contrato de sucursal para el nuevo módulo frontend de importaciones.

### Resumen de Implementación
1. **Router de importaciones**: Se agregó `Depends(auth_middleware)` a las cuatro rutas y una dependencia compartida `get_branch_id` que acepta los headers `X-Branch` y `branch-id`. Se añadió el modelo `ImportResponse` con `status`, `message` e `importedCount`.
2. **Parser CSV robusto**: `imports_controller.py` ahora valida extensión, tamaño máximo (10 MB), codificación UTF-8 con BOM, delimitador `,` o `;`, columnas obligatorias, montos decimales a centavos, cantidades enteras, booleanos y `tags` (lista JSON o valores separados por `;`). Los errores devuelven `400` con número de fila y campo.
3. **Inventario inicial**: Se valida que no exista previamente el documento de inventario inicial por sucursal y se cambió el `id` del documento de `0000` a `0000-{branchId}` para evitar colisiones entre sucursales.
4. **ProductImport**: Se agregó un validador de `tags` que tolera cadenas vacías, listas JSON y valores separados por `;`. También se agregó soporte para el cuarto precio (`price4`), aplicado en `salePrice4` durante la importación.
5. **Verificación**: `ruff check`, `ty check`, importación de `app.main` y pruebas del parser con BOM, `;`, campos vacíos y columnas faltantes pasaron correctamente.

## Fecha: 2026-11-08
### Objetivo
Agregar la moneda global configurable al módulo `app_settings`.

### Resumen de Implementación
1. **Modelo de configuración**: Se agregó `currency` a `BaseAppSetting` con tipo `Literal["NIO", "USD", "HNL", "GTQ", "CRC", "COP", "MXN", "EUR"]` y valor por defecto `"NIO"`. `UpdateAppSetting` acepta el campo como opcional para PATCH parcial.
2. **Retrocompatibilidad**: Los documentos existentes de MongoDB sin el campo se validan con `NIO` por defecto, sin requerir migración.
3. **Documentación**: Se actualizó `wiki/modules/app_settings.md` con el nuevo campo y su propósito visual.
4. **Verificación**: `ruff check` y `ty check` pasaron sin errores.

## Fecha: 2026-11-08
### Objetivo
Agregar la moneda secundaria informativa y su tasa de cambio al módulo `app_settings`.

### Resumen de Implementación
1. **Modelo de configuración**: Se agregó `secondaryCurrency` con tipo `CurrencyCode` y valor por defecto `"USD"`, y `exchangeRate` como `float` con valor por defecto `0.0` y validación `ge=0`. `UpdateAppSetting` acepta ambos como opcionales para PATCH parcial.
2. **Retrocompatibilidad**: Los documentos existentes sin estos campos se validan automáticamente con `USD` y `0.0`, sin migración.
3. **Alcance informativo**: La tasa representa cuántas unidades de `currency` equivalen a 1 unidad de `secondaryCurrency`. No se usa para convertir montos ni modificar precios, tickets o reportes.
4. **Documentación**: Se actualizó `wiki/modules/app_settings.md` con ambos campos.
5. **Verificación**: `ruff check`, `ty check` e importación de `app.main` sin errores.

## Fecha: 2026-11-08
### Objetivo
Habilitar la visualización del total de facturas en la moneda secundaria.

### Resumen de Implementación
1. **Modelo de configuración**: Se agregó `showInvoiceTotalInSecondaryCurrency` como `bool` con valor por defecto `False`. `UpdateAppSetting` lo acepta como opcional para PATCH parcial.
2. **Retrocompatibilidad**: Los documentos existentes sin el campo se validan automáticamente con `False`, sin migración.
3. **Alcance**: El campo solo habilita la línea informativa en el visor, ticket térmico y PDF A4 de facturas. No altera montos, pagos, cuentas por cobrar ni inventario.
4. **Documentación**: Se actualizó `wiki/modules/app_settings.md` con el nuevo campo.
5. **Verificación**: `ruff check`, `ty check` e importación de `app.main` sin errores.

## Fecha: 2026-11-08
### Objetivo
Estandarizar la numeración de facturas generadas por saldos iniciales usando `CounterManager`.

### Resumen de Implementación
1. **Alta de cliente con saldo**: `process_create_client_with_balance` ahora obtiene el folio con `CounterManager().next_invoice_number(session)`, en lugar de reutilizar el número de cliente.
2. **Saldo inicial individual**: `create_initial_balance` usa el contador de facturas en lugar del `id` del cliente para el `docNumber`.
3. **Saldo inicial masivo**: `_execute_multiple_initial_balance` dejó de generar folios largos con timestamp y número aleatorio; ahora usa `next_invoice_number(session)` dentro de la misma transacción.
4. **Integridad del movimiento**: El `document_id` del movimiento financiero ahora coincide con el `id` UUID real de la factura creada (antes apuntaba al folio temporal en el flujo masivo).
5. **Verificación**: `ruff check` y `ty check` pasaron sin errores.

## Escalas de Unidades con Fracciones Comerciales (Noviembre 2026)
### Objetivo
Reemplazar las escalas por defecto basadas en gramo/mililitro/centímetro por micro-escalas comerciales con `scaleType`.

### Resumen de Implementación
1. **Modelo**: `BaseUnitScale.scaleType` (`weight`, `volume`, `length`, `pack`, `fractionPack`, `custom`), también en `CreateUnitScale`, `UpdateUnitScale` y `UnitScaleInDb`. Los documentos viejos se leen como `custom`.
2. **Semillas**: `Libra`, `Litro` y `Metro` con base cuarto; `fractionPack` para Caja x10/x12/x20/x24/x30/x50/x60/x100 y Docena. `pack` y `time` no se siembran por ahora.
3. **Limpieza**: se eliminan las semillas viejas solo si coinciden nombre y unidad base (`Peso`/`Gramo`, `Volumen`/`Mililitro`, `Longitud`/`Centímetro`, `Tiempo`/`Segundo`), para no borrar escalas personalizadas.
4. **Documentación**: `wiki/modules/unit_scales.md` actualizado con `fractionPack`, `pack`, reglas de fracción y precios.
5. **Verificación**: `ruff check` y `ty check` pasaron sin errores; se confirmaron 12 escalas semilla con sus factores e índices.

## Decisiones P0 de Unidades, Notas de Crédito y Devoluciones (Noviembre 2026)
- Se cerró el alcance **P0 = C3 + C7**. Las **bonificaciones** quedan diferidas por decisión de negocio (la app aún no las muestra/explota visualmente) y las **devoluciones directas** quedan deprecadas, reemplazadas por notas de crédito.
- **C3 (backend):** solo notas de crédito; líneas identificadas por `invoiceItemIndex`; tope acumulado por línea/factura; devolución parcial permitida; rechazo de cantidades no múltiplas del `conversionFactor`; `floor` en cantidad y dinero; el backend recalcula `amount` desde las líneas; `idempotencyKey`; sin lock por factura (riesgo residual aceptado).
- **C7 (contrato frontend):** la unidad libre guarda el texto visible completo; `validator` desde el controlador; sincronización al guardar; el placeholder `Unidad Base` no se persiste; confirmación única.
- **P1** (cantidades/display/búsqueda rápida/transferencias) quedó implementado en la fase posterior (ver entrada siguiente); la revalidación de stock al cobrar no se cambió. **P2** (semillas, PATCH null, precio 0, etiquetas, N=2/4, `showButtons`) queda pendiente.
- **Producción:** la maneja el usuario; no se agrega migración ni guard de producción.
- Sesión de solo documentación: no se modificó código ni tests.

## P1 de Unidades: Metadata, Display, Búsqueda Rápida y Transferencias (Noviembre 2026)
### Objetivo
Documentar la implementación P1 de cantidades, presentación, búsqueda rápida y borradores de transferencia, con foco en el contrato backend.

### Resumen de Implementación
1. **Metadata backend:** `SaleItem` acepta `selectedUnitName`, `standardUnitName` y `standardUnitFactor`; `EntryItem`, `ExitItem` y `TransferItem` aceptan `standardUnitName`/`standardUnitFactor` (y `TransferItem` también `selectedUnitName`). Todos son opcionales y retrocompatibles; no requieren migración.
2. **Display:** la regla de presentación vive en el frontend (`UnitDisplayFormatter`): la unidad superior solo se usa si la cantidad base es divisible por su factor; si no, se muestra en la unidad estándar (ej. `1.5 Quintal → 150 Libra`). El backend sigue guardando cantidades y dinero como `int`.
3. **Búsqueda rápida (frontend-only):** no inserta ítems con cantidad base `0`; con stock `0` y `restrictStock` no inserta; sin `restrictStock` permite cantidad positiva y el backend decide.
4. **Borradores de transferencia (frontend-only):** `v3` guarda `baseUnitName`, `standardUnitName`, `standardUnitFactor`, `selectedUnitIndex`, `conversionFactor` y `selectedUnitName` por fila. `v2` reconvierte cantidad/costo con el factor guardado; `v1` o base cambiada infiere `defaultUnitIndex`, marca `needsUnitReview` y permite continuar con advertencia.
5. **Stock:** la política no cambió; el backend sigue decidiendo con `LET_NEGATIVE`/LITE.
6. **Verificación:** `ruff check` y `ty check` OK; `pytest` **14/14**; `git diff --check` OK. En frontend, `flutter analyze` limpio y `flutter test` **83/83**.

### Limitaciones Residuales
- Las tablas/list views de inventario y transferencia (frontend) guardan cantidad display `int`; no admiten fracciones en unidad estándar.
- Con `defaultUnitIndex = 0`, la regla considera “superiores” a todas las unidades extra; revisar en escalas personalizadas.
- Los documentos viejos sin metadata conservan el fallback decimal en la unidad seleccionada.
- No se ejecutó hot reload ni prueba manual de UI.
- **No hay commit.**

## Renombres de Fracciones y Contrato de Costos (Noviembre 2026)
### Objetivo
Alinear las semillas de unidades con los nombres `1/4 ...`/`1/2 ...` y documentar la presentación de costos base vs unidad seleccionada.

### Resumen
1. **Semillas:** `create_default_unit_scales.py` usa `1/4 Libra`, `1/4 Litro`, `1/4 Metro`, `1/4 Caja xN (M u)`, `1/2 Caja xN (M u)`, `1/4 Docena (3 u)` y `1/2 Docena (6 u)`.
2. **Sin cambios de contrato:** factores, `defaultUnitIndex`, cantidades (`int`) y dinero (`int`) no cambian.
3. **Base de datos:** si ya existen escalas con los nombres viejos, `create_unit_scale_if_absent` no las renombra; hay que recrearlas o migrarlas. Con BD vacía, el reinicio crea los nombres nuevos.
4. **Presentación:** el frontend muestra la fila base primero en la comparación de costos (`UnitCostComparison`) y ya no muestra el factor crudo en las etiquetas de unidad.
5. **Verificación:** `ruff check` y `ty check` OK; `pytest` **14/14**; sin commit.


## Fecha: 2026-11-10
### Objetivo
Agregar la imagen corporativa global (`companyLogoUrl`) a `AppSettings` para uso estético en el frontend.

### Resumen
1. **Modelo:** `BaseAppSetting` y `UpdateAppSetting` incluyen `companyLogoUrl: str | None = None`; los documentos existentes son retrocompatibles sin migración.
2. **Persistencia:** el PATCH parcial existente guarda la URL y refresca la caché de `AppSettingsTool`; no se modificaron repositorios, datasources ni controladores.
3. **Frontend:** `AppSettingsScreen` sube JPG/PNG con `ImageUploader` y guarda la URL al instante; el home, el Panel Administrativo y el selector multi-sucursal consumen el logo mediante `CompanyLogo`.
4. **Verificación:** `ruff check` y `ty check` OK; `flutter analyze` limpio y test de serialización aprobado.
5. **No hay commit.**

## Fecha: 2026-11-10 (Parte 2)
### Objetivo
Agregar totales y desglose por tipo de gasto (`expenses`) al endpoint `GET /api/v1/reports/total-results-by-date-range`, de forma retrocompatible.

### Resumen de Implementación
1. **Modelos:** `ExpenseTypeTotal` y `ExpenseTotals` en `repos/v1/expenses/models/expense_totals_model.py`, exportados desde el paquete de gastos.
2. **Agregado Mongo:** `ExpensesCollection.get_expenses_totals_in_range` filtra por `date` (no `createdAt`), `branchId`, `isDeleted=False`, `isActive=True` y opcionalmente `createdBy.id`; agrupa por `type` con `total`, `paid` (solo `status == "paid"` sobre `amount`) y `count`, y calcula `pending = total - paid`.
3. **Capas:** datasource y repository delegan/validan el resultado como `ExpenseTotals`; el controller lo inyecta en `TotalsResult` con manejo de errores no fatal (`logger.exception` + `expenses=None`).
4. **Índice:** se agregó `IndexModel([("branchId", 1), ("date", -1)])` a `ExpensesCollection.create_indexes()` sin eliminar los existentes.
5. **Verificación:** `ruff check` y `ty check` OK; sin cambios en el router de reportes, `/expenses` ni `get_expenses_summary_in_range`. No hay commit.

## Fecha: 2026-11-10 (Parte 3)
### Objetivo
Implementar el backend de `AdjustmentRequest`: solicitudes de conteo fisico con flujo de aprobacion y aplicacion atomica de ajustes de inventario.

### Resumen de Implementacion
1. **Generacion CLI:** `onion repo-mongo adjustment_request --version 1 --output-dir packages/kardex-business/src/kardex` y `onion router adjustment_request --version 1 --output-dir app`; se elimino el `kardex/config/onion-config.toml` generado y se registro `AdjustmentRequests` en `app/config/onion-config.toml`.
2. **Modelos:** `BaseAdjustmentRequest`, `CreateAdjustmentRequest`, `UpdateAdjustmentRequest`, `AdjustmentRequestInDb`, `AdjustmentRequestItem`, `CreateAdjustmentRequestItem`, `ApproveAdjustmentRequest` y `CancelAdjustmentRequest` con timestamps Unix ms, `isDeleted` y estado `pending|approved|cancelled`.
3. **Snapshot de inventario:** create/update recalculan `systemStock`, `difference`, `subtotal`, `entryTotal` y `exitTotal` desde `ProductAccounts`; nunca confian en valores del cliente.
4. **Aprobacion:** `AdjustmentRequestManager.approve` valida estado pendiente, autoria distinta al aprobador y ejecuta `process_adjustment_request` en una sola transaccion Mongo con mutex compartido y reintentos para el codigo 112. Genera `AdjustExit` y/o `AdjustEntry` segun el signo de la diferencia almacenada.
5. **Inmutabilidad y cancelacion:** update/delete/cancel solo operan sobre solicitudes pendientes; cancelar no altera stock.
6. **API:** router `/adjustment-requests` con CRUD, `approve` y `cancel`; listado con `ListResponse(count, data)` y notificaciones Telegram por cada documento generado.
7. **Verificacion:** `ruff check` y `ty check` OK; pruebas de humo de repositorio y manager con dobles en memoria. No hay commit.

## Fecha: 2026-11-10 (Parte 4)
### Objetivo
Refactorizar `process_adjustment_request` al patron Pipeline-Steps, con contexto compartido, pasos independientes y resultado final tipado.

### Resumen de Implementacion
1. **Base generica:** `pipeline/base.py` define `PipelineStep`, `Pipeline`, `PipelineResult` y `should_execute` para omitir pasos sin trabajo.
2. **Contexto:** `AdjustmentRequestContext` concentra request, aprobador, sesion, sucursal, items separados, cuentas, lotes, documentos y resultado final.
3. **Steps:** se separaron validacion, split de items, carga de sucursal/productos/cuentas, preparacion/ejecucion/persistencia de salida, preparacion/ejecucion/persistencia de entrada, aprobacion y construccion del resultado.
4. **Orquestador:** `process_adjustment_request.py` quedo reducido a abrir la transaccion Mongo, ejecutar el pipeline y devolver `context.result.request`; la transaccion y el control de concurrencia siguen fuera de los steps.
5. **Inyeccion:** cada step recibe colecciones/repositorios por constructor; el builder arma el pipeline con los singletons del proyecto.
6. **Tests:** `test/test_adjustment_request_pipeline.py` cubre orden/skip del pipeline, split de items, validaciones de estado/autoaprobacion y construccion del resultado.
7. **Verificacion:** `ruff check`, `ty check` y `pytest` OK. No hay cambios de API, manager, frontend ni comportamiento funcional. No hay commit.

## Fecha: 2026-11-11
### Objetivo
Restringir la aprobación de `AdjustmentRequest` a los roles `Supervisor` y `Admin`, permitiendo la autoaprobación únicamente al rol `Admin`.

### Resumen de Implementacion
1. **Manager:** `AdjustmentRequestManager` recibe `UsersRepository`, resuelve el aprobador por `approvedBy.id`, rechaza usuarios inexistentes/inactivos (`APPROVER_NOT_FOUND`) y valida el rol (`APPROVAL_REQUIRES_SUPERVISOR_OR_ADMIN`).
2. **Autoaprobación:** se mantiene `SELF_APPROVAL_NOT_ALLOWED` para Supervisores y Operadores; el rol `Admin` puede aprobar su propia solicitud.
3. **Pipeline:** `AdjustmentRequestContext` incorpora `approver_role`; `ValidateRequestStep` aplica la misma regla dentro de la transacción.
4. **Creación:** sin cambios; las solicitudes creadas por un Admin siguen guardándose como `pending` hasta su aprobación explícita.
5. **Tests:** se actualizó `test/test_adjustment_request_pipeline.py` con casos de Operador, Supervisor y Admin (10 pruebas).
6. **Verificación:** `ruff check`, `ty check` y `pytest test/test_adjustment_request_pipeline.py` OK. No hay commit.

## Fecha: 2026-11-11 (Parte 2)
### Objetivo
Guardar como snapshot la imagen del producto en cada ítem de `AdjustmentRequest` para mostrarla en el formulario y detalle del frontend.

### Resumen de Implementacion
1. **Modelo:** `AdjustmentRequestItem` agrega `image: str = ""`; los documentos históricos sin el campo se validan con cadena vacía.
2. **Repositorio:** `_build_items` indexa los productos consultados por ID y asigna `image=product.image` al construir cada ítem, sin confiar en el payload del cliente.
3. **Compatibilidad:** el campo es aditivo; creación, edición, aprobación y cancelación conservan el comportamiento actual.
4. **Tests:** `test/test_adjustment_request_item_image.py` cubre serialización y compatibilidad con documentos antiguos.
5. **Verificación:** `ruff check`, `ty check` y `pytest` OK. No hay migraciones de Mongo ni cambios de API obligatorios.

## Fecha: 2026-11-13
### Objetivo
Convertir `kardex-server` a multi-tenant (database-per-tenant) con tenant obligatorio en toda la rama `lite-multi-tenant`, implementando las fases 0 a 4 de `MULTI_TENANT_LITE_BRANCH.md`.

### Resumen de Implementacion
1. **Contexto obligatorio:** `app_middleware/depends/multi_tenant.py` (renombrado desde `multi-tenant.py`) exige `X-Servin` o `x-tenant-nickname`, valida `^[a-z0-9][a-z0-9_-]{2,48}$`, rechaza `admin/local/config/kardexcontrol`, normaliza `.strip().lower()` y publica `kardexCtx` en request scope con `yield` + `reset`. Se cablea como dependencia de `router_v1`, por lo que `/api/v1/*` sin header responde 400 sin fallback.
2. **Resolucion de DB:** `MongoService.get_collection` y `BaseMongoCollection._collection` resuelven solo por contexto o nickname explicito y lanzan `TenantContextMissingError` (mapeada a 500). Se elimino el uso de `DB_NAME` en runtime. `BaseMongoCollection` separa instancia por defecto (`nickname=""`) de instancias explicitas por tenant.
3. **Auth:** login y `refresh-token` emiten el claim `tenant`; `auth_middleware` y `refresh_token` exigen que coincida con el header (403 `Tenant mismatch`), cerrando la colision del usuario `0001` entre tenants.
4. **Caches por tenant:** `BranchesTool`, `UsersTool`, `AppSettingsTool`, `IntegrationTool` y `EtagTool` usan diccionarios keyed by nickname; `ensure_loaded()` en las tres primeras se invoca con `asyncio.gather` en el middleware. Sin precarga en el arranque.
5. **Background tasks:** helper `run_with_tenant_context` aplicado a las 5 tareas de `entry_docs`, `transfers`, `adjust_entries`, `adjust_exits` y `adjustment_requests`.
6. **Aprovisionamiento:** `kardex/core/tenant/provision_tenant.py` crea defaults idempotentes, propietario por `username` y `Meta` con estado intermedio; los indices se ejecutan en `BackgroundTasks` mediante `finalize_tenant_indexes`. `POST /core-settings` decodifica el super token, normaliza y compara el nickname, fija el contexto antes de leer y permite reparar aprovisionamientos incompletos. `PATCH` valida el path contra el claim y `DELETE` valida el dueno del registro.
7. **Indices:** `mongo_indexes.py` expone `CURRENT_INDEX_VERSION`, `get_target_indexes_version()`, `create_tenant_indexes()` (30 colecciones en paralelo) y `ensure_indexes_for_tenant()` con regla `stored < target` (aplica), `==` (skip) y `>` (WARN sin tocar). Se agregaron `Receipts`, `Users` y `UserRoles` y se unificaron los 5 `create_index` en `create_indexes`.
8. **Runner:** `kardex/core/tenant/migrate_tenants.py` con CLI en `tools/migrate_tenants.py` (`--indexes`, `--data`, `--tenant`, `--dry-run`); enumera DBs, exige `Meta.kind == "kardex-tenant"`, aplica versiones y migra `altCode` (antes `set_new_values` del arranque).
9. **Arranque:** `app_lifespan.py` solo aplica las banderas Lite y `MongoService().init_client()`. Se elimino `app/core/scheduler/` y los reportes programados; `AppNotifier` conserva solo notificaciones disparadas por request.
10. **Verificacion:** `ruff check` OK; `ty check` solo reporta 9 diagnosticos preexistentes en tests de notas de credito (dobles `SimpleNamespace`); `pytest` 67 passed / 9 skipped (integracion sin Mongo local). Commits por fase en `lite-multi-tenant`, sin push.

## Fecha: 2026-11-13 (Correcciones de auditoria)
### Objetivo
Corregir los hallazgos de la auditoria independiente sobre la rama `lite-multi-tenant`: runner sin cliente Mongo, PATCH/DELETE de core-settings con el token equivocado, Excel globales por tenant, routers de negocio sin auth, POST no idempotente y deuda de tipos/tests.

### Resumen de Implementacion
1. **Runner (B1/B4/M1/M2):** `migrate_tenants.run` inicializa `MongoService().init_client()` y usa `service.client`; cierra el cliente en `finally`, captura `PyMongoError` al enumerar y responde 1 con mensaje limpio. Nuevo `--adopt` que escribe `Meta` en bases legacy (con `CoreSettings`/`Products`), normaliza nicknames y luego aplica indices; `--dry-run` no escribe.
2. **Core settings (B2):** `PATCH` toma el nickname del `content_token` del body (no del `id_token` del header, que solo tiene `sub/origin/exp`); exige el token (400 si falta), valida path y `X-Servin` (403). `DELETE` recibe `?token=<content_token>`, fija el contexto con su nickname y valida el dueno del registro.
3. **Excel por tenant (B3):** `app/services/excel_service.py` resuelve `static/<nickname>/projection.xlsx` y `static/<nickname>/price_list.xlsx` via `get_tenant_static_path()`, con `mkdir(parents=True)` y `TenantContextMissingError` si no hay contexto.
4. **Auth en routers (A1):** `auth_middleware` agregado a `app_settings`, `products`, `product_categories`, `product_prices`, `product_accounts`, `product_stats`, `product_transactions`, `expenses`, `expense_categories`, `exports`, `integrations`, `reports`, `user_roles` y `daily_summaries`. `auths` sigue publico, `bi` usa API key y `core_settings` super token.
5. **POST idempotente (A2):** si el tenant ya esta provisionado (`Meta.isProvisioned=true`) responde 200 sin re-aprovisionar; si `CoreSettings` existe pero `Meta` falta o esta a medias, repara las semillas.
6. **Tipos y tests (B9/M3/B10/B8):** se corrigieron los 9 diagnosticos de `ty` en los tests de notas de credito (casts), `run_with_tenant_context` preserva `branchId`, `branches_controller.delete_branch_by_id` refresca el ETag, y se agregaron pruebas de runner en proceso limpio, PATCH con tokens reales, Excel por tenant, primer ETag no vacio, doble POST idempotente y limpieza de caches entre tests.
7. **Documentacion (B5):** `AGENTS.md`, `wiki/INDEX.md`, `wiki/project_index.md`, `wiki/modules/app_settings.md`, `wiki/modules/unit_scales.md`, `wiki/security.md`, `wiki/operations.md` y `packages/kardex-business/README.md` actualizados.
8. **Verificacion:** `ruff check` OK; `ty check` OK (0 diagnosticos); `pytest` 96 passed / 11 skipped (integracion sin Mongo). Commit nuevo en `lite-multi-tenant`, sin push.

## Fecha: 2026-11-14 (Segunda ronda de auditoria)
### Objetivo
Cerrar el Alto y los Medios/Bajos de la re-auditoria: cliente compartido del runner, endpoint publico de branding, adopcion segura de bases legacy, path traversal, token del DELETE y unicidad de CoreSettings.

### Resumen de Implementacion
1. **R1 runner:** `run()` reutiliza `MongoService.client` si ya existe y no lo cierra; si lo crea, lo cierra y elimina el atributo al salir. Tests de ambos casos.
2. **R2 app-settings:** `GET /api/v1/app-settings/current` queda publico (branding antes del login); el resto de endpoints exige `auth_middleware` por endpoint. Tests de 200 publico y 401 en POST/GET/PATCH/DELETE.
3. **R3 adopcion:** cualquier `Meta` (de cualquier `kind`) descarta la base; no se sobrescribe metadata ajena. Test con `Meta.kind="otra-cosa"` + `Products`.
4. **R4 adopcion segura:** `validate_adoptable_nickname` exige patron, no reservados y nombre fisico ya normalizado (si no, error con instrucciones `mongodump`/`mongorestore`); `Meta` nace `isProvisioned:false` / `indexesVersion:0` y `ensure_indexes_for_tenant` la cierra. Tests unitarios e integracion.
5. **R6 path traversal:** `get_tenant_static_path` valida `is_valid_tenant_nickname` y que la ruta resuelta quede dentro de `static/`.
6. **R7 DELETE:** el content token viaja en `X-Content-Token`, no en query string; router, controller, docs y tests actualizados.
7. **R8 concurrencia:** `CoreSettingsCollection.create_indexes` con indice unico en `nickname` (31 colecciones indexadas); el controller asegura el indice antes del insert y traduce `DuplicateKeyError` a idempotencia. Test unitario de la carrera y test de integracion del indice.
8. **R9/R10:** `README_ES.md` y `wiki/architecture.md` corregidos; riesgo conocido de `verify_exp=False` documentado en `wiki/security.md`.
9. **Verificacion:** `ruff` y `ty` en 0; `pytest` 123 passed / 15 skipped (integracion sin Mongo). Commit nuevo en `lite-multi-tenant`, sin push.

## Fecha: 2026-11-14 (Cierre de migracion legacy)
### Objetivo
Cerrar las condiciones de migracion legacy previas a produccion: nickname canonico en CoreSettings adoptado, version de indices 2 con la coleccion 31, deduplicacion segura antes del indice unico y carrera del propietario.

### Resumen de Implementacion
1. **R4-a:** `adopt_tenant` escribe siempre el nickname validado de la base fisica en todos los `CoreSettings` (no el valor viejo normalizado). Tras adoptar `mt_test_legacy`, el documento queda `mt_test_legacy`.
2. **R8-a:** `CURRENT_INDEX_VERSION = 2`. La version 2 agrega `CoreSettingsCollection` (31 colecciones) con indice unico en `nickname`; un tenant en version 1 pasa de `skipped` a `updated`.
3. **R8-b:** `deduplicate_core_settings` conserva el `CoreSettings` con menor `createdAt` (tie-break por `_id`), elimina el resto y loguea los ids; en `--dry-run` solo reporta. El runner deduplica antes de construir indices y `ensure_indexes_for_tenant` traduce `OperationFailure`/`DuplicateKeyError` a `TenantIndexBuildError`, marcando el tenant como fallido y continuando.
4. **R8-c:** la creacion del propietario captura `DuplicateKeyError`, reconsulta por `username` y continua si ya existe; si no, relanza.
5. **Correccion de contrato:** el `DELETE /api/v1/core-settings/{id}` usa el header `X-Content-Token` (no query string). Ya estaba implementado en la ronda anterior; se deja explicito aqui junto con el conteo de **31 colecciones**.
6. **Higiene:** `mt_test_without_meta` se limpia en `_drop_databases()`; tests nuevos de R4-a, R8-a, R8-b y R8-c.
7. **Verificacion:** `ruff` y `ty` en 0; `pytest` 128 passed / 18 skipped (integracion sin Mongo). Commit nuevo en `lite-multi-tenant`, sin push.

## Fecha: 2026-11-25
### Objetivo
Auditoría y corrección de los 5 hallazgos críticos y altos de multi-tenant en la rama `lite-multi-tenant`.

### Implementación
1. **Evitar DBs fantasma en `GET /api/v1/app-settings/current`:**
   - `packages/kardex-business/src/kardex/repos/v1/app_settings/app_settings_repository.py`: `get_current_app_settings()` ya no ejecuta `create_app_setting_if_absent()` en lectura y devuelve `None` si no hay configuración.
   - `packages/kardex-business/src/kardex/tools/app_settings_tool.py`: no cachea valores `None` y limpia el caché si el registro fue eliminado.
   - `app/api/v1/app_settings/app_settings_controller.py`: responde `404 Not Found` cuando el tenant no tiene `AppSettings`.
2. **Aislamiento de caché HTTP (`Cache-Control: private` + `Vary`):**
   - `app/app_middleware/depends/cache_header_response.py`: cambiado `public` a `private` y agregada cabecera `Vary: X-Servin, x-tenant-nickname, Authorization` para evitar fugas cross-tenant en proxies/CDNs.
3. **Cachés por tenant acotadas (LRU) y aislamiento de `nickname`:**
   - `packages/kardex-business/src/kardex/tools/tenant_cache.py`: nueva clase `BoundedTenantCache(OrderedDict)` con límite configurable (`MAX_TENANT_CACHE_SIZE`, default `256`).
   - `etag_tool.py`, `branches_tool.py`, `users_tool.py`, `app_settings_tool.py` e `integration_tool.py`: migrados a `BoundedTenantCache`, normalización de `nickname`, ejecución de lecturas con `nickname` explícito vía `run_with_tenant_context`, y en `EtagTool.update_branches_etags` uso de `BranchesCollection.get_instance()` (sin inflar `BaseMongoCollection._instances`).
4. **Condición de carrera en aprovisionamiento (`provision_tenant`):**
   - `packages/kardex-business/src/kardex/core/tenant/provision_tenant.py`: se asegura `UsersCollection.get_instance().create_indexes()` antes de `create_root_user()` y `_create_owner_if_absent()` para que el índice único de `username` exista aun cuando `run_indexes=False`.
5. **Pruebas:**
   - `test/test_multi_tenant_audit_fixes.py`: 7 pruebas unitarias cubriendo los 5 hallazgos.

### Verificación
- `ruff check packages/kardex-business/src/kardex/ app/ test/test_multi_tenant_audit_fixes.py`: `All checks passed!`
- `ty check`: `All checks passed!`
- `pytest` sobre la suite multi-tenant (9 archivos): `75 passed`.

## Fecha: 2026-11-14
### Objetivo
Implementar en `kardex-server` (rama `main`) el backend de la funcionalidad opcional de **Turnos y Caja**: apertura/cierre/arqueo de turnos por cajero y movimientos manuales de efectivo, con vinculacion aditiva de `shiftId` en facturas, recibos, devoluciones, notas de credito y gastos.

### Resumen de Implementacion
1. **Scaffolding Onion:** `onion repo-mongo shift shift-cash-movement` en `packages/kardex-business` y `onion router` en `app/`. Se elimino el `kardex/config/onion-config.toml` espurio, se registraron `Shifts` y `ShiftCashMovements` en `app/config/onion-config.toml` y se exportaron las colecciones en `mongo_collections/v1/__init__.py`. `mongo_service.py` y `base_mongo_collection.py` quedaron intactos.
2. **Modelos y filtros:** `ShiftInDb`, `ShiftPreview` (sin `closedAt`/`closedBy`), `CreateShift`, `CloseShiftRequest`, `UpdateShift`, `ShiftCashMovementInDb`; filtros `ShiftFilterParams` y `ShiftCashMovementFilterParams`. Dinero en `int`, campos `camelCase`, `amount > 0`, `countedCash >= 0`.
3. **Excepciones:** `ActiveShiftAlreadyExistsError` (409), `ShiftNotFound` (404), `CashMovementNotFound` (404) y `ShiftNotOpen` (400) en `kardex_exceptions.py`, registradas en `app/regis_exception_handlers.py`.
4. **Indices:** `Shifts` (`id` y `docNumber` unicos, `(openedBy.id, status)` unico parcial `ux_open_shift_per_user`, `(branchId, status, openedAt -1)`) y `ShiftCashMovements` (`id`, `docNumber` unicos, `shiftId`, `(branchId, createdAt -1)`). Se agrego `IndexModel([("shiftId", 1)])` no unico a `Invoices`, `Receipts`, `Devolutions`, `CreditNotes` y `Expenses`. Todo se ejecuta desde `mongo_indexes.create_indexes()` y no depende de `CURRENT_INDEX_VERSION`.
5. **Atomicidad:** `open_shift` genera `docNumber` antes del insert y traduce `DuplicateKeyError` (11000) a 409. `process_cash_movement` y `delete_cash_movement` usan `start_session()` + `start_transaction()`; `ExpensesRepository.create_expense`/`delete_expense_by_id` aceptan `session` opcional (retrocompatible).
6. **Consolidado:** agregaciones Mongo por turno (`` + ``) y funcion pura `compute_shift_totals` en `core/shift_register/shift_totals.py`. `expectedCash = initialCash + facturas cash + recibos cash + entradas - devoluciones confirmadas - salidas`. Devoluciones solo `confirmed`; notas de credito `approved`/`confirmed`/`applied` solo informativo; recibos con `isDeleted != True`.
7. **HTTP:** 7 endpoints en `/shifts` y 4 en `/shift-cash-movements`, ambos routers con `dependencies=[Depends(auth_middleware)]`, controllers delgados y `ListResponse[T]` en listados. `DELETE` de movimientos solo con turno `open` y borrado logico del movimiento y del gasto vinculado.
8. **Bandera:** `AppSettings.useShifts` (`false` por defecto) en `BaseAppSetting` y `UpdateAppSetting`; con `false` el comportamiento actual no cambia y `shiftId` queda `null`.
9. **Verificacion:** `ruff check` OK; `ty check` OK sobre `app` y el paquete; `pytest test/test_shifts.py` (8 pruebas) OK. Quedan 9 diagnosticos preexistentes de `ty` en `test/test_credit_note_policy.py` y `test/test_credit_note_vs_devolution.py`, ajenos a esta feature y sin modificar. No hay commit.

## Fecha: 2026-11-15
### Objetivo
Agregar el endpoint composite de arqueo de turno (`GET /api/v1/composite/shift-arqueo/{shift_id}`) para que el frontend obtenga turno, consolidado, movimientos y documentos en una sola llamada, sin cambiar el cierre ni la logica contable.

### Resumen de Implementacion
1. **Funciones puras:** `shift_totals.py` suma `totals_from_shift_document`, `is_document_counted` (con constantes de estados/colecciones) y `resolve_totals_source`.
2. **Armado:** `core/shift_register/shift_arqueo.py` expone `build_shift_arqueo`; turno `open` recalcula en vivo, turno `closed` devuelve el consolidado persistido (`stored`). Usa `asyncio.gather` para totales + 5 listados y consulta `limit + 1` para calcular `truncated`.
3. **Modelos:** `ShiftArqueoDocument`, `ShiftArqueoTotals`, `ShiftArqueoMeta` y `ShiftArqueoResponse` en `repos/v1/shifts/models/shift_arqueo_model.py` (exportados desde `repos.v1.shifts`).
4. **Colecciones:** `fetch_documents_by_shift` con ``, ` createdAt`, `` y proyeccion minima en invoices, receipts, devolutions y credit_notes. Movimientos reutilizan el repositorio existente.
5. **HTTP:** endpoint aditivo en `composite_router` con `includeDocuments` y `documentsLimit` (1..1000); controller delega en `build_shift_arqueo`.
6. **Docs y tests:** ficha en `wiki/modules/composite.md` y 4 pruebas puras nuevas en `test/test_shifts.py` (roundtrip de totales, defaults, reglas counted y live/stored). `ruff`, `ty` y `pytest` (57 pruebas) OK. No hay commit.

## Fecha: 2026-11-17
### Objetivo
Cerrar hallazgos de integridad de la feature de productos no inventariables y servicios (`productType`).

### Resumen de Implementacion
1. **Anulacion de notas de credito:** `reverse_credit_note` resuelve el tipo de cada item y solo resta stock a `item`; servicios y no inventariables ya no quedan con existencias negativas al anular una NC de devolucion.
2. **Transiciones de tipo:** `item -> nonInventory/service` se bloquea si existe `currentStock` distinto de 0 o `promiseStock > 0` en cualquier sucursal; se elimino el asentamiento de cierre y el borrado silencioso de existencias. `nonInventory/service -> item` reinicia costos con `reset_product_accounts_stock_and_cost_with_session` y regresa el producto al catalogo global sin aprovisionar cuentas en otras sucursales.
3. **Sucursal inmutable:** `UpdateProduct.branchId` solo se honra en la conversion `item -> nonInventory/service`; en cualquier otra actualizacion se descarta y el producto conserva la sucursal donde fue creado. La sucursal de un servicio o no inventariable no puede moverse (el middleware `multi_tenant_middleware` no esta cableado, por eso la conversion sigue recibiendo la sucursal en el body).
4. **Guard de inventario:** `ensure_inventory_products` rechaza IDs inexistentes (`PRODUCT_NOT_FOUND`) e ignora productos con `isDeleted`; `fetch_product_types_map` tambien ignora borrados. Se agrego el guard a `process_incoming_transfer` y `legacy_incoming_tranfer`.
5. **Validaciones:** `UpdateProductAccount`, `AddToProductAccount` y `SubstractToProductAccount` usan `Field(ge=0)`; `process_create_product_with_data` valida la sucursal con `resolve_required_branch_id` antes de crear cuentas o perfiles.
6. **Tests:** `test/test_product_types.py` cubre transiciones, inmutabilidad de sucursal, anulacion de NC, guard de productos inexistentes/borrados, rangos negativos y traslado entrante con servicios (20 pruebas). Suite completa: 83 passed.
7. **Verificacion:** `ruff check` OK; `ty check` solo reporta los 9 diagnosticos preexistentes de `test/test_credit_note_policy.py` y `test/test_credit_note_vs_devolution.py`. Sin commit.

---

## Fecha: 2026-11-24
### Objetivo
Soporte de `priceUnitFactor` y migración de escalas continuas (`Libra`, `Litro`, `Metro`) de cuartos (`1/4`) a centésimas (`0.01`, `priceUnitFactor = 100`) con 100% retrocompatibilidad, más correcciones derivadas de la revisión de código.

### Cambios Implementados
1. **Modelos Pydantic:** Agregado `priceUnitFactor: int = Field(default=1, ge=1)` en `BaseUnitScale`/`UpdateUnitScale`, `BaseProduct`/`UpdateProduct`, `InventoryProduct`, `SaleItem`, `EntryItem`, `ExitItem`, `TransferItem` y `CreateAdjustmentRequestItem`.
2. **Semillas (`create_default_unit_scales.py`):** Reemplazadas las escalas continuas de `1/4` por `0.01 Libra`, `0.01 Litro` y `0.01 Metro` (`conversionFactor = 100`, `priceUnitFactor = 100`) con limpieza automática de los pares `1/4` en `OLD_DEFAULT_SCALES`.
3. **Cálculos y consultas:**
   - `calculate_line_amount` con aritmética entera half-up (alineada con Dart `.round()`).
   - `fetch_product_types_and_price_factors_map` en una sola consulta a `Products` para facturas y pedidos.
   - `ensure_inventory_products` retorna `{productId: priceUnitFactor}` para fijar el factor server-side en entradas, salidas, ajustes y traslados sin queries extra.
   - Corregido fallback de `hold_sales_repository.py`, `orders_controller.py`, `adjustment_requests_repository.py`, `bi/repository.py` y `product_accounts_collection.py` (`get_total_current_stock` con `$floor(... + 0.5)`).
4. **Guard de inmutabilidad (`product_type_lifecycle.py`):** Bloquea el cambio de `priceUnitFactor` si hay stock, promesa o transacciones, excepto durante la transición `item -> service/nonInventory` (que ya valida stock 0).
5. **Tests:** `test/test_price_unit_factor.py` + verificación con `ruff check`, `ty check` y `pytest`.

---

## Fecha: 2026-11-27
### Objetivo
Eliminar la restricción que obligaba a usar Notas de Crédito para devoluciones de facturas a crédito, permitiendo devoluciones directas en facturas a crédito sin abonos (`amountPaid == 0` y `status == "open"`) y manteniendo el comportamiento habitual en contado, sin afectar el efectivo de turnos/reportes y validando el tope acumulado entre Devoluciones y Notas de Crédito.

### Resumen de Implementación
1. **Modelo (`devolution_model.py`):** Agregado `originalInvoicePaymentType: str | None = None` en `BaseDevolution` y `UpdateDevolution`.
2. **Validación en creación y confirmación (`devolution_register.py`, `devolutions_controller.py`, `process_devolution.py`):**
   - `DevolutionRegister.create_devolution` valida la factura y fija `originalInvoicePaymentType = invoice.paymentType`.
   - En facturas `credit`, se permiten devoluciones siempre que `amountPaid == 0` y `status == "open"`; se rechazan con `InvalidOperation` si tienen abonos o están pagadas (`partiallyPaid` / `paid`). Facturas de contado continúan permitiéndose sin restricciones de pago.
3. **Cruce acumulado (`process_credit_note.py` y `devolution_register.py`):** Agregado `sum_previously_returned_from_devolutions` (con soporte `invoiceItemIndex` y fallback determinista legacy) sumado en `_recalculate_devolution_items` y en `_validate_returned_quantities`.
4. **Turnos, Reporte Diario y Cobranza Compuesta (`devolutions_collection.py`, `shift_totals.py`, `shift_arqueo.py`, `composite_controller.py`):**
   - `get_totals_by_status_by_shift` y `fetch_confirmed_devolutions_total` filtran `originalInvoicePaymentType != "credit"`.
   - `is_document_counted` y `_to_arqueo_document` exponen `paymentMethod = originalInvoicePaymentType` y marcan `counted = False` en devoluciones de crédito.
   - `CompositeController.get_client_pending_invoices` filtra devoluciones vinculadas a las facturas pendientes.
5. **Verificación:** `ruff check`, `ty check` y `pytest test/test_credit_note_vs_devolution.py test/test_credit_note_policy.py test/test_shifts.py` (`45 passed`) e `import main` OK.
6. **Correcciones de Auditoría (`C1`, `C4`, `A1–A4`):**
   - **A1 (`process_devolution.py`):** Reingreso de `abs(item.quantity + item.bonQuantity)` al confirmar devoluciones (clientes y anónimas).
   - **C1 / A3 (`process_receipt.py`, `devolutions_collection.py`, `credit_notes_collection.py`):** Validación transaccional estricta de `appliedDevolutions` (existencia, sin duplicados, `status == "confirmed"`, `clientId`, `originalInvoicePaymentType in ("credit", None)`, `0 < amountApplied <= total`) y rechazo de facturas con devoluciones `open`.
   - **A4 (`reverse_receipt.py`):** Corregido `status="available"` → `status="confirmed"` al revertir recibos.
   - **C1 / C4 (`composite_controller.py`):** `get_client_pending_invoices` consulta devoluciones sin restringir por `branchId` activo y suma solo `confirmed` en `summary.totalDevolutions`.
   - **A2 (`report_manager.py`, `daily_report_maker.py`, `reports_controller.py`):** `totalReceiptCash` usa `totalReceipts` (efectivo real) en lugar de `totalAppliedInvoices`.
   - **Verificación ampliada:** `ruff check`, `ty check` y `pytest` (`69 passed` incluyendo `test_devolution_credit_audit_fixes.py`).

---

## Fecha: 2026-11-27
### Objetivo
Agregar la opción global `allowCancellationsOutsideShift` para permitir crear y aprobar solicitudes de anulación de facturas y recibos pertenecientes a turnos ya cerrados, sin relajar las demás validaciones de anulación.

### Resumen de Implementación
1. **AppSettings (`app_setting_model.py`):** `allowCancellationsOutsideShift: bool = False` en `BaseAppSetting` y `bool | None = None` en `UpdateAppSetting`.
2. **Validadores (`validate_invoice_cancellable.py`, `validate_receipt_cancellable.py`):** al detectar un turno cerrado se consulta `AppSettingsTool`; si la bandera está activa no se lanza `InvalidOperation`. El resto de reglas (estado, abonos, devoluciones, notas de crédito y facturas aplicadas) permanece intacto.
3. **Alcance:** aplica a la creación y a la aprobación de solicitudes. Los arqueos de turnos cerrados conservan sus totales almacenados.
4. **Tests:** nuevos casos con turno cerrado y bandera activa; los rechazos existentes se mockean con la bandera en `False`.
5. **Documentación:** `wiki/modules/app_settings.md` actualizado con el campo y la regla de negocio.
6. **Verificación:** `ruff check` OK; `pytest` de anulaciones 17/17. La suite completa queda en 156 passed y 1 fallo preexistente en `test_user_roles.py` (el catálogo comercial espera 11 submodules y hoy hay 13). `ty check` solo reporta diagnósticos preexistentes en archivos de test.

---

## Fecha: 2026-11-27 — Correcciones de auditoría
### Objetivo
Aplicar las correcciones aprobadas tras la revisión de la opción `allowCancellationsOutsideShift`.

### Resumen de Implementación
1. **C1 (aprobado):** nuevo `require_settings_access` en `app_middleware` (autenticación + módulo `settings`/rol Admin). Se aplica a `POST`, listado, consulta por id, `PATCH` y `DELETE` de `/app-settings`; `GET /app-settings/current` queda público para el arranque de la app. El frontend protege `/settings` con sesión + `Modules.settings`.
2. **M4 (aprobado):** tests de creación y aprobación con turno cerrado/bandera activa para facturas y recibos, más casos negativos con devoluciones activas y facturas anuladas.
3. **B1 (aprobado):** se restauró la aserción de `useReceiptCancellations` junto a la nueva bandera; el widget test del switch quedó en el frontend.
4. **B3 (aprobado):** documentación y subtítulo del switch advierten sobre reportes vivos y reembolso de efectivo.
5. **M2:** se resolvió en el frontend con PATCH parcial de solo campos modificados.
6. **Verificación:** `ruff check` OK; `pytest` de anulaciones y accesos de settings 27/27; `flutter analyze` sin issues y widget test del switch aprobado.
7. **N2 (aprobado):** `wiki/modules/INDEX.md` actualizado con el guard `JWT + settings` y la excepción pública de `GET /app-settings/current`.
8. **Deuda pendiente por decisión del usuario:** N1 (redirect web en `AuthInitial/AuthLoading`), N3 (cobertura del widget test), N4 (creación de recibo con turno cerrado), N5 (tests de integración de rutas) y N6 (semántica Admin/root backend vs frontend).

---

## Fecha: 2026-11-27 — Redondeo hacia arriba en facturas
### Objetivo
Agregar la opción global `roundUpInvoiceTotals` (`False` por defecto) para redondear hacia arriba los subtotales de línea y ajustar los descuentos hacia abajo, dejando el total de la factura en unidades enteras.

### Resumen de Implementación
1. **AppSettings (`app_setting_model.py`):** `roundUpInvoiceTotals: bool = False` en `BaseAppSetting` y `bool | None = None` en `UpdateAppSetting`.
2. **Normalización (`process_invoice.py`):** `normalize_invoice_discounts(..., round_up=False)` redondea el subtotal de cada línea hacia arriba y los descuentos de línea/global hacia abajo; el total queda entero y se mantiene `subtotal - descuentos = total`. No se agrega un campo de redondeo.
3. **Registro de facturas (`invoice_register.py`):** `InvoiceRegister` lee `AppSettingsTool` y pasa `round_up` a `process_invoice`/`process_anon_invoice`. Aplica a facturas directas, anónimas y conversiones; no a órdenes ni cotizaciones.
4. **Tests:** `test_invoice_discounts.py` agrega casos de subtotal redondeado, descuentos de línea/global redondeados hacia abajo y default `False`.
5. **Documentación:** `wiki/modules/app_settings.md` actualizado con el campo y la sección de redondeo.
6. **Correcciones de auditoría aprobadas (M2):** `process_anon_invoice` ahora normaliza después de `_prepare_and_execute_invoice_inventory`, garantizando que `priceUnitFactor` ya esté resuelto al calcular subtotales y redondeos.
7. **Deuda pendiente:** B1/B2/B3 y cobertura adicional documentadas en `../deuda_tecnica_pendiente.md`.
8. **Verificación:** `ruff check` OK; `pytest` de descuentos y anulaciones aprobado; `ty check` filtrado a archivos modificados sin diagnósticos.

---

## Fecha: 2026-11-27 — Validación de pagos en recibos
### Objetivo
Rechazar recibos con pagos incoherentes (método, moneda, monto recibido o cambio) antes de persistirlos, para proteger el arqueo y el comprobante impreso.

### Resumen de Implementación
1. **Nueva validación (`core/receipt_register/validate_receipt_payment.py`):** rechaza total negativo y montos aplicados negativos; exige referencia bancaria para tarjeta/transferencia; si hay `paymentDetail`, exige efectivo, total mayor que cero, moneda primaria o secundaria habilitada, tasa configurada válida, monto recibido convertido mayor o igual al total y cambio exacto. La conversión usa redondeo mitad hacia arriba para coincidir con Dart.
2. **Integración (`process_receipt.py`):** la validación se ejecuta antes de abrir la transacción. `AppSettingsTool` solo se consulta cuando hay `paymentDetail`, manteniendo la compatibilidad con recibos legacy y con tests que no inicializan Mongo.
3. **Compatibilidad:** los recibos en efectivo sin `paymentDetail` siguen permitidos; los pagos con tarjeta/transferencia sin referencia ahora se rechazan; la moneda secundaria requiere `allowSecondaryCurrencyPayment` y una tasa válida.
4. **Tests:** nuevo `test/test_receipt_payment_validation.py` con 16 casos (efectivo primario/secundario, moneda secundaria deshabilitada, tasa inválida, tarjeta/transferencia, cambio incorrecto, moneda inválida, total cero, montos negativos y recibos legacy).
5. **Verificación:** `ruff check` y `ty check` filtrados sin issues; `pytest -q` **188 passed**.
6. **Sin commit.** La sincronización `main` → `lite` queda pendiente para el lote final por decisión del usuario.

---

## Fecha: 2026-11-27 — Lote 1: Policy Object para AppSettings y pagos de recibos
### Objetivo
Extraer reglas de configuración y de validación de pagos de recibos a objetos de política puros, sin IO ni dependencias HTTP, preservando exactamente el comportamiento y los mensajes existentes.

### Resumen de Implementación
1. **Nuevo paquete `core/policies/`:** `AppSettingsPolicy` interpreta `AppSettingInDb | None` sin consultar Mongo ni usar `AppSettingsTool`; expone `converted_order_shift_policy`, `round_up_invoice_totals` y `allows_cancellations_outside_shift`. Con `settings=None` aplica defaults conservadores (`NEVER`, `False`, `False`).
2. **`ConvertedOrderShiftPolicy(str, Enum)`:** valores `NEVER`, `OPTIONAL`, `REQUIRED`; propiedades `links_to_shift` (OPTIONAL/REQUIRED) y `requires_open_shift` (solo REQUIRED). Centraliza la tabla de verdad de `useShifts` / `chargeConvertedOrdersToShift` / `requireShiftForConvertedOrders`.
3. **`ReceiptPaymentPolicy` (`core/receipt_register/receipt_payment_policy.py`):** `evaluate(receipt)` devuelve `ReceiptPaymentDecision(allowed, reason)` replicando el orden y los mensajes de `validate_receipt_payment` (total y montos negativos, referencia bancaria, `paymentDetail` solo en efectivo, settings ausente, monedas permitidas, moneda secundaria habilitada y tasa válida, monto recibido con redondeo mitad hacia arriba y cambio exacto). `_round_half_up` queda como helper privado.
4. **Integraciones:** `OrdersController` usa `converted_order_shift_policy` y conserva el HTTP 400 cuando falta `shiftId`; `InvoiceRegister` usa `round_up_invoice_totals`; `process_receipt` evalúa la policy y solo consulta settings cuando hay `paymentDetail`. `validate_receipt_payment` queda como wrapper delgado que lanza `InvalidOperation`.
5. **Tests:** `test/test_app_settings_policy.py` cubre las 8 combinaciones de turnos, las propiedades derivadas, redondeo, anulaciones fuera de turno y `settings=None`. `test/test_receipt_payment_policy.py` cubre la API de decisión para los casos permitidos y cada motivo de rechazo, incluido el redondeo mitad hacia arriba.
6. **Verificación:** `ruff check` OK; `ty check` OK; `pytest` dirigido a policies, validación de recibos y cancelaciones **80 passed**; suite completa **234 passed**. Sin levantar servicios ni tocar Mongo.
7. **Correcciones post-revisión:**
   - `AppSettingInDb` y `CreateReceipt` se importan solo bajo `TYPE_CHECKING` con `from __future__ import annotations`, evitando cargar módulos Mongo al importar las policies.
   - `allows_cancellations_outside_shift` ahora lo consumen `validate_invoice_cancellable` y `validate_receipt_cancellable`; se eliminó la lectura directa de la bandera.
   - `ReceiptPaymentDecision.__post_init__` exige `reason` no vacío cuando `allowed=False`; los consumidores usan `cast(str, decision.reason)` y se eliminó el fallback redundante.
   - Tests extra: referencia bancaria solo-espacios, wrapper con `settings=None` + `paymentDetail`, y decisión denegada con `None`, `""` y `"   "`.
   - Wiki actualizada: `wiki/modules/app_settings.md` sección 7 y `wiki/conventions.md` sección 4.1; se aclara que la policy lanza `InvalidOperation` y el mapeo HTTP vive en `app/regis_exception_handlers.py`.
8. **Sin commit.** Cambios locales en la rama `main`.

---

## Fecha: 2026-11-27 — Lote 2: Policy Object para anulación de facturas y recibos
### Objetivo
Extraer las reglas de anulación de facturas y recibos a policies puras, reutilizando `CancellationDecision` como contrato común y preservando exactamente el orden de validaciones, las consultas async, los cortes tempranos y los mensajes existentes.

### Resumen de Implementación
1. **`core/policies/cancellation_decision.py`:** nuevo `CancellationDecision(allowed, reason)`; un rechazo exige `reason` no vacío (`ValueError` en caso contrario). El barrel `core/policies/__init__.py` lo exporta, pero no reexporta las policies de anulación para evitar ciclos.
2. **`InvoiceCancellationPolicy` (`core/invoice_cancellation_register/invoice_cancellation_policy.py`):** etapas `header_decision` (anulada, borrador, crédito con abonos/pagada), `shift_decision` (turno `open` o ausente permitido; cerrado solo con `allowCancellationsOutsideShift`), `devolutions_decision` y `credit_notes_decision`. Las constantes `ACTIVE_DEVOLUTION_STATUSES` y `ACTIVE_CREDIT_NOTE_STATUSES` se movieron aquí.
3. **`ReceiptCancellationPolicy` (`core/receipt_cancellation_register/receipt_cancellation_policy.py`):** `header_decision` (recibo eliminado, devoluciones/notas aplicadas), `shift_decision` y `applied_invoice_decision` (factura inexistente o en `cancelled`/`draft`).
4. **Orquestadores:** `validate_invoice_cancellable` y `validate_receipt_cancellable` conservan las mismas consultas y su orden; solo consultan `AppSettingsTool` cuando el turno existe y no está `open`, y traducen la primera decisión denegada a `InvalidOperation` mediante `_ensure_allowed`. Se mantienen los imports `ShiftsCollection`, `DevolutionsCollection`, `CreditNotesCollection`, `InvoicesCollection` y `AppSettingsTool` en sus módulos para los parches de los tests existentes.
5. **Tests:** nuevos `test/test_invoice_cancellation_policy.py` y `test/test_receipt_cancellation_policy.py` con tablas de decisión sin base de datos: estados de cabecera, turnos abiertos/cerrados/ausentes, devoluciones y notas en cada estado activo e inerte, facturas aplicadas y la invariante de `CancellationDecision`.
6. **Documentación:** `wiki/conventions.md` sección 4.1 y `wiki/modules/app_settings.md` secciones 5 y 7 actualizadas con las nuevas policies y el contrato de decisión.
7. **Revisión:** revisor independiente **APROBADO CON MENORES**. Se agregaron casos de crédito parcial y efectivo con abonos, tests de regresión para turno sin `status`, aserciones de `session`/`client_id=None`, aserción estricta de `reason` en decisiones permitidas y precisión en la wiki sobre las etapas de recibos.
8. **Verificación:** `ruff check` sin errores en los archivos del lote; `ty check` OK; `pytest` dirigido **76 passed**; suite completa **288 passed**. Sin levantar servicios ni tocar Mongo. Se detectaron 3 errores E402 preexistentes en `test/test_user_roles.py`, ajenos a este lote.
9. **Sin commit.** Cambios locales en la rama `main`.

---

## Fecha: 2026-11-28 — Precios preferenciales de cliente opcionales
### Objetivo
Persistir la bandera global `useClientPreferredPrices` y la decisión por cliente (`usePreferredPrice` + `defaultPriceLevel`) para que el frontend pueda aplicar el nivel de precio (`1..4`) de forma opcional. Sin migración de datos ni lógica de repreciso en el backend.

### Resumen de Implementación
1. **`BaseAppSetting`:** agrega `useClientPreferredPrices: bool = True`, de modo que los documentos existentes conservan el comportamiento actual.
2. **`UpdateAppSetting`:** agrega `useClientPreferredPrices: bool | None = None` para PATCH parcial.
3. **Clientes:** `BaseClient` agrega `usePreferredPrice: bool = True` (legacy sin campo = `true`); `UpdateClient` agrega `usePreferredPrice: bool | None = None` para conservar `false`; `defaultPriceLevel` sigue siendo `int = 1`. “Sin Preferencia” se representa como `usePreferredPrice = False` + nivel `1`.
4. **Tests:** `test/test_app_settings_client_preferred_prices.py` cubre defaults de settings y cliente, lectura legacy, PATCH parcial, serialización y `UpdateClient(usePreferredPrice=False, defaultPriceLevel=1)`.
5. **Documentación:** `wiki/modules/app_settings.md` describe `useClientPreferredPrices` y la nueva semántica de `usePreferredPrice`.
6. **Verificación:** `ruff check` OK; `ty check` OK; `pytest` dirigido **8 passed**; suite completa **473 passed**; frontend `flutter test` **492 passed** y sin errores de runtime tras hot restart.
7. **Sin commit.** La sincronización `main` → `lite` queda pendiente para el lote final por decisión del usuario.

---

## Fecha: 2026-11-28 — Movimientos de caja sin turnos
### Objetivo
Permitir registrar y anular movimientos de caja cuando la funcionalidad de turnos está apagada (`useShifts = false`), manteniendo intacto el flujo con turnos y sin migrar datos históricos.

### Resumen de Implementación
1. **Modelo:** `BaseShiftCashMovement.shiftId` y `CreateShiftCashMovement.shiftId` pasan a `str | None = None`; un `field_validator` normaliza `""`/espacios a `None`. `createdBy` sigue obligatorio.
2. **Policy:** `AppSettingsPolicy.use_shifts` (default `False` sin settings) y `CashMovementPolicy` (`core/policies/cash_movements/`) con `requires_open_shift`, `link_decision(shift_id)` y `standalone_deletion_decision(...)`. Las decisiones reutilizan `PolicyDecision` frozen.
3. **Creación:** `process_cash_movement` consulta `AppSettingsTool`; con turnos activos exige `shiftId` (`InvalidOperation`) y, si llega uno, ejecuta `validate_shift_link(..., require_open=True)` sin importar la bandera. Con turnos apagados crea con `shiftId = null` anclado a `branchId` + `createdBy`.
4. **Anulación:** el movimiento con `shiftId` conserva la validación de turno abierto; sin `shiftId` solo permite al creador, al usuario `root` o a un rol `Admin`. Nueva excepción `CashMovementDeletionForbidden` mapeada a HTTP 403.
5. **Auth:** el middleware guarda `auth_user_role` desde `user.userRole.name`; router y controller DELETE propagan `auth_user_id` y `auth_user_role`.
6. **Tests:** `test/test_cash_movements.py` cubre policy, normalización de `shiftId`, rechazo con turnos activos, validación de turno y anulación standalone. Dirigidos `test_cash_movements.py`, `test_reports_cash_movements.py`, `test_shifts.py` y `test_app_settings_policy.py`: **51 passed**. `ruff check` filtrado y `ty check` sin issues.
7. **Sin migración:** los documentos históricos con `shiftId` siguen validando y anulándose con la regla del turno. El índice existente `(branchId, createdBy.id, createdAt)` cubre las consultas standalone.
8. **Sincronización `main` → `lite`:** el backend es compartido; `lite` hereda el cambio al hacer `git merge main`. No se agregó endpoint ni colección nueva.
9. **Sin commit.** Cambios locales en la rama `main`.

### Corrección de auditoría (2026-11-28)
1. **Filtro standalone:** `ShiftCashMovementFilterParams` agrega `standaloneOnly: bool = False`; `ShiftCashMovementsCollection.fetch_all_shift_cash_movements` filtra `shiftId` nulo/ausente/vacío solo cuando la bandera es `True`, sin alterar la consulta normal por turno.
2. **Anulación sin IO de settings:** `delete_cash_movement` ya no consulta `AppSettingsTool` para movimientos sin turno; usa `CashMovementPolicy()` con defaults conservadores. `CashMovementPolicy.__init__` acepta `settings=None`.
3. **Modelo:** la normalización de `shiftId` vacío se deduplicó con `Annotated[str | None, BeforeValidator(...)]`, compartido por `BaseShiftCashMovement` y `CreateShiftCashMovement`.
4. **Tests:** `test/test_cash_movements.py` agrega creación standalone permitida, anulación standalone para creador/Admin/root, rechazo de turno cerrado y serialización con `shiftId=None`; `test/test_reports_cash_movements.py` parametriza el reporte con/sin turno. Dirigidos: **58 passed**; `ruff check` y `ty check` sin issues.
5. **Sin commit.** Cambios locales en la rama `main`.

### Ajuste de requisito: lista por usuario (2026-11-28)
1. **Se eliminó `standaloneOnly`** de `ShiftCashMovementFilterParams` y el `$or` por `shiftId` de `ShiftCashMovementsCollection.fetch_all_shift_cash_movements`. La consulta vuelve a filtrar por `shiftId` solo cuando llega explícitamente.
2. **Consulta por usuario:** una consulta con `createdBy` (y sucursal/fechas) devuelve movimientos con y sin turno; ya no se excluyen por `shiftId`. Se mantienen las reglas de creación (`useShifts`) y anulación (por `movement.shiftId`).
3. **Tests:** se agregaron `test_filter_params_by_created_by_do_not_restrict_shift_id` y `test_repository_created_by_query_does_not_send_shift_filter`; se retiró cualquier validación de `standaloneOnly`. Dirigidos: **60 passed**; `ruff check` y `ty check` sin issues.
4. **Sin commit.** Cambios locales en la rama `main`.

### Nota de vigencia (2026-11-28)
Las menciones históricas a `standaloneOnly` quedan obsoletas. La consulta por `createdBy` devuelve movimientos con y sin turno; el filtro por `shiftId` solo se aplica si llega explícitamente. La anulación sigue dependiendo del `shiftId` de cada movimiento.

---

## Fecha: 2026-11-28 — Reporte de arqueo de efectivo por usuario
### Objetivo
Extender el reporte de totales por rango (`GET /reports/total-results-by-date-range`) con los totales y cantidades de devoluciones confirmadas y notas de crédito de monto, para alimentar la nueva pantalla "Arqueo de Usuarios" del frontend sin una llamada adicional.

### Resumen de Implementación
1. **Respuesta (`app/api/v1/reports/responses.py`):** `TotalsResult` agrega `devolutionTotal`, `devolutionCount`, `creditNoteTotal` y `creditNoteCount`, todos con default `0` para no romper consumidores existentes.
2. **Agregaciones Mongo:** `DevolutionsCollection.get_confirmed_totals_by_user_and_date` filtra por `branchId`, `createdBy.id`, `status = "confirmed"` y `originalInvoicePaymentType != "credit"`; suma `total` y cuenta documentos. `CreditNotesCollection.get_amount_totals_by_user_and_date` filtra por `branchId`, `createdBy.id`, `type = "amount"` y `status in ["approved", "confirmed", "applied"]`; suma `amount` y cuenta documentos. Ambas devuelven `{"total": 0, "count": 0}` sin filas.
3. **Repositorios/datasources:** `DevolutionsRepository` y `CreditNotesRepository` exponen el método correspondiente y delegan en su datasource, que resuelve la colección de forma perezosa.
4. **Controller:** `ReportsController` inyecta ambos repositorios y, cuando `params.userId` existe, los consulta en paralelo con `asyncio.gather(..., return_exceptions=True)`. Cada fallo se registra y se traduce de forma independiente a ceros, por lo que una agregación caída no tumba el reporte. Sin `userId` ambos bloques quedan en cero.
5. **Tests:** nuevo `test/test_reports_user_arqueo.py` cubre inclusión de totales/cantidades con `userId`, ceros sin `userId`, fallo independiente de cada agregación y autenticación del router (dependencia declarada y rechazo sin token). Dirigidos `test_reports_cash_movements.py`, `test_reports_user_arqueo.py`, `test_shifts.py`, `test_cash_movements.py` y `test_app_settings_policy.py`: **66 passed**.
6. **Verificación:** `ruff check` sobre lo tocado y `ty check` completo sin issues.
7. **Sincronización `main` → `lite`:** el backend es compartido; `lite` hereda el cambio con `git merge main`. No se agregó endpoint, colección ni índice nuevo.
8. **Sin commit.** Cambios locales en la rama `main`.

### Ajuste: autenticación del reporte (2026-11-28)
1. **Router:** `reports_router` se construye con `dependencies=[Depends(auth_middleware)]`, por lo que todos los endpoints de reportes exigen token. No se agregó restricción por rol ni por `userId`.
2. **Tests:** `test/test_reports_user_arqueo.py` verifica que `auth_middleware` está declarado en el router y que una petición sin `Authorization` responde `401`.
3. **Frontend:** sin cambios; ya envía `Authorization` en todas las peticiones.
4. **Verificación:** `pytest` dirigido **66 passed**; `ruff check` sobre lo tocado y `ty check` completo sin issues.
5. **Sin commit.** Cambios locales en la rama `main` (el commit base intencional es `0b1d4d7`).

---

## Fecha: 2026-11-28 — Composite de arqueo de usuarios
### Objetivo
Exponer `GET /composite/users-cash-arqueo` para que el frontend cargue los resúmenes de varios usuarios en una sola llamada, manteniendo la impresión por usuario bajo demanda.

### Resumen de Implementación
1. **Modelos:** `UserCashArqueoSummaryResponse` y `UsersCashArqueoCompositeResponse` en `composite_models.py`, con totales y conteos en centavos.
2. **Agregaciones por lote:** nuevos métodos en `InvoicesCollection`, `ReceiptsCollection`, `ShiftCashMovementsCollection`, `DevolutionsCollection` y `CreditNotesCollection`. Cada pipeline empieza por `$match` con `branchId`, rango `createdAt` y `createdBy.id: {$in: user_ids}`, antes del `$group`; se apoya en el índice existente `(branchId, createdAt)` y **no se agregaron índices nuevos**.
3. **Filtros espejo:** facturas de contado no canceladas, abonos en efectivo no eliminados, movimientos no eliminados agrupados por `in`/`out`, devoluciones confirmadas con factura original distinta de crédito y notas `amount` en `approved/confirmed/applied`.
4. **Repositorios/datasources:** los cinco repositorios exponen `get_*_by_users_and_date` y delegan en sus datasources.
5. **Controller:** `CompositeController.get_users_cash_arqueo` ejecuta las cinco agregaciones en paralelo con `asyncio.gather`, inicializa una fila en ceros por cada `userId`, normaliza filas con `userId` o `_id` y mezcla movimientos `in`/`out`.
6. **Router:** `GET /composite/users-cash-arqueo` con `branchId`, `startDate`, `endDate` y `userIds` separados por coma. Limpia y deduplica; `userIds` vacío responde `422`. Mantiene `auth_middleware`.
7. **Tests:** nuevo `test/test_composite_users_cash_arqueo.py` cubre 3 usuarios (uno sin datos), mezcla `in`/`out`, normalización `_id`/`userId`, filtros enviados, deduplicación y `userIds` vacío. Dirigidos: **70 passed**; `ruff check` y `ty check` sin issues.
8. **Sincronización `main` → `lite`:** backend compartido; `lite` hereda el endpoint con `git merge main`. No se agregaron índices.
9. **Sin commit.** Cambios locales en la rama `main`.

---

## Fecha: 2026-12-05 — IDs fijos y escalas `pack` por defecto
### Objetivo
Estabilizar los IDs de las escalas de unidades sembradas y agregar una versión `pack` de cada empaque fraccionado para permitir facturar por unidad suelta.

### Resumen de Implementación
1. **IDs fijos:** nuevo `DEFAULT_UNIT_SCALE_IDS` en `create_default_unit_scales.py` con 26 IDs legibles (`UNIT_SCALE_LIBRA`, `UNIT_SCALE_CAJA_X12_UNIDAD`, etc.), exportado desde `kardex.core.default_values`.
2. **Backfill:** `UnitScalesCollection.sync_unit_scale_id_by_name` fija el id de las semillas existentes por nombre, sin tocar `createdAt` ni el resto del documento. El seed ahora inserta por `id` con `create_unit_scale_if_absent_by_id` (`$setOnInsert`), por lo que un renombre del usuario ya no genera duplicados.
3. **Escalas `pack`:** `build_pack_scale` genera las 9 variantes (`Caja x10/x12/x20/x24/x30/x50/x60/x100` y `Docena`) con base `Unidad`, media parte cuando aplica y empaque completo. `defaultUnitIndex = 0` para que el POS facture por unidad primero; `wholesaleUnitIndex` apunta al empaque completo; `showBasicUnit = True` y `priceUnitFactor = 1`.
4. **Tests:** nuevo `test/test_default_unit_scales.py` valida cobertura y unicidad de IDs, forma de las escalas `pack`, `defaultUnitIndex = 0` e IDs de las variantes `fractionPack`.
5. **Documentación:** `wiki/modules/unit_scales.md` actualizado con las escalas continuas completas, la tabla `pack`, los IDs fijos y los nuevos métodos de colección.
6. **Sin cambios de frontend:** la paridad del generador `UnitScalePresets.buildPack` (`defaultUnitIndex = 0`) queda pendiente en el subproyecto `kardex_app_front` para una sesión separada.
7. **Sin commit.** Cambios locales en la rama `main`.

### Pendiente
- El backfill de IDs por `name` es temporal. Se cambiará a un flujo solo por
  `id` cuando todas las instancias de producción ya tengan los IDs fijos
  aplicados; entonces se eliminará `sync_unit_scale_id_by_name`.


---

## Fecha: 2026-12-06 - Segundo nombre de producto (name2)
### Objetivo
Agregar el atributo `name2` (segundo nombre / nombre alternativo, ej. "Nombre Quimico") al producto y su indexacion de texto, mas dos ajustes globales para controlar el campo en el frontend.

### Resumen de Implementacion
1. **Producto:** `BaseProduct.name2: str = ""` y `UpdateProduct.name2: str | None = None`. La persistencia existente (`model_dump()`) ya incluye el campo sin cambios en repos.
2. **Indice de texto:** `desired_text_weights["name2"] = 8` y `("name2", "text")` en el `IndexModel`. No se tocaron los pesos existentes, no se agregaron prefijos/silabas ni `name2Boost`.
3. **App settings:** `useProductName2: bool = False` y `productName2Label: str = "Nombre 2"` (max. 16, `BaseAppSetting`); equivalentes opcionales en `UpdateAppSetting`.
4. **Alcance:** `name2` vive en `Products` y en el snapshot operativo de ventas en espera y borradores; no llega a documentos finales (facturas, entradas, salidas, traslados emitidos, PDFs, listados ni impresiones).
5. **Tests:** nuevo `test/test_product_name2.py` (default, round-trip, PATCH parcial, limite 16 y peso 8 del indice). No se ejecutaron tests por indicacion.
6. **Verificacion:** `ruff check` y `ty check` sin issues.
7. **Sin commit.** Cambios locales en la rama `main`.

---

## Fecha: 2026-12-06 - Saldo inicial en movimientos de caja y arqueos
### Objetivo
Soportar el nuevo concepto de movimiento de caja "Saldo Inicial": un movimiento `type == "in"` cuyo motivo normalizado (trim + colapso de espacios + minúsculas) sea `"saldo inicial"` se clasifica aparte para mostrarse en línea propia en arqueos, sin restarlo de las "Entradas de caja" ni romper la compatibilidad de los totales existentes.

### Resumen de Implementacion
1. **Totales (`core/shift_register/shift_totals.py`):** `ShiftTotals` agrega `initialBalanceTotal` e `initialBalanceCount` (tras `cashOutTotal`, antes de `expectedCash`). Nuevo helper puro `is_opening_balance_reason(reason)` y constante `OPENING_BALANCE_REASON = "saldo inicial"`.
2. **Agregación (`cash_movement_totals_from_aggregation`):** ahora devuelve `(cashInTotal, cashOutTotal, initialBalanceTotal, initialBalanceCount)`. Acepta la forma nueva (`type` + `isOpeningBalance`) y la antigua (`_id` string o dict). `cashInTotal` sigue siendo inclusivo; el saldo inicial solo cuenta si el tipo es `in` y `isOpeningBalance` es `True`.
3. **`compute_shift_totals`:** acepta `initial_balance_total`/`initial_balance_count` y solo los reporta; no los vuelve a sumar a `expectedCash` ni a `grandTotal` (ya vienen dentro de `cash_in_total`). `close_shift.py` adaptado al desempaquetado de 4 valores.
4. **Mongo (`ShiftCashMovementsCollection`):** `get_type_totals_by_shift` y `get_type_totals_by_users_and_date` agregan `isOpeningBalance` (`$addFields`: type `in` AND `lower($trim($regexReplace($ifNull(reason, ""))))` == `"saldo inicial"`), agrupan por tipo + flag (+ `userId`) y proyectan campos planos.
5. **Modelos:** `BaseShift` (ShiftInDb/ShiftPreview) y `ShiftArqueoTotals` agregan los mismos dos campos en el mismo orden relativo; el test de paridad sigue pasando. `UserCashArqueoSummaryResponse` también los expone.
6. **Composite de usuarios:** el controller suma a `initialBalanceTotal`/`initialBalanceCount` las filas marcadas y mantiene `cashInMovementsTotal`/`cashInMovementsCount` inclusivos.
7. **Tests:** `test/test_shifts.py` cubre normalización del motivo, clasificación por formas nueva/legacy, caso `out` con motivo "Saldo Inicial" que no clasifica y no doble conteo en totales; `test/test_composite_users_cash_arqueo.py` agrega filas con `isOpeningBalance` y verifica los campos nuevos conservando las expectativas inclusivas.
8. **Verificación:** `ruff check` y `ty check` sin issues; `pytest -q` **711 passed**.
9. **Sin commit.** Cambios locales en la rama `main`.

---

## Fecha: 2026-12-12 — Variantes de Producto (Fase 1, backend)
### Objetivo
Implementar el backend de variantes de producto con **Producto Padre + Hijos reales** (SKUs independientes), configuración global `useProductVariants`/`variantAttributes`, creación/altas transaccionales, precios masivos, consultas agrupadas con `children`, escaneo exacto por código y bloqueo transaccional del padre.

### Resumen de Implementación
1. **AppSettings:** `VariantAttributeDefinition` (`name` 1..32, `values` normalizados, sin duplicados case-insensitive); `useProductVariants: bool = False` y `variantAttributes: list[...] = []` en `BaseAppSetting`/`UpdateAppSetting`; `AppSettingsPolicy.use_product_variants` y `variant_attributes` con defaults conservadores.
2. **Producto:** campos `isVariantParent`, `parentId`, `variantAxes`, `variantAttributes` en `BaseProduct`; `children` recursivo en `ProductInDbInBranch`; DTOs `VariantChildInput`, `CreateProductWithVariantsRequest`, `AddVariantsToParentRequest`, `BulkUpdateVariantPricesRequest`. `UpdateProduct` solo expone `variantAxes`/`variantAttributes`.
3. **Policy pura:** `core/policies/products/product_variant_policy.py` valida 1..2 ejes, padre solo `item`, sin nietos, atributos exactos, combinaciones únicas, genera nombre/código ASCII con colisión `-2`, calcula stock consolidado y rango de precios, y expone `ensure_not_variant_parent`.
4. **Creación transaccional:** `process_create_product_with_variants` valida settings/policy, genera códigos, inserta padre + hijos, cuentas y perfiles en todas las sucursales, stats en sucursales comerciales y kárdex inicial por hijo con cantidad > 0. `process_add_variants_to_parent` hereda campos maestros, rechaza combinaciones existentes (incluidas inactivas), respeta el límite de 200 hijos y copia precios de un hermano si se solicita.
5. **Consultas:** `_build_product_filters` acepta `parent_id`, `only_root_products` y `exclude_variant_parents`; se propagan por paginado, búsqueda global, búsqueda por sucursal, listado y stream. Nuevo índice `(parentId, isDeleted, isActive)`. Carga de `children` en lote con fallback de cuenta/perfil en cero; nuevo `fetch_product_in_branch_by_exact_code` y `fetch_variant_children_by_parent_ids`.
6. **Endpoints:** `POST /products/with-variants`, `GET/POST /products/{parent_id}/variants`, `PATCH /products/{parent_id}/variants/bulk-prices`, `GET /products/branch/{branch_id}/by-code/{code}`. Flags nuevos en `ProductFilterParams`: `includeChildren`, `onlyRootProducts`, `excludeVariantParents`, `parentId`.
7. **Guards:** `fetch_product_types_map`, `fetch_product_types_and_price_factors_map`, `ensure_inventory_products` y `fetch_product_price_unit_factors_map` rechazan padres con `No se puede operar directamente sobre un producto padre; seleccione una variante.` Cobertura verificada en facturas, órdenes, compras, entradas/salidas, transferencias, ajustes, notas de crédito/devoluciones y anulaciones.
8. **Edición/borrado:** bloqueo de `productType` en padre/hijo, ejes inmutables con hijos, propagación de campos maestros y regeneración de nombres, desactivación en cascada (sin reactivación automática), validación de atributos de hijos contra el padre y soft-delete del árbol en un solo `bulk_write`.
9. **Tests:** nuevo `test/test_product_variants.py` (23 casos) cubre defaults/retrocompatibilidad, validaciones de ejes/atributos, servicios/no inventariables, nietos, duplicados, nombres/códigos con acentos y colisiones, stock/rango de precios, guards, settings apagado, rechazo de `POST /products` normal, creación transaccional con mocks, duplicados con hijos inactivos, propagación/desactivación en cascada del padre, inmutabilidad de ejes, duplicados de hermanos en edición y validaciones de precios masivos.
10. **Documentación:** nueva ficha [`wiki/modules/product_variants.md`](wiki/modules/product_variants.md) y actualización de [`wiki/modules/INDEX.md`](wiki/modules/INDEX.md).
11. **Verificación:** `ruff check` y `ty check` sin issues; `pytest -q` **991 passed** (las 2 fallas de `test_discord_service.py` son preexistentes por el branding Neptuno/Kardex, ajenas a esta feature). `python -c "import main"` OK.
12. **Sin commit.** Cambios locales en la rama `main`.

### Correcciones de revisión — ronda 1 (histórico)
1. **Solicitudes de ajuste:** `LoadProductsStep` aplica `ProductVariantPolicy.ensure_not_variant_parent` después de validar inventariables; el pipeline completo queda cubierto porque entrada/salida dependen de ese step.
2. **Importaciones a sucursal:** `_load_existing_products_lookup` excluye padres de `by_code`/`by_name_brand`; `_resolve_branch_inventory_rows` devuelve error de fila si llega un padre; `process_branch_inventory_import` valida con la policy antes de tocar cuentas/perfiles.
3. **Valores iniciales:** `initialQuantity`, `initialCost`, `initialPrice`, `defaultSalePrice1` y `salePrice1..6` usan `ge=0`.
4. **Propagación de `None`:** el PATCH descarta `null` en campos no nullable y la propagación padre→hijos conserva el valor existente para `unitName`, `brandName`, `taxCategory`, `hasIva` y `fiscalProps`.
5. **Exportación de precios:** usa `excludeVariantParents=True`; incluye hijos y productos simples.
6. **Creación de variantes:** valida `parentId`/`variantAttributes` originales antes de normalizar. La rama de sucursal ya no elige una sucursal arbitraria si hay stock/costos/precios iniciales o copia de precios.
7. **Routing:** las rutas `/{parent_id}/variants` se movieron después de las estáticas; `GET /products/search/variants` llega a la búsqueda.
8. **Escaneo exacto:** filtra `isActive != False`, compara `code`/`altCode` case-insensitive y prioriza `code`. Los lookups de cuenta/perfil usan fallback `createdAt/updatedAt = 0`.
9. **Sucursales:** el repositorio valida `BranchesTool` para listados, búsquedas, detalle, by-code, variantes y precios masivos. `includeChildren` exige `0 < limit <= 50` y se rechaza en endpoints globales.
10. **Borrado:** el soft-delete del árbol corre en una transacción de MongoDB.
11. **Códigos:** `fetch_existing_product_codes` acepta `session` e `include_alt_codes`; se validan duplicados y colisiones de `code`/`altCode` dentro del request y contra la BD. Se agregaron índices no únicos `(productId, branchId)` a cuentas y perfiles.
12. **Stats:** solo se crean para la sucursal objetivo si es comercial, alineado con `process_create_product_with_data`.
13. **Rendimiento:** los lookups de cuenta/perfil corren después de paginar/ordenar/limitar.
14. **Limpieza:** se eliminaron `fetch_product_price_unit_factors_map`, `update_products_by_parent_id`, wrappers muertos del datasource y `ensure_not_variant_child`; se centralizaron `PROFILE_PRICE_KEYS` y el mensaje del guard.
15. **Tests:** `test_product_variants.py` ampliado a 37 casos; nuevos casos en `test_adjustment_request_pipeline.py` y `test_imports_branch_inventory.py`.
16. **Verificación:** `ruff check` y `ty check` sin issues; `pytest -q` **1009 passed**, 2 fallas preexistentes de `test_discord_service.py` por branding Neptuno/Kardex. `import main` + OpenAPI OK.
17. **Sin commit.** Cambios locales en la rama `main`.

### Correcciones de revisión — ronda 2
1. **Unicidad real de códigos:** `ProductsCollection` calcula `codeKey`/`altCodeKey` en todas las escrituras (`create_product`, `create_product_with_session`, `create_many_products`, `update_product_by_id`, `bulk_update_products_by_id`). Al vaciar `code`/`altCode` en un update se agrega `$unset` de la clave normalizada. Se agregaron índices únicos parciales `UniqueCodeKey` y `UniqueAltCodeKey`, manteniendo los índices no únicos de `code`/`altCode`. `DuplicateKeyError` y `BulkWriteError` 11000 se traducen a `InvalidOperation`; los `BulkWriteError` no duplicados se propagan.
2. **Validación previa:** `fetch_existing_product_codes` consulta `codeKey`/`altCodeKey` y `code`/`altCode` legacy con regex exacta case-insensitive, soporta prefijos y devuelve ambos tipos de identificador. El escaneo exacto prueba primero claves y solo cae al fallback legacy.
3. **Backfill:** sin migración destructiva; los legacy siguen por fallback y se normalizan al actualizarse/importarse. Documentado en la wiki.
4. **H2:** `fetch_products_in_branch_by_ids` ahora usa `_build_product_filters(branch_id=..., exclude_variant_parents=True, id in ...)`.
5. **H3:** cuentas y perfiles genéricos validan `ensure_not_variant_parent`. Perfil de producto inexistente responde `ProductNotFound`.
6. **H5:** PATCH distingue `[]`/`{}` según el rol: padre sin ejes es error, hijo sin atributos es error, y los vacíos en simple/hijo/padre se omiten cuando son no-op.
7. **H6:** `_attach_children_to_parents` cuenta hijos y rechaza más de 500 en una página, sin truncar.
8. **H7:** borrado de padre bloquea si los hijos tienen stock, stock comprometido o movimientos; se añadieron consultas bulk de cuentas y transacciones.
9. **H8:** creación/edición de solicitudes de ajuste valida padres en `_build_items`.
10. **H11:** el stream de exportación rechaza `includeChildren`.
11. **H10:** tests fortalecidos de exportación, creación, altas, precios masivos, cuentas/perfiles, PATCH de ejes/atributos, límite de hijos, borrado y solicitudes de ajuste. `test_product_variants.py` quedó con **61 casos**.
12. **H9:** sin índice único `(branchId, productId)` en cuentas/perfiles por falta de migración segura de duplicados; riesgo de concurrencia documentado.
13. **Verificación:** `ruff` y `ty` sin issues; `pytest -q` **1033 passed**, 2 fallas preexistentes de `test_discord_service.py` por branding Neptuno/Kardex. `import main` + OpenAPI OK. Falta prueba de integración con MongoDB real.
14. **Sin commit.** Cambios locales en la rama `main`.
