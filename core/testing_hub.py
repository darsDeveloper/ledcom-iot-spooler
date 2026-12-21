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
    ) -> Dict[str, Any]:
        testing_cfg = self._config.get("testing", {})
        serial = custom_serial or testing_cfg.get("simulated_serial", "Z1A0000001")
        doc_num = custom_number
        if not doc_num:
            if operation == "fiscal_invoice":
                doc_num = self._config.next_testing_sequence("next_invoice_number")
            elif operation == "fiscal_credit_note":
                doc_num = self._config.next_testing_sequence("next_credit_note_number")
            elif operation == "fiscal_z_report":
                doc_num = self._config.next_testing_sequence("next_z_number")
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
                **(extra or {}),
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
                resp = self._build_ok_response(job_uuid, operation)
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
