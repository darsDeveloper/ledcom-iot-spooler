"""Clases base abstractas para drivers fiscales, de tickets y de etiquetas."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List


class BaseFiscalDriver(ABC):
    """Interfaz estándar que debe implementar cada fabricante/modelo de impresora fiscal."""

    vendor_id: str = "generic"
    vendor_name: str = "Genérico"
    model_id: str = "base"
    model_name: str = "Base"
    capabilities: List[str] = [
        "invoice",
        "credit_note",
        "x_report",
        "z_report",
        "status",
        "cancel",
        "drawer",
        "non_fiscal",
    ]

    def __init__(self, settings: Dict[str, Any]) -> None:
        self.settings: Dict[str, Any] = dict(settings)

    def update_settings(self, settings: Dict[str, Any]) -> None:
        self.settings = dict(settings)

    @classmethod
    @abstractmethod
    def config_schema(cls) -> List[Dict[str, Any]]:
        """Retorna el esquema de campos configurables para generar el menú dinámico en UI."""

    @classmethod
    def error_catalog(cls) -> Dict[str, str]:
        """Retorna el catálogo oficial de códigos de error del fabricante."""
        return {}

    @abstractmethod
    def connect(self) -> Dict[str, Any]:
        ...

    @abstractmethod
    def disconnect(self) -> Dict[str, Any]:
        ...

    @abstractmethod
    def get_status(self) -> Dict[str, Any]:
        ...

    @abstractmethod
    def print_invoice(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        ...

    @abstractmethod
    def print_credit_note(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        ...

    @abstractmethod
    def print_x_report(self) -> Dict[str, Any]:
        ...

    @abstractmethod
    def print_z_report(self) -> Dict[str, Any]:
        ...

    @abstractmethod
    def cancel_document(self) -> Dict[str, Any]:
        ...

    @abstractmethod
    def open_drawer(self) -> Dict[str, Any]:
        ...

    @abstractmethod
    def print_memory_report(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        ...

    @abstractmethod
    def print_non_fiscal(self, lines: List[str]) -> Dict[str, Any]:
        ...
