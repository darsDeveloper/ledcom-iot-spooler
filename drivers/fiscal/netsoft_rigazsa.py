"""Driver nativo para Impresora Fiscal Rigazsa (NetSoft Technology C.A. - Manual DLL v1.0).

Carga en modo singleton la librería `rigazsaNetsoft-x64.dll` (Python 64-bit) o
`rigazsaNetsoft.dll` (Python 32-bit) mediante ctypes.
"""
from __future__ import annotations

import ctypes
import logging
import platform
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from config import RESOURCE_DIR
from drivers.base import BaseFiscalDriver

logger = logging.getLogger("ledcom_iot.driver.rigazsa")

DLL_DIR = RESOURCE_DIR / "drivers" / "fiscal" / "dlls"

# Catálogo oficial de errores — Anexo 1 del Manual Integración DLL Rigazsa v1.0
RIGAZSA_ERROR_CODES: Dict[str, str] = {
    "TO": "Tiempo de espera excedido (Timeout de comunicación)",
    "NP": "Puerto no abierto",
    "ER": "Error general en respuesta de la máquina fiscal",
    "01": "Ya existe una factura fiscal en curso (cancele el documento abierto)",
    "02": "Existe un documento no fiscal en curso",
    "04": "Se requiere emitir un Reporte Z (más de 24 horas desde el último Z)",
    "05": "Factura fiscal iniciada sin cerrar (cancele el documento abierto)",
    "08": "Equipo bloqueado esperando la impresión de un Reporte Z (emita un Corte Z para desbloquear)",
    "FFI": "Formato de fecha inválido",
    "FHI": "Formato de hora inválido",
    "PD": "Parámetro desconocido",
    "FCI": "Formato de cantidad inválido",
    "FMI": "Formato de monto inválido",
    "FDI": "Formato de descuento inválido",
    "FI": "Formato inválido",
    "0": "Errores en campo de datos",
    "14": "Errores bus I2C EEPROM",
    "15": "Error línea I2C RTC",
    "19": "Error RTC no avanza",
    "1A": "Error desbordamiento dirección MF",
    "1B": "Error en servidor Wi-Fi",
    "1C": "Error iniciando servidor Wi-Fi",
    "1D": "Error servidor Wi-Fi ocupado con otro cliente",
    "20": "Error de secuencia",
    "21": "Comando no válido para el estado fiscal actual",
    "22": "Comando no válido en modo entrenamiento",
    "23": "Comando no válido: Wi-Fi no conectada",
    "24": "Comando no válido: modo Wi-Fi activado",
    "25": "Timeout de comunicación Wi-Fi",
    "26": "Timeout de comunicación Serial",
    "28": "Timeout en comunicación",
    "2A": "Error de comunicación con la máquina",
    "32": "Fecha/hora ya cambiada en el periodo actual",
    "33": "Existen ventas en el periodo actual",
    "34": "Fecha/hora anterior al último Reporte Z emitido",
    "35": "Fecha/hora mayor en más de 1 día al último Reporte Z emitido",
    "36": "Fecha/hora menor a la última factura emitida",
    "37": "Fecha/hora menor a la última nota de crédito emitida",
    "3C": "Error en descripción del ítem",
    "3D": "Error en cantidad del ítem",
    "3E": "Error cantidad ítem cero",
    "3F": "Error en monto de ítem",
    "47": "Desborde de totales",
    "48": "Desborde de acumuladores en Reporte Z",
    "49": "Porcentaje de descuento mayor a 100",
    "4A": "División entre cero",
    "4B": "Descriptor de IVA repetido",
    "4C": "Desborde de total de IVA",
    "4D": "Desborde de acumuladores de IVA en Reporte Z",
    "4E": "Desborde de total de acumuladores en Reporte Z",
    "5B": "Límite de Memoria Fiscal alcanzado",
    "5C": "Error direccionamiento memoria de trabajo",
    "5D": "Límite de Memoria Auditora alcanzado",
    "5F": "Error en trama de datos (BCC)",
    "62": "Equipo sin fiscalizar",
    "63": "Error en subtotal",
    "65": "Se necesitan los datos del cliente",
    "68": "Es necesario emitir un Reporte Z (más de 24h)",
    "6E": "Error en texto",
    "6F": "Máxima cantidad de líneas de texto no fiscal",
    "70": "Error en texto fiscal",
    "71": "Error en texto no fiscal",
    "79": "Tasa de impuesto no válida",
    "7A": "Monto de ítem en cero",
    "7B": "Tasas de IVA no configuradas",
    "7C": "Desborde de cantidad por monto",
    "7D": "Error monto IVA cero",
    "7E": "Error monto mínimo de artículo",
    "7F": "Falla general de máquina",
    "80": "Máquina sin papel",
    "81": "Tapa de impresora abierta",
    "83": "Subtotal cero",
    "8F": "Emitiendo un pago en una devolución (no permitido en NC)",
    "90": "Factura ya pagada",
    "91": "Error en datos de devolución (factura afectada/serial/fecha)",
    "97": "No se encontró reporte en las fechas solicitadas",
    "98": "No se encontró reporte con los números solicitados",
    "9A": "Error en reporte de Memoria Fiscal",
    "9B": "Error en reporte de Memoria Auditora",
    "BD": "Pago inválido",
    "BE": "Error en cortador de papel",
    "BF": "Error en comando",
}

MACHINE_STATE_CODES: Dict[str, str] = {
    "00": "Máquina lista para emitir documentos",
    "01": "Factura fiscal en curso",
    "02": "Documento no fiscal en curso",
    "04": "Se requiere Reporte Z (>24 horas desde último Z)",
    "05": "Se imprimieron las primeras líneas de una factura fiscal",
    "08": "Equipo bloqueado esperando impresión de Reporte Z",
    "10": "Error crítico: BCC RAM (servicio técnico)",
    "11": "Error crítico: BCC ROM (servicio técnico)",
    "12": "Error crítico: formato de fecha en RAM",
    "13": "Error crítico: formato de datos al realizar Reporte Z",
    "14": "Error crítico: límite de memoria fiscal",
}

PAPER_LIMITS: Dict[str, Dict[str, int]] = {
    "80mm_large": {"razon_social": 34, "texto": 48, "item": 81},
    "80mm_small": {"razon_social": 50, "texto": 64, "item": 129},
    "57mm_small": {"razon_social": 30, "texto": 44, "item": 65},
}

# Singleton global de la DLL (el manual indica cargarla una sola vez por aplicación)
_LOADED_DLL: Optional[ctypes.CDLL] = None


def _clean_ascii(text: str, max_len: int) -> str:
    """Normaliza tildes y caracteres no soportados por la impresora térmica fiscal."""
    replacements = {
        "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ñ": "n",
        "Á": "A", "É": "E", "Í": "I", "Ó": "O", "Ú": "U", "Ñ": "N",
        "ü": "u", "Ü": "U", "\r": " ", "\n": " ", "\t": " ", ",": " ",
    }
    cleaned = "".join(replacements.get(ch, ch) for ch in (text or ""))
    cleaned = re.sub(r"[^\x20-\x7e]", "", cleaned).strip()
    return cleaned[:max_len]


def _fmt_qty(val: float) -> str:
    """Formato PFrenglon cantidad: <nnnnn.nnn> (punto decimal, 3 decimales)."""
    return f"{float(val):.3f}"


def _fmt_price(val: float) -> str:
    """Formato PFrenglon monto: <nnnnnn.nn> (punto decimal, 2 decimales)."""
    return f"{float(val):.2f}"


def _fmt_tax_code(tax_rate: float, tax_type: str = "general") -> str:
    """Formato PFrenglon impuesto: '0' Exento, '1' Percibido, o 'EEDD' (ej. '1600')."""
    if tax_type == "exempt" or float(tax_rate) <= 0.0:
        return "0"
    if tax_type == "perceived":
        return "1"
    return f"{int(round(float(tax_rate) * 100)):04d}"


def _fmt_cents_int(val: float) -> str:
    """Formato PFpagoMonto / PFpagoImpuesto: entero sin punto incluyendo 2 decimales (1.00 -> '100')."""
    return str(int(round(float(val) * 100)))


def _normalize_date_aammdd(val: str) -> str:
    digits = re.sub(r"\D", "", val or "")
    if len(digits) == 8:  # YYYYMMDD -> AAMMDD
        return digits[2:]
    if len(digits) == 6:
        return digits
    raise ValueError(f"Fecha inválida para Rigazsa (esperado AAMMDD o YYYY-MM-DD): {val}")


def _pad_fiscal_doc(val: Optional[str]) -> Optional[str]:
    """Formatea correlativos fiscales a 8 dígitos con ceros a la izquierda (1608 -> 00001608)."""
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    if s.isdigit():
        return s.zfill(8)
    return s


def _strip_status_prefix(fields: List[str], min_data_len: int = 2) -> List[str]:
    """Remueve los 2 campos iniciales de estado de impresora/fiscal (ej. '0','0000' o '0000','0000')."""
    if len(fields) >= min_data_len + 2 and len(fields[1]) == 4 and len(fields[0]) in (1, 2, 4):
        return fields[2:]
    return fields
def _normalize_time_hhmm(val: str) -> str:
    digits = re.sub(r"\D", "", val or "")
    if len(digits) >= 4:
        return digits[:4]
    return "0000"


def _parse_dll_response(raw_bytes: bytes | None) -> Tuple[bool, str, str, List[str]]:
    """Interpreta respuestas de rigazsaNetsoft.dll: OK[,...], ER[,cod], TO, NP."""
    if not raw_bytes:
        return False, "ER", "Respuesta vacía de la DLL Rigazsa", []
    text = raw_bytes.decode("latin1", errors="replace").strip()
    parts = [p.strip() for p in text.split(",")]
    head = parts[0].upper() if parts else "ER"

    if head == "OK":
        return True, "OK", "Operación exitosa", parts[1:]
    if head == "TO":
        return False, "TO", RIGAZSA_ERROR_CODES["TO"], parts[1:]
    if head == "NP":
        return False, "NP", RIGAZSA_ERROR_CODES["NP"], parts[1:]
    if head == "ER":
        code = parts[1].upper() if len(parts) > 1 and parts[1] else "ER"
        msg = RIGAZSA_ERROR_CODES.get(code, f"Error de impresora fiscal (código {code})")
        return False, code, msg, parts[1:]
    return False, head, f"Respuesta inesperada de DLL: {text}", parts


def _parse_rigazsa_amount(raw: Any) -> float:
    """Parsea montos devueltos por PFsubtotal / PFrepx / PFrepz (centavos enteros o decimales)."""
    s = str(raw or "").strip()
    if not s:
        return 0.0
    neg = s.startswith("-")
    if neg:
        s = s[1:].strip()
    try:
        if "." in s or "," in s:
            val = float(s.replace(",", "."))
        else:
            digits = re.sub(r"\D", "", s)
            if not digits:
                return 0.0
            val = int(digits) / 100.0
        return round(-val if neg else val, 2)
    except (ValueError, TypeError):
        return 0.0


def _parse_subtotal_fields(raw_fields: List[str]) -> Dict[str, float]:
    """
    Parsea los 22 campos de PFsubtotal() + PFultimo() (Manual NetSoft v1.0, pág. 10-11):
      0: Exento, 1: Percibido,
      2-4: Base/Tasa/IVA Reducido, 5-7: Base/Tasa/IVA General, 8-10: Base/Tasa/IVA Aumentado,
      11-21: Descuentos (Exento, Percibido, Reducido, General, Aumentado).
    """
    vals = _strip_status_prefix(raw_fields, min_data_len=22)
    if len(vals) < 11:
        return {}

    def _g(idx: int) -> float:
        return _parse_rigazsa_amount(vals[idx]) if idx < len(vals) else 0.0

    sales_exempt = _g(0)
    sales_perceived = _g(1)
    sales_base = round(_g(2) + _g(5) + _g(8), 2)
    sales_tax = round(_g(4) + _g(7) + _g(10), 2)

    disc_exempt = _g(11)
    disc_perceived = _g(12)
    disc_base = round(_g(13) + _g(16) + _g(19), 2)
    disc_tax = round(_g(15) + _g(18) + _g(21), 2)

    net_exempt = round(sales_exempt + sales_perceived - disc_exempt - disc_perceived, 2)
    net_base = round(sales_base - disc_base, 2)
    net_tax = round(sales_tax - disc_tax, 2)
    net_total = round(net_exempt + net_base + net_tax, 2)
    return {
        "printer_exempt_bs": net_exempt,
        "printer_base_bs": round(net_exempt + net_base, 2),
        "printer_taxable_base_bs": net_base,
        "printer_tax_bs": net_tax,
        "printer_total_bs": net_total,
    }


def _parse_xz_report_fields(raw_fields: List[str]) -> Dict[str, Any]:
    """
    Parsea los 35 campos de PFrepx() / PFrepz() + PFultimo() (Manual NetSoft v1.0, pág. 25-27):
      0: Fecha (AAMMDD), 1: Hora (HHMMSS),
      2-12: Ventas (Exento, Percibido, Red Base/Tasa/IVA, Gen Base/Tasa/IVA, Aum Base/Tasa/IVA),
      13-23: Notas de Crédito (misma estructura),
      24-34: Descuentos (misma estructura).
    """
    vals = _strip_status_prefix(raw_fields, min_data_len=35)
    if len(vals) < 13:
        return {}

    def _g(idx: int) -> float:
        return _parse_rigazsa_amount(vals[idx]) if idx < len(vals) else 0.0

    sales_exempt = round(_g(2) + _g(3), 2)
    sales_base_taxable = round(_g(4) + _g(7) + _g(10), 2)
    sales_base = round(sales_exempt + sales_base_taxable, 2)
    sales_tax = round(_g(6) + _g(9) + _g(12), 2)
    sales_total = round(sales_base + sales_tax, 2)

    cn_exempt = round(_g(13) + _g(14), 2)
    cn_base_taxable = round(_g(15) + _g(18) + _g(21), 2)
    cn_base = round(cn_exempt + cn_base_taxable, 2)
    cn_tax = round(_g(17) + _g(20) + _g(23), 2)
    cn_total = round(cn_base + cn_tax, 2)

    disc_exempt = round(_g(24) + _g(25), 2)
    disc_base = round(_g(26) + _g(29) + _g(32), 2)
    disc_tax = round(_g(28) + _g(31) + _g(34), 2)
    discounts_total = round(disc_exempt + disc_base + disc_tax, 2)

    net_total = round(sales_total - cn_total - discounts_total, 2)
    return {
        "report_date": vals[0] if len(vals) > 0 else "",
        "report_time": vals[1] if len(vals) > 1 else "",
        "sales_exempt_bs": sales_exempt,
        "sales_base_bs": sales_base,
        "sales_tax_bs": sales_tax,
        "sales_total_bs": sales_total,
        "cn_exempt_bs": cn_exempt,
        "cn_base_bs": cn_base,
        "cn_tax_bs": cn_tax,
        "cn_total_bs": cn_total,
        "discounts_total_bs": discounts_total,
        "net_total_bs": net_total,
    }


class NetsoftRigazsaDriver(BaseFiscalDriver):
    """Implementación completa del protocolo DLL NetSoft Rigazsa v1.0."""

    vendor_id = "netsoft"
    vendor_name = "NetSoft Technology"
    model_id = "rigazsa"
    model_name = "Rigazsa (DLL v1.0)"
    capabilities = [
        "invoice",
        "credit_note",
        "x_report",
        "z_report",
        "memory_dates",
        "memory_numbers",
        "audit_dates",
        "audit_numbers",
        "status",
        "cancel",
        "drawer",
        "non_fiscal",
        "cut_paper",
        "igtf",
    ]

    def __init__(self, settings: Dict[str, Any], dll_override: Any = None) -> None:
        super().__init__(settings)
        self._dll = dll_override
        self._port_open = False

    @classmethod
    def config_schema(cls) -> List[Dict[str, Any]]:
        return [
            {
                "key": "connection_type",
                "label": "Tipo de Conexión",
                "type": "select",
                "options": [
                    {"value": "serial", "label": "Serial / USB Virtual COM"},
                    {"value": "wifi", "label": "Wi-Fi / TCP-IP"},
                ],
                "default": "serial",
            },
            {
                "key": "com_port",
                "label": "Número de Puerto COM (ej. 3 para COM3)",
                "type": "text",
                "default": "3",
                "show_if": {"connection_type": "serial"},
            },
            {
                "key": "wifi_ip",
                "label": "Dirección IP Wi-Fi",
                "type": "text",
                "default": "192.168.1.50",
                "show_if": {"connection_type": "wifi"},
            },
            {
                "key": "wifi_port",
                "label": "Puerto TCP Wi-Fi",
                "type": "text",
                "default": "9100",
                "show_if": {"connection_type": "wifi"},
            },
            {
                "key": "paper_type",
                "label": "Rollo y Fuente",
                "type": "select",
                "options": [
                    {"value": "80mm_small", "label": "80 mm — Fuente Pequeña (50/64/129 chars)"},
                    {"value": "80mm_large", "label": "80 mm — Fuente Grande (34/48/81 chars)"},
                    {"value": "57mm_small", "label": "57 mm — Fuente Pequeña (30/44/65 chars)"},
                ],
                "default": "80mm_small",
            },
            {
                "key": "open_drawer_on_invoice",
                "label": "Abrir gaveta al cerrar factura",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "auto_close_port",
                "label": "Cerrar puerto al finalizar cada operación",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "max_diff_abort_bs",
                "label": "Diferencia máxima para abortar factura (Bs.)",
                "type": "text",
                "default": "5.0",
            },
        ]

    @classmethod
    def error_catalog(cls) -> Dict[str, str]:
        return dict(RIGAZSA_ERROR_CODES)

    def _get_dll(self) -> Any:
        global _LOADED_DLL
        if self._dll is not None:
            return self._dll
        if _LOADED_DLL is not None:
            self._dll = _LOADED_DLL
            return self._dll

        if sys.platform != "win32":
            raise RuntimeError("rigazsaNetsoft.dll solo puede ejecutarse en Windows")

        is_64 = platform.architecture()[0] == "64bit"
        dll_name = "rigazsaNetsoft-x64.dll" if is_64 else "rigazsaNetsoft.dll"
        dll_path = DLL_DIR / dll_name
        if not dll_path.exists():
            raise FileNotFoundError(f"No se encontró la librería fiscal: {dll_path}")

        dll = ctypes.CDLL(str(dll_path))
        self._bind_signatures(dll)
        _LOADED_DLL = dll
        self._dll = dll
        logger.info("DLL fiscal cargada en modo singleton: %s", dll_path)
        return dll

    @staticmethod
    def _bind_signatures(dll: Any) -> None:
        cstr = ctypes.c_char_p
        signatures = {
            "PFabrepuerto": [cstr],
            "PFabrepuertoWiFi": [cstr, cstr],
            "PFcierrapuerto": [],
            "PFabrefiscal": [cstr, cstr, cstr],
            "PFDevolucion": [cstr, cstr, cstr, cstr, cstr, cstr],
            "PFTfiscal": [cstr],
            "PFsubtotal": [],
            "PFCancelaDoc": [cstr, cstr],
            "PFcanceladocRG": [],
            "PFrenglon": [cstr, cstr, cstr, cstr],
            "PFtotal": [],
            "PFparcial": [],
            "PFBarra": [cstr, cstr, cstr],
            "PFdescuentomonto": [cstr, cstr, cstr],
            "PFdescuentoporc": [cstr, cstr, cstr],
            "PFpagoMonto": [cstr],
            "PFpagoImpuesto": [cstr],
            "PFAbreNF": [],
            "PFLineaNF": [cstr],
            "PFCierraNF": [],
            "PFSerial": [],
            "PFCortar": [],
            "PFavanzapapel": [],
            "PFGaveta": [],
            "PFconsultaconfiguracion": [cstr],
            "PFcambiofecha": [cstr, cstr],
            "PFLeereloj": [],
            "PFultimo": [],
            "PFrepx": [],
            "PFrepz": [],
            "PFrepMemNF": [cstr, cstr, cstr],
            "PFRepMemoriaNumero": [cstr, cstr, cstr],
            "PFrepmemauditorapf": [cstr, cstr, cstr],
            "PFrepmemauditorapn": [cstr, cstr, cstr],
            "PFestatus": [cstr],
        }
        for fn_name, argtypes in signatures.items():
            fn = getattr(dll, fn_name, None)
            if fn is not None:
                fn.argtypes = argtypes
                fn.restype = cstr

    def _call(self, fn_name: str, *args: str) -> Tuple[bool, str, str, List[str]]:
        dll = self._get_dll()
        fn = getattr(dll, fn_name)
        encoded = [a.encode("latin1", errors="ignore") for a in args]
        raw = fn(*encoded)
        return _parse_dll_response(raw)

    def _call_and_read_ultimo(self, fn_name: str, *args: str) -> Tuple[bool, str, str, List[str]]:
        ok, code, msg, fields = self._call(fn_name, *args)
        if not ok:
            return ok, code, msg, fields
        if fields:
            return True, "OK", "OK", fields
        return self._call("PFultimo")

    def _limits(self) -> Dict[str, int]:
        return PAPER_LIMITS.get(self.settings.get("paper_type", "80mm_small"), PAPER_LIMITS["80mm_small"])

    def connect(self) -> Dict[str, Any]:
        conn_type = self.settings.get("connection_type", "serial")
        if conn_type == "wifi":
            ip = str(self.settings.get("wifi_ip", "192.168.1.50"))
            port = str(self.settings.get("wifi_port", "9100"))
            ok, code, msg, _ = self._call("PFabrepuertoWiFi", ip, port)
        else:
            com = re.sub(r"\D", "", str(self.settings.get("com_port", "3"))) or "3"
            ok, code, msg, _ = self._call("PFabrepuerto", com)
        if ok:
            self._port_open = True
            return {"status": "ok", "data": {"connection_type": conn_type}}
        return {"status": "error", "error_code": code, "error_message": msg}

    def disconnect(self) -> Dict[str, Any]:
        try:
            ok, code, msg, _ = self._call("PFcierrapuerto")
            self._port_open = False
            return {"status": "ok" if ok else "error", "error_code": None if ok else code, "error_message": None if ok else msg}
        except Exception as exc:
            self._port_open = False
            return {"status": "error", "error_code": "EXCEPTION", "error_message": str(exc)}

    def _ensure_connected(self) -> Optional[Dict[str, Any]]:
        res = self.connect()
        if res.get("status") != "ok":
            return res
        return None

    def _maybe_close(self) -> None:
        if self.settings.get("auto_close_port", False):
            self.disconnect()

    def _read_serial_and_counters(self) -> Dict[str, Any]:
        info: Dict[str, Any] = {}
        ok_s, _, _, s_fields = self._call_and_read_ultimo("PFSerial")
        if ok_s and s_fields:
            vals = _strip_status_prefix(s_fields, min_data_len=2)
            if len(vals) >= 1:
                info["fiscal_machine_serial"] = vals[0]
            if len(vals) >= 2:
                info["fiscalized_rif"] = vals[1]

        ok_n, _, _, n_fields = self._call_and_read_ultimo("PFestatus", "N")
        if ok_n and n_fields:
            vals = n_fields[2:] if len(n_fields) >= 12 else _strip_status_prefix(n_fields, min_data_len=8)
            info["status_raw"] = n_fields
            if len(vals) >= 2:
                info["machine_state_code"] = vals[1]
                info["machine_state_label"] = MACHINE_STATE_CODES.get(vals[1], f"Estado {vals[1]}")
            if len(vals) >= 5:
                info["machine_date"] = vals[3]
                info["machine_time"] = vals[4]
            if len(vals) >= 6:
                info["period_invoice_count"] = vals[5]
            if len(vals) >= 8:
                info["last_invoice_number"] = _pad_fiscal_doc(vals[7])
            if len(vals) >= 10:
                info["last_z_number"] = vals[9]
        return info

    def get_status(self) -> Dict[str, Any]:
        err = self._ensure_connected()
        if err:
            return err
        try:
            info = self._read_serial_and_counters()
            ok_clk, _, _, clk_fields = self._call_and_read_ultimo("PFLeereloj")
            if ok_clk and clk_fields:
                info["clock_raw"] = clk_fields
            return {
                "status": "ok",
                "fiscal_machine_serial": info.get("fiscal_machine_serial"),
                "data": info,
            }
        finally:
            self._maybe_close()

    def print_invoice(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        err = self._ensure_connected()
        if err:
            return err
        limits = self._limits()
        try:
            # 1. Pre-check de estado de máquina
            pre = self._read_serial_and_counters()
            st_code = pre.get("machine_state_code")
            if st_code in ("04", "08"):
                return {
                    "status": "error",
                    "error_code": "68",
                    "error_message": MACHINE_STATE_CODES[st_code],
                    "data": pre,
                }
            if st_code in ("01", "05"):
                return {
                    "status": "error",
                    "error_code": "21",
                    "error_message": "Existe un documento fiscal abierto; cancélelo antes de emitir uno nuevo.",
                    "data": pre,
                }

            # 2. Abrir factura fiscal (en rigazsaNetsoft-x64.dll recibe 3 strings: razon, rif, campo3/email)
            cust = payload.get("customer") or {}
            razon = _clean_ascii(cust.get("name", ""), limits["razon_social"])
            rif = _clean_ascii(cust.get("vat", ""), 12)
            extra_field = _clean_ascii(cust.get("email", ""), 50)
            ok, code, msg, _ = self._call("PFabrefiscal", razon, rif, extra_field)
            if not ok:
                return {"status": "error", "error_code": code, "error_message": msg}

            # 3. Líneas informativas opcionales (dirección, orden Odoo, etc.)
            for line_txt in payload.get("extra_lines") or []:
                cleaned_line = _clean_ascii(str(line_txt), limits["texto"])
                if cleaned_line:
                    self._call("PFTfiscal", cleaned_line)

            # 4. Renglones de productos
            for line in payload.get("lines") or []:
                desc = _clean_ascii(line.get("description", "ITEM"), limits["item"])
                qty = _fmt_qty(line.get("quantity", 1.0))
                price = _fmt_price(line.get("price_unit", 0.0))
                tax = _fmt_tax_code(line.get("tax_rate", 16.0), line.get("tax_type", "general"))
                ok, code, msg, _ = self._call("PFrenglon", desc, qty, price, tax)
                if not ok:
                    self._call("PFcanceladocRG")
                    return {"status": "error", "error_code": code, "error_message": f"Error en renglón '{desc}': {msg}"}

                if float(line.get("discount_amount") or 0) > 0:
                    ok, code, msg, _ = self._call(
                        "PFdescuentomonto",
                        _fmt_price(line["discount_amount"]),
                        tax,
                        "DESCUENTO",
                    )
                    if not ok:
                        self._call("PFcanceladocRG")
                        return {"status": "error", "error_code": code, "error_message": msg}
                elif float(line.get("discount_percent") or 0) > 0:
                    ok, code, msg, _ = self._call(
                        "PFdescuentoporc",
                        _fmt_price(line["discount_percent"]),
                        tax,
                        "DESCUENTO",
                    )
                    if not ok:
                        self._call("PFcanceladocRG")
                        return {"status": "error", "error_code": code, "error_message": msg}

            # 4.5. Cotejo de totales con PFsubtotal() ANTES de pagos y cierre definitivo
            fiscal_comparison: Dict[str, Any] = {}
            printer_total_bs: Optional[float] = None
            ok_sub, _, _, sub_fields = self._call_and_read_ultimo("PFsubtotal")
            if ok_sub and sub_fields:
                parsed_sub = _parse_subtotal_fields(sub_fields)
                if parsed_sub:
                    printer_total_bs = parsed_sub["printer_total_bs"]
                    fiscal_comparison.update(parsed_sub)
                    exp_total = payload.get("expected_total_bs")
                    if exp_total is not None and float(exp_total) > 0:
                        exp_base = round(float(payload.get("expected_base_bs") or 0.0), 2)
                        exp_tax = round(float(payload.get("expected_tax_bs") or 0.0), 2)
                        exp_total_f = round(float(exp_total), 2)
                        diff_base = round(parsed_sub["printer_base_bs"] - exp_base, 2)
                        diff_tax = round(parsed_sub["printer_tax_bs"] - exp_tax, 2)
                        diff_total = round(printer_total_bs - exp_total_f, 2)
                        fiscal_comparison.update({
                            "odoo_base_bs": exp_base,
                            "odoo_tax_bs": exp_tax,
                            "odoo_total_bs": exp_total_f,
                            "diff_base_bs": diff_base,
                            "diff_tax_bs": diff_tax,
                            "diff_total_bs": diff_total,
                        })
                        try:
                            max_diff = float(self.settings.get("max_diff_abort_bs", 5.0))
                        except (ValueError, TypeError):
                            max_diff = 5.0
                        if abs(diff_total) > max_diff:
                            self._call("PFcanceladocRG")
                            return {
                                "status": "error",
                                "error_code": "TOTAL_MISMATCH",
                                "error_message": (
                                    f"Diferencia grave detectada antes de imprimir: "
                                    f"Odoo Bs. {exp_total_f:,.2f} vs Impresora Bs. {printer_total_bs:,.2f} "
                                    f"(Dif: {diff_total:+.2f} Bs., límite {max_diff:.2f} Bs.). Documento cancelado."
                                ),
                                "data": {"fiscal_comparison": fiscal_comparison},
                            }

            # 5. Pagos e IGTF
            igtf_base = float(payload.get("igtf_base_amount") or 0.0)
            if igtf_base > 0:
                ok, code, msg, _ = self._call("PFpagoImpuesto", _fmt_cents_int(igtf_base))
                if not ok:
                    self._call("PFcanceladocRG")
                    return {"status": "error", "error_code": code, "error_message": f"Error aplicando IGTF: {msg}"}

            pay_amounts = [round(float(p.get("amount") or 0.0), 2) for p in (payload.get("payments") or []) if float(p.get("amount") or 0.0) > 0]
            # Si PFsubtotal() devolvió el total exacto y difiere por céntimos de los pagos, ajustar el último pago
            if printer_total_bs is not None and printer_total_bs > 0 and pay_amounts:
                igtf_tax = round(igtf_base * 0.03, 2) if igtf_base > 0 else 0.0
                target_pay = round(printer_total_bs + igtf_tax, 2)
                sum_pays = round(sum(pay_amounts), 2)
                pay_diff = round(target_pay - sum_pays, 2)
                if 0.0 < abs(pay_diff) <= 1.0 and (pay_amounts[-1] + pay_diff) > 0:
                    pay_amounts[-1] = round(pay_amounts[-1] + pay_diff, 2)

            for amt in pay_amounts:
                if amt > 0:
                    ok, code, msg, _ = self._call("PFpagoMonto", _fmt_cents_int(amt))
                    if not ok:
                        self._call("PFcanceladocRG")
                        return {"status": "error", "error_code": code, "error_message": f"Error en pago: {msg}"}

            # 6. Código de barras opcional antes del cierre
            if payload.get("barcode"):
                self._call("PFBarra", _clean_ascii(str(payload["barcode"]), 120), "I", "I")

            # 7. Cierre definitivo
            ok, code, msg, _ = self._call("PFtotal")
            if not ok:
                return {"status": "error", "error_code": code, "error_message": f"Error cerrando factura: {msg}"}

            # 8. Gaveta opcional
            should_drawer = payload.get("open_drawer")
            if should_drawer is None:
                should_drawer = bool(self.settings.get("open_drawer_on_invoice", False))
            if should_drawer:
                self._call("PFGaveta")

            # 9. Lectura del N° de factura emitida y serial (fallback al pre-check si el puerto está ocupado cortando)
            post = self._read_serial_and_counters()
            serial = post.get("fiscal_machine_serial") or pre.get("fiscal_machine_serial")
            if serial:
                post["fiscal_machine_serial"] = serial
            if fiscal_comparison:
                post["fiscal_comparison"] = fiscal_comparison
            return {
                "status": "ok",
                "fiscal_document_number": post.get("last_invoice_number"),
                "fiscal_machine_serial": serial,
                "data": post,
            }
        finally:
            self._maybe_close()

    def print_credit_note(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        err = self._ensure_connected()
        if err:
            return err
        limits = self._limits()
        try:
            pre = self._read_serial_and_counters()
            cust = payload.get("customer") or {}
            razon = _clean_ascii(cust.get("name", ""), limits["razon_social"])
            rif = _clean_ascii(cust.get("vat", ""), 12)
            affected_num = _clean_ascii(str(payload.get("affected_invoice_number", "")), 20)
            affected_serial = _clean_ascii(str(payload.get("affected_machine_serial", "")), 20)
            affected_date = _normalize_date_aammdd(str(payload.get("affected_date", "")))
            affected_time = _normalize_time_hhmm(str(payload.get("affected_time", "0000")))

            ok, code, msg, _ = self._call(
                "PFDevolucion",
                razon,
                rif,
                affected_num,
                affected_serial,
                affected_date,
                affected_time,
            )
            if not ok:
                return {"status": "error", "error_code": code, "error_message": msg}

            for line_txt in payload.get("extra_lines") or []:
                cleaned_line = _clean_ascii(str(line_txt), limits["texto"])
                if cleaned_line:
                    self._call("PFTfiscal", cleaned_line)

            for line in payload.get("lines") or []:
                desc = _clean_ascii(line.get("description", "ITEM"), limits["item"])
                qty = _fmt_qty(line.get("quantity", 1.0))
                price = _fmt_price(line.get("price_unit", 0.0))
                tax = _fmt_tax_code(line.get("tax_rate", 16.0), line.get("tax_type", "general"))
                ok, code, msg, _ = self._call("PFrenglon", desc, qty, price, tax)
                if not ok:
                    self._call("PFcanceladocRG")
                    return {"status": "error", "error_code": code, "error_message": msg}

            # Nota: NO enviar PFpagoMonto en Nota de Crédito (error 8F según Anexo 1)
            ok, code, msg, _ = self._call("PFtotal")
            if not ok:
                return {"status": "error", "error_code": code, "error_message": msg}

            post = self._read_serial_and_counters()
            serial = post.get("fiscal_machine_serial") or pre.get("fiscal_machine_serial")
            if serial:
                post["fiscal_machine_serial"] = serial
            ok_t, _, _, t_fields = self._call_and_read_ultimo("PFestatus", "T")
            last_nc = _pad_fiscal_doc(t_fields[-1]) if ok_t and t_fields else None
            post["last_credit_note_number"] = last_nc
            return {
                "status": "ok",
                "fiscal_document_number": last_nc,
                "fiscal_machine_serial": serial,
                "data": post,
            }
        finally:
            self._maybe_close()

    def print_x_report(self) -> Dict[str, Any]:
        err = self._ensure_connected()
        if err:
            return err
        try:
            ok, code, msg, fields = self._call_and_read_ultimo("PFrepx")
            if not ok:
                return {"status": "error", "error_code": code, "error_message": msg}
            summary = _parse_xz_report_fields(fields)
            post = self._read_serial_and_counters()
            ok_t, _, _, t_fields = self._call_and_read_ultimo("PFestatus", "T")
            if ok_t and t_fields:
                post["last_credit_note_number"] = _pad_fiscal_doc(t_fields[-1])
            return {
                "status": "ok",
                "fiscal_machine_serial": post.get("fiscal_machine_serial"),
                "data": {"report": "X", "fields": fields, "summary": summary, **post},
            }
        finally:
            self._maybe_close()

    def print_z_report(self) -> Dict[str, Any]:
        err = self._ensure_connected()
        if err:
            return err
        try:
            ok, code, msg, fields = self._call_and_read_ultimo("PFrepz")
            if not ok:
                return {"status": "error", "error_code": code, "error_message": msg}
            summary = _parse_xz_report_fields(fields)
            post = self._read_serial_and_counters()
            ok_t, _, _, t_fields = self._call_and_read_ultimo("PFestatus", "T")
            if ok_t and t_fields:
                post["last_credit_note_number"] = _pad_fiscal_doc(t_fields[-1])
            return {
                "status": "ok",
                "fiscal_document_number": post.get("last_z_number"),
                "fiscal_machine_serial": post.get("fiscal_machine_serial"),
                "data": {"report": "Z", "fields": fields, "summary": summary, **post},
            }
        finally:
            self._maybe_close()

    def cancel_document(self) -> Dict[str, Any]:
        err = self._ensure_connected()
        if err:
            return err
        try:
            ok, code, msg, _ = self._call("PFcanceladocRG")
            if not ok:
                ok, code, msg, _ = self._call("PFCancelaDoc", "C", "0")
            if not ok:
                return {"status": "error", "error_code": code, "error_message": msg}
            return {"status": "ok", "data": {"cancelled": True}}
        finally:
            self._maybe_close()

    def open_drawer(self) -> Dict[str, Any]:
        err = self._ensure_connected()
        if err:
            return err
        try:
            ok, code, msg, _ = self._call("PFGaveta")
            if not ok:
                return {"status": "error", "error_code": code, "error_message": msg}
            return {"status": "ok", "data": {"drawer_opened": True}}
        finally:
            self._maybe_close()

    def print_memory_report(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        err = self._ensure_connected()
        if err:
            return err
        try:
            rtype = payload.get("report_type", "memory_dates")
            start_v = str(payload.get("start_value") or "")
            end_v = str(payload.get("end_value") or "")
            mode = str(payload.get("mode") or "R")

            if rtype == "memory_dates":
                fn = "PFrepMemNF"
                start_v = _normalize_date_aammdd(start_v)
                end_v = _normalize_date_aammdd(end_v)
            elif rtype == "memory_numbers":
                fn = "PFRepMemoriaNumero"
            elif rtype == "audit_dates":
                fn = "PFrepmemauditorapf"
                start_v = _normalize_date_aammdd(start_v)
                end_v = _normalize_date_aammdd(end_v)
            elif rtype == "audit_numbers":
                fn = "PFrepmemauditorapn"
            else:
                return {"status": "error", "error_code": "PD", "error_message": f"Tipo de reporte inválido: {rtype}"}

            ok, code, msg, fields = self._call_and_read_ultimo(fn, start_v, end_v, mode)
            if not ok:
                return {"status": "error", "error_code": code, "error_message": msg}
            return {"status": "ok", "data": {"report_type": rtype, "fields": fields}}
        finally:
            self._maybe_close()

    def print_non_fiscal(self, lines: List[str]) -> Dict[str, Any]:
        err = self._ensure_connected()
        if err:
            return err
        limits = self._limits()
        try:
            ok, code, msg, _ = self._call("PFAbreNF")
            if not ok:
                return {"status": "error", "error_code": code, "error_message": msg}
            for line in lines:
                self._call("PFLineaNF", _clean_ascii(str(line), limits["texto"]))
            ok, code, msg, _ = self._call("PFCierraNF")
            if not ok:
                return {"status": "error", "error_code": code, "error_message": msg}
            return {"status": "ok", "data": {"lines_printed": len(lines)}}
        finally:
            self._maybe_close()
