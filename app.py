"""Punto de entrada principal de LEDCOM IoT Spooler Fiscal (Systray + FastAPI)."""
from __future__ import annotations

import argparse
import ctypes
import logging
import sys
import threading
import time
import webbrowser
from logging.handlers import RotatingFileHandler

import uvicorn

from api.routes import create_app
from config import ConfigManager, LOGS_DIR
from core.odoo_sync import OdooSyncWorker
from core.registry import fiscal_registry
from core.spooler import IoTSpooler
from core.testing_hub import TestingHub
from drivers.fiscal.netsoft_rigazsa import NetsoftRigazsaDriver

_ERROR_ALREADY_EXISTS = 183
_SINGLE_INSTANCE_MUTEX_NAME = "Local\\LEDCOM_IoT_Spooler_SingleInstance"


def acquire_single_instance_mutex(name: str = _SINGLE_INSTANCE_MUTEX_NAME):
    """Adquiere un Mutex de Windows para garantizar una sola instancia activa.

    Retorna el handle del mutex si esta es la primera instancia, o None si ya
    existe otra instancia ejecutándose en la sesión actual.
    """
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_bool

    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        return True  # No bloquear arranque si falla la llamada al SO
    if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return handle


def release_single_instance_mutex(handle) -> None:
    if sys.platform == "win32" and isinstance(handle, int) and handle:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool
        kernel32.CloseHandle(handle)


def setup_logging() -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOGS_DIR / "iot_spooler.log"
    handlers: list[logging.Handler] = [
        RotatingFileHandler(str(log_file), maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"),
    ]
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


def register_drivers() -> None:
    fiscal_registry.register(NetsoftRigazsaDriver)


def main() -> None:
    parser = argparse.ArgumentParser(description="LEDCOM IoT Spooler Fiscal")
    parser.add_argument("--headless", action="store_true", help="Ejecutar sin ícono de Systray (modo consola/servidor)")
    parser.add_argument(
        "--no-open-existing",
        action="store_true",
        help="Si ya existe una instancia activa, salir sin abrir el navegador",
    )
    args = parser.parse_args()

    mutex_handle = acquire_single_instance_mutex()
    if mutex_handle is None:
        config = ConfigManager()
        server_cfg = config.get("server", {})
        host = server_cfg.get("host", "127.0.0.1")
        port = int(server_cfg.get("port", 8899))
        dashboard_url = f"http://{host}:{port}"
        if sys.stderr is not None:
            print(f"[LEDCOM IoT] Ya existe una instancia en ejecucion ({dashboard_url}).", file=sys.stderr)
        if not args.headless and not args.no_open_existing:
            try:
                webbrowser.open(dashboard_url)
            except Exception:
                pass
        return

    try:
        setup_logging()
        register_drivers()

        config = ConfigManager()
        testing_hub = TestingHub(config)
        spooler = IoTSpooler(config, testing_hub)

        server_cfg = config.get("server", {})
        host = server_cfg.get("host", "127.0.0.1")
        port = int(server_cfg.get("port", 8899))
        dashboard_url = f"http://{host}:{port}"

        systray_holder = {"instance": None}

        def refresh_tray(_val=None) -> None:
            if systray_holder["instance"]:
                systray_holder["instance"].refresh_icon()

        odoo_sync = OdooSyncWorker(config, spooler, on_status_change=refresh_tray)
        app = create_app(config, spooler, testing_hub, odoo_sync, on_mode_change=refresh_tray)

        uvicorn_config = uvicorn.Config(app, host=host, port=port, log_level="info", log_config=None)
        uvicorn_server = uvicorn.Server(uvicorn_config)

        def run_http() -> None:
            uvicorn_server.run()

        http_thread = threading.Thread(target=run_http, name="UvicornServer", daemon=True)
        http_thread.start()
        odoo_sync.start()

        if args.headless:
            logging.getLogger("ledcom_iot").info("Iniciado en modo headless en %s", dashboard_url)
            try:
                while http_thread.is_alive():
                    time.sleep(1.0)
            except KeyboardInterrupt:
                pass
            finally:
                odoo_sync.stop()
                uvicorn_server.should_exit = True
            return

        from ui.systray import IoTSystray

        def shutdown() -> None:
            odoo_sync.stop()
            uvicorn_server.should_exit = True

        tray = IoTSystray(config, spooler, odoo_sync, dashboard_url, on_quit=shutdown)
        systray_holder["instance"] = tray
        tray.run()
    finally:
        release_single_instance_mutex(mutex_handle)


if __name__ == "__main__":
    main()
