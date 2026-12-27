"""Cliente HTTPS saliente para sincronizar el Terminal IoT (Global) y la Caja Fiscal (1-a-1) con Odoo 18."""
from __future__ import annotations

import contextlib
import logging
import threading
import time
from typing import Any, Callable, Dict, Optional

import httpx

from config import ConfigManager
from core.spooler import IoTSpooler
from drivers.receipt.escpos_raw import list_windows_printers

logger = logging.getLogger("ledcom_iot.odoo_sync")


class OdooSyncWorker:
    """Mantiene heartbeat global, verificación 1-a-1 de Caja Fiscal y polling de jobs remotos hacia Odoo."""

    def __init__(
        self,
        config: ConfigManager,
        spooler: IoTSpooler,
        on_status_change: Optional[Callable[[bool], None]] = None,
    ) -> None:
        self.config = config
        self.spooler = spooler
        self._on_status_change = on_status_change
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.connected: bool = False
        self.last_sync_at: Optional[str] = None
        self.last_error: Optional[str] = None
        self._cached_fiscal_serial: Optional[str] = None
        self._cached_fiscal_rif: Optional[str] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="OdooSyncWorker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=3.0)

    def _set_connected(self, value: bool) -> None:
        if self.connected != value:
            self.connected = value
            if self._on_status_change:
                try:
                    self._on_status_change(value)
                except Exception:
                    pass

    def _headers(self, odoo_cfg: Dict[str, Any], cashbox_cfg: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "X-LEDCOM-IOT-TOKEN": str(odoo_cfg.get("api_token") or "").strip(),
        }
        cb_tok = str((cashbox_cfg or self.config.get("cashbox", {})).get("api_token") or "").strip()
        if cb_tok:
            headers["X-LEDCOM-CASHBOX-TOKEN"] = cb_tok
        return headers

    def get_current_fiscal_identity(self, force_refresh: bool = False) -> Dict[str, str]:
        """Obtiene serial y RIF de la máquina fiscal (producción real o simulado en testing)."""
        mode = self.config.get("mode", "testing")
        fiscal_cfg = self.config.get("fiscal", {})
        if not bool(fiscal_cfg.get("enabled", True)):
            self._cached_fiscal_serial = None
            self._cached_fiscal_rif = None
            return {"serial": "", "rif": ""}

        if mode == "testing":
            t_cfg = self.config.get("testing", {})
            return {
                "serial": str(t_cfg.get("simulated_serial") or "Z1A0000001").strip(),
                "rif": str(t_cfg.get("simulated_rif") or "J-50260188-0").strip(),
            }

        if force_refresh or not self._cached_fiscal_serial or not self._cached_fiscal_rif:
            try:
                st = self.spooler.execute("fiscal_status", {}, allow_idempotency=False)
                if st.get("status") == "ok":
                    if st.get("fiscal_machine_serial"):
                        self._cached_fiscal_serial = str(st["fiscal_machine_serial"]).strip()
                    rif = (st.get("data") or {}).get("fiscalized_rif")
                    if rif:
                        self._cached_fiscal_rif = str(rif).strip()
            except Exception:
                pass
        return {
            "serial": self._cached_fiscal_serial or "",
            "rif": self._cached_fiscal_rif or "",
        }

    def update_cached_fiscal_identity(self, serial: Optional[str] = None, rif: Optional[str] = None) -> None:
        if serial:
            self._cached_fiscal_serial = str(serial).strip()
        if rif:
            self._cached_fiscal_rif = str(rif).strip()

    @contextlib.contextmanager
    def _open_client(self, odoo_cfg: Dict[str, Any], timeout: float = 8.0):
        """Crea cliente httpx y enlaza la sesión a la BD indicada (necesario en servidores multi-BD)."""
        url = (odoo_cfg.get("url") or "").rstrip("/")
        db = (odoo_cfg.get("database") or "").strip()
        with httpx.Client(
            timeout=timeout,
            verify=bool(odoo_cfg.get("verify_ssl", True)),
            follow_redirects=False,
        ) as client:
            if url and db:
                try:
                    client.get(f"{url}/web", params={"db": db})
                except Exception:
                    pass
            yield client

    def _apply_cashbox_response(self, data: Dict[str, Any]) -> None:
        cb_patch: Dict[str, Any] = {
            "cashbox_id": data.get("cashbox_id"),
            "cashbox_name": data.get("cashbox_name") or "",
            "company_id": data.get("company_id"),
            "company_name": data.get("company_name") or "",
            "company_vat": data.get("company_vat") or "",
            "fiscal_print_mode": data.get("fiscal_print_mode") or "none",
            "linked": bool(data.get("cashbox_linked", False)),
            "rif_match": data.get("rif_match"),
            "last_error": data.get("cashbox_error") or (data.get("message") if data.get("status") != "ok" else None),
        }
        self.config.update({"cashbox": cb_patch})

    def sync_now(self) -> Dict[str, Any]:
        """Envía heartbeat global del Terminal a Odoo y actualiza empresas + estado de caja vinculada."""
        odoo_cfg = self.config.get("odoo", {})
        cashbox_cfg = self.config.get("cashbox", {})
        url = (odoo_cfg.get("url") or "").rstrip("/")
        token = (odoo_cfg.get("api_token") or "").strip()
        if not url or not token:
            self._set_connected(False)
            self.last_error = "URL de Odoo o Token Global del Terminal no configurados"
            return {"status": "error", "message": self.last_error}

        fiscal_cfg = self.config.get("fiscal", {})
        receipt_cfg = self.config.get("receipt_printer", {})
        label_cfg = self.config.get("label_printer", {})
        server_cfg = self.config.get("server", {})

        mode = self.config.get("mode", "testing")
        ident = self.get_current_fiscal_identity(force_refresh=False)

        payload = {
            "mode": mode,
            "local_url": f"http://{server_cfg.get('host', '127.0.0.1')}:{server_cfg.get('port', 8899)}",
            "fiscal_vendor": fiscal_cfg.get("vendor", "netsoft"),
            "fiscal_model": fiscal_cfg.get("model", "rigazsa"),
            "fiscal_serial": ident["serial"] if mode == "production" else "",
            "fiscal_rif": ident["rif"],
            "cashbox_api_token": str(cashbox_cfg.get("api_token") or "").strip(),
            "receipt_printer_name": receipt_cfg.get("printer_name", ""),
            "label_printer_name": label_cfg.get("printer_name", ""),
            "detected_printers": list_windows_printers(),
        }

        try:
            with self._open_client(odoo_cfg, timeout=8.0) as client:
                r = client.post(
                    f"{url}/ledcom_iot/api/v1/heartbeat",
                    headers=self._headers(odoo_cfg, cashbox_cfg),
                    json=payload,
                )
                r.raise_for_status()
                body = r.json()
                data = body.get("result", body) if isinstance(body, dict) else {}
                if data.get("status") == "ok":
                    self._set_connected(True)
                    self.last_sync_at = time.strftime("%Y-%m-%d %H:%M:%S")
                    self.last_error = None
                    patch: Dict[str, Any] = {}
                    if data.get("terminal_id"):
                        patch["terminal_id"] = str(data["terminal_id"])
                    if data.get("terminal_name"):
                        patch["terminal_name"] = data["terminal_name"]
                    if "companies" in data:
                        patch["companies"] = data.get("companies") or []
                    if patch:
                        self.config.update({"odoo": patch})
                    if str(cashbox_cfg.get("api_token") or "").strip():
                        self._apply_cashbox_response(data)
                    return {"status": "ok", "data": data}
                self._set_connected(False)
                self.last_error = data.get("message", "Respuesta inválida de Odoo")
                return {"status": "error", "message": self.last_error}
        except Exception as exc:
            self._set_connected(False)
            self.last_error = str(exc)
            logger.warning("Heartbeat Odoo falló: %s", exc)
            return {"status": "error", "message": self.last_error}

    def verify_cashbox(self) -> Dict[str, Any]:
        """Verifica el Token API de la Caja contra Odoo y coteja el RIF de la máquina fiscal."""
        odoo_cfg = self.config.get("odoo", {})
        cashbox_cfg = self.config.get("cashbox", {})
        url = (odoo_cfg.get("url") or "").rstrip("/")
        term_token = (odoo_cfg.get("api_token") or "").strip()
        cb_token = (cashbox_cfg.get("api_token") or "").strip()

        if not url or not term_token:
            return {"status": "error", "message": "Configure primero la conexión con Odoo (URL y Token Global del Terminal)."}
        if not cb_token:
            self.config.update({"cashbox": {
                "cashbox_id": None,
                "cashbox_name": "",
                "company_id": None,
                "company_name": "",
                "company_vat": "",
                "fiscal_print_mode": "none",
                "linked": False,
                "rif_match": None,
                "last_error": "Token API de Caja no configurado.",
            }})
            return {"status": "error", "message": "Ingrese el Token API de la Caja."}

        ident = self.get_current_fiscal_identity(force_refresh=True)
        try:
            with self._open_client(odoo_cfg, timeout=10.0) as client:
                r = client.post(
                    f"{url}/ledcom_iot/api/v1/cashbox/verify",
                    headers=self._headers(odoo_cfg, cashbox_cfg),
                    json={
                        "cashbox_api_token": cb_token,
                        "fiscal_rif": ident["rif"],
                    },
                )
                r.raise_for_status()
                body = r.json()
                data = body.get("result", body) if isinstance(body, dict) else {}
                self._apply_cashbox_response(data)
                data["printer_rif"] = ident["rif"]
                data["printer_serial"] = ident["serial"]
                return data
        except Exception as exc:
            err_msg = str(exc)
            self.config.update({"cashbox": {"linked": False, "last_error": err_msg}})
            return {"status": "error", "message": err_msg}

    def poll_and_process_once(self) -> int:
        """Consulta trabajos pendientes en Odoo (Cola Remota) enviando Token Global + Token de Caja."""
        odoo_cfg = self.config.get("odoo", {})
        cashbox_cfg = self.config.get("cashbox", {})
        url = (odoo_cfg.get("url") or "").rstrip("/")
        token = (odoo_cfg.get("api_token") or "").strip()
        if not odoo_cfg.get("enabled") or not url or not token:
            return 0

        processed = 0
        try:
            with self._open_client(odoo_cfg, timeout=10.0) as client:
                r = client.get(
                    f"{url}/ledcom_iot/api/v1/jobs/pending",
                    headers=self._headers(odoo_cfg, cashbox_cfg),
                )
                r.raise_for_status()
                body = r.json()
                data = body.get("result", body) if isinstance(body, dict) else {}
                jobs = data.get("jobs", []) if isinstance(data, dict) else []
                for job in jobs:
                    jid = job.get("job_uuid")
                    op = job.get("operation")
                    payload = job.get("payload") or {}
                    if not jid or not op:
                        continue
                    res = self.spooler.execute(op, payload, job_uuid=jid)
                    client.post(
                        f"{url}/ledcom_iot/api/v1/jobs/{jid}/result",
                        headers=self._headers(odoo_cfg, cashbox_cfg),
                        json=res,
                    )
                    processed += 1
        except Exception as exc:
            logger.debug("Polling Odoo sin conexión: %s", exc)
        return processed

    def _run_loop(self) -> None:
        last_hb = 0.0
        while not self._stop_event.is_set():
            odoo_cfg = self.config.get("odoo", {})
            if odoo_cfg.get("enabled") and odoo_cfg.get("url") and odoo_cfg.get("api_token"):
                now = time.time()
                hb_interval = float(odoo_cfg.get("heartbeat_interval_sec", 15.0))
                if now - last_hb >= hb_interval:
                    self.sync_now()
                    last_hb = now
                self.poll_and_process_once()
                sleep_sec = max(0.5, float(odoo_cfg.get("poll_interval_sec", 2.0)))
            else:
                self._set_connected(False)
                sleep_sec = 3.0
            self._stop_event.wait(timeout=sleep_sec)
