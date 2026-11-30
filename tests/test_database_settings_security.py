from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from psa_automation.database import Database
from psa_automation.bootstrap import prepare_workspace
from psa_automation.importers import ExcelImporter
from psa_automation.models import Module
from psa_automation.paths import WorkspaceLocationService
from psa_automation.services.masking import mask_identifier, sanitize_for_log
from psa_automation.settings import AppSettings, SettingsService
from psa_automation.ui.calendar_picker import month_grid
from psa_automation.ui.pages.history import MODULE_OPTIONS, STATUS_OPTIONS, selected_filter

from conftest import VALID_ROW


def test_foreign_key_is_enabled(database: Database) -> None:
    with database.connect() as connection:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO import_rows(batch_id,source_row_number,nik_masked,raw_data_json,normalized_data_json,validation_result_json,created_at) VALUES(999,3,'***','{}','{}','{}','now')"
            )


def test_connection_context_releases_database_file(database: Database) -> None:
    with database.connect() as connection:
        assert connection.execute("SELECT 1").fetchone()[0] == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        connection.execute("SELECT 1")


def test_schema_migrated(database: Database) -> None:
    with database.connect() as connection:
        assert connection.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 11
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"


def test_settings_save_load(tmp_path: Path) -> None:
    service = SettingsService(tmp_path / "settings.json")
    settings = AppSettings(
        sheet_name="Data",
        header_row=4,
        report_folder=str(tmp_path),
        screenshot_folder=str(tmp_path),
        remembered_username="operator.ps",
        remember_username=True,
        upload_attachment_description="Employee document",
        upload_split_size_value="800",
        upload_split_size_unit="KB",
    )
    service.save(settings)
    loaded = service.load()
    assert loaded.sheet_name == "Data"
    assert loaded.header_row == 4
    assert loaded.remembered_username == "operator.ps"
    assert loaded.upload_attachment_description == "Employee document"
    assert loaded.upload_split_size_value == "800"
    assert loaded.upload_split_size_unit == "KB"


def test_settings_defaults() -> None:
    settings = AppSettings()
    assert settings.sheet_name == "Sheet0"
    assert settings.header_row == 2
    assert settings.conflict_policy == "overwrite"
    assert settings.browser_mode == "visible"
    assert settings.upload_split_size_value == "1.05"
    assert settings.upload_split_size_unit == "MB"


def test_masking_sensitive_values() -> None:
    assert mask_identifier("5171041234560003") == "517104******0003"
    payload = sanitize_for_log({"nik": "00001234567", "nama": "Budi"})
    assert payload["nik"] != "00001234567"
    assert payload["nama"] == "Budi"


def test_dashboard_total_counts_operations_and_batch_progress(database: Database, workbook_factory) -> None:
    batch_id = ExcelImporter(database).import_file(
        workbook_factory([VALID_ROW]), "Sheet0", 2, Module.BOTH
    ).batch_id
    assert database.full_dashboard_stats()["TOTAL DATA"] == 2
    assert database.batch_progress(batch_id) == (0, 2)
    assert database.batch_rows(batch_id)[0]["nik_value"] == VALID_ROW[0]
    history = database.search_history(module=Module.BPJS_KESEHATAN.value)
    assert history[0]["nik_display"] == VALID_ROW[0]


def test_workspace_location_is_persisted_outside_workspace(tmp_path: Path) -> None:
    pointer = tmp_path / "local-app-data" / "bootstrap.json"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    service = WorkspaceLocationService(pointer)
    assert service.load() is None
    assert service.save(workspace) == workspace.resolve()
    assert service.load() == workspace.resolve()
    assert not (workspace / "bootstrap.json").exists()


def test_workspace_rejects_network_share(tmp_path: Path) -> None:
    service = WorkspaceLocationService(tmp_path / "bootstrap.json")
    with pytest.raises(ValueError, match="disk lokal"):
        service.validate(Path(r"\\server\shared\PSA"))


def test_prepare_workspace_creates_database_settings_and_folders(tmp_path: Path) -> None:
    root = tmp_path / "PSA Data"
    paths, database, settings = prepare_workspace(root)
    assert paths.data.is_dir() and paths.logs.is_dir()
    assert paths.reports.is_dir() and paths.screenshots.is_dir()
    assert (paths.data / "psa_automation.db").is_file()
    assert settings.settings_path.is_file()
    with database.connect() as connection:
        assert connection.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 11


def test_history_filter_lists_and_calendar_grid() -> None:
    assert MODULE_OPTIONS == ("SEMUA", "BPJS_KESEHATAN", "BPJS_DATA_IDN", "UPLOAD_DOCUMENT")
    assert "SUCCESS" in STATUS_OPTIONS and "VALIDATION_FAILED" in STATUS_OPTIONS
    assert "VERIFY_REQUIRED" in STATUS_OPTIONS and "NEEDS_REVIEW" in STATUS_OPTIONS
    assert selected_filter("SEMUA") == ""
    assert selected_filter("FAILED") == "FAILED"
    weeks = month_grid(2026, 11)
    assert len(weeks) == 6 and all(len(week) == 7 for week in weeks)
    assert any(day.isoformat() == "2026-11-19" for week in weeks for day in week)

