from __future__ import annotations

import math
import re
from datetime import date, datetime
from typing import Any

from psa_automation.models import Module

KESEHATAN_FIELDS = {"nik", "nama", "no_kk", "no_ktp", "status_peserta"}
DATA_IDN_FIELDS = {
    "nik", "hubungan_keluarga", "nomor_registrasi_bpjs", "status_data_idn",
    "effective_date", "kelas_rawat", "bpjs_number",
}
IDENTIFIER_LIMITS = {"nik": 11, "no_kk": 16, "no_ktp": 16, "nomor_registrasi_bpjs": 13, "bpjs_number": 13}

HUBUNGAN = {
    "karyawan/ti": "1", "karyawan/t": "1", "suami": "2", "istri": "3", "anak ke-1": "4", "anak ke-2": "5",
    "anak ke-3": "6", "anak ke-4": "7", "anak ke-5": "8", "anak ke-6": "9",
}
STATUS_PESERTA = {**HUBUNGAN, "karyawan/t": "1"}
STATUS_IDN = {"active": "A", "inactive": "I"}
KELAS_RAWAT = {"1": "1", "kelas i": "1", "2": "2", "kelas ii": "2"}


def _clean_label(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value).strip()).casefold()


def normalize_name(value: Any) -> tuple[str | None, str | None]:
    text = re.sub(r"\s+", " ", "" if value is None else str(value).strip())
    if not text:
        return None, "Nama lengkap wajib diisi."
    if len(text) > 120:
        return None, "Nama lengkap maksimal 120 karakter."
    return text, None


def normalize_identifier(value: Any, field: str, exact_national_id_length: bool = False) -> tuple[str | None, str | None]:
    label = field.replace("_", " ").upper()
    if value is None or str(value).strip() == "":
        return None, f"{label} wajib diisi."
    if isinstance(value, (bool, int)):
        return None, f"{label} harus disimpan sebagai teks digit."
    if isinstance(value, float):
        if not math.isfinite(value):
            return None, f"{label} bukan angka valid."
        return None, f"{label} terbaca sebagai angka/float ({value}); format cell Excel harus Text agar presisi aman."
    text = str(value).strip()
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?[eE][+-]?\d+", text):
        return None, f"{label} menggunakan scientific notation; format cell Excel harus Text."
    if re.fullmatch(r"\d+\.0+", text):
        return None, f"{label} berubah menjadi nilai desimal; format cell Excel harus Text."
    if not text.isdigit():
        return None, f"{label} hanya boleh berisi digit."
    limit = IDENTIFIER_LIMITS[field]
    if len(text) > limit:
        return None, f"{label} maksimal {limit} karakter."
    if exact_national_id_length and field in {"no_kk", "no_ktp"} and len(text) != 16:
        return None, f"{label} harus tepat 16 digit."
    return text, None


def normalize_date(value: Any) -> tuple[str | None, str | None]:
    if isinstance(value, datetime):
        return value.date().isoformat(), None
    if isinstance(value, date):
        return value.isoformat(), None
    text = "" if value is None else str(value).strip()
    if not text:
        return None, "Effective Date wajib diisi."
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat(), None
        except ValueError:
            pass
    return None, "Effective Date teks harus YYYY-MM-DD atau MM/DD/YYYY; format ambigu ditolak."


def _mapped(value: Any, mapping: dict[str, str], label: str) -> tuple[str | None, str | None]:
    key = _clean_label(value)
    if not key:
        return None, f"{label} wajib diisi."
    result = mapping.get(key)
    if result is None:
        return None, f"{label} tidak dikenal: '{str(value).strip()}'."
    return result, None


def _validate_module(raw: dict[str, Any], module: Module, exact_length: bool) -> tuple[dict[str, Any], list[str]]:
    required = KESEHATAN_FIELDS if module == Module.BPJS_KESEHATAN else DATA_IDN_FIELDS
    normalized: dict[str, Any] = {}
    errors: list[str] = []
    formula_fields = set(raw.get("__formula_fields__", []))
    for field in sorted(required & formula_fields):
        errors.append(f"{field} berisi formula; field input wajib harus berupa nilai statis.")
    for field in required:
        value = raw.get(field)
        if field in IDENTIFIER_LIMITS:
            clean, error = normalize_identifier(value, field, exact_length)
        elif field == "nama":
            clean, error = normalize_name(value)
        elif field == "status_peserta":
            clean, error = _mapped(value, STATUS_PESERTA, "Status peserta")
        elif field == "hubungan_keluarga":
            clean, error = _mapped(value, HUBUNGAN, "Hubungan keluarga")
        elif field == "status_data_idn":
            clean, error = _mapped(value, STATUS_IDN, "Status Data IDN")
        elif field == "kelas_rawat":
            clean, error = _mapped(value, KELAS_RAWAT, "Kelas rawat")
        elif field == "effective_date":
            clean, error = normalize_date(value)
        else:
            clean, error = value, None
        if error:
            errors.append(error)
        else:
            normalized[field] = clean
    return normalized, errors


def validate_record(raw: dict[str, Any], selected_module: Module, exact_national_id_length: bool = False) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    modules = (
        [Module.BPJS_KESEHATAN, Module.BPJS_DATA_IDN]
        if selected_module == Module.BOTH else [selected_module]
    )
    combined: dict[str, Any] = {}
    results: dict[str, dict[str, Any]] = {}
    for module in modules:
        normalized, errors = _validate_module(raw, module, exact_national_id_length)
        combined.update(normalized)
        results[module.value] = {"valid": not errors, "errors": errors}
    return combined, results

