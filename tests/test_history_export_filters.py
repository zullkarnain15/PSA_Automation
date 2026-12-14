from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import load_workbook

from psa_automation.database import Database
from psa_automation.database.repository import local_date_range_utc_bounds
from psa_automation.importers import ExcelImporter
from psa_automation.models import Module
from psa_automation.services import HistoryExportService
from psa_automation.ui.pages.history import ALL_OPTION, validate_date_range

from conftest import VALID_ROW


def test_bangkok_date_range_is_converted_to_inclusive_utc_bounds() -> None:
    start, end = local_date_range_utc_bounds("2026-11-25", "2026-11-25")
    assert start == "2026-11-24T17:00:00+00:00"
    assert end == "2026-11-25T17:00:00+00:00"


def test_date_range_validation_allows_open_ends_and_blocks_reverse() -> None:
    assert validate_date_range(ALL_OPTION, ALL_OPTION) == ("", "")
    assert validate_date_range("2026-11-01", ALL_OPTION) == ("2026-11-01", "")
    assert validate_date_range(ALL_OPTION, "2026-11-30") == ("", "2026-11-30")
    with pytest.raises(ValueError, match="Tanggal Mulai"):
        validate_date_range("2026-12-01", "2026-11-30")


def test_history_range_filters_by_bangkok_calendar_date(
    database: Database, workbook_factory,
) -> None:
    included = ExcelImporter(database).import_file(
        workbook_factory([VALID_ROW]), "Sheet0", 2, Module.BPJS_KESEHATAN,
    ).batch_id
    excluded = ExcelImporter(database).import_file(
        workbook_factory([VALID_ROW]), "Sheet0", 2, Module.BPJS_KESEHATAN,
    ).batch_id
    with database.transaction() as connection:
        connection.execute(
            "UPDATE import_batches SET imported_at=? WHERE id=?",
            ("2026-11-24T17:30:00+00:00", included),
        )
        connection.execute(
            "UPDATE import_batches SET imported_at=? WHERE id=?",
            ("2026-11-25T17:30:00+00:00", excluded),
        )

    rows = database.search_history(
        date_from="2026-11-25", date_to="2026-11-25",
        module="BPJS_KESEHATAN", limit=None,
    )
    assert {row["batch_id"] for row in rows} == {included}


def test_history_export_contains_active_filters_and_normalized_rows(tmp_path: Path) -> None:
    rows = [{
        "display_id": "OP-10",
        "record_type": "BPJS",
        "batch_id": 3,
        "source_filename": "data.xlsx",
        "row_or_part": 2,
        "nik_display": "00100001",
        "employee_name": "ANDI",
        "module": "BPJS_KESEHATAN",
        "status": "SUCCESS",
        "attempt_count": 1,
        "started_at": "2026-11-25T01:00:00+00:00",
        "finished_at": "2026-11-25T01:01:00+00:00",
        "error_code": None,
        "error_message": None,
        "screenshot_path": None,
    }]
    filters = {
        "date_from": "2026-11-01", "date_to": "2026-11-25",
        "nik": "001", "module": "BPJS_KESEHATAN", "status": "SUCCESS",
    }
    output = HistoryExportService().export(
        rows, tmp_path, filters, datetime(2026, 11, 25, 12, 0, 0),
    )
    workbook = load_workbook(output, read_only=True)
    try:
        assert output.name == "PSA_History_20261125_120000.xlsx"
        assert workbook.sheetnames == ["Summary", "History"]
        assert workbook["Summary"]["B2"].value == "2026-11-01"
        assert workbook["Summary"]["B3"].value == "2026-11-25"
        history_values = list(workbook["History"].values)
        assert history_values[0][0:4] == ("ID", "Record Type", "Batch ID", "Source File")
        assert history_values[1][0:9] == (
            "OP-10", "BPJS", 3, "data.xlsx", 2, "00100001", "ANDI",
            "BPJS_KESEHATAN", "SUCCESS",
        )
    finally:
        workbook.close()


def test_history_export_rejects_empty_results(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Tidak ada data"):
        HistoryExportService().export([], tmp_path, {})


def test_history_ui_uses_two_existing_calendar_pickers_and_background_export() -> None:
    source = (
        Path(__file__).parents[1] / "src" / "psa_automation" / "ui" / "pages" / "history.py"
    ).read_text(encoding="utf-8")
    assert '("date_from", "TANGGAL MULAI")' in source
    assert '("date_to", "TANGGAL AKHIR")' in source
    assert "CalendarPickerDialog(" in source
    assert "self.task_runner = TaskRunner()" in source
    assert "limit=None" in source
    assert "self.open_output_button" in source
    assert "def open_output(self)" in source
    export_body = source.split("    def export(self) -> None:", 1)[1].split(
        "    def poll_events", 1,
    )[0]
    assert "_selected()" not in export_body
