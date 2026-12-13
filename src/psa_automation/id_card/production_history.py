from __future__ import annotations

import getpass
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from psa_automation.database import Database
from psa_automation.database.repository import utc_now


PRODUCTION_TYPES = ("BATCH", "MANUAL", "REPRINT")
BATCH_STATUSES = ("PROCESSING", "COMPLETED", "PARTIAL", "FAILED", "CANCELLED", "INTERRUPTED")
DETAIL_STATUSES = ("PENDING", "SUCCESS", "FAILED", "SKIPPED", "CANCELLED")


def file_sha256(path: Path | str) -> str:
    candidate = Path(path)
    if not candidate.is_file():
        return ""
    digest = hashlib.sha256()
    with candidate.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _iso_duration(started: str, finished: str) -> float:
    try:
        begin = datetime.fromisoformat(started)
        end = datetime.fromisoformat(finished)
        return max(0.0, (end - begin).total_seconds())
    except (TypeError, ValueError):
        return 0.0


class ProductionHistoryRepository:
    """SQLite persistence for ID card production batches and immutable details."""

    def __init__(self, database: Database, workspace_root: Path) -> None:
        self.database = database
        self.workspace_root = Path(workspace_root).resolve()
        self.snapshot_root = self.workspace_root / "data" / "id_card" / "production_snapshots"
        self.snapshot_root.mkdir(parents=True, exist_ok=True)
        self.database.migrate()

    def recover_interrupted(self) -> int:
        now = utc_now()
        with self.database.transaction() as connection:
            cursor = connection.execute(
                """UPDATE id_card_production_batches
                   SET status='INTERRUPTED', updated_at=?, notes=CASE
                       WHEN notes='' THEN 'Aplikasi tertutup saat produksi berjalan.'
                       ELSE notes || ' Aplikasi tertutup saat produksi berjalan.' END
                   WHERE status='PROCESSING'""",
                (now,),
            )
        return int(cursor.rowcount)

    def create_batch(
        self,
        *,
        template_id: int | None,
        template_name: str,
        production_type: str,
        total_employee: int,
        output_directory: Path,
        company: str = "",
        notes: str = "",
        original_production_reference: str | None = None,
        created_by: str | None = None,
    ) -> dict[str, Any]:
        if production_type not in PRODUCTION_TYPES:
            raise ValueError(f"Production type tidak dikenal: {production_type}")
        now = utc_now()
        user = created_by or getpass.getuser()
        with self.database.transaction() as connection:
            cursor = connection.execute(
                """INSERT INTO id_card_production_batches(
                    production_id, production_datetime, template_id, template_name,
                    template_version, production_type, company, total_employee,
                    output_directory, status, created_by, notes,
                    original_production_reference, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    f"PENDING-{now}-{id(self)}",
                    now,
                    template_id,
                    template_name,
                    "1",
                    production_type,
                    company,
                    int(total_employee),
                    str(output_directory),
                    "PROCESSING",
                    user,
                    notes,
                    original_production_reference,
                    now,
                    now,
                ),
            )
            batch_id = int(cursor.lastrowid)
            production_id = f"PRD-{datetime.now(timezone.utc):%Y%m}-{batch_id:04d}"
            connection.execute(
                "UPDATE id_card_production_batches SET production_id=? WHERE id=?",
                (production_id, batch_id),
            )
        return self.batch(batch_id) or {}

    def add_detail(
        self,
        batch_id: int,
        *,
        nik: str,
        employee_name: str = "",
        data: dict[str, Any] | None = None,
        photo_reference: str = "",
        output_file_path: str = "",
        status: str,
        error_message: str = "",
        pdf_page_number: int | None = None,
        card_position: str = "",
        original_production_reference: str | None = None,
        reprint_reason: str = "",
        snapshot: dict[str, Any] | None = None,
    ) -> int:
        if status not in DETAIL_STATUSES:
            raise ValueError(f"Detail status tidak dikenal: {status}")
        values = dict(data or {})
        company = str(values.get("company") or values.get("perusahaan") or "")
        branch = str(values.get("branch") or values.get("cabang") or "")
        department = str(values.get("department") or values.get("departemen") or values.get("divisi") or "")
        job_title = str(values.get("job_title") or values.get("jabatan") or values.get("position") or "")
        photo_path = str(photo_reference or values.get("photo_path") or "")
        captured = dict(snapshot or {})
        captured.setdefault("data", values)
        captured.setdefault("photo_reference", photo_path)
        captured.setdefault("photo_hash", file_sha256(photo_path))
        captured.setdefault("captured_at", utc_now())
        if captured.get("photo_hash") and Path(photo_path).is_file():
            photo_snapshot = self._copy_hashed_asset(Path(photo_path), str(captured["photo_hash"]), "photos")
            captured.setdefault("photo_snapshot_path", str(photo_snapshot))
        template_asset = Path(str(captured.get("template_asset") or ""))
        template_hash = str(captured.get("template_asset_hash") or file_sha256(template_asset))
        if template_hash and template_asset.is_file():
            template_snapshot = self._copy_hashed_asset(template_asset, template_hash, "templates")
            captured.setdefault("template_snapshot_path", str(template_snapshot))
        created = utc_now()
        with self.database.transaction() as connection:
            cursor = connection.execute(
                """INSERT INTO id_card_production_details(
                    batch_id, nik, employee_name, company, branch, department, job_title,
                    photo_reference, photo_hash, output_file_path, pdf_page_number,
                    card_position, status, error_message, production_timestamp,
                    original_production_reference, reprint_reason, snapshot_json, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    batch_id,
                    str(nik),
                    str(employee_name),
                    company,
                    branch,
                    department,
                    job_title,
                    photo_path,
                    str(captured.get("photo_hash") or ""),
                    str(output_file_path),
                    pdf_page_number,
                    card_position,
                    status,
                    str(error_message),
                    created,
                    original_production_reference,
                    str(reprint_reason),
                    json.dumps(captured, ensure_ascii=False, default=str, sort_keys=True),
                    created,
                ),
            )
        return int(cursor.lastrowid)

    def _copy_hashed_asset(self, source: Path, content_hash: str, category: str) -> Path:
        folder = self.snapshot_root / category
        folder.mkdir(parents=True, exist_ok=True)
        suffix = source.suffix.lower() or ".bin"
        target = folder / f"{content_hash}{suffix}"
        if not target.is_file():
            shutil.copy2(source, target)
        return target

    def finish_batch(self, batch_id: int, *, cancelled: bool = False) -> dict[str, Any]:
        finished = utc_now()
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT production_datetime, total_employee FROM id_card_production_batches WHERE id=?",
                (batch_id,),
            ).fetchone()
            if not row:
                raise ValueError(f"Production batch #{batch_id} tidak ditemukan.")
            counts = dict(connection.execute(
                "SELECT status, COUNT(*) AS count FROM id_card_production_details WHERE batch_id=? GROUP BY status",
                (batch_id,),
            ).fetchall())
            total = int(row["total_employee"])
            success = int(counts.get("SUCCESS", 0))
            failed = int(counts.get("FAILED", 0))
            skipped = int(counts.get("SKIPPED", 0))
            if cancelled:
                status = "CANCELLED"
            elif success == total and total > 0:
                status = "COMPLETED"
            elif success > 0:
                status = "PARTIAL"
            elif failed > 0:
                status = "FAILED"
            else:
                status = "PARTIAL"
            connection.execute(
                """UPDATE id_card_production_batches
                   SET total_success=?, total_failed=?, total_skipped=?, status=?,
                       duration_seconds=?, updated_at=? WHERE id=?""",
                (success, failed, skipped, status, _iso_duration(row["production_datetime"], finished), finished, batch_id),
            )
        return self.batch(batch_id) or {}

    def batch(self, batch_id: int) -> dict[str, Any] | None:
        with self.database.connect() as connection:
            row = connection.execute("SELECT * FROM id_card_production_batches WHERE id=?", (batch_id,)).fetchone()
        return dict(row) if row else None

    def detail(self, detail_id: int) -> dict[str, Any] | None:
        with self.database.connect() as connection:
            row = connection.execute(
                """SELECT d.*, b.production_id, b.template_name, b.production_type
                   FROM id_card_production_details d
                   JOIN id_card_production_batches b ON b.id=d.batch_id
                   WHERE d.id=?""",
                (detail_id,),
            ).fetchone()
        return dict(row) if row else None

    def record_label_export(
        self,
        batch_id: int,
        *,
        preset_name: str,
        output_path: Path,
        printer_name: str = "",
        offset_x_mm: float = 0.0,
        offset_y_mm: float = 0.0,
        start_position: int = 0,
        label_count: int,
        sheet_count: int,
        status: str = "EXPORTED",
    ) -> int:
        with self.database.transaction() as connection:
            cursor = connection.execute(
                """INSERT INTO id_card_label_exports(
                    batch_id, preset_name, output_path, printer_name, offset_x_mm,
                    offset_y_mm, start_position, label_count, sheet_count, status, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    batch_id, preset_name, str(output_path), printer_name,
                    float(offset_x_mm), float(offset_y_mm), int(start_position),
                    int(label_count), int(sheet_count), status, utc_now(),
                ),
            )
        return int(cursor.lastrowid)

    def label_exports(self, batch_id: int) -> list[dict[str, Any]]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM id_card_label_exports WHERE batch_id=? ORDER BY id DESC",
                (batch_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _filters(filters: dict[str, Any] | None) -> tuple[str, list[Any]]:
        values = filters or {}
        clauses = ["1=1"]
        params: list[Any] = []
        search = str(values.get("search", "")).strip()
        if search:
            clauses.append("(b.production_id LIKE ? OR b.template_name LIKE ? OR d.nik LIKE ? OR d.employee_name LIKE ?)")
            params.extend([f"%{search}%"] * 4)
        for key, column in (("company", "d.company"), ("branch", "d.branch"), ("template", "b.template_name"), ("production_type", "b.production_type"), ("status", "b.status")):
            value = str(values.get(key, "")).strip()
            if value:
                clauses.append(f"{column}=?")
                params.append(value)
        date_from = str(values.get("date_from", "")).strip()
        date_to = str(values.get("date_to", "")).strip()
        if date_from:
            clauses.append("b.production_datetime >= ?")
            params.append(date_from)
        if date_to:
            clauses.append("b.production_datetime < ?")
            params.append(date_to + "T23:59:59+00:00")
        return " AND ".join(clauses), params

    def list_batches(self, filters: dict[str, Any] | None = None, *, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        values = filters or {}
        clauses, params = self._filters(values)
        query = f"""SELECT b.* FROM id_card_production_batches b
                    WHERE EXISTS (SELECT 1 FROM id_card_production_details d WHERE d.batch_id=b.id AND {clauses})
                    ORDER BY b.production_datetime DESC LIMIT ? OFFSET ?"""
        with self.database.connect() as connection:
            rows = connection.execute(query, [*params, limit, offset]).fetchall()
        return [dict(row) for row in rows]

    def list_details(self, batch_id: int) -> list[dict[str, Any]]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM id_card_production_details WHERE batch_id=? ORDER BY id",
                (batch_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_employees(self, filters: dict[str, Any] | None = None, *, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        clauses, params = self._filters(filters)
        query = f"""SELECT d.company, d.nik, MAX(d.employee_name) AS employee_name,
                           MAX(d.branch) AS branch, MAX(d.department) AS department,
                           MAX(d.job_title) AS job_title, MAX(b.production_datetime) AS last_production_date,
                           SUM(CASE WHEN d.status='SUCCESS' THEN 1 ELSE 0 END) AS total_generated,
                           SUM(CASE WHEN b.production_type='REPRINT' AND d.status='SUCCESS' THEN 1 ELSE 0 END) AS total_reprint,
                           MAX(b.template_name) AS last_template,
                           MAX(d.status) AS last_status
                    FROM id_card_production_details d
                    JOIN id_card_production_batches b ON b.id=d.batch_id
                    WHERE {clauses}
                    GROUP BY d.company, d.nik
                    ORDER BY last_production_date DESC LIMIT ? OFFSET ?"""
        with self.database.connect() as connection:
            rows = connection.execute(query, [*params, limit, offset]).fetchall()
        return [dict(row) for row in rows]

    def employee_timeline(self, company: str, nik: str, *, limit: int = 500) -> list[dict[str, Any]]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """SELECT b.*, d.id AS detail_id, d.employee_name, d.branch, d.department,
                          d.job_title, d.output_file_path, d.status AS detail_status,
                          d.error_message, d.snapshot_json, d.reprint_reason
                   FROM id_card_production_details d
                   JOIN id_card_production_batches b ON b.id=d.batch_id
                   WHERE d.company=? AND d.nik=?
                   ORDER BY b.production_datetime DESC LIMIT ?""",
                (company, nik, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def duplicate_productions(self, keys: Iterable[tuple[str, str]]) -> list[dict[str, Any]]:
        pairs = list(keys)
        if not pairs:
            return []
        clauses = " OR ".join("(d.company=? AND d.nik=?)" for _ in pairs)
        params = [value for pair in pairs for value in pair]
        with self.database.connect() as connection:
            rows = connection.execute(
                f"""SELECT d.company, d.nik, d.employee_name, MAX(b.production_datetime) AS last_production_date,
                           MAX(b.template_name) AS last_template, COUNT(*) AS total_production
                    FROM id_card_production_details d
                    JOIN id_card_production_batches b ON b.id=d.batch_id
                    WHERE d.status='SUCCESS' AND ({clauses})
                    GROUP BY d.company, d.nik""",
                params,
            ).fetchall()
        return [dict(row) for row in rows]

    def summary(self, filters: dict[str, Any] | None = None) -> dict[str, int]:
        clauses, params = self._filters(filters)
        with self.database.connect() as connection:
            row = connection.execute(
                f"""SELECT COUNT(DISTINCT b.id) AS batches,
                           COALESCE(SUM(CASE WHEN d.status='SUCCESS' THEN 1 ELSE 0 END),0) AS generated,
                           COALESCE(SUM(CASE WHEN b.production_type='REPRINT' AND d.status='SUCCESS' THEN 1 ELSE 0 END),0) AS reprint,
                           COALESCE(SUM(CASE WHEN d.status='FAILED' THEN 1 ELSE 0 END),0) AS failed
                    FROM id_card_production_details d
                    JOIN id_card_production_batches b ON b.id=d.batch_id
                    WHERE {clauses}""",
                params,
            ).fetchone()
            month = connection.execute(
                """SELECT COUNT(*) FROM id_card_production_batches
                   WHERE production_datetime >= strftime('%Y-%m-01T00:00:00+00:00','now')""",
            ).fetchone()[0]
        return {"batches": int(row["batches"]), "generated": int(row["generated"]), "reprint": int(row["reprint"]), "failed": int(row["failed"]), "this_month": int(month)}

    def export_excel(self, output: Path, filters: dict[str, Any] | None = None) -> Path:
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        workbook = Workbook()
        summary = workbook.active
        summary.title = "Production Summary"
        stats = self.summary(filters)
        summary.append(["Metric", "Value"])
        for key, value in stats.items():
            summary.append([key, value])
        batch_sheet = workbook.create_sheet("Batch History")
        batch_headers = ["Production ID", "Date & Time", "Template", "Type", "Company", "Total", "Success", "Failed", "Skipped", "Status", "Duration", "Output Directory"]
        batch_sheet.append(batch_headers)
        for row in self.list_batches(filters, limit=100000):
            batch_sheet.append([row.get("production_id"), row.get("production_datetime"), row.get("template_name"), row.get("production_type"), row.get("company"), row.get("total_employee"), row.get("total_success"), row.get("total_failed"), row.get("total_skipped"), row.get("status"), row.get("duration_seconds"), row.get("output_directory")])
        employee_sheet = workbook.create_sheet("Employee Detail")
        employee_headers = ["Company", "NIK", "Employee Name", "Branch", "Department", "Job Title", "Last Production", "Total Generated", "Total Reprint", "Last Template", "Status"]
        employee_sheet.append(employee_headers)
        for row in self.list_employees(filters, limit=100000):
            employee_sheet.append([row.get(key) for key in ("company", "nik", "employee_name", "branch", "department", "job_title", "last_production_date", "total_generated", "total_reprint", "last_template", "last_status")])
        detail_sheet = workbook.create_sheet("Failed Records")
        detail_sheet.append(["Production ID", "NIK", "Employee Name", "Status", "Error", "Output File"])
        for batch in self.list_batches(filters, limit=100000):
            for detail in self.list_details(int(batch["id"])):
                if detail["status"] == "FAILED":
                    detail_sheet.append([batch["production_id"], detail["nik"], detail["employee_name"], detail["status"], detail["error_message"], detail["output_file_path"]])
        for sheet in workbook.worksheets:
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            for cell in sheet[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="071D49")
            for cell in sheet["B"]:
                if cell.row > 1:
                    cell.number_format = "@"
            for column in sheet.columns:
                letter = column[0].column_letter
                sheet.column_dimensions[letter].width = min(42, max(12, max(len(str(cell.value or "")) for cell in column) + 2))
        workbook.save(output)
        return output
