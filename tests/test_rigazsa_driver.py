"""Pruebas unitarias para NetsoftRigazsaDriver (Manual DLL v1.0) y drivers RAW."""
from __future__ import annotations

from unittest.mock import MagicMock

from drivers.fiscal.netsoft_rigazsa import (
    NetsoftRigazsaDriver,
    _fmt_cents_int,
    _fmt_price,
    _fmt_qty,
    _fmt_tax_code,
    _parse_dll_response,
)
from drivers.label.raw_label import RawLabelDriver
from drivers.receipt.escpos_raw import EscPosRawDriver


def _make_fake_dll():
    dll = MagicMock()
    dll.PFabrepuerto.return_value = b"OK"
    dll.PFabrepuertoWiFi.return_value = b"OK"
    dll.PFcierrapuerto.return_value = b"OK"
    dll.PFabrefiscal.return_value = b"OK"
    dll.PFTfiscal.return_value = b"OK"
    dll.PFrenglon.return_value = b"OK"
    dll.PFpagoMonto.return_value = b"OK"
    dll.PFpagoImpuesto.return_value = b"OK"
    dll.PFtotal.return_value = b"OK"
    dll.PFDevolucion.return_value = b"OK"
    dll.PFcanceladocRG.return_value = b"OK"
    dll.PFSerial.return_value = b"OK"
    dll.PFestatus.return_value = b"OK"
    dll.PFrepx.return_value = b"OK"
    dll.PFrepz.return_value = b"OK"
    dll.PFultimo.side_effect = [
        b"OK,Z1A0001234,J502601880",                                          # pre PFSerial
        b"OK,01,00,00,261221,113000,10,5,00000041,00000005,00000012",         # pre PFestatus("N")
        b"OK,Z1A0001234,J502601880",                                          # post PFSerial
        b"OK,02,00,00,261221,113005,11,5,00000042,00000005,00000012",         # post PFestatus("N")
    ]
    return dll


def test_formatting_helpers():
    assert _fmt_qty(2.5) == "2.500"
    assert _fmt_price(1500.5) == "1500.50"
    assert _fmt_tax_code(16.0) == "1600"
    assert _fmt_tax_code(8.0) == "0800"
    assert _fmt_tax_code(0.0, "exempt") == "0"
    assert _fmt_tax_code(16.0, "perceived") == "1"
    assert _fmt_cents_int(1.00) == "100"
    assert _fmt_cents_int(1500.50) == "150050"


def test_parse_anexo1_errors():
    ok, code, msg, _ = _parse_dll_response(b"ER,80")
    assert not ok
    assert code == "80"
    assert "sin papel" in msg.lower()

    ok, code, msg, _ = _parse_dll_response(b"ER,68")
    assert not ok
    assert code == "68"
    assert "Reporte Z" in msg


def test_rigazsa_invoice_sequence_and_igtf():
    fake_dll = _make_fake_dll()
    drv = NetsoftRigazsaDriver({"connection_type": "serial", "com_port": "3"}, dll_override=fake_dll)

    res = drv.print_invoice({
        "customer": {"name": "CLAUDIA HERRERA", "vat": "V24250983"},
        "extra_lines": ["Orden: SO0001"],
        "lines": [
            {"description": "SSD 512GB", "quantity": 2, "price_unit": 100.0, "tax_rate": 16.0, "tax_type": "general"},
        ],
        "payments": [{"label": "EFECTIVO", "amount": 232.0}],
        "igtf_base_amount": 100.0,
    })

    assert res["status"] == "ok"
    assert res["fiscal_document_number"] == "00000042"
    assert res["fiscal_machine_serial"] == "Z1A0001234"
    fake_dll.PFabrepuerto.assert_called_with(b"3")
    fake_dll.PFabrefiscal.assert_called_once_with(b"CLAUDIA HERRERA", b"V24250983", b"")
    fake_dll.PFrenglon.assert_called_once_with(b"SSD 512GB", b"2.000", b"100.00", b"1600")
    fake_dll.PFpagoImpuesto.assert_called_once_with(b"10000")
    fake_dll.PFpagoMonto.assert_called_once_with(b"23200")
    fake_dll.PFtotal.assert_called_once()


def test_rigazsa_credit_note_no_payment_call():
    fake_dll = _make_fake_dll()
    fake_dll.PFultimo.side_effect = [
        b"OK,Z1A0001234,J502601880",
        b"OK,02,00,00,261221,113500,11,5,00000042,00000005,00000012",
        b"OK,00000007",
    ]
    drv = NetsoftRigazsaDriver({"connection_type": "serial", "com_port": "3"}, dll_override=fake_dll)

    res = drv.print_credit_note({
        "customer": {"name": "CLAUDIA HERRERA", "vat": "V24250983"},
        "affected_invoice_number": "00000042",
        "affected_machine_serial": "Z1A0001234",
        "affected_date": "2026-12-21",
        "affected_time": "11:30",
        "lines": [
            {"description": "SSD 512GB", "quantity": 1, "price_unit": 100.0, "tax_rate": 16.0, "tax_type": "general"},
        ],
    })

    assert res["status"] == "ok"
    assert res["fiscal_document_number"] == "00000007"
    fake_dll.PFDevolucion.assert_called_once_with(
        b"CLAUDIA HERRERA", b"V24250983", b"00000042", b"Z1A0001234", b"261221", b"1130"
    )
    fake_dll.PFpagoMonto.assert_not_called()


def test_escpos_and_label_builders():
    esc = EscPosRawDriver().build_bytes(
        {"title": "LEDCOM", "lines": [{"text": "Hola", "bold": True}], "barcode": "SO001", "cut": True},
        {"cut_paper": True},
    )
    assert b"LEDCOM" in esc
    assert b"\x1dV\x42\x03" in esc  # CUT_PARTIAL

    tspl = RawLabelDriver().build_commands(
        {"product_name": "CABLE HDMI", "sku": "03069", "price": "$12.50", "copies": 2},
        {"language": "tspl"},
    )
    assert b"PRINT 2,1" in tspl
    zpl = RawLabelDriver().build_commands(
        {"language": "zpl", "product_name": "CABLE HDMI", "sku": "03069", "price": "$12.50", "copies": 3},
        {"language": "zpl"},
    )
    assert b"^PQ3" in zpl


def test_rigazsa_real_12_field_status_parsing():
    """Verifica el parseo exacto del arreglo real de 12 campos devuelto por Rigazsa FD10001315."""
    fake_dll = _make_fake_dll()
    fake_dll.PFLeereloj.return_value = b"OK"
    fake_dll.PFultimo.side_effect = [
        b"OK,0000,0000,FD10001315,J-50260188-0",
        b"OK,0,0000,2B,00,80,261221,200739,1,3,1608,2028,649",
        b"OK,0000,0000,261221,200740",
    ]
    drv = NetsoftRigazsaDriver({"connection_type": "serial", "com_port": "3"}, dll_override=fake_dll)
    st = drv.get_status()
    assert st["status"] == "ok"
    assert st["fiscal_machine_serial"] == "FD10001315"
    assert st["data"]["machine_state_code"] == "00"
    assert st["data"]["period_invoice_count"] == "1"
    assert st["data"]["last_invoice_number"] == "00001608"
    assert st["data"]["last_z_number"] == "649"
