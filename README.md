# LEDCOM IoT Spooler Fiscal & RAW

Servicio local de escritorio en Python (Windows Systray + Dashboard Web) diseñado para conectar **Odoo 18** (`ledcom_iot_spooler` + `ledcom_sales_cashbox`) con periféricos físicos en estaciones de caja:

- **Arquitectura Multi-Empresa + Doble Token (Terminal Global vs. Caja Fiscal 1-a-1):**
  - **Token Global del Terminal (`X-LEDCOM-IOT-TOKEN`):** conecta la PC con Odoo en línea y comparte sus impresoras de **Tickets 80 mm** y **Etiquetas RAW** entre múltiples empresas (`company_ids`).
  - **Token API de Caja (`X-LEDCOM-CASHBOX-TOKEN`):** vincula la **Impresora Fiscal** de forma exclusiva **1-a-1 a una única Caja y Empresa**, con validación automática de **RIF fiscalizado SENIAT** (`PFSerial()` vs. RIF de la empresa en Odoo).
  - **Modo PC sin Impresora Fiscal:** permite desactivar el puerto fiscal en estaciones de almacén/etiquetado manteniendo activos los tickets 80 mm y etiquetas multi-empresa.
- **Impresoras Fiscales (SENIAT — Venezuela):** arquitectura multi-fabricante extensible por plugins, iniciando con **Rigazsa (NetSoft Technology)** mediante su librería nativa `rigazsaNetsoft-x64.dll` (Serial/USB COM y Wi-Fi/TCP), incluyendo cotejo previo **`PFsubtotal()`**, parseo estructurado de 35 campos de **Corte X/Z** y **Test de Conexión (Serial y RIF)**.
- **Impresión Directa RAW sin PDF ni cuadro de diálogo:** tickets térmicos de **80 mm (ESC/POS)** y etiquetas (**TSPL / ZPL**) enviados directo al spooler nativo de Windows (`win32print`) o por TCP.
- **Comunicación Híbrida con Odoo 18 (Odoo.sh o local):**
  - **Camino rápido local (`< 50 ms`):** el navegador de la PC de caja envía directo a `http://127.0.0.1:8899` verificando `terminal_id`.
  - **Cola remota HTTPS (fallback automático):** si el vendedor opera desde otra PC o tablet, el servicio en la PC de caja descarga y procesa el trabajo vía *polling* HTTPS saliente sin abrir puertos en el router.
- **Modo Producción vs. Modo Testing Interactivo:** simulador en vivo con **Serial y RIF simulados** configurables y botones de respuesta rápida usando los códigos oficiales del Anexo 1 (*OK*, *Sin papel `[80]`*, *Tapa abierta `[81]`*, *Requiere Corte Z `[68]`*, *Memoria llena `[5B]`*, *Timeout `[TO]`*) para probar todo el flujo de Odoo sin gastar papel ni afectar la memoria fiscal.
- **Seguridad Local por Clave (PIN):** sin clave solo es visible la pestaña de **Actividad** (solo lectura); el cambio de entorno, la configuración y los cortes X/Z requieren desbloqueo de administrador.

---

## Documentación

- **[Especificaciones Técnicas](doc/especificaciones_tecnicas.md)**: arquitectura, endpoints REST, seguridad, protocolo `rigazsaNetsoft-x64.dll` (v1.0), RAW ESC/POS/TSPL/ZPL y guía para agregar nuevos fabricantes.
- **[Manual de Usuario](doc/manual_usuario.md)**: instalación en terminal de caja, emparejamiento con Odoo 18, configuración de impresoras, Modo Testing, Cortes X/Z y solución de problemas.

---

## Estructura del Repositorio

```text
ledcom-iot-spooler/
├── app.py                          # Punto de entrada (Systray + Uvicorn/FastAPI)
├── config.py                       # Configuración local persistente + seguridad PBKDF2
├── start_iot.bat                   # Inicio rápido en desarrollo (entorno virtual)
├── build_exe.bat                   # Compilación a ejecutable standalone (.exe)
├── requirements.txt                # Dependencias Python
├── api/
│   ├── routes.py                   # Endpoints REST locales + autenticación admin
│   └── schemas.py                  # Esquemas Pydantic
├── core/
│   ├── spooler.py                  # Cola serializada con lock de hardware e idempotencia
│   ├── odoo_sync.py                # Heartbeat, sync de caja y polling HTTPS con Odoo
│   ├── testing_hub.py              # Motor del simulador interactivo (Modo Testing)
│   └── registry.py                 # Registro dinámico de fabricantes/modelos fiscales
├── drivers/
│   ├── base.py                     # Interfaz abstracta BaseFiscalDriver
│   ├── fiscal/
│   │   ├── netsoft_rigazsa.py      # Driver Rigazsa (NetSoft DLL v1.0)
│   │   └── dlls/                   # rigazsaNetsoft-x64.dll / rigazsaNetsoft.dll
│   ├── receipt/escpos_raw.py       # Tickets térmicos 80mm RAW (win32print / TCP)
│   └── label/raw_label.py          # Etiquetas RAW TSPL / ZPL
├── ui/
│   ├── systray.py                  # Ícono y menú del Systray en Windows
│   └── static/index.html           # Dashboard Web local (http://127.0.0.1:8899)
├── tests/                          # Suite unitaria pytest
└── doc/                            # Especificaciones técnicas y manual de usuario
```

---

## Inicio Rápido

### Opción 1: Ejecutable Windows (Recomendado para estaciones de caja)
1. Descarga siempre la última versión compilada y probada desde el enlace permanente de GitHub Releases:
   - **[Descargar LEDCOM-IoT-Spooler.exe (Último Release)](https://github.com/darsDeveloper/ledcom-iot-spooler/releases/latest/download/LEDCOM-IoT-Spooler.exe)**
2. Copia `LEDCOM-IoT-Spooler.exe` a una carpeta fija en la PC de caja (ej. `C:\LEDCOM-IoT\`) y ejecútalo.
3. Abre `http://127.0.0.1:8899`, pulsa **🔒 Desbloquear Admin** (clave inicial: `1234`) y configura **Odoo (Terminal)** y **Caja (Fiscal)**.
4. Para futuras versiones, solo abre la pestaña **Actualizaciones** en el Dashboard y pulsa **Descargar e Instalar Actualización** (verifica SHA-256 y reinicia automáticamente conservando tu configuración).

### Publicar un Nuevo Release Automático (Rama `dist`)
Cada push a la rama `dist` ejecuta `pytest`, compila `LEDCOM-IoT-Spooler.exe` en Windows x64 y publica automáticamente el GitHub Release:
```bash
git checkout dist
git merge main
git push origin dist
```

### Opción 2: Desarrollo con Python 3.10+ (Windows)
```bat
start_iot.bat
```
El script crea automáticamente `.venv`, instala `requirements.txt`, inicia el servicio en el Systray y abre el Dashboard en `http://127.0.0.1:8899`.

### Ejecutar Pruebas Unitarias
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Módulo Contraparte en Odoo 18
Este repositorio contiene exclusivamente el servicio de escritorio Windows. Su módulo contraparte para Odoo 18 (**`ledcom_iot_spooler`**) reside en el repositorio de addons `odoo-ledcom` y se integra de forma nativa con `ledcom_sales_cashbox` y `sale_payment_wizard`.
