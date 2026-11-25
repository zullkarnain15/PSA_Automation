from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from threading import Event
import time
from typing import Any, Callable

from psa_automation.database import Database
from psa_automation.peoplesoft.errors import AutomationError

from .pdf_engine import MAX_UPLOAD_BYTES


@dataclass(slots=True)
class UploadSummary:
    processed: int = 0
    success: int = 0
    failed: int = 0
    verify_required: int = 0
    warnings: int = 0
    stopped: bool = False


class DocumentUploadRunner:
    def __init__(self, database: Database, adapter: Any) -> None:
        self.database = database
        self.adapter = adapter

    def run(
        self,
        batch_id: int,
        *,
        pause_event: Event | None = None,
        stop_event: Event | None = None,
        progress: Callable[[int, str], None] | None = None,
    ) -> UploadSummary:
        queue = self.database.upload_queue(batch_id, {"READY"})
        summary = UploadSummary()
        if not queue:
            return summary
        batch = self.database.upload_batch(batch_id) or {}
        attachment_description = str(batch.get("attachment_description") or "").strip()
        self.adapter.navigate_to_employee_documents()
        current_nik = ""
        for index, part in enumerate(queue, start=1):
            while pause_event and pause_event.is_set() and not (stop_event and stop_event.is_set()):
                if stop_event:
                    stop_event.wait(0.2)
                else:
                    time.sleep(0.2)
            if stop_event and stop_event.is_set():
                summary.stopped = True
                break
            if progress:
                progress(int((index - 1) / len(queue) * 100), f"Upload {Path(part['archive_path']).name}")
            attempt = self.database.start_upload_part(part["id"])
            attachment_submitted = False
            description_warning = ""
            try:
                archive_path = Path(part["archive_path"])
                if not archive_path.is_file():
                    self.database.finish_upload_part(
                        part["id"], attempt, "FAILED", "UPLOAD_FILE_MISSING",
                        "File prepared tidak ditemukan; jalankan preparation kembali.",
                    )
                    summary.processed += 1
                    summary.failed += 1
                    continue
                actual_size = archive_path.stat().st_size
                if actual_size > MAX_UPLOAD_BYTES:
                    self.database.finish_upload_part(
                        part["id"], attempt, "FAILED", "UPLOAD_LIMIT_EXCEEDED",
                        f"Ukuran aktual {actual_size} byte melebihi batas upload "
                        f"PeopleSoft {MAX_UPLOAD_BYTES} byte.",
                    )
                    summary.processed += 1
                    summary.failed += 1
                    continue
                if current_nik != part["nik"]:
                    self.adapter.open_employee(part["nik"])
                    current_nik = part["nik"]
                self.adapter.upload_attachment(archive_path)
                attachment_submitted = True
                description_filled = False
                try:
                    fill_description = getattr(self.adapter, "fill_attachment_description", None)
                    description_filled = bool(
                        attachment_description
                        and callable(fill_description)
                        and fill_description(archive_path.name, attachment_description)
                    )
                except Exception:
                    description_filled = False
                if not description_filled:
                    description_warning = "Uploaded successfully, description not filled."
                verified = self.adapter.save_and_verify_attachment(archive_path.name)
                if not verified:
                    self.database.finish_upload_part(
                        part["id"], attempt, "VERIFY_REQUIRED", "SAVE_NOT_VERIFIED",
                        "Save selesai tetapi attachment belum dapat diverifikasi; jangan retry otomatis.",
                    )
                    summary.processed += 1
                    summary.verify_required += 1
                    break
                self.database.finish_upload_part(
                    part["id"], attempt, "SUCCESS",
                    "DESCRIPTION_NOT_FILLED" if description_warning else None,
                    description_warning or None,
                )
                summary.processed += 1
                summary.success += 1
                summary.warnings += int(bool(description_warning))
            except AutomationError as exc:
                uncertain = attachment_submitted or exc.error_code in {
                    "UPLOAD_RESULT_UNCERTAIN", "PEOPLESOFT_SAVE_ERROR", "BROWSER_DISCONNECTED",
                    "NAVIGATION_TIMEOUT", "SESSION_EXPIRED", "UPLOAD_TIMEOUT",
                    "TEMPORARY_CONNECTION_ERROR",
                }
                status = "VERIFY_REQUIRED" if uncertain else "FAILED"
                self.database.finish_upload_part(part["id"], attempt, status, exc.error_code, exc.user_message)
                summary.processed += 1
                if uncertain:
                    summary.verify_required += 1
                    break
                summary.failed += 1
                current_nik = ""
            except Exception as exc:
                status = "VERIFY_REQUIRED" if attachment_submitted else "FAILED"
                self.database.finish_upload_part(
                    part["id"], attempt, status, "UNEXPECTED_UPLOAD_ERROR", str(exc)
                )
                summary.processed += 1
                if attachment_submitted:
                    summary.verify_required += 1
                    break
                summary.failed += 1
                current_nik = ""
        if progress:
            progress(100, "Upload queue selesai.")
        return summary
