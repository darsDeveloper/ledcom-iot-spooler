"""Motor interactivo del Modo Testing para simular respuestas desde el Dashboard."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from config import ConfigManager


@dataclass
class PendingTestRequest:
    job_uuid: str
    operation: str
    payload: Dict[str, Any]
    created_at: float = field(default_factory=time.time)
    event: threading.Event = field(default_factory=threading.Event)
    decision: Optional[Dict[str, Any]] = None


class TestingHub:
    """Intercepta peticiones en Modo Testing y espera respuesta manual o automática."""

    def __init__(self, config: ConfigManager) -> None:
        self._config = config
        self._lock = threading.RLock()
        self._pending: Dict[str, PendingTestRequest] = {}
        self._history: List[Dict[str, Any]] = []

    def list_pending(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [
                {
                    "job_uuid": req.job_uuid,
                    "operation": req.operation,
                    "payload": req.payload,
                    "created_at": req.created_at,
                    "elapsed_sec": round(time.time() - req.created_at, 1),
                }
                for req in self._pending.values()
            ]

    def list_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._history[-limit:])[::-1]

    def _build_ok_response(
        self,
        job_uuid: str,
        operation: str,
        custom_number: Optional[str] = None,
        custom_serial: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        testing_cfg = self._config.get("testing", {})
        serial = custom_serial or testing_cfg.get("simulated_serial", "Z1A0000001")
        sim_rif = str(testing_cfg.get("simulated_rif") or "J-50260188-0").strip()
        doc_num = custom_number
        if not doc_num:
            if operation == "fiscal_invoice":
                doc_num = self._config.next_testing_sequence("next_invoice_number")
            elif operation == "fiscal_credit_note":
                doc_num = self._config.next_testing_sequence("next_credit_note_number")
            elif operation == "fiscal_z_report":
                doc_num = self._config.next_testing_sequence("next_z_number")

        extra_data: Dict[str, Any] = dict(extra or {})
        payload = payload or {}
        now_date = time.strftime("%y%m%d")
        now_time = time.strftime("%H%M%S")

        if operation == "fiscal_invoice" and "fiscal_comparison" not in extra_data:
            exp_base = float(payload.get("expected_base_bs") or 0.0)
            exp_tax = float(payload.get("expected_tax_bs") or 0.0)
            exp_total = float(payload.get("expected_total_bs") or 0.0)
            sim_diff = float(extra_data.get("simulate_diff_bs") or 0.0)
            if exp_total > 0:
                prn_base = round(exp_base + sim_diff, 2)
                prn_tax = round(exp_tax, 2)
                prn_total = round(exp_total + sim_diff, 2)
                extra_data["fiscal_comparison"] = {
                    "printer_exempt_bs": 0.0,
                    "printer_base_bs": prn_base,
                    "printer_tax_bs": prn_tax,
                    "printer_total_bs": prn_total,
                    "odoo_base_bs": round(exp_base, 2),
                    "odoo_tax_bs": round(exp_tax, 2),
                    "odoo_total_bs": round(exp_total, 2),
                    "diff_base_bs": round(prn_base - exp_base, 2),
                    "diff_tax_bs": round(prn_tax - exp_tax, 2),
                    "diff_total_bs": round(prn_total - exp_total, 2),
                }
            extra_data.setdefault("machine_date", now_date)
            extra_data.setdefault("machine_time", now_time)
            extra_data.setdefault("fiscal_machine_serial", serial)
            extra_data.setdefault("fiscalized_rif", sim_rif)

        elif operation == "fiscal_status":
            extra_data.setdefault("fiscal_machine_serial", serial)
            extra_data.setdefault("fiscalized_rif", sim_rif)
            extra_data.setdefault("machine_state_code", "00")
            extra_data.setdefault("machine_state_label", "Listo (Simulado)")
            extra_data.setdefault("machine_date", now_date)
            extra_data.setdefault("machine_time", now_time)
            next_inv = max(int(testing_cfg.get("next_invoice_number", 1)) - 1, 0)
            next_z = max(int(testing_cfg.get("next_z_number", 1)) - 1, 0)
            extra_data.setdefault("period_invoice_count", str(next_inv))
            extra_data.setdefault("last_invoice_number", f"{next_inv:08d}")
            extra_data.setdefault("last_z_number", f"{next_z:08d}")

        elif operation in ("fiscal_x_report", "fiscal_z_report") and "summary" not in extra_data:
            next_inv = max(int(testing_cfg.get("next_invoice_number", 1)) - 1, 0)
            next_z = max(int(testing_cfg.get("next_z_number", 1)) - 1, 0)
            extra_data.setdefault("report", "X" if operation == "fiscal_x_report" else "Z")
            extra_data.setdefault("fiscal_machine_serial", serial)
            extra_data.setdefault("period_invoice_count", str(next_inv))
            extra_data.setdefault("last_invoice_number", f"{next_inv:08d}")
            extra_data.setdefault("last_z_number", doc_num or f"{next_z:08d}")
            extra_data.setdefault("machine_date", now_date)
            extra_data.setdefault("machine_time", now_time)
            extra_data["summary"] = {
                "report_date": now_date,
                "report_time": now_time,
                "sales_exempt_bs": 0.0,
                "sales_base_bs": 0.0,
                "sales_tax_bs": 0.0,
                "sales_total_bs": 0.0,
                "cn_exempt_bs": 0.0,
                "cn_base_bs": 0.0,
                "cn_tax_bs": 0.0,
                "cn_total_bs": 0.0,
                "discounts_total_bs": 0.0,
                "net_total_bs": 0.0,
            }

        return {
            "status": "ok",
            "mode": "testing",
            "job_uuid": job_uuid,
            "operation": operation,
            "fiscal_document_number": doc_num,
            "fiscal_machine_serial": serial,
            "error_code": None,
            "error_message": None,
            "data": {
                "simulated": True,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                **extra_data,
            },
        }

    def _build_error_response(
        self,
        job_uuid: str,
        operation: str,
        error_code: str,
        error_message: str,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return {
            "status": "error",
            "mode": "testing",
            "job_uuid": job_uuid,
            "operation": operation,
            "fiscal_document_number": None,
            "fiscal_machine_serial": None,
            "error_code": error_code,
            "error_message": error_message,
            "data": {
                "simulated": True,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                **(extra or {}),
            },
        }

    def submit_and_wait(self, job_uuid: str, operation: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        testing_cfg = self._config.get("testing", {})
        if testing_cfg.get("auto_respond", False):
            default_outcome = testing_cfg.get("default_outcome", "ok")
            if default_outcome == "ok":
                resp = self._build_ok_response(job_uuid, operation, payload=payload)
            else:
                resp = self._build_error_response(
                    job_uuid,
                    operation,
                    error_code=default_outcome,
                    error_message=f"Error simulado automático ({default_outcome})",
                )
            self._record_history(job_uuid, operation, payload, resp)
            return resp

        req = PendingTestRequest(job_uuid=job_uuid, operation=operation, payload=payload)
        with self._lock:
            self._pending[job_uuid] = req

        timeout = float(testing_cfg.get("request_timeout_sec", 120))
        signaled = req.event.wait(timeout=timeout)

        with self._lock:
            self._pending.pop(job_uuid, None)

        if not signaled or req.decision is None:
            resp = self._build_error_response(
                job_uuid,
                operation,
                error_code="TO",
                error_message="Timeout esperando respuesta en el Dashboard de Modo Testing",
            )
        else:
            dec = req.decision
            if dec.get("outcome") == "ok":
                resp = self._build_ok_response(
                    job_uuid,
                    operation,
                    custom_number=dec.get("fiscal_document_number"),
                    custom_serial=dec.get("fiscal_machine_serial"),
                    extra=dec.get("extra"),
                    payload=payload,
                )
            else:
                resp = self._build_error_response(
                    job_uuid,
                    operation,
                    error_code=dec.get("error_code") or "ER",
                    error_message=dec.get("error_message") or "Error simulado desde Dashboard Testing",
                    extra=dec.get("extra"),
                )

        self._record_history(job_uuid, operation, payload, resp)
        return resp

    def resolve(self, job_uuid: str, decision: Dict[str, Any]) -> bool:
        with self._lock:
            req = self._pending.get(job_uuid)
            if not req:
                return False
            req.decision = decision
            req.event.set()
            return True

    def _record_history(
        self,
        job_uuid: str,
        operation: str,
        payload: Dict[str, Any],
        response: Dict[str, Any],
    ) -> None:
        with self._lock:
            self._history.append({
                "job_uuid": job_uuid,
                "operation": operation,
                "payload": payload,
                "response": response,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            })
            if len(self._history) > 200:
                self._history = self._history[-200:]
