from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import Workbook

from psa_automation.database import Database


HEADERS = [
    "nik", "nama", "no_kk", "no_ktp", "status_peserta", "Hubungan_keluarga",
    "Nomor_Registrasi_BPJS", "status_data_IDN", "eff_date_Data_IDN_(mm/dd/yyyy)",
    "Kelas_Rawat", "BPJS_Number",
]

VALID_ROW = [
    "00001234567", "Budi Santoso", "0000000000001234", "0000000000005678", "Karyawan/ti",
    "Karyawan/ti", "0000000000123", "Active", "11/18/2026", "Kelas I", "0000000000456",
]


@pytest.fixture
def database(tmp_path: Path) -> Database:
    db = Database(tmp_path / "test.db")
    db.migrate()
    return db


@pytest.fixture
def workbook_factory(tmp_path: Path):
    def build(rows=None, headers=None, name="template.xlsx") -> Path:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Sheet0"
        sheet.append(["PSA AUTOMATION TEMPLATE"])
        sheet.append(headers or HEADERS)
        for row in rows if rows is not None else [VALID_ROW]:
            sheet.append(row)
        path = tmp_path / name
        workbook.save(path)
        return path
    return build

