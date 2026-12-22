"""Esquemas Pydantic compartidos para el API local y la cola de trabajos."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class FiscalCustomer(BaseModel):
    name: str = ""
    vat: str = ""
    address: str = ""
    phone: str = ""


class FiscalLine(BaseModel):
    code: str = ""
    description: str
    quantity: float = Field(..., gt=0)
    price_unit: float = Field(..., ge=0)
    tax_rate: float = Field(16.0, description="Alícuota IVA: 16.0, 8.0, 31.0, 0.0 (Exento)")
    tax_type: Literal["general", "reduced", "additional", "exempt", "perceived"] = "general"
    discount_amount: float = 0.0
    discount_percent: float = 0.0


class FiscalPayment(BaseModel):
    label: str = "EFECTIVO"
    amount: float = Field(..., gt=0)
    is_foreign_currency: bool = False


class FiscalInvoiceRequest(BaseModel):
    job_uuid: Optional[str] = None
    odoo_move_id: Optional[int] = None
    odoo_move_name: Optional[str] = None
    customer: FiscalCustomer
    lines: List[FiscalLine]
    payments: List[FiscalPayment] = Field(default_factory=list)
    igtf_base_amount: float = 0.0
    discount_amount: float = 0.0
    discount_percent: float = 0.0
    extra_lines: List[str] = Field(default_factory=list)
    barcode: Optional[str] = None
    open_drawer: Optional[bool] = None
    expected_base_bs: Optional[float] = None
    expected_tax_bs: Optional[float] = None
    expected_total_bs: Optional[float] = None


class FiscalCreditNoteRequest(BaseModel):
    job_uuid: Optional[str] = None
    odoo_move_id: Optional[int] = None
    odoo_move_name: Optional[str] = None
    customer: FiscalCustomer
    affected_invoice_number: str
    affected_machine_serial: str
    affected_date: str = Field(..., description="Fecha factura afectada AAMMDD o YYYY-MM-DD")
    affected_time: str = Field("0000", description="Hora factura afectada HHMM o HH:MM")
    lines: List[FiscalLine]
    extra_lines: List[str] = Field(default_factory=list)


class FiscalReportRequest(BaseModel):
    job_uuid: Optional[str] = None
    report_type: Literal["x", "z", "memory_dates", "memory_numbers", "audit_dates", "audit_numbers"]
    start_value: Optional[str] = None
    end_value: Optional[str] = None
    mode: str = "C"  # 'C' salida PC, 'R'/'M'/'D' imprimir


class ReceiptLine(BaseModel):
    text: str
    align: Literal["left", "center", "right"] = "left"
    bold: bool = False
    double_height: bool = False
    double_width: bool = False


class ReceiptPrintRequest(BaseModel):
    job_uuid: Optional[str] = None
    logo_base64: Optional[str] = None
    logo_max_width: int = Field(384, ge=64, le=576)
    title: Optional[str] = None
    lines: List[ReceiptLine] = Field(default_factory=list)
    raw_text: Optional[str] = None
    barcode: Optional[str] = None
    qr_data: Optional[str] = None
    cut: Optional[bool] = None
    open_drawer: Optional[bool] = None
    printer_name: Optional[str] = None


class LabelPrintRequest(BaseModel):
    job_uuid: Optional[str] = None
    language: Optional[Literal["tspl", "zpl"]] = None
    raw_commands: Optional[str] = None
    product_name: Optional[str] = None
    sku: Optional[str] = None
    price: Optional[str] = None
    barcode: Optional[str] = None
    copies: int = Field(1, ge=1, le=200)
    printer_name: Optional[str] = None


class TestingDecisionRequest(BaseModel):
    outcome: Literal["ok", "error"]
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    fiscal_document_number: Optional[str] = None
    fiscal_machine_serial: Optional[str] = None
    extra: Dict[str, Any] = Field(default_factory=dict)


class StandardResponse(BaseModel):
    status: Literal["ok", "error"]
    mode: Literal["production", "testing"]
    job_uuid: str
    operation: str
    fiscal_document_number: Optional[str] = None
    fiscal_machine_serial: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    data: Dict[str, Any] = Field(default_factory=dict)
