"""Registro extensible de fabricantes y modelos de impresoras fiscales."""
from __future__ import annotations

from typing import Any, Dict, List, Type

from drivers.base import BaseFiscalDriver


class FiscalDriverRegistry:
    """Permite registrar múltiples fabricantes/modelos con su esquema de configuración."""

    def __init__(self) -> None:
        self._drivers: Dict[str, Type[BaseFiscalDriver]] = {}

    def register(self, driver_cls: Type[BaseFiscalDriver]) -> None:
        key = f"{driver_cls.vendor_id}:{driver_cls.model_id}".lower()
        self._drivers[key] = driver_cls

    def get_class(self, vendor_id: str, model_id: str) -> Type[BaseFiscalDriver]:
        key = f"{vendor_id}:{model_id}".lower()
        if key not in self._drivers:
            raise KeyError(f"Driver fiscal no registrado: {key}")
        return self._drivers[key]

    def list_catalog(self) -> List[Dict[str, Any]]:
        catalog: List[Dict[str, Any]] = []
        for cls in self._drivers.values():
            catalog.append({
                "vendor_id": cls.vendor_id,
                "vendor_name": cls.vendor_name,
                "model_id": cls.model_id,
                "model_name": cls.model_name,
                "capabilities": list(cls.capabilities),
                "config_schema": cls.config_schema(),
                "error_catalog": cls.error_catalog(),
            })
        return catalog


fiscal_registry = FiscalDriverRegistry()
