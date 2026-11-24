from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pymupdf as fitz
import pytest
from openpyxl import load_workbook

from psa_automation.database import Database
from psa_automation.employee_documents import DocumentPreparationService, PreparedPart, UploadReportService


def make_source(root: Path, name: str = "doc.pdf", text: str = "document") -> Path:
    path = root / "90000000001_BUDI SANTOSO" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with fitz.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), text)
        document.save(path)
    return path


def test_prepare_archive_naming_idempotency_and_revision(database: Database, tmp_path: Path) -> None:
    source_root, archive = tmp_path / "2026", tmp_path / "archive"
    source = make_source(source_root)
    service = DocumentPreparationService(database)
    first = service.prepare(source_root, archive, "PREPARE_ONLY")
    first_rows = database.upload_queue(first.batch_id)
    assert [Path(row["archive_path"]).name for row in first_rows] == ["90000000001_001.pdf"]

    second = service.prepare(source_root, archive, "PREPARE_ONLY")
    second_rows = database.upload_queue(second.batch_id)
    assert second.reused_sources == 1
    assert second_rows[0]["archive_path"] == first_rows[0]["archive_path"]

    source.unlink()
    make_source(source_root, text="revised")
    third = service.prepare(source_root, archive, "PREPARE_ONLY")
    assert Path(database.upload_queue(third.batch_id)[0]["archive_path"]).name == "90000000001_002.pdf"


def test_multiple_pdfs_in_employee_folder_are_combined_in_order(
    database: Database, tmp_path: Path
) -> None:
    source_root, archive = tmp_path / "2026", tmp_path / "archive"
    make_source(source_root, "c.pdf", "DOCUMENT-C")
    make_source(source_root, "a.pdf", "DOCUMENT-A")
    make_source(source_root, "b.pdf", "DOCUMENT-B")

    summary = DocumentPreparationService(database).prepare(
        source_root, archive, "PREPARE_ONLY", protect_pdf=True
    )
    queue = database.upload_queue(summary.batch_id)

    assert summary.sources == 3
    assert len(queue) == 1
    assert queue[0]["source_count"] == 3
    assert database.upload_batch(summary.batch_id)["total_sources"] == 3
    assert database.upload_stats(summary.batch_id)["SOURCE PDFS"] == 3
    with fitz.open(queue[0]["archive_path"]) as document:
        assert document.authenticate("90000000001") > 0
        assert [page.get_text().strip() for page in document] == [
            "DOCUMENT-A", "DOCUMENT-B", "DOCUMENT-C",
        ]


def test_pdf_protection_is_saved_per_batch_and_controls_reuse(database: Database, tmp_path: Path) -> None:
    source_root, archive = tmp_path / "2026", tmp_path / "archive"
    make_source(source_root)
    service = DocumentPreparationService(database)

    unprotected = service.prepare(source_root, archive, "PREPARE_ONLY", protect_pdf=False)
    protected = service.prepare(source_root, archive, "PREPARE_ONLY", protect_pdf=True)
    reused = service.prepare(source_root, archive, "PREPARE_ONLY", protect_pdf=True)

    assert database.upload_batch(unprotected.batch_id)["protect_pdf"] == 0
    assert database.upload_batch(protected.batch_id)["protect_pdf"] == 1
    assert database.upload_batch(protected.batch_id)["password_mode"] == "NIK"
    assert protected.reused_sources == 0
    assert reused.reused_sources == 1
    protected_path = Path(database.upload_queue(protected.batch_id)[0]["archive_path"])
    assert protected_path.name == "90000000001_002.pdf"
    with fitz.open(protected_path) as document:
        assert document.needs_pass
        assert document.authenticate("90000000001") > 0


def test_custom_password_is_not_stored_or_reused(database: Database, tmp_path: Path) -> None:
    source_root, archive = tmp_path / "2026", tmp_path / "archive"
    make_source(source_root)
    service = DocumentPreparationService(database)

    first = service.prepare(
        source_root,
        archive,
        "PREPARE_ONLY",
        protect_pdf=True,
        custom_password="Rahasia-2026",
    )
    second = service.prepare(
        source_root,
        archive,
        "PREPARE_ONLY",
        protect_pdf=True,
        custom_password="Password-Baru",
    )

    first_batch = database.upload_batch(first.batch_id)
    assert first_batch["password_mode"] == "CUSTOM"
    assert "Rahasia-2026" not in repr(first_batch)
    assert first.reused_sources == 0 and second.reused_sources == 0
    first_path = Path(database.upload_queue(first.batch_id)[0]["archive_path"])
    second_path = Path(database.upload_queue(second.batch_id)[0]["archive_path"])
    assert first_path != second_path
    with fitz.open(first_path) as document:
        assert document.authenticate("Rahasia-2026") > 0
    with fitz.open(second_path) as document:
        assert document.authenticate("Password-Baru") > 0


def test_empty_custom_password_is_rejected_before_batch_creation(
    database: Database, tmp_path: Path
) -> None:
    source_root = tmp_path / "2026"
    make_source(source_root)

    with pytest.raises(ValueError, match="is required"):
        DocumentPreparationService(database).prepare(
            source_root,
            tmp_path / "archive",
            "PREPARE_ONLY",
            protect_pdf=True,
            custom_password="",
        )
    assert database.latest_upload_batch() is None


@dataclass
class FakeSource:
    nik: str
    employee_name: str
    employee_folder: Path
    source_path: Path
    sha256: str
    size_bytes: int


def test_archive_transaction_rolls_back_and_removes_partial_files(database: Database, tmp_path: Path) -> None:
    source_file = tmp_path / "source.pdf"
    source_file.write_bytes(b"source")
    part = tmp_path / "part.pdf"
    part.write_bytes(b"part")
    source = FakeSource("90000000001", "BUDI", tmp_path, source_file, "hash", 6)
    batch = database.create_upload_batch(tmp_path, tmp_path / "archive", "PREPARE_ONLY")
    parts = (
        PreparedPart(part, 1, 1, 4),
        PreparedPart(tmp_path / "missing.pdf", 2, 2, 4),
    )
    with pytest.raises(FileNotFoundError):
        database.archive_prepared_upload_document(batch, source, parts, tmp_path / "archive")
    assert database.upload_queue(batch) == []
    assert list((tmp_path / "archive").glob("*.pdf")) == []


def test_archive_collision_never_overwrites_existing_file(database: Database, tmp_path: Path) -> None:
    root, archive = tmp_path / "2026", tmp_path / "archive"
    make_source(root)
    employee_archive = archive / "2026" / "90000000001_BUDI SANTOSO"
    employee_archive.mkdir(parents=True)
    existing = employee_archive / "90000000001_001.pdf"
    existing.write_bytes(b"existing-file-must-remain")

    summary = DocumentPreparationService(database).prepare(root, archive, "PREPARE_ONLY")
    queued = database.upload_queue(summary.batch_id)
    assert existing.read_bytes() == b"existing-file-must-remain"
    assert Path(queued[0]["archive_path"]).name == "90000000001_002.pdf"


def test_crash_recovery_and_retry_safety(database: Database, tmp_path: Path) -> None:
    root, archive = tmp_path / "2026", tmp_path / "archive"
    make_source(root)
    summary = DocumentPreparationService(database).prepare(root, archive, "PREPARE_ONLY")
    part = database.upload_queue(summary.batch_id)[0]
    attempt = database.start_upload_part(part["id"])
    assert attempt == 1
    assert database.recover_interrupted_uploads() == 1
    recovered = database.upload_queue(summary.batch_id)[0]
    assert recovered["status"] == "VERIFY_REQUIRED"
    assert database.retry_failed_uploads(summary.batch_id) == 0
    assert database.retryable_upload_count(summary.batch_id) == 0

    # Hasil yang tidak pasti tidak boleh dianggap reusable dan tidak boleh
    # membuat revision berikutnya diam-diam melewati upload.
    next_summary = DocumentPreparationService(database).prepare(root, archive, "PREPARE_ONLY")
    assert next_summary.reused_sources == 0
    assert Path(database.upload_queue(next_summary.batch_id)[0]["archive_path"]).name == "90000000001_002.pdf"


def test_known_display_only_search_error_is_recovered_as_retryable(database: Database, tmp_path: Path) -> None:
    root, archive = tmp_path / "2026", tmp_path / "archive"
    make_source(root)
    summary = DocumentPreparationService(database).prepare(root, archive, "PREPARE_ONLY")
    part = database.upload_queue(summary.batch_id)[0]
    attempt = database.start_upload_part(part["id"])
    database.finish_upload_part(
        part["id"],
        attempt,
        "VERIFY_REQUIRED",
        "UNEXPECTED_UPLOAD_ERROR",
        'Element is not an <input>; locator [id="SAG_LST_POSTN_EMPLID"] resolved to span',
    )

    assert database.recover_known_safe_upload_errors() == 1
    recovered = database.upload_queue(summary.batch_id)[0]
    assert recovered["status"] == "FAILED"
    assert recovered["error_code"] == "EMPLOYEE_SEARCH_INPUT_ERROR"
    assert database.retry_failed_uploads(summary.batch_id) == 1


def test_scan_issues_are_persisted_for_reporting(database: Database, tmp_path: Path) -> None:
    root = tmp_path / "2026"
    invalid = root / "INVALID_FOLDER"
    invalid.mkdir(parents=True)
    (invalid / "broken.pdf").write_bytes(b"not-pdf")
    summary = DocumentPreparationService(database).prepare(root, tmp_path / "archive", "PREPARE_ONLY")
    issues = database.upload_scan_issues(summary.batch_id)
    assert summary.scan_issues == 1
    assert issues[0]["issue_code"] == "INVALID_FOLDER"
    assert database.upload_stats(summary.batch_id)["FAILED"] == 1


def test_upload_excel_report_contains_summary_queue_and_issues(database: Database, tmp_path: Path) -> None:
    root = tmp_path / "2026"
    make_source(root)
    invalid = root / "INVALID_FOLDER"
    invalid.mkdir()
    summary = DocumentPreparationService(database).prepare(root, tmp_path / "archive", "PREPARE_ONLY")
    output = UploadReportService(database).export(summary.batch_id, tmp_path / "reports", "READY")
    workbook = load_workbook(output, read_only=True)
    assert workbook.sheetnames == ["Summary", "Upload Queue", "Issues"]
    assert workbook["Upload Queue"].max_row == 2
    assert workbook["Issues"].max_row == 2


def test_upload_records_are_available_in_main_history(database: Database, tmp_path: Path) -> None:
    root = tmp_path / "2026"
    make_source(root)
    invalid = root / "INVALID_FOLDER"
    invalid.mkdir()
    summary = DocumentPreparationService(database).prepare(root, tmp_path / "archive", "PREPARE_ONLY")

    rows = database.search_history(module="UPLOAD_DOCUMENT")
    assert {row["record_type"] for row in rows} == {"UPLOAD_PART", "UPLOAD_SCAN_ISSUE"}
    part = next(row for row in rows if row["record_type"] == "UPLOAD_PART")
    assert part["module"] == "UPLOAD_DOCUMENT"
    assert part["status"] == "READY"
    assert part["nik_display"] == "90000000001"
    assert part["batch_id"] == summary.batch_id
    detail = database.upload_history_detail(part["record_type"], part["id"])
    assert detail and Path(detail["archive_path"]).name == "90000000001_001.pdf"

    filtered = database.search_history(module="UPLOAD_DOCUMENT", status="NEEDS_REVIEW")
    assert len(filtered) == 1 and filtered[0]["record_type"] == "UPLOAD_SCAN_ISSUE"
