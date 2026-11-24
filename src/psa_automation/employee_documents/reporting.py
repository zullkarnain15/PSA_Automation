from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from psa_automation.database import Database


class UploadReportService:
    def __init__(self, database: Database) -> None:
        self.database = database

    def export(self, batch_id: int, folder: Path, status_filter: str = "") -> Path:
        batch = self.database.upload_batch(batch_id)
        if not batch:
            raise ValueError("Batch Upload Document tidak ditemukan.")
        rows = self.database.upload_queue(batch_id)
        if status_filter:
            rows = [row for row in rows if row["status"] == status_filter]
        folder.mkdir(parents=True, exist_ok=True)
        output = folder / f"PSA_Upload_Document_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
        workbook = Workbook()
        summary = workbook.active
        summary.title = "Summary"
        counts = Counter(row["status"] for row in rows)
        summary.append([
            "Batch ID", "Source Root", "Mode", "Attachment Description",
            "Total Parts", "Success", "Failed", "Pending",
        ])
        summary.append([
            batch_id, batch["source_root"], batch["processing_mode"],
            batch["attachment_description"], len(rows), counts["SUCCESS"],
            counts["FAILED"] + counts["VERIFY_REQUIRED"] + counts["NEEDS_REVIEW"],
            counts["READY"] + counts["PENDING"] + counts["UPLOADING"],
        ])
        detail = workbook.create_sheet("Upload Queue")
        detail.append([
            "Batch ID", "NIK", "Employee Name", "Source PDF Count", "Source Path",
            "Source Manifest", "Uploaded PDF Filename", "Part Number", "PDF Size", "Status",
            "Upload Timestamp", "Attempts", "Error Message",
        ])
        for row in rows:
            detail.append([
                batch_id, row["nik"], row["employee_name"], row["source_count"],
                row["source_path"], row["source_manifest_json"] or "",
                Path(row["archive_path"]).name, row["part_number"], row["file_size"],
                row["status"], row["uploaded_at"] or "", row["attempt_count"],
                row["error_message"] or "",
            ])
        issues = workbook.create_sheet("Issues")
        issues.append(["Batch ID", "Type", "NIK", "Employee Name", "Source Path", "Code", "Status", "Message"])
        for row in self.database.upload_scan_issues(batch_id):
            issues.append([
                batch_id, "SCAN", "", "", row["source_path"], row["issue_code"],
                "NEEDS_REVIEW", row["message"],
            ])
        for row in self.database.upload_document_issues(batch_id):
            issues.append([
                batch_id, "DOCUMENT", row["nik"], row["employee_name"], row["source_path"],
                row["error_code"] or "", row["status"], row["error_message"] or "",
            ])
        for sheet in (summary, detail, issues):
            for cell in sheet[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="071D49")
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            for column in sheet.columns:
                letter = column[0].column_letter
                sheet.column_dimensions[letter].width = min(
                    50, max(12, max(len(str(cell.value or "")) for cell in column) + 2)
                )
        workbook.save(output)
        return output
