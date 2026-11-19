from __future__ import annotations

from pathlib import Path
from copy import copy

import pytest
from openpyxl import load_workbook

from psa_automation.importers import ExcelImportError, ExcelImporter
from psa_automation.models import Module

from conftest import HEADERS, VALID_ROW


def test_import_ignores_formatted_empty_rows_and_creates_batch(database, workbook_factory) -> None:
    path = workbook_factory()
    book = load_workbook(path)
    sheet = book["Sheet0"]
    sheet["A20"].fill = copy(sheet["A2"].fill)
    book.save(path)
    result = ExcelImporter(database).import_file(path, "Sheet0", 2, Module.BOTH)
    assert result.total_rows == 1
    assert result.valid_rows == 1
    assert database.get_batch(result.batch_id)["source_sha256"]


def test_duplicate_nik_marks_second_row_invalid(database, workbook_factory) -> None:
    path = workbook_factory([VALID_ROW, VALID_ROW.copy()])
    result = ExcelImporter(database).import_file(path, "Sheet0", 2, Module.BPJS_KESEHATAN)
    assert result.total_rows == 2
    assert result.invalid_rows == 1
    assert "duplikat" in result.rows[1].module_results[Module.BPJS_KESEHATAN.value]["errors"][0]


def test_missing_header_fails_batch(database, workbook_factory) -> None:
    path = workbook_factory(headers=[header for header in HEADERS if header != "nama"])
    with pytest.raises(ExcelImportError, match="nama"):
        ExcelImporter(database).import_file(path, "Sheet0", 2, Module.BPJS_KESEHATAN)
    assert database.latest_batch()["status"] == "VALIDATION_FAILED"


def test_formula_is_detected(database, workbook_factory) -> None:
    path = workbook_factory()
    book = load_workbook(path)
    book["Sheet0"]["B3"] = '=CONCAT("Budi"," Santoso")'
    book.save(path)
    result = ExcelImporter(database).import_file(path, "Sheet0", 2, Module.BPJS_KESEHATAN)
    assert result.invalid_rows == 1
    assert "formula" in result.rows[0].module_results[Module.BPJS_KESEHATAN.value]["errors"][0]


def test_source_file_is_not_modified(database, workbook_factory) -> None:
    path = workbook_factory()
    before = path.read_bytes()
    ExcelImporter(database).import_file(path, "Sheet0", 2, Module.BPJS_KESEHATAN)
    assert path.read_bytes() == before

