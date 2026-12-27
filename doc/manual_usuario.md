# Manual de Usuario — LEDCOM IoT Spooler Fiscal

Este manual explica cómo instalar, configurar y operar **LEDCOM IoT Spooler** en las estaciones de caja de Windows conectadas a **Odoo 18**.

---

## 1. Instalación en la PC de Caja

1. Crea una carpeta fija en el equipo, por ejemplo: `C:\LEDCOM-IoT\`.
2. Copia el archivo **`LEDCOM-IoT-Spooler.exe`** dentro de esa carpeta (no requiere instalar Python ni librerías adicionales).
3. Haz doble clic sobre **`LEDCOM-IoT-Spooler.exe`**.
   - Aparecerá un ícono circular con la letra **L** en la bandeja del sistema (**Systray**, esquina inferior derecha de Windows).
   - Al lado del ejecutable se crearán automáticamente las carpetas `data\` (configuración) y `logs\` (registro técnico).
4. *(Opcional — Inicio automático con Windows):* presiona `Win + R`, escribe `shell:startup`, y crea allí un acceso directo a `C:\LEDCOM-IoT\LEDCOM-IoT-Spooler.exe`.

### Significado de los colores del ícono en el Systray
- **Amarillo (`L`):** Servicio en **Modo Testing** (simulador de pruebas, no imprime en máquina real).
- **Verde (`L`):** Servicio en **Modo Producción** y conectado en línea con Odoo.
- **Rojo (`L`):** Servicio en **Modo Producción** pero sin conexión con Odoo.

---

## 2. Acceso al Panel Web y Seguridad Local

1. Haz clic derecho sobre el ícono **L** en el Systray → **Abrir Panel Web (Dashboard)**, o entra en Chrome/Edge a:
   **`http://127.0.0.1:8899`**
2. **Vista para Cajeros (Bloqueada por defecto):**
   - Sin ingresar clave, el panel muestra **únicamente la pestaña `Actividad`** (solo lectura) donde el cajero puede verificar si las últimas facturas/tickets salieron `ok` o con error.
   - Los botones de cambio de entorno y toda la configuración permanecen ocultos.
3. **Acceso de Administrador / Soporte:**
   - Haz clic en **🔒 Desbloquear Admin** (esquina superior derecha) e ingresa la clave local (clave inicial de fábrica: **`1234`**).
   - **Recomendado:** al desbloquear por primera vez, ve a la pestaña **Odoo (Terminal)** → sección **Seguridad Local** y cambia la clave `1234` por una clave propia.
   - Al terminar de configurar, haz clic en **🔓 Bloquear** (o cierra la pestaña del navegador).

---

## 3. Emparejamiento con Odoo 18 (Multi-Empresa + Caja Fiscal 1 a 1)

### Paso A: Configurar el Terminal IoT en Odoo 18 (Global)
1. Ve a **Punto de Venta → Configuración → Terminales IoT → Nuevo**.
2. Asigna un nombre (ej. `PC Caja 1 - Gran Bazar`), código (ej. `IOT-BAZAR-01`) y selecciona las **Empresas Disponibles** (`company_ids`) que podrán compartir sus impresoras de tickets 80 mm y etiquetas RAW.
3. Guarda el registro y copia el **Token API del Terminal (Global)**.

### Paso B: Conectar el Spooler con Odoo (Pestaña `Odoo (Terminal)`)
1. Desbloquea el panel (`http://127.0.0.1:8899`) y entra a la pestaña **Odoo (Terminal)**.
2. Completa los campos:
   - Marca **Activar sincronización automática con Odoo**.
   - **URL de Odoo:** `https://www.ledcomtienda.com` (producción) o `http://localhost:18069` (pruebas locales).
   - **Base de Datos:** déjalo vacío en Odoo.sh; en servidores locales multi-BD escribe el nombre (ej. `odoo_ledcom_dev`).
   - **Token API Global del Terminal:** pega el token copiado del Terminal IoT.
3. Pulsa **Guardar Conexión** y **Sincronizar Ahora**.
4. Verifica que aparezca **`Odoo Online`** y la lista de **Empresas Habilitadas**. *(Si esta PC solo imprime tickets 80 mm o etiquetas y NO tiene impresora fiscal, la configuración termina aquí).*

### Paso C: Vincular la Impresora Fiscal a una Única Caja (Pestaña `Caja (Fiscal)`)
1. En Odoo, ve a **Punto de Venta → Configuración → Cajas**, abre la caja que usará la impresora fiscal:
   - En **Método de Facturación / Impresión**, selecciona **`Impresora Fiscal (IoT Spooler)`**.
   - En la pestaña **Configuración de Impresión**, selecciona el **Terminal IoT** (Odoo garantiza que solo una caja en todo el sistema pueda vincular su impresora fiscal) y copia el **Token API de Caja**.
2. En el Spooler, abre la pestaña **Caja (Fiscal)**, pega el **Token API de la Caja** y haz clic en **Guardar y Verificar Caja**.
3. Verifica que muestre el estado **`VINCULADA`**, el nombre de la **Empresa**, la **Caja** y **`✅ RIF coincide`**.

---

## 4. Configuración de Impresoras

### Impresora Fiscal Rigazsa (NetSoft)
1. En el Dashboard, abre la pestaña **Impresora Fiscal (Fabricantes)**.
2. Selecciona **`NetSoft Technology — Rigazsa (DLL v1.0)`**.
3. Elige el tipo de conexión:
   - **Serial / USB Virtual COM:** indica el número de puerto COM asignado por Windows (ej. `3` para `COM3`).
   - **Wi-Fi / TCP-IP:** indica la IP y puerto TCP de la impresora.
4. Selecciona el tipo de rollo/fuente (`80 mm — Fuente Pequeña` recomendado) y pulsa **Guardar Configuración Fiscal**.
5. Pulsa **Test de Conexión (Serial y RIF)** para validar la comunicación con el equipo: mostrará el **Serial**, el **RIF fiscalizado** de la máquina y si coincide con el RIF de la empresa vinculada en la pestaña **Caja (Fiscal)**.
   - *(Si esta PC no tiene impresora fiscal, desmarca **"Impresora Fiscal Habilitada en este Terminal"** y guarda).*

### Tickets 80 mm (USB Windows) y Etiquetas RAW
1. Abre la pestaña **Tickets 80mm & Etiquetas RAW**.
2. Selecciona la impresora térmica instalada en Windows para tickets (80 mm) y, si aplica, la impresora de etiquetas (TSPL o ZPL).
3. Pulsa **Guardar Impresoras** y valida con **Imprimir Ticket de Prueba (RAW)** o **Imprimir Etiqueta de Prueba (RAW)** — debe imprimir al instante sin abrir ventana de PDF ni diálogo de impresión.

---

## 5. Uso del Modo Testing (Pruebas sin gastar papel)

1. Con el panel desbloqueado, pulsa **Modo Testing** en la barra superior.
2. Abre la pestaña **Consola Testing**. Puedes definir el **Serial simulado** y el **RIF simulado** (ej. `J-50260188-0`) para probar tanto coincidencias como alertas por RIF distinto.
3. Desde Odoo, procesa una venta, nota de crédito o corte X/Z en la caja vinculada.
4. La petición aparecerá en vivo en la Consola Testing con el detalle del documento y los botones de respuesta simulada:
   - **✅ Impresión OK:** devuelve un correlativo fiscal y serial simulado a Odoo.
   - **📄 `[80]` Sin Papel / 🔓 `[81]` Tapa Abierta / 🧾 `[68]` Requiere Corte Z / 🔌 `[NP]` Desconectada / 💾 `[5B]` Memoria Llena / ⏱️ `[TO]` Timeout:** devuelve el error exacto para comprobar cómo reacciona Odoo y probar reintentos.
5. Al concluir las pruebas y conectar la impresora real, cambia a **Modo Producción** y pulsa **🔓 Bloquear**.

---

## 6. Operaciones Locales de Respaldo (Cortes X/Z y Memoria)

En la pestaña **Cortes X/Z & Respaldo** (requiere desbloqueo de administrador) dispones de botones directos para:
- **Emitir Corte X** (lectura parcial del turno).
- **Emitir Corte Z** (cierre diario de jornada fiscal — solicita confirmación previa).
- **Leer Estatus / Reloj**, **Abrir Gaveta** y **Cancelar Doc. Abierto** (útil si un corte de luz dejó una factura a medias).
- **Reportes de Memoria Fiscal y Auditora** por rango de fechas (`YYYY-MM-DD`) o por rango de números Z/documentos.

---

## 7. Actualización Automática en 1 Clic

Cuando haya una nueva versión publicada en GitHub Releases (rama `dist`):
1. Desbloquea el panel (`http://127.0.0.1:8899`) con la clave de administrador.
2. Abre la pestaña **Actualizaciones** y haz clic en **Buscar Actualizaciones**.
3. Si aparece **`ACTUALIZACIÓN DISPONIBLE`**, haz clic en **Descargar e Instalar Actualización**:
   - El servicio descarga el nuevo `LEDCOM-IoT-Spooler.exe`, verifica su firma **SHA-256**, guarda un respaldo `.bak` del ejecutable anterior, aplica el reemplazo y se reinicia automáticamente.
   - Toda tu configuración (`data/config.json`: URL de Odoo, Tokens, clave local e impresoras) se conserva intacta.

---

## 8. Solución de Problemas Frecuentes

| Síntoma | Causa Probable | Solución |
| :--- | :--- | :--- |
| Indicador en **Odoo Offline** (`401`) | Token Global del Terminal incorrecto | Copia el Token desde Odoo → Terminales IoT y pégalo en **Odoo (Terminal)**. |
| Error `401` al facturar (Caja) | Token de Caja vacío o de otra caja | Copia el **Token API de Caja** desde Odoo → Cajas → Configuración de Impresión y pégalo en **Caja (Fiscal)**. |
| Bloqueo `403` por RIF SENIAT | El RIF de la impresora no coincide con la empresa de la caja | Verifica que pegaste el Token de la caja correcta para esa máquina fiscal y pulsa **Test de Conexión (Serial y RIF)**. |
| Indicador en **Odoo Offline** (`404`) | Servidor local multi-BD sin nombre de BD | Escribe el nombre de la BD en el campo **Base de Datos** y pulsa **Sincronizar Ahora**. |
| Error `[80] Máquina sin papel` | Rollo agotado o mal colocado | Cambia el rollo térmico y pulsa **Imprimir Fiscal (IoT)** o **Reintentar** en Odoo (no duplica la factura). |
| Error `[68] Es necesario un Reporte Z` | Pasaron más de 24 horas desde el último Z | Desbloquea el panel, ejecuta **Emitir Corte Z** en **Cortes X/Z & Respaldo** y reintenta la factura. |
| Error `[NP] Puerto no abierto` | Cable USB desconectado o puerto COM cambiado | Verifica el número de COM en el *Administrador de Dispositivos* de Windows y actualízalo en **Impresora Fiscal**. |
| El vendedor en otra PC tarda 1–2s en imprimir | Comportamiento normal (Cola Remota) | Odoo detecta que esa PC no tiene la impresora local y envía el trabajo automáticamente por HTTPS a la PC de Caja. |
