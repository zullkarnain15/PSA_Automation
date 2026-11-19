from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from psa_automation.database import Database


class ReportExportService:
    def __init__(self, database: Database) -> None:
        self.database = database

    def export_batch(self, batch_id: int, folder: Path, now: datetime | None = None) -> Path:
        batch = self.database.get_batch(batch_id)
        if not batch:
            raise ValueError(f"Batch #{batch_id} tidak ditemukan.")
        rows = self.database.search_operations(batch_id=batch_id)
        timestamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
        folder.mkdir(parents=True, exist_ok=True)
        output = folder / f"PSA_Automation_Result_{timestamp}.xlsx"
        workbook = Workbook()
        summary = workbook.active
        summary.title = "Summary"
        headers = [
            "Batch ID", "Source File", "Imported At", "Module", "Total", "Success",
            "No Change", "Conflict", "Failed", "Validation Failed",
        ]
        summary.append(headers)
        modules = sorted({row["module"] for row in rows}) or [batch["selected_module"]]
        for module in modules:
            module_rows = [row for row in rows if row["module"] == module]
            counts = Counter(row["status"] for row in module_rows)
            summary.append([
                batch_id, batch["source_filename"], batch["imported_at"], module, len(module_rows),
                counts["SUCCESS"], counts["NO_CHANGE"], counts["CONFLICT"],
                counts["FAILED"] + counts["CANCELLED"], counts["VALIDATION_FAILED"],
            ])
        results = workbook.create_sheet("Results")
        result_headers = [
            "batch_id", "source_row", "nik", "nama", "module", "status",
            "attempt_count", "effective_date", "processed_at", "error_code", "error_message",
        ]
        results.append(result_headers)
        for row in rows:
            normalized = row["normalized_data"]
            results.append([
                row["batch_id"], row["source_row_number"], row.get("nik_value") or normalized.get("nik", ""), normalized.get("nama", ""),
                row["module"], row["status"], row["attempt_count"], normalized.get("effective_date", ""),
                row["finished_at"] or "", row["error_code"] or "", row["error_message"] or "",
            ])
        for sheet in (summary, results):
            for cell in sheet[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="071D49")
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            for column in sheet.columns:
                letter = column[0].column_letter
                sheet.column_dimensions[letter].width = min(42, max(12, max(len(str(cell.value or "")) for cell in column) + 2))
        workbook.save(output)
        return output

