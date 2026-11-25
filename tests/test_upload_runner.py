from __future__ import annotations

from pathlib import Path

import pymupdf as fitz

from psa_automation.employee_documents import (
    MAX_UPLOAD_BYTES,
    DocumentPreparationService,
    DocumentUploadRunner,
)
from psa_automation.peoplesoft.errors import AutomationError


def prepared_batch(database, tmp_path: Path) -> int:
    root = tmp_path / "2026"
    folder = root / "90000000001_BUDI SANTOSO"
    folder.mkdir(parents=True)
    with fitz.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), "document")
        document.save(folder / "doc.pdf")
    return DocumentPreparationService(database).prepare(
        root,
        tmp_path / "archive",
        "PREPARE_ONLY",
        attachment_description="Employee document",
    ).batch_id


class FakeUploadAdapter:
    def __init__(self, verified: bool = True) -> None:
        self.verified = verified
        self.calls = []

    def navigate_to_employee_documents(self): self.calls.append("navigate")
    def open_employee(self, nik): self.calls.append(("employee", nik))
    def upload_attachment(self, path): self.calls.append(("upload", Path(path).name))
    def fill_attachment_description(self, filename, description):
        self.calls.append(("description", filename, description))
        return True
    def save_and_verify_attachment(self, filename): self.calls.append(("save", filename)); return self.verified


def test_upload_runner_success_and_duplicate_prevention(database, tmp_path: Path) -> None:
    batch = prepared_batch(database, tmp_path)
    adapter = FakeUploadAdapter()
    first = DocumentUploadRunner(database, adapter).run(batch)
    assert first.success == 1
    assert database.upload_queue(batch)[0]["status"] == "SUCCESS"
    second = DocumentUploadRunner(database, adapter).run(batch)
    assert second.processed == 0


def test_missing_description_field_keeps_success_with_warning(database, tmp_path: Path) -> None:
    batch = prepared_batch(database, tmp_path)

    class MissingDescriptionAdapter(FakeUploadAdapter):
        def fill_attachment_description(self, filename, description):
            self.calls.append(("description-missing", filename, description))
            return False

    result = DocumentUploadRunner(database, MissingDescriptionAdapter()).run(batch)
    queued = database.upload_queue(batch)[0]

    assert result.success == 1 and result.warnings == 1
    assert queued["status"] == "SUCCESS"
    assert queued["error_code"] == "DESCRIPTION_NOT_FILLED"
    assert queued["error_message"] == "Uploaded successfully, description not filled."


def test_unverified_save_is_not_retried_automatically(database, tmp_path: Path) -> None:
    batch = prepared_batch(database, tmp_path)
    result = DocumentUploadRunner(database, FakeUploadAdapter(False)).run(batch)
    assert result.verify_required == 1
    assert database.upload_queue(batch)[0]["status"] == "VERIFY_REQUIRED"
    assert database.retry_failed_uploads(batch) == 0


def test_save_error_after_attachment_is_always_verify_required(database, tmp_path: Path) -> None:
    batch = prepared_batch(database, tmp_path)

    class SaveFailureAdapter(FakeUploadAdapter):
        def save_and_verify_attachment(self, filename):
            raise AutomationError("SAVE_BUTTON_NOT_FOUND", "Save tidak ditemukan")

    result = DocumentUploadRunner(database, SaveFailureAdapter()).run(batch)
    assert result.verify_required == 1
    assert database.upload_queue(batch)[0]["status"] == "VERIFY_REQUIRED"


def test_unexpected_employee_search_error_before_upload_is_retryable(database, tmp_path: Path) -> None:
    batch = prepared_batch(database, tmp_path)

    class SearchFailureAdapter(FakeUploadAdapter):
        def open_employee(self, nik):
            raise RuntimeError("search input is display-only")

    result = DocumentUploadRunner(database, SearchFailureAdapter()).run(batch)
    assert result.failed == 1
    assert result.verify_required == 0
    assert database.upload_queue(batch)[0]["status"] == "FAILED"
    assert database.retry_failed_uploads(batch) == 1


def test_upload_runner_blocks_file_that_changed_above_peoplesoft_limit(database, tmp_path: Path) -> None:
    batch = prepared_batch(database, tmp_path)
    queued = database.upload_queue(batch)[0]
    archive = Path(queued["archive_path"])
    archive.write_bytes(archive.read_bytes() + b"x" * (MAX_UPLOAD_BYTES + 1))
    adapter = FakeUploadAdapter()

    result = DocumentUploadRunner(database, adapter).run(batch)
    refreshed = database.upload_queue(batch)[0]

    assert result.failed == 1
    assert refreshed["status"] == "FAILED"
    assert refreshed["error_code"] == "UPLOAD_LIMIT_EXCEEDED"
    assert not any(call[0] == "upload" for call in adapter.calls if isinstance(call, tuple))
