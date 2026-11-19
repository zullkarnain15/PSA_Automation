from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from threading import Event
from typing import Any

from openpyxl import load_workbook

from psa_automation.database import Database
from psa_automation.models import ImportResult, Module, RowValidation
from psa_automation.services.masking import mask_identifier
from psa_automation.validators.headers import HeaderValidationError, resolve_headers
from psa_automation.validators.records import DATA_IDN_FIELDS, KESEHATAN_FIELDS, validate_record


class ExcelImportError(ValueError):
    pass


class ExcelImporter:
    def __init__(self, database: Database) -> None:
        self.database = database

    @staticmethod
    def file_sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def import_file(
        self,
        path: Path,
        sheet_name: str,
        header_row: int,
        selected_module: Module,
        exact_national_id_length: bool = False,
        progress: Callable[[int, str], None] | None = None,
        cancel_event: Event | None = None,
    ) -> ImportResult:
        if not path.is_file():
            raise ExcelImportError("File Excel tidak ditemukan.")
        if path.suffix.lower() not in {".xlsx", ".xlsm"}:
            raise ExcelImportError("Format file harus .xlsx atau .xlsm.")
        if progress:
            progress(5, "Menghitung sidik berkas…")
        source_hash = self.file_sha256(path)
        batch_id = self.database.create_batch(path, source_hash, sheet_name, header_row, selected_module)
        try:
            required = KESEHATAN_FIELDS if selected_module == Module.BPJS_KESEHATAN else DATA_IDN_FIELDS
            if selected_module == Module.BOTH:
                required = KESEHATAN_FIELDS | DATA_IDN_FIELDS
            if progress:
                progress(12, "Membuka workbook read-only…")
            values_book = load_workbook(path, read_only=True, data_only=True)
            formulas_book = load_workbook(path, read_only=True, data_only=False)
            try:
                if sheet_name not in values_book.sheetnames:
                    raise ExcelImportError(f"Sheet '{sheet_name}' tidak ditemukan.")
                value_sheet = values_book[sheet_name]
                formula_sheet = formulas_book[sheet_name]
                header_values = next(
                    value_sheet.iter_rows(min_row=header_row, max_row=header_row, values_only=True), None
                )
                if header_values is None:
                    raise ExcelImportError(f"Header row {header_row} kosong.")
                try:
                    mapping = resolve_headers(header_values, required)
                except HeaderValidationError as exc:
                    raise ExcelImportError(str(exc)) from exc
                rows: list[RowValidation] = []
                seen_nik: dict[str, int] = {}
                value_iter = value_sheet.iter_rows(min_row=header_row + 1, values_only=False)
                formula_iter = formula_sheet.iter_rows(min_row=header_row + 1, values_only=False)
                for value_cells, formula_cells in zip(value_iter, formula_iter):
                    if cancel_event and cancel_event.is_set():
                        raise ExcelImportError("Import dibatalkan pengguna.")
                    raw: dict[str, Any] = {}
                    formula_fields: list[str] = []
                    for column, canonical in mapping.items():
                        value_cell = value_cells[column - 1]
                        formula_cell = formula_cells[column - 1]
                        raw[canonical] = value_cell.value
                        if formula_cell.data_type == "f":
                            formula_fields.append(canonical)
                    if raw.get("nik") is None or str(raw.get("nik")).strip() == "":
                        continue
                    raw["__formula_fields__"] = formula_fields
                    normalized, module_results = validate_record(raw, selected_module, exact_national_id_length)
                    nik_key = normalized.get("nik") or str(raw.get("nik")).strip()
                    if nik_key in seen_nik:
                        reason = f"NIK duplikat dalam batch; pertama ditemukan pada baris {seen_nik[nik_key]}."
                        for result in module_results.values():
                            result["valid"] = False
                            result["errors"].append(reason)
                    else:
                        seen_nik[nik_key] = value_cells[0].row
                    rows.append(RowValidation(
                        source_row_number=value_cells[0].row,
                        raw_data=raw,
                        normalized_data=normalized,
                        module_results=module_results,
                        nik_masked=mask_identifier(nik_key),
                    ))
                    if progress and len(rows) % 25 == 0:
                        progress(min(85, 20 + len(rows)), f"Memvalidasi {len(rows)} record…")
            finally:
                values_book.close()
                formulas_book.close()
            if progress:
                progress(90, "Menyimpan batch ke SQLite…")
            self.database.save_import(batch_id, rows, selected_module)
            valid_count = sum(row.is_valid for row in rows)
            if progress:
                progress(100, "Import selesai.")
            return ImportResult(batch_id, path, len(rows), valid_count, len(rows) - valid_count, rows)
        except Exception:
            self.database.fail_batch(batch_id)
            raise

