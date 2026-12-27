"""API REST local (FastAPI) para comunicación con el navegador de caja y el Dashboard Web."""
from __future__ import annotations

from pathlib import Path
import hashlib
import os
import re
import secrets
import threading
import time
from typing import Any, Callable, Dict, Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from api.schemas import (
    FiscalCreditNoteRequest,
    FiscalInvoiceRequest,
    FiscalReportRequest,
    LabelPrintRequest,
    ReceiptPrintRequest,
    TestingDecisionRequest,
)
from config import ConfigManager, IS_FROZEN, RESOURCE_DIR
from core.odoo_sync import OdooSyncWorker
from core.registry import fiscal_registry
from core.spooler import IoTSpooler
from core.testing_hub import TestingHub
from core.updater import (
    DEFAULT_GITHUB_REPO,
    check_for_updates,
    download_and_verify_update,
    get_current_version,
    launch_windows_self_update,
)
from drivers.receipt.escpos_raw import list_windows_printers

STATIC_DIR = RESOURCE_DIR / "ui" / "static"


class LoginPayload(BaseModel):
    pin: str


class ChangePinPayload(BaseModel):
    current_pin: str
    new_pin: str


def create_app(
    config: ConfigManager,
    spooler: IoTSpooler,
    testing_hub: TestingHub,
    odoo_sync: OdooSyncWorker,
    on_mode_change: Optional[Callable[[str], None]] = None,
) -> FastAPI:
    app = FastAPI(
        title="LEDCOM IoT Spooler Fiscal",
        version="1.0.0",
        description="Servicio local de Spooler Fiscal (Rigazsa/NetSoft), Tickets 80mm RAW y Etiquetas.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    admin_sessions: Dict[str, float] = {}

    def _is_valid_token(token: Optional[str]) -> bool:
        if not token:
            return False
        exp = admin_sessions.get(token)
        if not exp or exp < time.time():
            admin_sessions.pop(token, None)
            return False
        return True

    def require_admin(x_iot_admin_token: Optional[str] = Header(default=None)) -> str:
        if not _is_valid_token(x_iot_admin_token):
            raise HTTPException(status_code=401, detail="Acceso restringido: ingrese la clave local de administrador.")
        return x_iot_admin_token or ""

    def _token_fingerprint(token: Optional[str]) -> str:
        tok = str(token or "").strip()
        if not tok:
            return ""
        return hashlib.sha256(tok.encode("utf-8")).hexdigest()[:12]

    def _norm_rif(val: Optional[str]) -> str:
        return re.sub(r"[^A-Z0-9]", "", str(val or "").upper())

    def require_admin_or_odoo_token(
        x_iot_admin_token: Optional[str] = Header(default=None),
        x_ledcom_iot_token: Optional[str] = Header(default=None),
        x_ledcom_cashbox_token: Optional[str] = Header(default=None),
    ) -> str:
        if _is_valid_token(x_iot_admin_token):
            return x_iot_admin_token or ""
        expected_cb = str((config.get("cashbox") or {}).get("api_token") or "").strip()
        if expected_cb and x_ledcom_cashbox_token and secrets.compare_digest(str(x_ledcom_cashbox_token).strip(), expected_cb):
            return "cashbox"
        expected_odoo_token = str((config.get("odoo") or {}).get("api_token") or "").strip()
        if expected_odoo_token and x_ledcom_iot_token and secrets.compare_digest(str(x_ledcom_iot_token).strip(), expected_odoo_token):
            return "odoo"
        raise HTTPException(status_code=401, detail="Acceso restringido: ingrese la clave local de administrador.")

    def require_matching_terminal_token(
        x_iot_admin_token: Optional[str] = Header(default=None),
        x_ledcom_iot_token: Optional[str] = Header(default=None),
    ) -> str:
        """Autenticación Global del Terminal IoT (Tickets 80mm & Etiquetas RAW multi-empresa)."""
        if _is_valid_token(x_iot_admin_token):
            return x_iot_admin_token or ""
        expected_odoo_token = str((config.get("odoo") or {}).get("api_token") or "").strip()
        if not expected_odoo_token:
            return "local_unpaired"
        if x_ledcom_iot_token and secrets.compare_digest(str(x_ledcom_iot_token).strip(), expected_odoo_token):
            return "odoo"
        raise HTTPException(
            status_code=401,
            detail="Token Global del Terminal IoT no coincide con este Spooler local.",
        )

    def require_matching_cashbox_token(
        x_iot_admin_token: Optional[str] = Header(default=None),
        x_ledcom_cashbox_token: Optional[str] = Header(default=None),
        x_ledcom_iot_token: Optional[str] = Header(default=None),
    ) -> str:
        """Autenticación estricta 1-a-1 de la Caja para operaciones Fiscales (SENIAT)."""
        if not bool((config.get("fiscal") or {}).get("enabled", True)):
            raise HTTPException(
                status_code=403,
                detail="Impresora Fiscal deshabilitada en este terminal (solo Tickets 80mm / Etiquetas RAW).",
            )
        if _is_valid_token(x_iot_admin_token):
            return x_iot_admin_token or ""

        cb_cfg = config.get("cashbox") or {}
        expected_cb = str(cb_cfg.get("api_token") or "").strip()
        expected_term = str((config.get("odoo") or {}).get("api_token") or "").strip()

        if expected_cb:
            if not x_ledcom_cashbox_token or not secrets.compare_digest(str(x_ledcom_cashbox_token).strip(), expected_cb):
                raise HTTPException(
                    status_code=401,
                    detail="Token API de Caja no coincide con la impresora fiscal vinculada a este Spooler.",
                )
            if config.get("mode") == "production" and cb_cfg.get("rif_match") is False:
                raise HTTPException(
                    status_code=403,
                    detail=cb_cfg.get("last_error") or "Bloqueo SENIAT: el RIF de la máquina fiscal no coincide con la empresa de la caja.",
                )
            return "cashbox"

        # Si el terminal ya está emparejado a Odoo pero falta el Token de Caja: bloquear emisión fiscal remota/browser
        if expected_term:
            raise HTTPException(
                status_code=401,
                detail="Falta vincular el Token API de la Caja en la pestaña 'Caja' del Spooler IoT.",
            )
        return "local_unpaired"

    @app.post("/auth/login")
    def auth_login(body: LoginPayload) -> Dict[str, Any]:
        if not config.verify_admin_pin(body.pin):
            raise HTTPException(status_code=401, detail="Clave local incorrecta")
        ttl_min = int((config.get("security") or {}).get("session_ttl_minutes", 30))
        token = secrets.token_urlsafe(24)
        admin_sessions[token] = time.time() + (ttl_min * 60)
        return {"status": "ok", "token": token, "expires_in_minutes": ttl_min}

    @app.post("/auth/logout")
    def auth_logout(x_iot_admin_token: Optional[str] = Header(default=None)) -> Dict[str, Any]:
        if x_iot_admin_token:
            admin_sessions.pop(x_iot_admin_token, None)
        return {"status": "ok"}

    @app.get("/auth/status")
    def auth_status(x_iot_admin_token: Optional[str] = Header(default=None)) -> Dict[str, Any]:
        return {"authenticated": _is_valid_token(x_iot_admin_token)}

    @app.post("/auth/change-pin")
    def auth_change_pin(body: ChangePinPayload, _tok: str = Depends(require_admin)) -> Dict[str, Any]:
        if not config.verify_admin_pin(body.current_pin):
            raise HTTPException(status_code=401, detail="La clave actual es incorrecta")
        try:
            config.set_admin_pin(body.new_pin)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return {"status": "ok", "message": "Clave local actualizada"}

    @app.get("/")
    def dashboard_home():
        index_file = STATIC_DIR / "index.html"
        if not index_file.exists():
            return {"status": "ok", "service": "LEDCOM IoT"}
        return FileResponse(str(index_file), headers={"Cache-Control": "no-store, no-cache, must-revalidate"})

    @app.get("/logo.png")
    def dashboard_logo():
        logo_file = STATIC_DIR / "logo.png"
        if not logo_file.exists():
            raise HTTPException(status_code=404, detail="Logo no encontrado")
        return FileResponse(str(logo_file), media_type="image/png")

    @app.get("/health")
    def health() -> Dict[str, Any]:
        odoo_cfg = config.get("odoo", {})
        cb_cfg = config.get("cashbox", {})
        fiscal_cfg = config.get("fiscal", {})
        return {
            "status": "ok",
            "service": "ledcom-iot-spooler",
            "version": get_current_version(),
            "is_frozen": IS_FROZEN,
            "mode": config.get("mode", "testing"),
            "terminal_id": str(odoo_cfg.get("terminal_id") or ""),
            "terminal_name": odoo_cfg.get("terminal_name") or "",
            "token_fingerprint": _token_fingerprint(odoo_cfg.get("api_token")),
            "companies": odoo_cfg.get("companies") or [],
            "cashbox_id": cb_cfg.get("cashbox_id"),
            "cashbox_name": cb_cfg.get("cashbox_name") or "",
            "cashbox_company_name": cb_cfg.get("company_name") or "",
            "cashbox_company_vat": cb_cfg.get("company_vat") or "",
            "cashbox_linked": bool(cb_cfg.get("linked", False)),
            "cashbox_rif_match": cb_cfg.get("rif_match"),
            "cashbox_last_error": cb_cfg.get("last_error"),
            "cashbox_token_fingerprint": _token_fingerprint(cb_cfg.get("api_token")),
            "odoo_connected": odoo_sync.connected,
            "last_sync_at": odoo_sync.last_sync_at,
            "last_sync_error": odoo_sync.last_error,
            "fiscal_enabled": bool(fiscal_cfg.get("enabled", True)),
            "fiscal_vendor": fiscal_cfg.get("vendor"),
            "fiscal_model": fiscal_cfg.get("model"),
            "pending_test_count": len(testing_hub.list_pending()),
        }

    @app.get("/config")
    def get_config(_tok: str = Depends(require_admin)) -> Dict[str, Any]:
        return config.get_public_config()

    @app.post("/config")
    def update_config(patch: Dict[str, Any], _tok: str = Depends(require_admin)) -> Dict[str, Any]:
        patch.pop("security", None)
        updated = config.update(patch)
        if "mode" in patch and on_mode_change:
            on_mode_change(updated["mode"])
        return {"status": "ok", "config": config.get_public_config()}

    @app.post("/mode/{mode}")
    def set_mode(mode: str, _tok: str = Depends(require_admin)) -> Dict[str, Any]:
        try:
            new_mode = config.set_mode(mode)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if on_mode_change:
            on_mode_change(new_mode)
        return {"status": "ok", "mode": new_mode}

    @app.get("/catalog/fiscal")
    def fiscal_catalog() -> Dict[str, Any]:
        return {"vendors": fiscal_registry.list_catalog()}

    @app.get("/printers/windows")
    def windows_printers(_tok: str = Depends(require_admin)) -> Dict[str, Any]:
        return {"printers": list_windows_printers()}

    @app.post("/odoo/sync")
    def sync_odoo(_tok: str = Depends(require_admin)) -> Dict[str, Any]:
        return odoo_sync.sync_now()

    @app.post("/cashbox/verify")
    def verify_cashbox(_tok: str = Depends(require_admin)) -> Dict[str, Any]:
        return odoo_sync.verify_cashbox()

    # ------------------------------------------------------------------
    # Auto-Actualizaciones (GitHub Releases)
    # ------------------------------------------------------------------
    @app.get("/updates/check")
    def updates_check(_tok: str = Depends(require_admin)) -> Dict[str, Any]:
        repo = (config.get("updater") or {}).get("github_repo") or DEFAULT_GITHUB_REPO
        return check_for_updates(github_repo=repo)

    @app.post("/updates/apply")
    def updates_apply(_tok: str = Depends(require_admin)) -> Dict[str, Any]:
        repo = (config.get("updater") or {}).get("github_repo") or DEFAULT_GITHUB_REPO
        info = check_for_updates(github_repo=repo)
        if info.get("status") != "ok":
            raise HTTPException(status_code=502, detail=info.get("message") or "Error consultando GitHub Releases")
        if not info.get("download_url"):
            raise HTTPException(status_code=404, detail="El Release actual no contiene LEDCOM-IoT-Spooler.exe")

        dl = download_and_verify_update(info["download_url"], info.get("sha256_url"))
        if dl.get("status") != "ok":
            raise HTTPException(status_code=400, detail=dl.get("message") or "Error descargando actualización")

        res = launch_windows_self_update(Path(dl["file_path"]))
        if res.get("restarting"):
            def _delayed_exit():
                time.sleep(0.8)
                os._exit(0)
            threading.Thread(target=_delayed_exit, daemon=True).start()

        return {
            **res,
            "target_tag": info.get("latest_tag"),
            "sha256": dl.get("sha256"),
            "sha256_verified": dl.get("sha256_verified"),
        }

    # ------------------------------------------------------------------
    # Endpoints Fiscales (estrictamente vinculados 1-a-1 al Token de Caja)
    # ------------------------------------------------------------------
    @app.post("/fiscal/invoice")
    def fiscal_invoice(
        req: FiscalInvoiceRequest,
        _tok: str = Depends(require_matching_cashbox_token),
    ) -> Dict[str, Any]:
        return spooler.execute("fiscal_invoice", req.model_dump(), job_uuid=req.job_uuid, allow_idempotency=True)

    @app.post("/fiscal/credit-note")
    def fiscal_credit_note(
        req: FiscalCreditNoteRequest,
        _tok: str = Depends(require_matching_cashbox_token),
    ) -> Dict[str, Any]:
        return spooler.execute("fiscal_credit_note", req.model_dump(), job_uuid=req.job_uuid, allow_idempotency=True)

    @app.post("/fiscal/x-report")
    def fiscal_x_report(_tok: str = Depends(require_matching_cashbox_token)) -> Dict[str, Any]:
        return spooler.execute("fiscal_x_report", {}, allow_idempotency=False)

    @app.post("/fiscal/z-report")
    def fiscal_z_report(_tok: str = Depends(require_matching_cashbox_token)) -> Dict[str, Any]:
        return spooler.execute("fiscal_z_report", {}, allow_idempotency=False)

    @app.get("/fiscal/status")
    def fiscal_status(_tok: str = Depends(require_admin_or_odoo_token)) -> Dict[str, Any]:
        res = spooler.execute("fiscal_status", {}, allow_idempotency=False)
        data = res.get("data") or {}
        prn_rif = str(data.get("fiscalized_rif") or "").strip()
        prn_serial = str(res.get("fiscal_machine_serial") or data.get("fiscal_machine_serial") or "").strip()
        if res.get("status") == "ok":
            odoo_sync.update_cached_fiscal_identity(serial=prn_serial, rif=prn_rif)
            cb_cfg = config.get("cashbox") or {}
            comp_vat = str(cb_cfg.get("company_vat") or "").strip()
            rif_match = None
            if prn_rif and comp_vat:
                rif_match = _norm_rif(prn_rif) == _norm_rif(comp_vat)
                config.update({"cashbox": {"rif_match": rif_match}})
            data["rif_check"] = {
                "printer_serial": prn_serial,
                "printer_rif": prn_rif,
                "company_name": cb_cfg.get("company_name") or "",
                "company_vat": comp_vat,
                "cashbox_name": cb_cfg.get("cashbox_name") or "",
                "rif_match": rif_match,
            }
            res["data"] = data
        return res

    @app.post("/fiscal/cancel")
    def fiscal_cancel(_tok: str = Depends(require_matching_cashbox_token)) -> Dict[str, Any]:
        return spooler.execute("fiscal_cancel", {}, allow_idempotency=False)

    @app.post("/fiscal/drawer")
    def fiscal_drawer(_tok: str = Depends(require_matching_cashbox_token)) -> Dict[str, Any]:
        return spooler.execute("fiscal_drawer", {}, allow_idempotency=False)

    @app.post("/fiscal/memory-report")
    def fiscal_memory_report(req: FiscalReportRequest, _tok: str = Depends(require_matching_cashbox_token)) -> Dict[str, Any]:
        return spooler.execute("fiscal_memory_report", req.model_dump(), job_uuid=req.job_uuid, allow_idempotency=False)

    # ------------------------------------------------------------------
    # Impresión Directa RAW (Tickets 80mm USB & Etiquetas)
    # ------------------------------------------------------------------
    @app.post("/receipt/print")
    def receipt_print(
        req: ReceiptPrintRequest,
        _tok: str = Depends(require_matching_terminal_token),
    ) -> Dict[str, Any]:
        return spooler.execute("receipt_ticket", req.model_dump(), job_uuid=req.job_uuid, allow_idempotency=False)

    @app.post("/label/print")
    def label_print(
        req: LabelPrintRequest,
        _tok: str = Depends(require_matching_terminal_token),
    ) -> Dict[str, Any]:
        return spooler.execute("product_label", req.model_dump(), job_uuid=req.job_uuid, allow_idempotency=False)

    # ------------------------------------------------------------------
    # Consola de Modo Testing (Dashboard Interactivo)
    # ------------------------------------------------------------------
    @app.get("/testing/pending")
    def testing_pending(_tok: str = Depends(require_admin)) -> Dict[str, Any]:
        return {"pending": testing_hub.list_pending()}

    @app.post("/testing/resolve/{job_uuid}")
    def testing_resolve(job_uuid: str, decision: TestingDecisionRequest, _tok: str = Depends(require_admin)) -> Dict[str, Any]:
        ok = testing_hub.resolve(job_uuid, decision.model_dump())
        if not ok:
            raise HTTPException(status_code=404, detail=f"Petición de prueba no encontrada o expirada: {job_uuid}")
        return {"status": "ok", "resolved": job_uuid}

    @app.get("/testing/history")
    def testing_history(_tok: str = Depends(require_admin)) -> Dict[str, Any]:
        return {"history": testing_hub.list_history()}

    @app.get("/activity")
    def activity_log() -> Dict[str, Any]:
        return {"activity": spooler.list_activity()}

    return app
