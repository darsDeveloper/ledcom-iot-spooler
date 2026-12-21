# Especificaciones Técnicas — LEDCOM IoT Spooler Fiscal & RAW

## 1. Arquitectura General

El sistema divide responsabilidades entre la nube (**Odoo 18**) y la estación física (**Windows**):

- **Odoo 18 (`ledcom_iot_spooler`)**: gestiona la lógica contable/comercial, crea registros auditables en `ledcom.iot.job` (con `job_uuid` idempotente), construye el payload fiscal en Bolívares, expone endpoints HTTPS autenticados por token y guarda los resultados (`fiscal_invoice_number`, `iot_fiscal_machine_serial`).
- **LEDCOM IoT Spooler (este repositorio)**: corre en la PC de caja como aplicación Windows sin consola (`pythonw.exe` o `LEDCOM-IoT-Spooler.exe`), levanta un servidor HTTP local en `127.0.0.1:8899` (FastAPI + Uvicorn) y mantiene un hilo en segundo plano (`OdooSyncWorker`) hacia Odoo.

### Enrutamiento Híbrido Seguro
Cuando el usuario dispara una impresión fiscal desde el navegador de Odoo (`static/src/js/iot_client.js`):
1. El cliente OWL consulta `GET http://127.0.0.1:8899/health` (timeout `500 ms`) y verifica que el `terminal_id` local coincida con el terminal asignado a la caja de la orden.
2. **Camino Rápido Local (`local_browser`, `< 50 ms`):** si coincide, el navegador envía el JSON directo a `http://127.0.0.1:8899/fiscal/...`, recibe el resultado síncrono y lo registra en Odoo mediante `rpc_report_local_result`.
3. **Camino Cola Remota (`remote_queue`, `~1–2 s`):** si `127.0.0.1:8899` no responde o pertenece a otra caja, el trabajo permanece en estado `pending` en Odoo hasta que el `OdooSyncWorker` de la PC de caja correcta lo recoge por *polling* HTTPS, lo procesa y devuelve el resultado.

---

## 2. Seguridad y Persistencia

### Persistencia de Datos (`config.py`)
- Cuando se ejecuta en desarrollo: `data/config.json` y `logs/iot_spooler.log` se crean en la raíz del proyecto.
- Cuando se ejecuta compilado (`LEDCOM-IoT-Spooler.exe`, `sys.frozen == True`):
  - **Archivos escribibles** (`data/config.json`, `logs/iot_spooler.log`): se guardan junto al `.exe` (`APP_DIR`).
  - **Recursos empaquetados de solo lectura** (`ui/static/index.html`, `drivers/fiscal/dlls/*.dll`): se resuelven desde `sys._MEIPASS` (`RESOURCE_DIR`).

### Autenticación Local y Remota
- **Clave Local de Administrador:** almacenada con **PBKDF2-HMAC-SHA256** (100,000 iteraciones + salt aleatorio por clave). Clave inicial: `1234`. Al iniciar sesión (`POST /auth/login`), se emite un token temporal en memoria (TTL configurable, 30 min por defecto) que el Dashboard guarda únicamente en `sessionStorage` y envía en el header `X-IOT-ADMIN-TOKEN`.
- **Comunicación IoT → Odoo:** autenticada mediante el header `X-LEDCOM-IOT-TOKEN` (token único por registro `ledcom.iot.terminal`). En servidores locales multi-BD sin `dbfilter`, el cliente enlaza automáticamente la sesión con `GET /web?db=<database>`.

---

## 3. Referencia de API Local (`http://127.0.0.1:8899`)

### Endpoints Públicos / Operativos (Odoo Browser & Solo Lectura)
| Método | Ruta | Descripción |
| :--- | :--- | :--- |
| `GET` | `/` | Dashboard Web local |
| `GET` | `/health` | Estado del servicio, modo, `terminal_id`, conexión Odoo y contador de pruebas pendientes |
| `GET` | `/activity` | Historial reciente de operaciones (pestaña Actividad) |
| `GET` | `/catalog/fiscal` | Catálogo de fabricantes/modelos fiscales registrados y su esquema de configuración |
| `POST` | `/fiscal/invoice` | Emisión de Factura Fiscal (idempotente por `job_uuid`) |
| `POST` | `/fiscal/credit-note` | Emisión de Nota de Crédito Fiscal (idempotente por `job_uuid`) |
| `POST` | `/receipt/print` | Impresión directa RAW ESC/POS 80mm |
| `POST` | `/label/print` | Impresión directa RAW TSPL / ZPL |

### Endpoints Protegidos (`Header: X-IOT-ADMIN-TOKEN`)
| Método | Ruta | Descripción |
| :--- | :--- | :--- |
| `POST` | `/auth/login` | Valida PIN y retorna `token` de sesión |
| `POST` | `/auth/logout` | Invalida sesión de administrador |
| `GET` | `/auth/status` | Verifica validez del token actual |
| `POST` | `/auth/change-pin` | Actualiza el PIN local (`current_pin`, `new_pin`) |
| `GET` / `POST` | `/config` | Lee o actualiza `config.json` (sin exponer hashes de seguridad) |
| `POST` | `/mode/{mode}` | Cambia entre `production` y `testing` |
| `GET` | `/printers/windows` | Lista impresoras instaladas en Windows (`win32print.EnumPrinters`) |
| `POST` | `/odoo/sync` | Ejecuta *heartbeat* y sincronización inmediata con Odoo |
| `GET` | `/fiscal/status` | Consulta estatus fiscal, serial, contadores y reloj |
| `POST` | `/fiscal/x-report` | Emite Corte X |
| `POST` | `/fiscal/z-report` | Emite Corte Z |
| `POST` | `/fiscal/memory-report` | Reportes de Memoria Fiscal y Auditora (por fechas o números) |
| `POST` | `/fiscal/cancel` | Cancela documento fiscal abierto |
| `POST` | `/fiscal/drawer` | Envía pulso de apertura de gaveta |
| `GET` | `/testing/pending` | Lista peticiones detenidas esperando decisión en Modo Testing |
| `POST` | `/testing/resolve/{job_uuid}` | Resuelve una petición pendiente con `ok` o código de error simulado |

---

## 4. Especificación del Driver Fiscal Rigazsa (NetSoft DLL v1.0)

Implementado en `drivers/fiscal/netsoft_rigazsa.py`:
- **Carga Singleton:** carga `rigazsaNetsoft-x64.dll` (Python 64-bit) o `rigazsaNetsoft.dll` (Python 32-bit) una sola vez por proceso mediante `ctypes.CDLL`, serializando todas las invocaciones bajo `threading.RLock` en `IoTSpooler`.
- **Conectividad:** soporta Serial/USB Virtual COM (`PFabrepuerto("<num_com>")`) y Wi-Fi TCP/IP (`PFabrepuertoWiFi("<ip>", "<puerto>")`).
- **Formatos exigidos por la DLL:**
  - `PFrenglon(desc, cantidad, monto, impuesto)`: cantidad `<nnnnn.nnn>` (3 decimales), precio `<nnnnnn.nn>` (2 decimales), impuesto `EEDD` (`"1600"`, `"0800"`, `"3100"`, `"0"` Exento, `"1"` Percibido).
  - `PFpagoMonto(monto)` y `PFpagoImpuesto(base_igtf)`: **entero sin punto incluyendo 2 decimales** (ej. `1500.50` → `"150050"`).
  - `PFDevolucion(razon, rif, num_factura, serial, AAMMDD, HHMM)`: abre Nota de Crédito y cierra con `PFtotal()` **sin** llamar `PFpagoMonto` (evita error `8F`).
  - Lectura de correlativos: `PFestatus("N")` + `PFultimo()` (Campo 8 = última factura, Campo 10 = último Z), `PFestatus("T")` + `PFultimo()` (última Nota de Crédito) y `PFSerial()` + `PFultimo()` (Serial y RIF fiscalizado).
- **Catálogo de Errores (Anexo 1):** incluye los códigos oficiales (`80` Sin Papel, `81` Tapa Abierta, `68` Requiere Corte Z, `5B` Límite Memoria Fiscal, `1D` Wi-Fi ocupado, `8F` Pago en devolución, `91` Datos devolución inválidos, `TO` Timeout, `NP` Puerto no abierto, etc.).

---

## 5. Impresión Directa RAW (Tickets 80mm y Etiquetas)

- **Tickets 80mm (`drivers/receipt/escpos_raw.py`):** genera secuencias binarias ESC/POS (codificación CP850 para español, alineación, negrita, doble tamaño, código de barras CODE128, QR, corte parcial `GS V 66 3` y pulso de gaveta `ESC p`) y las envía en modo `RAW` a `win32print` o TCP 9100 sin renderizar PDF ni abrir el diálogo de impresión.
- **Etiquetas (`drivers/label/raw_label.py`):** soporta plantillas **TSPL** (Xprinter / TSC / 4Barcode) y **ZPL** (Zebra) o envío de comandos RAW directos.

---

## 6. Extensibilidad: Cómo Agregar un Nuevo Fabricante Fiscal

1. Crear una nueva clase en `drivers/fiscal/<fabricante>_<modelo>.py` heredando de `BaseFiscalDriver` (`drivers/base.py`).
2. Definir `vendor_id`, `vendor_name`, `model_id`, `model_name`, `capabilities`, `config_schema()` y `error_catalog()`.
3. Registrar la clase en `register_drivers()` dentro de `app.py`:
   ```python
   fiscal_registry.register(MiNuevoDriverFiscal)
   ```
El Dashboard Web renderizará automáticamente el nuevo fabricante/modelo y sus campos de configuración desde `/catalog/fiscal`.
