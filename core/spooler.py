"""Spooler transaccional FIFO con lock de hardware e idempotencia por job_uuid."""
from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from config import ConfigManager
from core.registry import fiscal_registry
from core.testing_hub import TestingHub
from drivers.base import BaseFiscalDriver
from drivers.label.raw_label import RawLabelDriver
from drivers.receipt.escpos_raw import EscPosRawDriver

logger = logging.getLogger("ledcom_iot.spooler")


class IoTSpooler:
    """Orquesta todas las operaciones fiscales, de tickets y de etiquetas de forma serializada."""

    def __init__(self, config: ConfigManager, testing_hub: TestingHub) -> None:
        self.config = config
        self.testing_hub = testing_hub
        self._hw_lock = threading.RLock()
        self._cache_lock = threading.RLock()
        self._completed_jobs: Dict[str, Dict[str, Any]] = {}
        self._activity_log: List[Dict[str, Any]] = []
        self._fiscal_driver: Optional[BaseFiscalDriver] = None
        self._fiscal_driver_key: Optional[str] = None
        self.receipt_driver = EscPosRawDriver()
        self.label_driver = RawLabelDriver()

    def get_fiscal_driver(self) -> BaseFiscalDriver:
        with self._hw_lock:
            fiscal_cfg = self.config.get("fiscal", {})
            vendor = fiscal_cfg.get("vendor", "netsoft")
            model = fiscal_cfg.get("model", "rigazsa")
            settings = fiscal_cfg.get("settings", {})
            key = f"{vendor}:{model}"
            if self._fiscal_driver is None or self._fiscal_driver_key != key:
                if self._fiscal_driver is not None:
                    try:
                        self._fiscal_driver.disconnect()
                    except Exception:
                        pass
                driver_cls = fiscal_registry.get_class(vendor, model)
                self._fiscal_driver = driver_cls(settings)
                self._fiscal_driver_key = key
            else:
                self._fiscal_driver.update_settings(settings)
            return self._fiscal_driver

    def list_activity(self, limit: int = 80) -> List[Dict[str, Any]]:
        with self._cache_lock:
            return list(self._activity_log[-limit:])[::-1]

    def _log_event(self, operation: str, job_uuid: str, response: Dict[str, Any]) -> None:
        with self._cache_lock:
            self._activity_log.append({
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "operation": operation,
                "job_uuid": job_uuid,
                "mode": response.get("mode"),
                "status": response.get("status"),
                "fiscal_document_number": response.get("fiscal_document_number"),
                "error_code": response.get("error_code"),
                "error_message": response.get("error_message"),
            })
            if len(self._activity_log) > 300:
                self._activity_log = self._activity_log[-300:]

    def execute(
        self,
        operation: str,
        payload: Dict[str, Any],
        job_uuid: Optional[str] = None,
        allow_idempotency: bool = True,
    ) -> Dict[str, Any]:
        jid = job_uuid or str(uuid.uuid4())
        mode = self.config.get("mode", "testing")

        if mode == "testing":
            if allow_idempotency:
                with self._cache_lock:
                    cached = self._completed_jobs.get(jid)
                    if cached and cached.get("status") == "ok":
                        logger.info("Idempotency hit (testing) for job_uuid=%s (%s)", jid, operation)
                        return cached
            resp = self.testing_hub.submit_and_wait(jid, operation, payload)
            if allow_idempotency and resp.get("status") == "ok":
                with self._cache_lock:
                    self._completed_jobs[jid] = resp
            self._log_event(operation, jid, resp)
            return resp

        # En producción: la verificación de idempotencia se ejecuta DENTRO de _hw_lock
        # para eliminar cualquier condición de carrera entre el navegador local y el polling remoto.
        with self._hw_lock:
            if allow_idempotency:
                with self._cache_lock:
                    cached = self._completed_jobs.get(jid)
                    if cached and cached.get("status") == "ok":
                        logger.info("Idempotency hit (locked) for job_uuid=%s (%s)", jid, operation)
                        return cached
            resp = self._execute_production(jid, operation, payload)
            if allow_idempotency and resp.get("status") == "ok":
                with self._cache_lock:
                    self._completed_jobs[jid] = resp

        self._log_event(operation, jid, resp)
        return resp

    def _execute_production(self, job_uuid: str, operation: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._hw_lock:
            try:
                if operation.startswith("fiscal_") and not bool(self.config.get("fiscal", {}).get("enabled", True)):
                    res = {
                        "status": "error",
                        "error_code": "FISCAL_DISABLED",
                        "error_message": "La impresora fiscal está desactivada en la configuración de este Terminal IoT.",
                    }
                elif operation == "fiscal_invoice":
                    res = self.get_fiscal_driver().print_invoice(payload)
                elif operation == "fiscal_credit_note":
                    res = self.get_fiscal_driver().print_credit_note(payload)
                elif operation == "fiscal_x_report":
                    res = self.get_fiscal_driver().print_x_report()
                elif operation == "fiscal_z_report":
                    res = self.get_fiscal_driver().print_z_report()
                elif operation == "fiscal_status":
                    res = self.get_fiscal_driver().get_status()
                elif operation == "fiscal_cancel":
                    res = self.get_fiscal_driver().cancel_document()
                elif operation == "fiscal_drawer":
                    res = self.get_fiscal_driver().open_drawer()
                elif operation == "fiscal_memory_report":
                    res = self.get_fiscal_driver().print_memory_report(payload)
                elif operation == "fiscal_non_fiscal":
                    res = self.get_fiscal_driver().print_non_fiscal(payload.get("lines", []))
                elif operation == "receipt_ticket":
                    receipt_cfg = self.config.get("receipt_printer", {})
                    res = self.receipt_driver.print_receipt(payload, receipt_cfg)
                elif operation == "product_label":
                    label_cfg = self.config.get("label_printer", {})
                    res = self.label_driver.print_label(payload, label_cfg)
                else:
                    res = {
                        "status": "error",
                        "error_code": "UNKNOWN_OP",
                        "error_message": f"Operación no soportada: {operation}",
                    }
            except Exception as exc:
                logger.exception("Error ejecutando operación %s (%s)", operation, job_uuid)
                res = {
                    "status": "error",
                    "error_code": "EXCEPTION",
                    "error_message": str(exc),
                }

        return {
            "status": res.get("status", "error"),
            "mode": "production",
            "job_uuid": job_uuid,
            "operation": operation,
            "fiscal_document_number": res.get("fiscal_document_number"),
            "fiscal_machine_serial": res.get("fiscal_machine_serial"),
            "error_code": res.get("error_code"),
            "error_message": res.get("error_message"),
            "data": res.get("data", {}),
        }
