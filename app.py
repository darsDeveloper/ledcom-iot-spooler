"""Punto de entrada principal de LEDCOM IoT Spooler Fiscal (Systray + FastAPI)."""
from __future__ import annotations

import argparse
import logging
import sys
import threading
import time
from logging.handlers import RotatingFileHandler

import uvicorn

from api.routes import create_app
from config import ConfigManager, LOGS_DIR
from core.odoo_sync import OdooSyncWorker
from core.registry import fiscal_registry
from core.spooler import IoTSpooler
from core.testing_hub import TestingHub
from drivers.fiscal.netsoft_rigazsa import NetsoftRigazsaDriver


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
    args = parser.parse_args()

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


if __name__ == "__main__":
    main()
