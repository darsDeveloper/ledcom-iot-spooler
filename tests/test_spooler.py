"""Pruebas unitarias de cola, idempotencia y Modo Testing interactivo."""
from __future__ import annotations

import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from api.routes import create_app
from config import ConfigManager
from core.odoo_sync import OdooSyncWorker
from core.registry import fiscal_registry
from core.spooler import IoTSpooler
from core.testing_hub import TestingHub
from drivers.fiscal.netsoft_rigazsa import NetsoftRigazsaDriver


def _build_env(tmp_path: Path):
    fiscal_registry.register(NetsoftRigazsaDriver)
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    hub = TestingHub(cfg)
    spooler = IoTSpooler(cfg, hub)
    sync = OdooSyncWorker(cfg, spooler)
    app = create_app(cfg, spooler, hub, sync)
    return cfg, hub, spooler, TestClient(app)


def _login_headers(client: TestClient, pin: str = "1234"):
    r = client.post("/auth/login", json={"pin": pin})
    assert r.status_code == 200
    return {"X-IOT-ADMIN-TOKEN": r.json()["token"]}


def test_testing_mode_interactive_ok_and_idempotency(tmp_path: Path):
    cfg, hub, spooler, client = _build_env(tmp_path)
    cfg.set_mode("testing")
    headers = _login_headers(client)

    result_box = {}

    def send_invoice():
        resp = client.post(
            "/fiscal/invoice",
            json={
                "job_uuid": "job-test-001",
                "customer": {"name": "CLIENTE TEST", "vat": "V12345678"},
                "lines": [{"description": "MOUSE", "quantity": 1, "price_unit": 10.0, "tax_rate": 16.0}],
            },
        )
        result_box["resp"] = resp.json()

    t = threading.Thread(target=send_invoice)
    t.start()

    # Esperar a que aparezca en /testing/pending
    deadline = time.time() + 3.0
    while time.time() < deadline:
        pend = client.get("/testing/pending", headers=headers).json()["pending"]
        if pend:
            break
        time.sleep(0.05)

    assert len(pend) == 1
    assert pend[0]["job_uuid"] == "job-test-001"

    # Responder OK desde el Dashboard Testing
    r_res = client.post("/testing/resolve/job-test-001", json={"outcome": "ok"}, headers=headers)
    assert r_res.status_code == 200
    t.join(timeout=3.0)

    data = result_box["resp"]
    assert data["status"] == "ok"
    assert data["mode"] == "testing"
    assert data["fiscal_document_number"] == "00000001"

    # Idempotencia: reenviar mismo job_uuid NO bloquea ni duplica correlativo
    dup = client.post(
        "/fiscal/invoice",
        json={
            "job_uuid": "job-test-001",
            "customer": {"name": "CLIENTE TEST", "vat": "V12345678"},
            "lines": [{"description": "MOUSE", "quantity": 1, "price_unit": 10.0, "tax_rate": 16.0}],
        },
    ).json()
    assert dup["fiscal_document_number"] == "00000001"


def test_testing_mode_simulated_paper_out_error(tmp_path: Path):
    cfg, hub, spooler, client = _build_env(tmp_path)
    cfg.set_mode("testing")
    headers = _login_headers(client)

    result_box = {}

    def send_invoice():
        resp = client.post(
            "/fiscal/invoice",
            json={
                "job_uuid": "job-err-80",
                "customer": {"name": "CLIENTE TEST", "vat": "V12345678"},
                "lines": [{"description": "TECLADO", "quantity": 1, "price_unit": 20.0, "tax_rate": 16.0}],
            },
        )
        result_box["resp"] = resp.json()

    t = threading.Thread(target=send_invoice)
    t.start()

    deadline = time.time() + 3.0
    while time.time() < deadline:
        pend = client.get("/testing/pending", headers=headers).json()["pending"]
        if pend:
            break
        time.sleep(0.05)

    client.post(
        "/testing/resolve/job-err-80",
        json={"outcome": "error", "error_code": "80", "error_message": "Máquina sin papel"},
        headers=headers,
    )
    t.join(timeout=3.0)

    data = result_box["resp"]
    assert data["status"] == "error"
    assert data["error_code"] == "80"
    assert "sin papel" in data["error_message"].lower()


def test_admin_pin_protection(tmp_path: Path):
    _cfg, _hub, _spooler, client = _build_env(tmp_path)
    # Sin clave: /activity y /health abiertos, pero /config y /mode bloqueados (401)
    assert client.get("/health").status_code == 200
    assert client.get("/activity").status_code == 200
    assert client.get("/config").status_code == 401
    assert client.post("/mode/production").status_code == 401

    # Clave incorrecta -> 401
    assert client.post("/auth/login", json={"pin": "9999"}).status_code == 401

    # Clave correcta -> desbloquea y permite cambiar PIN
    headers = _login_headers(client, "1234")
    assert client.post("/mode/production", headers=headers).status_code == 200
    assert client.post("/auth/change-pin", json={"current_pin": "1234", "new_pin": "5678"}, headers=headers).status_code == 200
    assert client.post("/auth/login", json={"pin": "1234"}).status_code == 401
    assert client.post("/auth/login", json={"pin": "5678"}).status_code == 200


def test_health_and_fiscal_catalog(tmp_path: Path):
    _cfg, _hub, _spooler, client = _build_env(tmp_path)
    h = client.get("/health").json()
    assert h["status"] == "ok"
    cat = client.get("/catalog/fiscal").json()["vendors"]
    assert any(v["vendor_id"] == "netsoft" and v["model_id"] == "rigazsa" for v in cat)
