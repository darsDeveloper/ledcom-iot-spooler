"""Ícono en la bandeja del sistema (Systray) de Windows para LEDCOM IoT Spooler."""
from __future__ import annotations

import logging
import threading
import webbrowser
from typing import Callable, Optional

from PIL import Image, ImageDraw
import pystray

from config import ConfigManager
from core.odoo_sync import OdooSyncWorker
from core.spooler import IoTSpooler

logger = logging.getLogger("ledcom_iot.systray")


def _create_badge_icon(color_hex: str) -> Image.Image:
    """Genera un ícono circular nítido 64x64 con inicial 'L' para el Systray."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, 60, 60), fill=color_hex, outline="#1e293b", width=3)
    # Letra L estilizada en blanco
    draw.rectangle((22, 16, 30, 46), fill="#ffffff")
    draw.rectangle((22, 39, 44, 46), fill="#ffffff")
    return img


class IoTSystray:
    """Controla el ícono del Systray y su menú contextual."""

    def __init__(
        self,
        config: ConfigManager,
        spooler: IoTSpooler,
        odoo_sync: OdooSyncWorker,
        dashboard_url: str,
        on_quit: Callable[[], None],
    ) -> None:
        self.config = config
        self.spooler = spooler
        self.odoo_sync = odoo_sync
        self.dashboard_url = dashboard_url
        self._on_quit = on_quit
        self._icon: Optional[pystray.Icon] = None

    def _current_color_and_title(self) -> tuple[str, str]:
        mode = self.config.get("mode", "testing")
        if mode == "testing":
            return "#f59e0b", "LEDCOM IoT Spooler — MODO TESTING"
        if self.odoo_sync.connected:
            return "#16a34a", "LEDCOM IoT Spooler — PRODUCCIÓN (Odoo Online)"
        return "#dc2626", "LEDCOM IoT Spooler — PRODUCCIÓN (Odoo Offline)"

    def refresh_icon(self) -> None:
        if not self._icon:
            return
        color, title = self._current_color_and_title()
        self._icon.icon = _create_badge_icon(color)
        self._icon.title = title
        try:
            self._icon.update_menu()
        except Exception:
            pass

    def _open_dashboard(self, _icon=None, _item=None) -> None:
        webbrowser.open(self.dashboard_url)

    def _set_mode(self, mode: str) -> None:
        self.config.set_mode(mode)
        self.refresh_icon()

    def _run_bg(self, fn: Callable[[], None]) -> None:
        threading.Thread(target=fn, daemon=True).start()

    def _corte_x(self, _icon=None, _item=None) -> None:
        self._run_bg(lambda: self.spooler.execute("fiscal_x_report", {}, allow_idempotency=False))

    def _corte_z(self, _icon=None, _item=None) -> None:
        self._run_bg(lambda: self.spooler.execute("fiscal_z_report", {}, allow_idempotency=False))

    def _sync_odoo(self, _icon=None, _item=None) -> None:
        self._run_bg(lambda: (self.odoo_sync.sync_now(), self.refresh_icon()))

    def _quit(self, icon, _item=None) -> None:
        icon.stop()
        self._on_quit()

    def run(self) -> None:
        color, title = self._current_color_and_title()
        menu = pystray.Menu(
            pystray.MenuItem("Abrir Panel Web (Dashboard)", self._open_dashboard, default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Salir", self._quit),
        )
        self._icon = pystray.Icon("ledcom_iot_spooler", _create_badge_icon(color), title, menu)
        logger.info("Systray iniciado (%s)", self.dashboard_url)
        self._icon.run()
