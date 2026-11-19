from __future__ import annotations

import re
from collections.abc import Iterable

CANONICAL_HEADERS = (
    "nik",
    "nama",
    "no_kk",
    "no_ktp",
    "status_peserta",
    "hubungan_keluarga",
    "nomor_registrasi_bpjs",
    "status_data_idn",
    "effective_date",
    "kelas_rawat",
    "bpjs_number",
)

HEADER_ALIASES = {
    "nik": "nik",
    "nama": "nama",
    "no kk": "no_kk",
    "no_kk": "no_kk",
    "no ktp": "no_ktp",
    "no_ktp": "no_ktp",
    "status peserta": "status_peserta",
    "status_peserta": "status_peserta",
    "hubungan keluarga": "hubungan_keluarga",
    "hubungan_keluarga": "hubungan_keluarga",
    "nomor registrasi bpjs": "nomor_registrasi_bpjs",
    "nomor_registrasi_bpjs": "nomor_registrasi_bpjs",
    "status data idn": "status_data_idn",
    "status_data_idn": "status_data_idn",
    "eff date data idn (mm/dd/yyyy)": "effective_date",
    "eff_date_data_idn_(mm/dd/yyyy)": "effective_date",
    "effective date": "effective_date",
    "effective_date": "effective_date",
    "kelas rawat": "kelas_rawat",
    "kelas_rawat": "kelas_rawat",
    "bpjs number": "bpjs_number",
    "bpjs_number": "bpjs_number",
}


class HeaderValidationError(ValueError):
    pass


def normalize_header(value: object) -> str:
    text = "" if value is None else str(value)
    return re.sub(r"\s+", " ", text.replace("\r", " ").replace("\n", " ").strip().lower())


def resolve_headers(values: Iterable[object], required: set[str]) -> dict[int, str]:
    mapping: dict[int, str] = {}
    seen: dict[str, int] = {}
    for column, raw in enumerate(values, start=1):
        normalized = normalize_header(raw)
        canonical = HEADER_ALIASES.get(normalized)
        if not canonical:
            continue
        if canonical in seen:
            raise HeaderValidationError(
                f"Header duplikat setelah normalisasi: '{canonical}' (kolom {seen[canonical]} dan {column})."
            )
        mapping[column] = canonical
        seen[canonical] = column
    missing = sorted(required - set(seen))
    if missing:
        raise HeaderValidationError(f"Header wajib tidak ditemukan: {', '.join(missing)}.")
    return mapping

