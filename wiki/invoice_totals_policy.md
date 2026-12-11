# InvoiceTotalsPolicy — reparto de centavos en facturas y pedidos

> **Policy pura de cálculo.** Vive en `core/policies/invoices/` y es la fuente de verdad del algoritmo de totales. El frontend replica la misma lógica en Dart; cualquier cambio debe hacerse primero aquí.

---

## 1. Problema que resuelve

El cálculo histórico redondeaba cada línea por separado. Con precios fraccionarios (`priceUnitFactor > 1`), descuentos porcentuales o descuentos globales, la suma de las líneas podía diferir en uno o más centavos de la cabecera.

`InvoiceTotalsPolicy` evita esa deriva:

- calcula los importes intermedios en **micro-centavos** (`1 centavo = 1_000_000 micros`);
- redondea una sola vez el subtotal, los descuentos de línea y el descuento global;
- reparte los centavos residuales entre las líneas para que la suma de líneas cuadre exactamente con la cabecera;
- mantiene todos los campos públicos como `int` en centavos, sin cambiar los contratos HTTP ni los modelos de MongoDB.

La policy **no recalcula IVA**: deja consistentes los subtotales y descuentos que sirven de base. La capa fiscal calcula el impuesto después (ver §6).

---

## 2. Ubicación y contrato

- **Archivo:** `packages/kardex-business/src/kardex/core/policies/invoices/invoice_totals_policy.py`
- **Exports:** `kardex.core.policies` y `kardex.core.policies.invoices`.
- **Pureza:** no importa FastAPI, Mongo, `AppSettingsTool`, `session` ni hace IO. Solo recibe datos y devuelve un resultado inmutable.

### 2.1. Entradas

| Tipo | Campos |
| :--- | :--- |
| `InvoiceLineInput` | `index: int`, `price: int`, `quantity: int`, `price_unit_factor: int = 1`, `discount_type: "none" / "percentage" / "amount"`, `discount_value: int = 0` |
| `InvoiceTotalsInput` | `lines: Sequence[InvoiceLineInput]`, `discount_type: InvoiceDiscountType` (opcional), `discount_value: int = 0`, `round_up: bool = False` |

`index` es el identificador de la línea dentro del documento y se usa para desempatar el reparto de residuales.

### 2.2. Salidas

| Tipo | Campos |
| :--- | :--- |
| `InvoiceLineResult` | `index`, `sub_total`, `total_discount`, `total` |
| `InvoiceTotalsResult` | `lines`, `sub_total`, `item_discounts`, `items_net_total`, `invoice_discount`, `total` |

### 2.3. Invariantes garantizadas

```text
Σ line.sub_total      = result.sub_total
Σ line.total_discount = result.item_discounts
Σ line.total          = result.items_net_total
result.total          = result.items_net_total - result.invoice_discount
0 ≤ line.total_discount ≤ line.sub_total
0 ≤ result.total
```

Estas invariantes son la razón de existir de la policy: la cabecera y las líneas nunca se desalinean por redondeo.

---

## 3. Modo normal (micro-centavos)

Es el modo por defecto (`round_up=False`) y el que usan facturas nuevas y pedidos/cotizaciones.

### 3.1. Cálculo por línea

Para cada línea:

1. Se normalizan los valores de entrada:
   - `factor = max(price_unit_factor, 1)`
   - `quantity = max(quantity, 0)`
   - `price = max(price, 0)`
2. Bruto en micro-centavos:

   ```text
   gross_micros = half_up(price × quantity × 1_000_000 / factor)
   ```

3. Descuento de línea:
   - **percentage:** `half_up(gross_micros × pct / 100)`, con `pct` limitado a `0..100`.
   - **amount:** `min(max(value, 0) × 1_000_000, gross_micros)`.
   - **none:** `0`.

### 3.2. Totales antes del reparto

```text
gross_sum    = Σ gross_micros
discount_sum = Σ discount_micros
net_sum      = gross_sum - discount_sum
```

- `sub_total = half_up(gross_sum / 1_000_000)`
- `item_discounts = clamp(half_up(discount_sum / 1_000_000), 0, sub_total)`
- `items_net_total = sub_total - item_discounts`

El descuento global se calcula sobre `net_sum`:

- **percentage:** `half_up(net_sum × pct / 100)`, con `pct` limitado a `0..100`.
- **amount:** `min(max(value, 0) × 1_000_000, net_sum)`.
- **none:** `0`.

Luego se redondea a centavos y se limita a `0..items_net_total`.

### 3.3. Reparto de residuales

El reparto se hace con el método del **mayor remainder**:

1. Para cada línea se separa la parte entera y el residuo:
   - `base = floor(micros / 1_000_000)`
   - `remainder = micros % 1_000_000`
2. El residual es `target - Σ base`.
3. Se ordenan las líneas por `remainder` descendente y, en empate, por `index` ascendente.
4. Se asigna un centavo por vuelta a cada línea en ese orden hasta agotar el residual.
5. En los descuentos, una línea nunca recibe más centavos que su propio subtotal (`capacity = sub_total`).

Se aplica dos veces: una para los subtotales de línea y otra para los descuentos de línea.

### 3.4. Ejemplos

**Tres líneas de 100 con `priceUnitFactor=3`:**

| Línea | Bruto (micros) | Subtotal | Descuento | Total |
| :--- | :--- | ---: | ---: | ---: |
| 0 | 33 333 333 | 34 | 0 | 34 |
| 1 | 33 333 333 | 33 | 0 | 33 |
| 2 | 33 333 333 | 33 | 0 | 33 |
| **Total** | | **100** | **0** | **100** |

El residual de un centavo va a la línea 0 por el desempate de `index`.

**Tres líneas de 1¢ con 50% de descuento de línea:**

| Línea | Subtotal | Descuento | Total |
| :--- | ---: | ---: | ---: |
| 0 | 1 | 1 | 0 |
| 1 | 1 | 1 | 0 |
| 2 | 1 | 0 | 1 |
| **Total** | **3** | **2** | **1** |

**Caso mixto (paridad cross-stack):** el test `test_mixed_discounts_keep_header_and_lines_consistent` produce `sub_total=299`, `item_discounts=14`, `items_net_total=285`, `invoice_discount=14`, `total=271`.

---

## 4. Modo legado (`round_up=True`)

Reproduce el comportamiento histórico de `roundUpInvoiceTotals`. Solo se activa cuando la bandera global está encendida y el modo fiscal está apagado.

1. Bruto de línea en centavos: `half_up(price × quantity / factor)`.
2. Subtotal de línea: se redondea **hacia arriba** a la siguiente unidad entera de la moneda (`100` centavos).
3. Descuento de línea:
   - porcentaje sobre el subtotal ya redondeado, o monto directo;
   - se redondea **hacia abajo** a la unidad entera anterior;
   - se limita al subtotal.
4. Descuento global: porcentaje o monto sobre `items_net_total`, redondeado hacia abajo a unidad entera.
5. Total: `max(0, items_net_total - invoice_discount)`.

Ejemplo: línea de `1012` con 10% de descuento de línea y 10% global:

| Concepto | Valor |
| :--- | ---: |
| Subtotal legado | 1100 |
| Descuento de línea | 100 |
| Neto de líneas | 1000 |
| Descuento global | 100 |
| **Total** | **900** |

> **Importante:** `round_up=False` no significa “sin policy”. Significa modo normal en micro-centavos. El modo legado es solo una rama de compatibilidad.

---

## 5. Integración en el backend

| Punto | Archivo | Comportamiento |
| :--- | :--- | :--- |
| Normalización de facturas | `core/invoice_register/process_invoice.py` → `normalize_invoice_discounts` | Construye el input desde cada `SaleItem`, delega en la policy y escribe `subTotal`, `totalDiscount`, `total`, `discountType`, `discountPercentage`, `itemDiscounts`, `invoiceDiscount` y `total`. |
| Facturas directas y anónimas | `process_invoice.py` → `process_invoice` / `process_anon_invoice` | Llaman a `normalize_invoice_discounts` después de preparar inventario y antes de pagos mixtos y proveedor fiscal. |
| Origen de `round_up` | `core/invoice_register/invoice_register.py` + `AppSettingsPolicy.round_up_invoice_totals` | Pasa `round_up` a la normalización. Con `use_fiscal=True` la bandera se fuerza a `False`. |
| Creación de pedidos | `core/order_register/process_order.py` → `normalize_order_totals` | Recalcula líneas y cabecera antes de persistir el pedido. Siempre usa modo normal (`round_up=False`). |
| Actualización de pedidos con líneas | `app/api/v1/orders/orders_controller.py` → `update_order_draft_by_id` | Normaliza copias de `saleItems` con `normalize_order_items_and_totals` y persiste las líneas ajustadas. |
| Actualización solo de descuento | `orders_controller.py` + `compute_order_global_discount` | Usa una línea sintética sobre el neto persistido para recalcular el descuento global sin alterar líneas históricas. |
| Respuesta pública | `core/policies/__init__.py` | Reexporta la policy y sus dataclasses; `test_policies_public_api.py` verifica el contrato. |

Flujo típico de una factura nueva:

```text
inventario → normalize_invoice_discounts → pagos mixtos → proveedor fiscal → persistencia
```

El proveedor fiscal recibe los `SaleItem` ya normalizados. En Honduras SAR calcula `item.iva` y puede ajustar `create_invoice.total` si los precios no incluyen impuesto.

---

## 6. Alcance y exclusiones

- **No cambia los tipos de dinero:** todo sigue siendo `int` en centavos. No hay migración a decimal.
- **No toca `cost` ni `totalCost`:** el costo se calcula por separado (`calculate_line_amount`).
- **No reparte IVA:** la policy trabaja antes de impuestos. La capa fiscal calcula el IVA sobre los subtotales normalizados y puede ajustar el total final.
- **No modifica `iva`, pagos, saldos, caja ni kárdex.**
- **No recalcula documentos históricos:** solo facturas nuevas y pedidos nuevos/actualizados explícitamente.
- **Pedidos y cotizaciones no usan el modo legado:** `normalize_order_items_and_totals` siempre pasa `round_up=False`.
- **`InvoiceRoundingPolicy`:** conserva los helpers históricos de redondeo a unidades enteras. El flujo nuevo no la invoca; `InvoiceTotalsPolicy` absorbe el modo legado. Su retiro es una tarea de limpieza separada.

---

## 7. Pruebas

| Archivo | Cobertura |
| :--- | :--- |
| `test/test_invoice_totals_policy.py` | Especificación de la policy: factor 3, descuentos porcentuales y por monto, límites, valores negativos/cero, modo legado, caso mixto y factura vacía. |
| `test/test_invoice_discounts.py` | Integración con `normalize_invoice_discounts`, incluido el fallback de subtotal cuando falta precio o cantidad. |
| `test/test_order_global_discount.py` | Normalización de pedidos, reparto de residuales, creación vs actualización y descuento solo sobre el neto persistido. |
| `test/test_price_unit_factor.py` | Interacción con `priceUnitFactor` y subtotales inflados. |
| `test/test_policies_public_api.py` | Exports públicos de la policy y sus dataclasses. |

Comando dirigido:

```powershell
.venv\Scripts\python.exe -m pytest test/test_invoice_totals_policy.py test/test_invoice_discounts.py test/test_order_global_discount.py test/test_price_unit_factor.py -q
```

---

## 8. Paridad y mantenimiento

1. **Backend primero:** cualquier cambio de algoritmo se implementa y prueba aquí.
2. **Replicar en Dart:** el espejo vive en `packages/kardex_business/lib/src/core/policies/invoices/invoice_totals_policy.dart`. Mantener las mismas fórmulas, límites, fallback y desempate por `index`.
3. **No duplicar aritmética:** controllers, vistas y modelos no deben reimplementar el reparto. Deben construir el input, llamar a la policy y aplicar el resultado.
4. **Actualizar pruebas de paridad:** los casos de `test_invoice_totals_policy.py` deben tener equivalentes en `test/invoice_totals_policy_test.dart`.
5. **Mantener el contrato:** no cambiar los campos `int` ni los nombres `camelCase` de los modelos persistidos.
