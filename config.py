"""Persistencia y gestión de configuración local del Servicio IoT LEDCOM."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
import threading
from pathlib import Path
from typing import Any, Dict

IS_FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR)) if IS_FROZEN else Path(__file__).resolve().parent
BASE_DIR = APP_DIR
DATA_DIR = APP_DIR / "data"
LOGS_DIR = APP_DIR / "logs"
CONFIG_FILE = DATA_DIR / "config.json"

DEFAULT_CONFIG: Dict[str, Any] = {
    "server": {
        "host": "127.0.0.1",
        "port": 8899,
        "allowed_origins": [
            "https://www.ledcomtienda.com",
            "http://localhost:18069",
            "http://127.0.0.1:18069",
            "*",
        ],
    },
    "security": {
        "admin_pin_salt": "ledcom_iot_default_salt",
        "admin_pin_hash": hashlib.pbkdf2_hmac("sha256", b"1234", b"ledcom_iot_default_salt", 100000).hex(),
        "session_ttl_minutes": 30,
    },
    "mode": "testing",  # "production" | "testing"
    "testing": {
        "auto_respond": False,
        "default_outcome": "ok",
        "simulated_serial": "Z1A0000001",
        "simulated_rif": "J-50260188-0",
        "next_invoice_number": 1,
        "next_credit_note_number": 1,
        "next_z_number": 1,
        "request_timeout_sec": 120,
    },
    "odoo": {
        "enabled": False,
        "url": "http://localhost:18069",
        "database": "odoo_ledcom_dev",
        "terminal_id": "",
        "terminal_name": "Caja Principal",
        "api_token": "",
        "companies": [],
        "poll_interval_sec": 2.0,
        "heartbeat_interval_sec": 15.0,
        "verify_ssl": True,
    },
    "cashbox": {
        "api_token": "",
        "cashbox_id": None,
        "cashbox_name": "",
        "company_id": None,
        "company_name": "",
        "company_vat": "",
        "fiscal_print_mode": "none",
        "linked": False,
        "rif_match": None,
        "last_error": None,
    },
    "fiscal": {
        "enabled": True,
        "vendor": "netsoft",
        "model": "rigazsa",
        "settings": {
            "connection_type": "serial",  # "serial" | "wifi"
            "com_port": "3",
            "wifi_ip": "192.168.1.50",
            "wifi_port": "9100",
            "paper_type": "80mm_small",  # "80mm_large" | "80mm_small" | "57mm_small"
            "open_drawer_on_invoice": False,
            "cut_paper": True,
            "auto_close_port": False,
            "max_diff_abort_bs": 5.0,
        },
    },
    "receipt_printer": {
        "enabled": True,
        "interface": "win32_raw",  # "win32_raw" | "tcp"
        "printer_name": "",
        "tcp_host": "192.168.1.60",
        "tcp_port": 9100,
        "paper_width_chars": 48,  # 80mm estándar
        "cut_paper": True,
        "open_drawer": False,
    },
    "label_printer": {
        "enabled": True,
        "interface": "win32_raw",  # "win32_raw" | "tcp"
        "language": "tspl",  # "tspl" | "zpl"
        "printer_name": "",
        "tcp_host": "192.168.1.61",
        "tcp_port": 9100,
    },
    "updater": {
        "github_repo": "darsDeveloper/ledcom-iot-spooler",
    },
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


class ConfigManager:
    """Almacena y actualiza la configuración local de manera thread-safe."""

    def __init__(self, config_path: Path | None = None) -> None:
        self._path = config_path or CONFIG_FILE
        self._lock = threading.RLock()
        self._data: Dict[str, Any] = {}
        self.load()

    def load(self) -> Dict[str, Any]:
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            LOGS_DIR.mkdir(parents=True, exist_ok=True)
            if self._path.exists():
                try:
                    raw = json.loads(self._path.read_text(encoding="utf-8"))
                    self._data = _deep_merge(DEFAULT_CONFIG, raw)
                except Exception:
                    self._data = json.loads(json.dumps(DEFAULT_CONFIG))
            else:
                self._data = json.loads(json.dumps(DEFAULT_CONFIG))
                self._save_unlocked()
            return self.get_all()

    def _save_unlocked(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self._path)

    def get_all(self) -> Dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._data))

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def update(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            self._data = _deep_merge(self._data, patch)
            self._save_unlocked()
            return self.get_all()

    def set_mode(self, mode: str) -> str:
        if mode not in ("production", "testing"):
            raise ValueError("El modo debe ser 'production' o 'testing'")
        self.update({"mode": mode})
        return mode

    def next_testing_sequence(self, seq_key: str) -> str:
        with self._lock:
            testing = self._data.setdefault("testing", {})
            val = int(testing.get(seq_key, 1))
            testing[seq_key] = val + 1
            self._save_unlocked()
            return f"{val:08d}"

    def verify_admin_pin(self, pin: str) -> bool:
        with self._lock:
            sec = self._data.get("security") or {}
            salt = str(sec.get("admin_pin_salt") or "ledcom_iot_default_salt").encode("utf-8")
            expected = str(sec.get("admin_pin_hash") or "")
            computed = hashlib.pbkdf2_hmac("sha256", (pin or "").encode("utf-8"), salt, 100000).hex()
            return secrets.compare_digest(computed, expected)

    def set_admin_pin(self, new_pin: str) -> None:
        if not new_pin or len(new_pin.strip()) < 4:
            raise ValueError("La clave local debe tener al menos 4 caracteres.")
        with self._lock:
            salt = secrets.token_hex(16)
            pin_hash = hashlib.pbkdf2_hmac("sha256", new_pin.strip().encode("utf-8"), salt.encode("utf-8"), 100000).hex()
            sec = self._data.setdefault("security", {})
            sec["admin_pin_salt"] = salt
            sec["admin_pin_hash"] = pin_hash
            self._save_unlocked()

    def get_public_config(self) -> Dict[str, Any]:
        """Retorna la configuración sin exponer salt/hash de la clave local."""
        data = self.get_all()
        if "security" in data:
            data["security"] = {"session_ttl_minutes": data["security"].get("session_ttl_minutes", 30)}
        return data
