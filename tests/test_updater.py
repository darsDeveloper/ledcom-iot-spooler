"""Pruebas unitarias para el módulo de auto-actualización (GitHub Releases + SHA-256)."""
from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from api.routes import create_app
from config import ConfigManager
from core.odoo_sync import OdooSyncWorker
from core.spooler import IoTSpooler
from core.testing_hub import TestingHub
from core.updater import (
    compute_file_sha256,
    get_current_version,
    is_newer_version,
    parse_sha256sums,
)


def test_version_comparison():
    assert is_newer_version("1.1.0", "v1.2.0-20261227-abc1234") is True
    assert is_newer_version("1.1.0", "v1.1.1") is True
    assert is_newer_version("1.1.2", "v1.1.2-20261227-f09778e") is False
    assert is_newer_version("1.2.0", "v1.1.0-20261227-abc1234") is False
    assert is_newer_version("1.1.0", "v1.1.0") is False
    assert get_current_version() == "1.1.5"


def test_sha256_parsing_and_computation(tmp_path: Path):
    f = tmp_path / "LEDCOM-IoT-Spooler.exe"
    f.write_bytes(b"fake-exe-binary-payload")
    digest = compute_file_sha256(f)
    assert len(digest) == 64

    sums_txt = f"{digest}  LEDCOM-IoT-Spooler.exe\n"
    assert parse_sha256sums(sums_txt) == digest
    assert parse_sha256sums("invalid content") is None


def test_updates_endpoints_require_admin_pin(tmp_path: Path):
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    hub = TestingHub(cfg)
    spooler = IoTSpooler(cfg, hub)
    sync = OdooSyncWorker(cfg, spooler)
    client = TestClient(create_app(cfg, spooler, hub, sync))

    # Sin PIN -> 401
    assert client.get("/updates/check").status_code == 401
    assert client.post("/updates/apply").status_code == 401

    # /health expone version actual
    h = client.get("/health").json()
    assert h["version"] == "1.1.5"
