"""Impresión directa RAW ESC/POS para impresoras térmicas de 80mm (USB Windows / TCP)."""
from __future__ import annotations

import socket
import sys
from typing import Any, Dict, List

ESC = b"\x1b"
GS = b"\x1d"
INIT = ESC + b"@"
ALIGN_LEFT = ESC + b"a\x00"
ALIGN_CENTER = ESC + b"a\x01"
ALIGN_RIGHT = ESC + b"a\x02"
BOLD_ON = ESC + b"E\x01"
BOLD_OFF = ESC + b"E\x00"
SIZE_NORMAL = GS + b"!\x00"
SIZE_DOUBLE_H = GS + b"!\x01"
SIZE_DOUBLE_W = GS + b"!\x10"
SIZE_DOUBLE_HW = GS + b"!\x11"
CUT_PARTIAL = GS + b"V\x42\x03"
DRAWER_KICK = ESC + b"p\x00\x19\xfa"


def list_windows_printers() -> List[str]:
    """Lista las impresoras instaladas en Windows para seleccionarlas desde el Dashboard."""
    if sys.platform != "win32":
        return []
    try:
        import win32print

        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        return [p[2] for p in win32print.EnumPrinters(flags)]
    except Exception:
        return []


def send_raw_windows(printer_name: str, raw_bytes: bytes, doc_name: str = "LEDCOM RAW Print") -> None:
    """Envía bytes RAW directo a la cola de Windows sin generar PDF ni abrir diálogo."""
    import win32print

    if not printer_name:
        printer_name = win32print.GetDefaultPrinter()
    handle = win32print.OpenPrinter(printer_name)
    try:
        job = win32print.StartDocPrinter(handle, 1, (doc_name, None, "RAW"))
        try:
            win32print.StartPagePrinter(handle)
            win32print.WritePrinter(handle, raw_bytes)
            win32print.EndPagePrinter(handle)
        finally:
            win32print.EndDocPrinter(handle)
    finally:
        win32print.ClosePrinter(handle)


def send_raw_tcp(host: str, port: int, raw_bytes: bytes, timeout: float = 5.0) -> None:
    with socket.create_connection((host, int(port)), timeout=timeout) as sock:
        sock.sendall(raw_bytes)


def _encode_cp850(text: str) -> bytes:
    return text.encode("cp850", errors="replace")


def _build_barcode_code128(code: str) -> bytes:
    data = code.encode("ascii", errors="ignore")
    if not data:
        return b""
    # CODE128 (subset B: {B)
    payload = b"{B" + data
    return (
        ALIGN_CENTER
        + GS + b"h\x40"  # altura 64 dots
        + GS + b"w\x02"  # ancho módulo 2
        + GS + b"H\x02"  # HRI debajo
        + GS + b"k\x49" + bytes([len(payload)]) + payload
        + b"\n"
    )


def _build_qr(data: str) -> bytes:
    raw = data.encode("utf-8", errors="ignore")
    if not raw:
        return b""
    store_len = len(raw) + 3
    pL = store_len & 0xFF
    pH = (store_len >> 8) & 0xFF
    return (
        ALIGN_CENTER
        + GS + b"(k\x04\x00\x31\x41\x32\x00"  # Model 2
        + GS + b"(k\x03\x00\x31\x43\x05"      # Size 5
        + GS + b"(k\x03\x00\x31\x45\x30"      # Error correction L
        + GS + b"(k" + bytes([pL, pH]) + b"\x31\x50\x30" + raw
        + GS + b"(k\x03\x00\x31\x51\x30"      # Print QR
        + b"\n"
    )


class EscPosRawDriver:
    """Construye y envía tickets ESC/POS de 80mm directo a Windows USB RAW o TCP."""

    def build_bytes(self, payload: Dict[str, Any], cfg: Dict[str, Any]) -> bytes:
        buf = bytearray(INIT)
        # Seleccionar tabla de caracteres PC850 (español: ñ, á, é, í, ó, ú)
        buf.extend(ESC + b"t\x02")

        if payload.get("title"):
            buf.extend(ALIGN_CENTER + BOLD_ON + SIZE_DOUBLE_HW)
            buf.extend(_encode_cp850(str(payload["title"]) + "\n"))
            buf.extend(SIZE_NORMAL + BOLD_OFF + ALIGN_LEFT)

        if payload.get("raw_text"):
            buf.extend(_encode_cp850(str(payload["raw_text"]) + "\n"))

        for line in payload.get("lines") or []:
            align = line.get("align", "left")
            if align == "center":
                buf.extend(ALIGN_CENTER)
            elif align == "right":
                buf.extend(ALIGN_RIGHT)
            else:
                buf.extend(ALIGN_LEFT)

            if line.get("bold"):
                buf.extend(BOLD_ON)
            dh = bool(line.get("double_height"))
            dw = bool(line.get("double_width"))
            if dh and dw:
                buf.extend(SIZE_DOUBLE_HW)
            elif dh:
                buf.extend(SIZE_DOUBLE_H)
            elif dw:
                buf.extend(SIZE_DOUBLE_W)
            else:
                buf.extend(SIZE_NORMAL)

            buf.extend(_encode_cp850(str(line.get("text", "")) + "\n"))
            buf.extend(SIZE_NORMAL + BOLD_OFF)

        if payload.get("barcode"):
            buf.extend(_build_barcode_code128(str(payload["barcode"])))

        if payload.get("qr_data"):
            buf.extend(_build_qr(str(payload["qr_data"])))

        buf.extend(b"\n\n\n")

        do_cut = payload.get("cut")
        if do_cut is None:
            do_cut = bool(cfg.get("cut_paper", True))
        if do_cut:
            buf.extend(CUT_PARTIAL)

        do_drawer = payload.get("open_drawer")
        if do_drawer is None:
            do_drawer = bool(cfg.get("open_drawer", False))
        if do_drawer:
            buf.extend(DRAWER_KICK)

        return bytes(buf)

    def print_receipt(self, payload: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
        raw = self.build_bytes(payload, cfg)
        interface = cfg.get("interface", "win32_raw")
        if interface == "tcp":
            send_raw_tcp(cfg.get("tcp_host", "127.0.0.1"), int(cfg.get("tcp_port", 9100)), raw)
            target = f"tcp://{cfg.get('tcp_host')}:{cfg.get('tcp_port')}"
        else:
            printer_name = payload.get("printer_name") or cfg.get("printer_name") or ""
            send_raw_windows(printer_name, raw, doc_name="LEDCOM Ticket 80mm")
            target = printer_name or "(Impresora Predeterminada Windows)"
        return {
            "status": "ok",
            "data": {"target": target, "bytes_sent": len(raw)},
        }
