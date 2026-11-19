from __future__ import annotations

from datetime import date, datetime

import pytest

from psa_automation.models import Module
from psa_automation.validators.records import (
    normalize_date,
    normalize_identifier,
    normalize_name,
    validate_record,
)


def valid_raw() -> dict:
    return {
        "nik": "00001234567", "nama": "Budi Santoso", "no_kk": "0000000000001234",
        "no_ktp": "0000000000005678", "status_peserta": "Karyawan/Ti",
        "hubungan_keluarga": "  anak   ke-1 ", "nomor_registrasi_bpjs": "0000000000123",
        "status_data_idn": "active", "effective_date": "11/18/2026", "kelas_rawat": "Kelas II",
        "bpjs_number": "0000000000456", "__formula_fields__": [],
    }


def test_identifier_preserves_leading_zero() -> None:
    assert normalize_identifier("00001234567", "nik") == ("00001234567", None)


@pytest.mark.parametrize("value", [12345, 12345.0, "12345.0"])
def test_identifier_float_rejected(value) -> None:
    assert normalize_identifier(value, "nik")[1]


def test_identifier_scientific_notation_rejected() -> None:
    assert "scientific" in normalize_identifier("1.2345E+10", "nik")[1]


def test_normalize_name() -> None:
    assert normalize_name("  Budi   bin   Santoso ") == ("Budi bin Santoso", None)


def test_status_and_module_mappings() -> None:
    normalized, results = validate_record(valid_raw(), Module.BOTH)
    assert results[Module.BPJS_KESEHATAN.value]["valid"]
    assert results[Module.BPJS_DATA_IDN.value]["valid"]
    assert normalized["status_peserta"] == "1"
    assert normalized["hubungan_keluarga"] == "4"
    assert normalized["status_data_idn"] == "A"
    assert normalized["kelas_rawat"] == "2"


def test_unknown_relationship_rejected_only_for_idn() -> None:
    raw = valid_raw()
    raw["hubungan_keluarga"] = "Saudara"
    _, results = validate_record(raw, Module.BOTH)
    assert results[Module.BPJS_KESEHATAN.value]["valid"]
    assert not results[Module.BPJS_DATA_IDN.value]["valid"]


def test_all_production_relationship_labels_are_supported() -> None:
    expected = {
        "Karyawan/ti": "1", "Suami": "2", "Istri": "3", "Anak ke-1": "4",
        "Anak ke-2": "5", "Anak ke-3": "6", "Anak ke-4": "7",
        "Anak ke-5": "8", "Anak ke-6": "9",
    }
    for label, value in expected.items():
        raw = valid_raw()
        raw["status_peserta"] = label
        normalized, results = validate_record(raw, Module.BPJS_KESEHATAN)
        assert results[Module.BPJS_KESEHATAN.value]["valid"]
        assert normalized["status_peserta"] == value


def test_data_idn_accepts_production_employee_label_and_rejects_missing_class_option() -> None:
    raw = valid_raw()
    raw["hubungan_keluarga"] = "Karyawan/t"
    normalized, results = validate_record(raw, Module.BPJS_DATA_IDN)
    assert results[Module.BPJS_DATA_IDN.value]["valid"]
    assert normalized["hubungan_keluarga"] == "1"

    raw["kelas_rawat"] = "Kelas III"
    _, results = validate_record(raw, Module.BPJS_DATA_IDN)
    assert not results[Module.BPJS_DATA_IDN.value]["valid"]


def test_excel_and_text_dates() -> None:
    assert normalize_date(date(2026, 11, 18))[0] == "2026-11-18"
    assert normalize_date(datetime(2026, 11, 18, 10, 0))[0] == "2026-11-18"
    assert normalize_date("2026-11-18")[0] == "2026-11-18"
    assert normalize_date("11/18/2026")[0] == "2026-11-18"


def test_ambiguous_date_rejected() -> None:
    assert normalize_date("01/02/26")[1]


def test_formula_required_field_rejected() -> None:
    raw = valid_raw()
    raw["__formula_fields__"] = ["nama"]
    _, results = validate_record(raw, Module.BPJS_KESEHATAN)
    assert not results[Module.BPJS_KESEHATAN.value]["valid"]
    assert "formula" in results[Module.BPJS_KESEHATAN.value]["errors"][0]

