"""Impresión directa RAW de etiquetas (TSPL / ZPL) para impresoras USB Windows o TCP."""
from __future__ import annotations

from typing import Any, Dict

from drivers.receipt.escpos_raw import send_raw_tcp, send_raw_windows


class RawLabelDriver:
    """Genera comandos TSPL o ZPL y los envía en modo RAW sin pasar por PDF."""

    def build_commands(self, payload: Dict[str, Any], cfg: Dict[str, Any]) -> bytes:
        if payload.get("raw_commands"):
            return str(payload["raw_commands"]).encode("latin1", errors="replace")

        lang = (payload.get("language") or cfg.get("language") or "tspl").lower()
        name = (payload.get("product_name") or "PRODUCTO")[:36].replace('"', "'")
        sku = (payload.get("sku") or "").replace('"', "'")
        price = (payload.get("price") or "").replace('"', "'")
        barcode = (payload.get("barcode") or sku or "00000000").replace('"', "")
        copies = max(1, int(payload.get("copies", 1)))

        if lang == "zpl":
            zpl = (
                "^XA\n"
                "^CI28\n"
                f"^FO20,18^A0N,26,26^FD{name}^FS\n"
                f"^FO20,52^A0N,22,22^FDSKU: {sku}   {price}^FS\n"
                f"^FO20,86^BY2,2,55^BCN,55,Y,N,N^FD{barcode}^FS\n"
                f"^PQ{copies}\n"
                "^XZ\n"
            )
            return zpl.encode("utf-8", errors="replace")

        # TSPL por defecto (Xprinter, TSC, 4Barcode, etc.)
        tspl = (
            "SIZE 50 mm,30 mm\r\n"
            "GAP 2 mm,0 mm\r\n"
            "DIRECTION 1\r\n"
            "CLS\r\n"
            f'TEXT 18,16,"2",0,1,1,"{name}"\r\n'
            f'TEXT 18,48,"2",0,1,1,"SKU:{sku}  {price}"\r\n'
            f'BARCODE 18,80,"128",60,1,0,2,2,"{barcode}"\r\n'
            f"PRINT {copies},1\r\n"
        )
        return tspl.encode("latin1", errors="replace")

    def print_label(self, payload: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
        raw = self.build_commands(payload, cfg)
        interface = cfg.get("interface", "win32_raw")
        if interface == "tcp":
            send_raw_tcp(cfg.get("tcp_host", "127.0.0.1"), int(cfg.get("tcp_port", 9100)), raw)
            target = f"tcp://{cfg.get('tcp_host')}:{cfg.get('tcp_port')}"
        else:
            printer_name = payload.get("printer_name") or cfg.get("printer_name") or ""
            send_raw_windows(printer_name, raw, doc_name="LEDCOM Etiqueta RAW")
            target = printer_name or "(Impresora Predeterminada Windows)"
        return {
            "status": "ok",
            "data": {"target": target, "bytes_sent": len(raw)},
        }
