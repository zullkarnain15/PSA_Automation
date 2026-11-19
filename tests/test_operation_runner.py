from __future__ import annotations

import threading
from pathlib import Path

from psa_automation.importers import ExcelImporter
from psa_automation.models import Module
from psa_automation.peoplesoft.errors import AutomationError
from psa_automation.peoplesoft.fake_adapter import FakePeopleSoftAdapter
from psa_automation.peoplesoft.operation_runner import OperationRunner
from psa_automation.peoplesoft.retry import RetryPolicy
from psa_automation.peoplesoft.screenshots import ScreenshotService

from conftest import VALID_ROW


NIK = "00001234567"
EMPTY = {field: "" for field in ("no_kk", "no_ktp", "nama", "status_peserta")}


def imported_batch(database, workbook_factory) -> int:
    path = workbook_factory([VALID_ROW])
    return ExcelImporter(database).import_file(path, "Sheet0", 2, Module.BPJS_KESEHATAN).batch_id


def make_runner(database, adapter, tmp_path: Path, retries: int = 1) -> OperationRunner:
    return OperationRunner(
        database, adapter, RetryPolicy(retries), ScreenshotService(tmp_path / "screenshots", True)
    )


def test_fake_end_to_end_success_and_sqlite_audit(database, workbook_factory, tmp_path: Path) -> None:
    batch_id = imported_batch(database, workbook_factory)
    adapter = FakePeopleSoftAdapter({NIK: EMPTY})
    summary = make_runner(database, adapter, tmp_path).run(batch_id)
    assert summary.success == 1
    operation = database.list_operations(batch_id, Module.BPJS_KESEHATAN)[0]
    assert operation["status"] == "SUCCESS"
    assert operation["attempt_count"] == 1
    audits = database.field_audits(operation["id"])
    assert len(audits) == 4
    assert {audit["result"] for audit in audits} == {"VERIFIED"}


def test_resume_does_not_reprocess_success(database, workbook_factory, tmp_path: Path) -> None:
    batch_id = imported_batch(database, workbook_factory)
    runner = make_runner(database, FakePeopleSoftAdapter({NIK: EMPTY}), tmp_path)
    assert runner.run(batch_id).success == 1
    assert runner.run(batch_id).processed == 0
    assert database.list_operations(batch_id, Module.BPJS_KESEHATAN)[0]["attempt_count"] == 1


def test_stop_before_start_leaves_pending(database, workbook_factory, tmp_path: Path) -> None:
    batch_id = imported_batch(database, workbook_factory)
    cancel = threading.Event(); cancel.set()
    summary = make_runner(database, FakePeopleSoftAdapter({NIK: EMPTY}), tmp_path).run(batch_id, cancel_event=cancel)
    assert summary.processed == 0
    assert database.list_operations(batch_id, Module.BPJS_KESEHATAN)[0]["status"] == "PENDING"


def test_active_cancellation_is_cancelled(database, workbook_factory, tmp_path: Path) -> None:
    batch_id = imported_batch(database, workbook_factory)
    cancel = threading.Event()

    class CancellingAdapter(FakePeopleSoftAdapter):
        def find_employee(self, nik: str) -> None:
            super().find_employee(nik)
            cancel.set()

    summary = make_runner(database, CancellingAdapter({NIK: EMPTY}), tmp_path).run(batch_id, cancel_event=cancel)
    assert summary.cancelled == 1
    operation = database.list_operations(batch_id, Module.BPJS_KESEHATAN)[0]
    assert operation["status"] == "CANCELLED"
    assert operation["error_code"] == "CANCELLED"


def test_safe_retry_then_success(database, workbook_factory, tmp_path: Path) -> None:
    batch_id = imported_batch(database, workbook_factory)

    class OnceExpiredAdapter(FakePeopleSoftAdapter):
        calls = 0
        def find_employee(self, nik: str) -> None:
            self.calls += 1
            if self.calls == 1:
                raise AutomationError("SESSION_EXPIRED", "Sesi berakhir.", retryable=True)
            super().find_employee(nik)

    summary = make_runner(database, OnceExpiredAdapter({NIK: EMPTY}), tmp_path, retries=1).run(batch_id)
    operation = database.list_operations(batch_id, Module.BPJS_KESEHATAN)[0]
    assert summary.success == 1
    assert operation["attempt_count"] == 2


def test_verification_failure_persists_values_audit_and_screenshot(database, workbook_factory, tmp_path: Path) -> None:
    batch_id = imported_batch(database, workbook_factory)
    adapter = FakePeopleSoftAdapter({NIK: EMPTY}, verification_override={
        "no_kk": VALID_ROW[2], "no_ktp": VALID_ROW[3], "nama": "Berbeda", "status_peserta": "1",
    })
    summary = make_runner(database, adapter, tmp_path).run(batch_id)
    operation = database.list_operations(batch_id, Module.BPJS_KESEHATAN)[0]
    assert summary.failed == 1
    assert operation["error_code"] == "SAVE_VERIFICATION_FAILED"
    assert operation["screenshot_path"] and Path(operation["screenshot_path"]).is_file()
    assert any(audit["result"] == "MISMATCH" for audit in database.field_audits(operation["id"]))


def test_recovery_processing_previous_run(database, workbook_factory) -> None:
    batch_id = imported_batch(database, workbook_factory)
    operation = database.list_operations(batch_id, Module.BPJS_KESEHATAN)[0]
    database.start_operation(operation["id"])
    assert database.recover_interrupted_operations() == 1
    recovered = database.list_operations(batch_id, Module.BPJS_KESEHATAN)[0]
    assert recovered["status"] == "FAILED"
    assert recovered["error_code"] == "INTERRUPTED_PREVIOUS_RUN"


def test_retry_failed_does_not_process_unrelated_pending(database, workbook_factory, tmp_path: Path) -> None:
    second_row = list(VALID_ROW)
    second_row[0] = "00001234568"
    second_row[1] = "Siti Aminah"
    path = workbook_factory([VALID_ROW, second_row])
    batch_id = ExcelImporter(database).import_file(
        path, "Sheet0", 2, Module.BPJS_KESEHATAN
    ).batch_id
    operations = database.list_operations(batch_id, Module.BPJS_KESEHATAN)

    make_runner(database, FakePeopleSoftAdapter({}), tmp_path).run(
        batch_id, operation_ids=[operations[0]["id"]]
    )
    assert database.list_operations(batch_id, Module.BPJS_KESEHATAN)[0]["status"] == "FAILED"

    adapter = FakePeopleSoftAdapter({NIK: EMPTY, "00001234568": EMPTY})
    summary = make_runner(database, adapter, tmp_path).run(batch_id, include_failed=True)
    refreshed = database.list_operations(batch_id, Module.BPJS_KESEHATAN)
    assert summary.success == 1
    assert refreshed[0]["status"] == "SUCCESS"
    assert refreshed[1]["status"] == "PENDING"
    assert refreshed[1]["attempt_count"] == 0

