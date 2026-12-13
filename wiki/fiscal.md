# Capa Fiscal — Arquitectura Extensible (Fase 0)

Documentación técnica de la **capa fiscal extensible** de `kardex-server`, diseñada para soportar múltiples regímenes fiscales (Honduras SAR, El Salvador DTE, etc.) de forma **opt-in** sin acoplar el núcleo de facturación ni romper documentos históricos.

> [!NOTE]
> Por defecto la capa fiscal inicia apagada (`enabled=False`, `country="NONE"`, `regime="none"`). Los tenants sin régimen fiscal activo continúan operando exactamente igual que antes, con `NoOpFiscalProvider`.

---

## 1. Arquitectura `Envelope + props` tipado

El diseño separa los campos estructurales comunes de cada país/régimen en un **envelope tipado** y deja las propiedades específicas de cada normativa dentro de diccionarios `props` / `fiscalProps`:

- **Envelope tipado:** campos comunes con tipos y valores por defecto seguros (`country`, `regime`, `documentType`, `fiscalStatus`, `fiscalNumber`, `taxBreakdown`, `taxCategory`, etc.).
- **Bolsa de extensión (`props` / `fiscalProps`):** `dict[str, Any]` para metadatos específicos de país (por ejemplo `cai`, `rangeEnd`, sello de recepción o código de generación) sin proliferar columnas por país en los modelos base.
- **Compatibilidad legacy:** los campos nuevos tienen valores por defecto o son `None`, por lo que documentos existentes en MongoDB validan sin migración previa.

```mermaid
flowchart LR
    AS["AppSettings.fiscal"] -->|"AppSettingsPolicy"| FP["FiscalPolicy"]
    FP -->|"allows_round_up_invoice_totals"| IR["InvoiceRegister._register_transaction"]
    FP -->|"resolve_fiscal_provider()"| FProv["FiscalProvider (NoOpFiscalProvider)"]
    IR -->|"round_up, fiscal_provider"| PI["process_invoice / process_anon_invoice"]
    PI -->|"prepare_before_issue / commit_after_save"| FProv
    FP -->|"FiscalInvoiceTemplatePolicy"| Tpl["InvoiceTemplateDecision"]
```

---

## 2. Modelos Comunes y Extensiones de Dominio

### 2.1. Modelos fiscales compartidos (`fiscal_models.py`)

- **Archivo:** `packages/kardex-business/src/kardex/repos/v1/common/models/fiscal_models.py`

Define los literales de país, régimen, estado fiscal, categorías tributarias y el envelope `InvoiceFiscalData`:

```python
FiscalCountry = Literal["NONE", "HN", "SV"]
FiscalRegime = Literal["none", "hondurasSar", "elSalvadorDte"]
FiscalStatus = Literal[
    "notApplicable",
    "issued",
    "pendingContingency",
    "rejected",
    "invalidated",
]
TaxCategory = Literal["taxed", "exempt", "exonerated", "nonSubject", "zeroRate"]
ProductTaxCategory = Literal["taxed", "exempt", "nonSubject", "zeroRate"]
```

```python
class FiscalTaxLine(BaseModel):
    rate: float = Field(ge=0, le=100)
    baseAmount: int = Field(default=0, ge=0)
    taxAmount: int = Field(default=0, ge=0)


class FiscalTaxBreakdown(BaseModel):
    taxLines: list[FiscalTaxLine] = Field(default_factory=list)
    exemptAmount: int = 0
    exoneratedAmount: int = 0
    nonSubjectAmount: int = 0
    zeroRateAmount: int = 0
    totalTax: int = 0
    withheldTax: int = 0
    perceivedTax: int = 0


class InvoiceFiscalData(BaseModel):
    country: str = "NONE"
    regime: str = "none"
    documentType: str = ""
    fiscalStatus: FiscalStatus = "notApplicable"
    fiscalNumber: str = ""
    currencyCode: str | None = None
    exchangeRateAtIssue: float | None = None
    taxBreakdown: FiscalTaxBreakdown = Field(default_factory=FiscalTaxBreakdown)
    props: dict[str, Any] = Field(default_factory=dict)
```

### 2.2. Configuración global (`AppSettings.fiscal`)

- **Archivo:** `packages/kardex-business/src/kardex/repos/v1/app_settings/models/app_setting_model.py`

```python
class FiscalSettings(BaseModel):
    enabled: bool = False
    country: FiscalCountry = "NONE"
    regime: FiscalRegime = "none"
    pricesIncludeTax: bool = True
    props: dict[str, Any] = Field(default_factory=dict)


class UpdateFiscalSettings(BaseModel):
    enabled: bool | None = None
    country: FiscalCountry | None = None
    regime: FiscalRegime | None = None
    pricesIncludeTax: bool | None = None
    props: dict[str, Any] | None = None
```

En `BaseAppSetting` se expone `fiscal: FiscalSettings = Field(default_factory=FiscalSettings)` (y `fiscal: UpdateFiscalSettings | None = None` en `UpdateAppSetting`).

### 2.3. Facturas, líneas, clientes y productos

| Modelo | Archivo | Campos fiscales agregados |
| :--- | :--- | :--- |
| `BaseInvoice` | `kardex/repos/v1/invoices/models/invoice_model.py` | `fiscalData: InvoiceFiscalData \| None = None` |
| `SaleItem` | `kardex/repos/v1/common/models/sale_item.py` | `taxCategory: TaxCategory = "taxed"`, `taxRate: float = Field(default=0.0, ge=0, le=100)`, `fiscalProps: dict[str, Any] = Field(default_factory=dict)` |
| `ClientInfo` | `kardex/repos/v1/common/models/client_info.py` | `fiscalProps: dict[str, Any] = Field(default_factory=dict)` |
| `BaseClient` / `UpdateClient` | `kardex/repos/v1/clients/models/client_model.py` | `fiscalProps: dict[str, Any] = Field(default_factory=dict)` (y `dict[str, Any] \| None = None` en `UpdateClient`) |
| `BaseProduct` / `UpdateProduct` | `kardex/repos/v1/products/models/product_model.py` | `taxCategory: ProductTaxCategory = "taxed"`, `customTaxRate: float \| None = Field(default=None, ge=0, le=100)`, `fiscalProps: dict[str, Any] = Field(default_factory=dict)` |

---

## 3. Regla de `_flatten_update` en `AppSettingsRepository`

- **Archivo:** `packages/kardex-business/src/kardex/repos/v1/app_settings/app_settings_repository.py`

Al hacer `PATCH` sobre `app_settings`, `_flatten_update` convierte el diccionario parcial en rutas con punto para `$set` de MongoDB, evitando sobrescribir objetos anidados completos. Para `fiscal` aplica una regla mixta:

1. **Protección de primer nivel:** `fiscal`, `fiscal.enabled`, `fiscal.country`, `fiscal.regime`, `fiscal.pricesIncludeTax` y `fiscal.props` ignoran valores `None` (no se emiten en `$set`, evitando corromper `AppSettingInDb`).
2. **`None` permitido dentro de `fiscal.props.*`:** cualquier subclave dentro de `fiscal.props` sí emite `None` para poder limpiar o anular atributos específicos del país.
3. **Limpieza explícita con `props={}`:** cuando llega `fiscal.props == {}`, se emite `"fiscal.props": {}` explícitamente para vaciar el diccionario vía `PATCH`.

```python
_FISCAL_PROTECTED_PATHS = frozenset(
    {
        FISCAL_SETTINGS_KEY,
        f"{FISCAL_SETTINGS_KEY}.enabled",
        f"{FISCAL_SETTINGS_KEY}.country",
        f"{FISCAL_SETTINGS_KEY}.regime",
        f"{FISCAL_SETTINGS_KEY}.pricesIncludeTax",
        FISCAL_PROPS_PATH,
    }
)


def _is_protected_nested_path(path: str) -> bool:
    if path in _FISCAL_PROTECTED_PATHS:
        return True
    return any(
        path == key or path.startswith(f"{key}.")
        for key in _NON_NULLABLE_NESTED_KEYS
    )
```

```python
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else key
        if value is None and _is_protected_nested_path(path):
            continue
        if isinstance(value, dict):
            if value:
                flat.update(_flatten_update(value, path))
            elif path == FISCAL_PROPS_PATH:
                flat[path] = {}
        else:
            flat[path] = value
```

---

## 4. Policies Fiscales y `round_up_invoice_totals`

- **Archivos:**
  - `packages/kardex-business/src/kardex/core/policies/fiscal/fiscal_policy.py`
  - `packages/kardex-business/src/kardex/core/policies/app_settings/app_settings_policy.py`

### 4.1. `FiscalPolicy`

Interpreta `FiscalSettings` sin I/O. Un punto clave es que el modo fiscal solo se considera activo cuando **ambos** se cumplen (`enabled == True` y `regime != "none"`):

```python
    @property
    def is_fiscal_enabled(self) -> bool:
        """Indica si el modo fiscal está habilitado con un régimen activo."""
        return (
            self._settings is not None
            and self._settings.enabled
            and self._settings.regime != FiscalRegimeEnum.NONE.value
        )

    @property
    def allows_round_up_invoice_totals(self) -> bool:
        """Indica si se permite redondear hacia arriba los totales de factura."""
        return not self.is_fiscal_enabled
```

### 4.2. Desactivación automática de `round_up_invoice_totals`

En `AppSettingsPolicy`, cuando `use_fiscal` es `True`, `round_up_invoice_totals` devuelve `False` automáticamente aunque la bandera `roundUpInvoiceTotals` esté encendida en base de datos, evitando alteraciones de centavos incompatibles con cálculos tributarios:

```python
    @property
    def round_up_invoice_totals(self) -> bool:
        """Indica si las facturas nuevas redondean sus totales hacia arriba."""
        if self.use_fiscal:
            return False
        if self._settings is None:
            return False
        return self._settings.roundUpInvoiceTotals
```

Este bloqueo desactiva únicamente el **modo legado** de redondeo hacia unidades enteras. La normalización normal de `InvoiceTotalsPolicy` sigue ejecutándose en micro-centavos para que líneas y cabecera cuadren; el IVA se calcula después en el proveedor fiscal sobre los subtotales ya normalizados. Ver [`invoice_totals_policy.md`](./invoice_totals_policy.md).

### 4.3. `FiscalInvoiceTemplatePolicy`

Resuelve qué plantilla de impresión/representación corresponde a una factura (`InvoiceTemplateDecision`):

| Caso | Condición | Resultado (`InvoiceTemplateKind`) | Flags requeridos |
| :--- | :--- | :--- | :--- |
| Factura emitida con `fiscalData` | `fiscalData.regime == "hondurasSar"` | `HONDURAS_SAR` | `requires_cai_block`, `requires_amount_in_words` |
| Factura emitida con `fiscalData` | `fiscalData.regime == "elSalvadorDte"` y `documentType == "03"` | `EL_SALVADOR_DTE_CCF` | `requires_qr_code`, `requires_json_attachment` |
| Factura emitida con `fiscalData` | `fiscalData.regime == "elSalvadorDte"` y otro `documentType` | `EL_SALVADOR_DTE_FACTURA` | `requires_qr_code`, `requires_json_attachment` |
| Factura histórica sin `fiscalData` | `invoice_fiscal_data is None` y `is_preview=False` | `STANDARD` | Todos `False` (aunque haya un régimen activo hoy) |
| Vista previa | `invoice_fiscal_data is None` y `is_preview=True` y `is_fiscal_enabled` | Según `fiscal_policy.regime` | Según régimen activo |

---

## 5. `FiscalProvider` e Integración en `InvoiceRegister`

- **Proveedor:** `packages/kardex-business/src/kardex/core/fiscal/fiscal_provider.py`
- **Orquestador:** `packages/kardex-business/src/kardex/core/invoice_register/invoice_register.py`
- **Procesadores transaccionales:** `packages/kardex-business/src/kardex/core/invoice_register/process_invoice.py`

### 5.1. Contrato `FiscalProvider` y `NoOpFiscalProvider`

```python
class FiscalProvider(Protocol):
    """Contrato de integración fiscal para el ciclo de vida de facturas."""

    async def prepare_before_issue(
        self, create_invoice: CreateInvoice, *, session: Any = None
    ) -> None: ...

    async def commit_after_save(
        self, invoice: InvoiceInDb, *, session: Any = None
    ) -> None: ...

    async def invalidate(
        self, invoice: InvoiceInDb, *, reason: str = "", session: Any = None
    ) -> None: ...
```

En Fase 0, `resolve_fiscal_provider(fiscal_policy)` retorna siempre `NoOpFiscalProvider()`, cuyos tres métodos son no-op asíncronos.

### 5.2. Conexión en `_register_transaction` → `process_invoice` / `process_anon_invoice`

En `InvoiceRegister._register_transaction`, antes de ejecutar `process_function` (`process_invoice` o `process_anon_invoice`), se lee la configuración actual, se evalúa `AppSettingsPolicy` y se inyectan `round_up` y `fiscal_provider`:

```python
        settings = await self.app_settings_tool.get_current_app_settings()
        policy = AppSettingsPolicy(settings)
        round_up = policy.round_up_invoice_totals
        fiscal_provider = resolve_fiscal_provider(policy.fiscal_policy)

        max_retries = 3
        for _ in range(max_retries):
            try:
                return await process_function(
                    create_invoice,
                    round_up=round_up,
                    fiscal_provider=fiscal_provider,
                )
```

Dentro de la sesión/transacción MongoDB tanto de `process_invoice` como de `process_anon_invoice`:

1. Tras `normalize_invoice_discounts(create_invoice, round_up=round_up)`, se invoca `await provider.prepare_before_issue(create_invoice, session=session)` (antes de insertar la factura).
2. Tras `create_invoice_with_session(...)` y validar `InvoiceInDb`, se invoca `await provider.commit_after_save(new_invoice_in_db, session=session)`.

---

## 6. Pruebas y Estado por Fases

### 6.1. Suite de pruebas (Fase 0)

- **Archivo:** `test/test_fiscal_phase0.py`

Cubre los contratos base de Fase 0:

- Valores por defecto de `BaseAppSetting.fiscal` (`enabled=False`, `country="NONE"`, `regime="none"`, `pricesIncludeTax=True`, `props={}`).
- Comportamiento de `_flatten_update`: ignora `None` en `fiscal` y sus claves de primer nivel, permite `None` en `fiscal.props.*`, emite `fiscal.props={}` cuando llega vacío y omite `fiscal.props=None`.
- Validación retrocompatible de modelos legacy (`ClientInfo`, `ClientInDb`, `ProductInDb`, `SaleItem`, `InvoiceInDb`) sin campos fiscales.
- Desactivación automática de `round_up_invoice_totals` en `AppSettingsPolicy` cuando `use_fiscal=True`, y habilitación cuando `regime="none"`.
- Resolución de `FiscalInvoiceTemplatePolicy` para facturas históricas (`STANDARD`), reimpresiones de otro régimen, Honduras SAR, El Salvador DTE (`01` Factura y `03` CCF) y vistas previas.
- Resolución y ejecución de `NoOpFiscalProvider` vía `resolve_fiscal_provider`.
- Round-trip de serialización de `FiscalTaxBreakdown` e `InvoiceFiscalData`.

### 6.2. Estado de implementación por fases

| Fase | Alcance | Estado |
| :--- | :--- | :--- |
| **Fase 0** | Arquitectura `Envelope + props`, modelos comunes, `_flatten_update`, `FiscalPolicy`, `FiscalInvoiceTemplatePolicy`, `FiscalProvider` / `NoOpFiscalProvider`, conexión en `InvoiceRegister` y tests base. | **Completa** (rama `feat/fiscal-honduras`) |
| **Fase 1A** | Implementación fiscal **Honduras (SAR — Autoimpresor / CAI)** para Factura `01`: `HondurasSarProvider`, `HondurasSarTaxPolicy` (ISV `15%`/`18%` + `round_half_up`), `HondurasSarValidationPolicy` (umbral `> L 10,000.00`, RTN, exonerados), `FiscalAuthorizationsCollection` / `Repository` / API `/v1/fiscal-authorizations` (consumo atómico, auto-transición `active → exhausted → next`, conciliación y reporte de no utilizados). Ver [documentación de Fase 1A](../../NUEVAS_FEATURES/facturacion_electronica/implementation_doc/01_fase1a_honduras_sar.md). | **Completa** (rama `feat/fiscal-honduras`, `746 passed`) |
| **Fase 1B** | Emisión fiscal de **Nota de Crédito (`06`)** Honduras SAR para devoluciones y ajustes por monto: `BaseCreditNote.fiscalData` / `UpdateCreditNote.fiscalData`, `HondurasSarProvider.prepare_credit_note_on_approval` (consumo atómico CAI `06`, desglose ISV y referencia a factura origen), integración en `approve_credit_note.py` y `reverse_credit_note.py` (`fiscalStatus = "invalidated"`). Ver [documentación de Fase 1B](../../NUEVAS_FEATURES/facturacion_electronica/implementation_doc/02_fase1b_honduras_nc.md). | **Completa** (rama `feat/fiscal-honduras`, `753 passed in 5.53s`) |
| **Fase 2** | Implementación fiscal **El Salvador (DTE)**: proveedor DTE (`01` Factura, `03` CCF), firma/transmisión, contingencia, QR y adjunto JSON. | Pendiente |
