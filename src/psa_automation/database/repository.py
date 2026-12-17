from __future__ import annotations

import json
import os
import shutil
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

from psa_automation.models import Module, RowValidation

from .migrations import MIGRATIONS


class ClosingConnection(sqlite3.Connection):
    """SQLite connection whose context manager also releases the file handle."""

    def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> bool:
        try:
            return bool(super().__exit__(exc_type, exc_value, traceback))
        finally:
            self.close()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def local_date_range_utc_bounds(
    date_from: str = "",
    date_to: str = "",
) -> tuple[str | None, str | None]:
    """Convert inclusive local calendar dates to UTC [start, end) ISO bounds."""
    start_date = date.fromisoformat(date_from) if date_from else None
    end_date = date.fromisoformat(date_to) if date_to else None
    if start_date and end_date and start_date > end_date:
        raise ValueError("Tanggal Mulai tidak boleh lebih besar dari Tanggal Akhir.")
    # Thailand uses UTC+07:00 year-round and does not observe daylight saving time.
    local_zone = timezone(timedelta(hours=7), name="Asia/Bangkok")
    start = (
        datetime.combine(start_date, time.min, local_zone).astimezone(timezone.utc)
        if start_date else None
    )
    end = (
        datetime.combine(end_date + timedelta(days=1), time.min, local_zone).astimezone(timezone.utc)
        if end_date else None
    )
    return (
        start.isoformat(timespec="seconds") if start else None,
        end.isoformat(timespec="seconds") if end else None,
    )


class Database:
    def __init__(self, path: Path, busy_timeout_ms: int = 5000) -> None:
        self.path = path
        self.busy_timeout_ms = busy_timeout_ms

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(
            self.path,
            timeout=self.busy_timeout_ms / 1000,
            factory=ClosingConnection,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute(f"PRAGMA busy_timeout = {int(self.busy_timeout_ms)}")
        return connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def migrate(self) -> None:
        if self.path.exists():
            with sqlite3.connect(self.path) as source:
                has_schema = source.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='schema_version'"
                ).fetchone()
                applied = (
                    {int(row[0]) for row in source.execute("SELECT version FROM schema_version")}
                    if has_schema
                    else set()
                )
                if any(version not in applied for version, _ in MIGRATIONS):
                    backup = self.path.with_name(
                        self.path.name + datetime.now().strftime(".backup-%Y%m%d-%H%M%S-%f")
                    )
                    with sqlite3.connect(backup) as target:
                        source.backup(target)
        with self.transaction() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            versions = {row[0] for row in connection.execute("SELECT version FROM schema_version")}
            for version, sql in MIGRATIONS:
                if version not in versions:
                    connection.executescript(sql)
                    connection.execute(
                        "INSERT INTO schema_version(version, applied_at) VALUES (?, ?)", (version, utc_now())
                    )

    def create_batch(self, source_path: Path, source_sha256: str, sheet_name: str, header_row: int, module: Module) -> int:
        with self.transaction() as connection:
            cursor = connection.execute(
                """INSERT INTO import_batches(
                    source_path, source_filename, source_sha256, sheet_name, header_row,
                    selected_module, status, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'PROCESSING', ?)""",
                (str(source_path), source_path.name, source_sha256, sheet_name, header_row, module.value, utc_now()),
            )
            return int(cursor.lastrowid)

    def save_import(self, batch_id: int, rows: list[RowValidation], module: Module) -> None:
        modules = [Module.BPJS_KESEHATAN, Module.BPJS_DATA_IDN] if module == Module.BOTH else [module]
        valid_count = sum(row.is_valid for row in rows)
        with self.transaction() as connection:
            for row in rows:
                raw_safe = {key: value for key, value in row.raw_data.items() if not key.startswith("__")}
                cursor = connection.execute(
                    """INSERT INTO import_rows(
                        batch_id, source_row_number, nik_masked, nik_value, raw_data_json,
                        normalized_data_json, validation_result_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        batch_id, row.source_row_number, row.nik_masked,
                        row.normalized_data.get("nik"), json.dumps(raw_safe, default=str),
                        json.dumps(row.normalized_data, default=str), json.dumps(row.module_results), utc_now(),
                    ),
                )
                import_row_id = int(cursor.lastrowid)
                for current_module in modules:
                    result = row.module_results[current_module.value]
                    status = "PENDING" if result["valid"] else "VALIDATION_FAILED"
                    message = "; ".join(result["errors"]) or None
                    connection.execute(
                        """INSERT INTO operations(
                            batch_id, import_row_id, module, status, error_code, error_message
                        ) VALUES (?, ?, ?, ?, ?, ?)""",
                        (batch_id, import_row_id, current_module.value, status,
                         None if result["valid"] else "VALIDATION_ERROR", message),
                    )
            total = len(rows)
            connection.execute(
                """UPDATE import_batches SET total_rows=?, valid_rows=?, invalid_rows=?, status=? WHERE id=?""",
                (total, valid_count, total - valid_count, "IMPORTED" if total else "VALIDATION_FAILED", batch_id),
            )

    def fail_batch(self, batch_id: int) -> None:
        with self.transaction() as connection:
            connection.execute("UPDATE import_batches SET status='VALIDATION_FAILED' WHERE id=?", (batch_id,))

    def dashboard_stats(self) -> dict[str, int]:
        stats = {key: 0 for key in ("TOTAL DATA", "MENUNGGU", "DIPROSES", "BERHASIL", "GAGAL", "VALIDATION FAILED")}
        with self.connect() as connection:
            stats["TOTAL DATA"] = int(connection.execute("SELECT COUNT(*) FROM import_rows").fetchone()[0])
            counts = dict(connection.execute("SELECT status, COUNT(*) FROM operations GROUP BY status").fetchall())
        stats["MENUNGGU"] = counts.get("PENDING", 0)
        stats["DIPROSES"] = counts.get("PROCESSING", 0)
        stats["BERHASIL"] = counts.get("SUCCESS", 0) + counts.get("NO_CHANGE", 0)
        stats["GAGAL"] = counts.get("FAILED", 0) + counts.get("CONFLICT", 0) + counts.get("CANCELLED", 0)
        stats["VALIDATION FAILED"] = counts.get("VALIDATION_FAILED", 0)
        return stats

    def list_batches(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM import_batches ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def get_batch(self, batch_id: int) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute("SELECT * FROM import_batches WHERE id=?", (batch_id,)).fetchone()
        return dict(row) if row else None

    def batch_rows(self, batch_id: int, module: Module | None = None, limit: int = 500) -> list[dict[str, Any]]:
        query = """SELECT r.id, r.source_row_number, r.nik_masked, r.nik_value, r.normalized_data_json,
                          o.id AS operation_id, o.module, o.status, o.attempt_count,
                          o.error_code, o.error_message, o.screenshot_path
                   FROM import_rows r JOIN operations o ON o.import_row_id=r.id
                   WHERE r.batch_id=?"""
        params: list[Any] = [batch_id]
        if module and module != Module.BOTH:
            query += " AND o.module=?"
            params.append(module.value)
        query += " ORDER BY r.source_row_number, o.module LIMIT ?"
        params.append(limit)
        with self.connect() as connection:
            rows = connection.execute(query, params).fetchall()
        results = []
        for row in rows:
            item = dict(row)
            item["normalized_data"] = json.loads(item.pop("normalized_data_json"))
            results.append(item)
        return results

    def latest_batch(self) -> dict[str, Any] | None:
        rows = self.list_batches(limit=1)
        return rows[0] if rows else None

    def recover_interrupted_operations(self) -> int:
        """Convert abandoned PROCESSING rows into a safe, retryable failure state."""
        with self.transaction() as connection:
            cursor = connection.execute(
                """UPDATE operations
                   SET status='FAILED', finished_at=?, error_code='INTERRUPTED_PREVIOUS_RUN',
                       error_message='Proses sebelumnya terhenti sebelum selesai.', session_recovered=1
                   WHERE status='PROCESSING'""",
                (utc_now(),),
            )
            return int(cursor.rowcount)

    def operation_stats(self, batch_id: int, module: Module) -> dict[str, int]:
        keys = (
            "TOTAL DATA", "PENDING", "PROCESSING", "SUCCESS", "NO CHANGE",
            "CONFLICT", "FAILED", "VALIDATION FAILED",
        )
        stats = {key: 0 for key in keys}
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT status, COUNT(*) FROM operations WHERE batch_id=? AND module=? GROUP BY status",
                (batch_id, module.value),
            ).fetchall()
        counts = dict(rows)
        stats["TOTAL DATA"] = sum(counts.values())
        for key in keys[1:]:
            stats[key] = counts.get(key.replace(" ", "_"), 0)
        stats["FAILED"] += counts.get("CANCELLED", 0)
        return stats

    def list_operations(
        self,
        batch_id: int,
        module: Module,
        statuses: set[str] | None = None,
        operation_ids: list[int] | None = None,
    ) -> list[dict[str, Any]]:
        query = """SELECT o.*, r.source_row_number, r.nik_masked, r.nik_value,
                          r.normalized_data_json
                   FROM operations o JOIN import_rows r ON r.id=o.import_row_id
                   WHERE o.batch_id=? AND o.module=?"""
        params: list[Any] = [batch_id, module.value]
        if statuses:
            placeholders = ",".join("?" for _ in statuses)
            query += f" AND o.status IN ({placeholders})"
            params.extend(sorted(statuses))
        if operation_ids:
            placeholders = ",".join("?" for _ in operation_ids)
            query += f" AND o.id IN ({placeholders})"
            params.extend(operation_ids)
        query += " ORDER BY r.source_row_number"
        with self.connect() as connection:
            rows = connection.execute(query, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["normalized_data"] = json.loads(item.pop("normalized_data_json"))
            result.append(item)
        return result

    def start_operation(self, operation_id: int) -> int:
        now = utc_now()
        with self.transaction() as connection:
            row = connection.execute(
                "SELECT attempt_count FROM operations WHERE id=?", (operation_id,)
            ).fetchone()
            if not row:
                raise ValueError(f"Operation #{operation_id} tidak ditemukan.")
            attempt = int(row[0]) + 1
            connection.execute(
                """UPDATE operations SET status='PROCESSING', attempt_count=?, started_at=?,
                   finished_at=NULL, error_code=NULL, error_message=NULL WHERE id=?""",
                (attempt, now, operation_id),
            )
            connection.execute(
                """INSERT INTO operation_attempts(
                    operation_id, attempt_number, status, started_at, created_at
                ) VALUES (?, ?, 'PROCESSING', ?, ?)""",
                (operation_id, attempt, now, now),
            )
            return attempt

    def finish_operation(
        self,
        operation_id: int,
        attempt: int,
        status: str,
        *,
        error_code: str | None = None,
        error_message: str | None = None,
        existing_values: dict[str, Any] | None = None,
        applied_values: dict[str, Any] | None = None,
        verification_values: dict[str, Any] | None = None,
        screenshot_path: str | None = None,
    ) -> None:
        now = utc_now()
        encoded = lambda value: json.dumps(value, default=str) if value is not None else None
        with self.transaction() as connection:
            connection.execute(
                """UPDATE operations SET status=?, finished_at=?, error_code=?, error_message=?,
                   existing_values_json=?, applied_values_json=?, verification_values_json=?, screenshot_path=?
                   , cancelled_at=? WHERE id=?""",
                (
                    status, now, error_code, error_message, encoded(existing_values), encoded(applied_values),
                    encoded(verification_values), screenshot_path, now if status == "CANCELLED" else None, operation_id,
                ),
            )
            connection.execute(
                """UPDATE operation_attempts SET status=?, finished_at=?, error_code=?,
                   error_message=?, screenshot_path=? WHERE operation_id=? AND attempt_number=?""",
                (status, now, error_code, error_message, screenshot_path, operation_id, attempt),
            )

    def replace_field_audit(self, operation_id: int, audits: list[dict[str, Any]]) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM field_audit WHERE operation_id=?", (operation_id,))
            for audit in audits:
                connection.execute(
                    """INSERT INTO field_audit(
                        operation_id, field_name, source_value, existing_value, applied_value,
                        verification_value, result, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        operation_id, audit["field_name"], audit.get("source_value"),
                        audit.get("existing_value"), audit.get("applied_value"),
                        audit.get("verification_value"), audit.get("result"), utc_now(),
                    ),
                )

    def field_audits(self, operation_id: int) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM field_audit WHERE operation_id=? ORDER BY id", (operation_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def reset_failed_operations(
        self,
        batch_id: int,
        module: Module,
        operation_ids: list[int] | None = None,
    ) -> int:
        query = """UPDATE operations SET status='PENDING', error_code=NULL, error_message=NULL
                   WHERE batch_id=? AND module=? AND status IN ('FAILED','CANCELLED')"""
        params: list[Any] = [batch_id, module.value]
        if operation_ids is not None:
            if not operation_ids:
                return 0
            placeholders = ",".join("?" for _ in operation_ids)
            query += f" AND id IN ({placeholders})"
            params.extend(operation_ids)
        with self.transaction() as connection:
            cursor = connection.execute(query, params)
            return int(cursor.rowcount)

    def search_operations(
        self,
        *,
        date_text: str = "",
        date_from: str = "",
        date_to: str = "",
        batch_id: int | None = None,
        module: str = "",
        status: str = "",
        nik_masked: str = "",
        limit: int | None = 1000,
    ) -> list[dict[str, Any]]:
        query = """SELECT o.*, b.source_filename, b.imported_at, r.source_row_number,
                          r.nik_masked, r.nik_value, r.normalized_data_json
                   FROM operations o
                   JOIN import_batches b ON b.id=o.batch_id
                   JOIN import_rows r ON r.id=o.import_row_id
                   WHERE 1=1"""
        params: list[Any] = []
        if date_text:
            query += " AND substr(b.imported_at,1,10)=?"
            params.append(date_text)
        else:
            start_utc, end_utc = local_date_range_utc_bounds(date_from, date_to)
            if start_utc:
                query += " AND b.imported_at>=?"
                params.append(start_utc)
            if end_utc:
                query += " AND b.imported_at<?"
                params.append(end_utc)
        if batch_id is not None:
            query += " AND b.id=?"
            params.append(batch_id)
        if module:
            query += " AND o.module=?"
            params.append(module)
        if status:
            query += " AND o.status=?"
            params.append(status)
        if nik_masked:
            query += " AND (r.nik_value LIKE ? OR r.nik_masked LIKE ?)"
            params.extend((f"%{nik_masked}%", f"%{nik_masked}%"))
        query += " ORDER BY o.id DESC"
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)
        with self.connect() as connection:
            rows = connection.execute(query, params).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["normalized_data"] = json.loads(item.pop("normalized_data_json"))
            result.append(item)
        return result

    def operation_detail(self, operation_id: int) -> dict[str, Any] | None:
        query = """SELECT o.*, b.source_filename, b.imported_at, r.source_row_number,
                          r.nik_masked, r.nik_value, r.normalized_data_json
                   FROM operations o
                   JOIN import_batches b ON b.id=o.batch_id
                   JOIN import_rows r ON r.id=o.import_row_id
                   WHERE o.id=?"""
        with self.connect() as connection:
            row = connection.execute(query, (operation_id,)).fetchone()
        if not row:
            return None
        detail = dict(row)
        detail["normalized_data"] = json.loads(detail.pop("normalized_data_json"))
        for key in ("existing_values_json", "applied_values_json", "verification_values_json"):
            raw = detail.get(key)
            detail[key.removesuffix("_json")] = json.loads(raw) if raw else {}
        detail["field_audit"] = self.field_audits(operation_id)
        with self.connect() as connection:
            attempts = connection.execute(
                "SELECT * FROM operation_attempts WHERE operation_id=? ORDER BY attempt_number", (operation_id,)
            ).fetchall()
        detail["attempt_history"] = [dict(row) for row in attempts]
        return detail

    def search_history(
        self,
        *,
        date_text: str = "",
        date_from: str = "",
        date_to: str = "",
        module: str = "",
        status: str = "",
        nik_masked: str = "",
        limit: int | None = 1000,
    ) -> list[dict[str, Any]]:
        """Return BPJS and Upload Document activity in one normalized history feed."""
        rows: list[dict[str, Any]] = []
        start_utc, end_utc = (
            (None, None)
            if date_text else local_date_range_utc_bounds(date_from, date_to)
        )
        if module != "UPLOAD_DOCUMENT":
            bpjs = self.search_operations(
                date_text=date_text,
                date_from=date_from,
                date_to=date_to,
                module=module,
                status=status,
                nik_masked=nik_masked,
                limit=limit,
            )
            for item in bpjs:
                item.update({
                    "history_key": f"BPJS:{item['id']}",
                    "display_id": f"OP-{item['id']}",
                    "record_type": "BPJS",
                    "employee_name": item["normalized_data"].get("nama", "-"),
                    "nik_display": item.get("nik_value") or item["normalized_data"].get("nik", "-"),
                    "row_or_part": item["source_row_number"],
                    "sort_at": item["started_at"] or item["imported_at"],
                })
                rows.append(item)

        if module in ("", "UPLOAD_DOCUMENT"):
            query = """SELECT p.*, d.batch_id, d.employee_name, d.source_path,
                              b.created_at AS batch_created_at,
                              a.started_at, a.finished_at
                       FROM document_parts p
                       JOIN employee_documents d ON d.id=p.document_id
                       JOIN upload_batches b ON b.id=d.batch_id
                       LEFT JOIN upload_attempts a ON a.part_id=p.id
                            AND a.attempt_number=p.attempt_count
                       WHERE 1=1"""
            params: list[Any] = []
            if date_text:
                query += " AND substr(b.created_at,1,10)=?"
                params.append(date_text)
            else:
                if start_utc:
                    query += " AND b.created_at>=?"
                    params.append(start_utc)
                if end_utc:
                    query += " AND b.created_at<?"
                    params.append(end_utc)
            if status:
                query += " AND p.status=?"
                params.append(status)
            query += " ORDER BY p.id DESC"
            if limit is not None:
                query += " LIMIT ?"
                params.append(limit)
            with self.connect() as connection:
                parts = [dict(row) for row in connection.execute(query, params).fetchall()]
            for item in parts:
                if nik_masked and nik_masked.casefold() not in item["nik"].casefold():
                    continue
                rows.append({
                    **item,
                    "history_key": f"UPLOAD_PART:{item['id']}",
                    "display_id": f"UP-{item['id']}",
                    "record_type": "UPLOAD_PART",
                    "source_filename": Path(item["source_path"]).name,
                    "row_or_part": item["part_number"],
                    "nik_display": item["nik"],
                    "module": "UPLOAD_DOCUMENT",
                    "screenshot_path": None,
                    "sort_at": item["started_at"] or item["batch_created_at"],
                })

            issue_query = """SELECT d.*, b.created_at AS batch_created_at
                             FROM employee_documents d
                             JOIN upload_batches b ON b.id=d.batch_id
                             WHERE d.status IN ('NEEDS_REVIEW','FAILED','VERIFY_REQUIRED')
                               AND NOT EXISTS (
                                   SELECT 1 FROM document_parts p WHERE p.document_id=d.id
                               )"""
            issue_params: list[Any] = []
            if date_text:
                issue_query += " AND substr(b.created_at,1,10)=?"
                issue_params.append(date_text)
            else:
                if start_utc:
                    issue_query += " AND b.created_at>=?"
                    issue_params.append(start_utc)
                if end_utc:
                    issue_query += " AND b.created_at<?"
                    issue_params.append(end_utc)
            if status:
                issue_query += " AND d.status=?"
                issue_params.append(status)
            with self.connect() as connection:
                document_issues = [
                    dict(row) for row in connection.execute(issue_query, issue_params).fetchall()
                ]
            for item in document_issues:
                if nik_masked and nik_masked.casefold() not in item["nik"].casefold():
                    continue
                rows.append({
                    **item,
                    "history_key": f"UPLOAD_DOCUMENT_ISSUE:{item['id']}",
                    "display_id": f"UD-{item['id']}",
                    "record_type": "UPLOAD_DOCUMENT_ISSUE",
                    "source_filename": Path(item["source_path"]).name,
                    "row_or_part": "-",
                    "nik_display": item["nik"],
                    "module": "UPLOAD_DOCUMENT",
                    "attempt_count": 0,
                    "started_at": item["created_at"],
                    "finished_at": item["updated_at"],
                    "screenshot_path": None,
                    "sort_at": item["created_at"],
                })

            scan_query = """SELECT s.*, b.created_at AS batch_created_at
                            FROM upload_scan_issues s
                            JOIN upload_batches b ON b.id=s.batch_id WHERE 1=1"""
            scan_params: list[Any] = []
            if date_text:
                scan_query += " AND substr(b.created_at,1,10)=?"
                scan_params.append(date_text)
            else:
                if start_utc:
                    scan_query += " AND b.created_at>=?"
                    scan_params.append(start_utc)
                if end_utc:
                    scan_query += " AND b.created_at<?"
                    scan_params.append(end_utc)
            if status and status != "NEEDS_REVIEW":
                scan_query += " AND 1=0"
            with self.connect() as connection:
                scan_issues = [dict(row) for row in connection.execute(scan_query, scan_params).fetchall()]
            if not nik_masked:
                for item in scan_issues:
                    rows.append({
                        **item,
                        "history_key": f"UPLOAD_SCAN_ISSUE:{item['id']}",
                        "display_id": f"US-{item['id']}",
                        "record_type": "UPLOAD_SCAN_ISSUE",
                        "source_filename": Path(item["source_path"]).name,
                        "row_or_part": "-",
                        "nik_display": "-",
                        "employee_name": "-",
                        "module": "UPLOAD_DOCUMENT",
                        "status": "NEEDS_REVIEW",
                        "attempt_count": 0,
                        "started_at": item["created_at"],
                        "finished_at": item["created_at"],
                        "error_code": item["issue_code"],
                        "error_message": item["message"],
                        "screenshot_path": None,
                        "sort_at": item["created_at"],
                    })

        rows.sort(key=lambda item: (item.get("sort_at") or "", item["history_key"]), reverse=True)
        return rows if limit is None else rows[:limit]

    def upload_history_detail(self, record_type: str, record_id: int) -> dict[str, Any] | None:
        with self.connect() as connection:
            if record_type == "UPLOAD_PART":
                row = connection.execute(
                    """SELECT p.*, d.batch_id, d.employee_name, d.source_path, d.source_sha256,
                              d.source_size, b.source_root, b.archive_root, b.processing_mode
                       FROM document_parts p
                       JOIN employee_documents d ON d.id=p.document_id
                       JOIN upload_batches b ON b.id=d.batch_id WHERE p.id=?""",
                    (record_id,),
                ).fetchone()
                if not row:
                    return None
                detail = dict(row)
                attempts = connection.execute(
                    "SELECT * FROM upload_attempts WHERE part_id=? ORDER BY attempt_number",
                    (record_id,),
                ).fetchall()
                detail["attempt_history"] = [dict(attempt) for attempt in attempts]
                return detail
            table = "employee_documents" if record_type == "UPLOAD_DOCUMENT_ISSUE" else "upload_scan_issues"
            if record_type not in {"UPLOAD_DOCUMENT_ISSUE", "UPLOAD_SCAN_ISSUE"}:
                return None
            row = connection.execute(f"SELECT * FROM {table} WHERE id=?", (record_id,)).fetchone()
            if not row:
                return None
            detail = dict(row)
            detail["attempt_history"] = []
            return detail

    def full_dashboard_stats(self) -> dict[str, int]:
        labels = ("TOTAL DATA", "PENDING", "PROCESSING", "SUCCESS", "NO CHANGE", "CONFLICT", "FAILED", "VALIDATION FAILED")
        stats = {label: 0 for label in labels}
        with self.connect() as connection:
            stats["TOTAL DATA"] = int(connection.execute("SELECT COUNT(*) FROM operations").fetchone()[0])
            counts = dict(connection.execute("SELECT status, COUNT(*) FROM operations GROUP BY status").fetchall())
        for label in labels[1:]:
            stats[label] = counts.get(label.replace(" ", "_"), 0)
        stats["FAILED"] += counts.get("CANCELLED", 0)
        return stats

    def module_progress(self) -> dict[str, dict[str, int]]:
        result: dict[str, dict[str, int]] = {}
        with self.connect() as connection:
            for module in (Module.BPJS_KESEHATAN.value, Module.BPJS_DATA_IDN.value):
                rows = connection.execute(
                    "SELECT status, COUNT(*) FROM operations WHERE module=? GROUP BY status", (module,)
                ).fetchall()
                counts = dict(rows)
                result[module] = {
                    "total": sum(counts.values()),
                    "complete": counts.get("SUCCESS", 0) + counts.get("NO_CHANGE", 0),
                    "pending": counts.get("PENDING", 0),
                    "failed": (
                        counts.get("FAILED", 0) + counts.get("CONFLICT", 0)
                        + counts.get("CANCELLED", 0) + counts.get("VALIDATION_FAILED", 0)
                    ),
                }
        return result

    def batch_progress(self, batch_id: int) -> tuple[int, int]:
        terminal = (
            "SUCCESS", "NO_CHANGE", "CONFLICT", "FAILED", "CANCELLED",
            "VALIDATION_FAILED",
        )
        placeholders = ",".join("?" for _ in terminal)
        with self.connect() as connection:
            total = int(connection.execute(
                "SELECT COUNT(*) FROM operations WHERE batch_id=?", (batch_id,)
            ).fetchone()[0])
            complete = int(connection.execute(
                f"SELECT COUNT(*) FROM operations WHERE batch_id=? AND status IN ({placeholders})",
                (batch_id, *terminal),
            ).fetchone()[0])
        return complete, total

    # Upload Employee Document queue
    def create_upload_batch(
        self,
        source_root: Path,
        archive_root: Path,
        mode: str,
        protect_pdf: bool = False,
        password_mode: str | None = None,
        attachment_description: str = "",
    ) -> int:
        resolved_password_mode = password_mode or ("NIK" if protect_pdf else "NONE")
        if resolved_password_mode not in {"NONE", "NIK", "CUSTOM"}:
            raise ValueError("Mode password PDF tidak valid.")
        now = utc_now()
        with self.transaction() as connection:
            cursor = connection.execute(
                """INSERT INTO upload_batches(
                       source_root, archive_root, processing_mode, protect_pdf, password_mode,
                       attachment_description, status, created_at, updated_at
                   ) VALUES (?, ?, ?, ?, ?, ?, 'PREPARING', ?, ?)""",
                (
                    str(source_root), str(archive_root), mode, int(protect_pdf),
                    resolved_password_mode, attachment_description, now, now,
                ),
            )
            return int(cursor.lastrowid)

    def upload_batch(self, batch_id: int) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute("SELECT * FROM upload_batches WHERE id=?", (batch_id,)).fetchone()
        return dict(row) if row else None

    def latest_upload_batch(self) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute("SELECT * FROM upload_batches ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    def finish_upload_preparation(self, batch_id: int, status: str = "READY") -> None:
        now = utc_now()
        with self.transaction() as connection:
            counts = connection.execute(
                """SELECT COUNT(DISTINCT nik), COALESCE(SUM(source_count), 0),
                          COALESCE((SELECT COUNT(*) FROM document_parts p
                                    JOIN employee_documents d ON d.id=p.document_id WHERE d.batch_id=?), 0)
                   FROM employee_documents WHERE batch_id=?""",
                (batch_id, batch_id),
            ).fetchone()
            issue_count = int(connection.execute(
                """SELECT
                    (SELECT COUNT(*) FROM upload_scan_issues WHERE batch_id=?) +
                    (SELECT COUNT(*) FROM employee_documents
                     WHERE batch_id=? AND status IN ('NEEDS_REVIEW','FAILED'))""",
                (batch_id, batch_id),
            ).fetchone()[0])
            if status == "READY" and issue_count:
                status = "READY_WITH_ISSUES"
            connection.execute(
                """UPDATE upload_batches SET status=?, total_employees=?, total_sources=?,
                   total_parts=?, updated_at=? WHERE id=?""",
                (status, int(counts[0]), int(counts[1]), int(counts[2]), now, batch_id),
            )

    def save_upload_scan_issues(self, batch_id: int, issues: Any) -> None:
        now = utc_now()
        with self.transaction() as connection:
            connection.executemany(
                """INSERT INTO upload_scan_issues(
                    batch_id, issue_code, source_path, message, created_at
                ) VALUES (?, ?, ?, ?, ?)""",
                [
                    (batch_id, issue.code, str(issue.path), issue.message, now)
                    for issue in issues
                ],
            )

    def upload_scan_issues(self, batch_id: int) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM upload_scan_issues WHERE batch_id=? ORDER BY id",
                (batch_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def upload_document_issues(self, batch_id: int) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT nik, employee_name, source_path, status, error_code, error_message
                   FROM employee_documents
                   WHERE batch_id=? AND status IN ('NEEDS_REVIEW','FAILED','VERIFY_REQUIRED')
                   ORDER BY id""",
                (batch_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def add_upload_document_issue(
        self, batch_id: int, source: Any, status: str, error_code: str, error_message: str
    ) -> int:
        now = utc_now()
        with self.transaction() as connection:
            cursor = connection.execute(
                """INSERT INTO employee_documents(
                    batch_id, nik, employee_name, employee_folder, source_path, source_sha256,
                    source_size, source_count, source_manifest_json, status, error_code,
                    error_message, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    batch_id, source.nik, source.employee_name, str(source.employee_folder),
                    str(source.source_path), source.sha256, source.size_bytes,
                    int(getattr(source, "source_count", 1)),
                    getattr(source, "source_manifest_json", None), status, error_code,
                    error_message, now, now,
                ),
            )
            return int(cursor.lastrowid)

    def find_reusable_upload_document(
        self,
        source_path: Path,
        source_sha256: str,
        protect_pdf: bool = False,
        password_mode: str | None = None,
    ) -> dict[str, Any] | None:
        resolved_password_mode = password_mode or ("NIK" if protect_pdf else "NONE")
        with self.connect() as connection:
            row = connection.execute(
                """SELECT d.* FROM employee_documents d
                   JOIN upload_batches b ON b.id=d.batch_id
                   WHERE d.source_path=? AND d.source_sha256=?
                     AND d.status IN ('READY','SUCCESS')
                     AND b.protect_pdf=? AND b.password_mode=?
                   ORDER BY d.id DESC LIMIT 1""",
                (
                    str(source_path), source_sha256, int(protect_pdf),
                    resolved_password_mode,
                ),
            ).fetchone()
            if not row:
                return None
            item = dict(row)
            parts = [dict(part) for part in connection.execute(
                "SELECT * FROM document_parts WHERE document_id=? ORDER BY part_number", (item["id"],)
            ).fetchall()]
        if not parts or any(not Path(part["archive_path"]).is_file() for part in parts):
            return None
        item["parts"] = parts
        return item

    def clone_reusable_upload_document(self, batch_id: int, source: Any, reusable: dict[str, Any]) -> int:
        now = utc_now()
        with self.transaction() as connection:
            cursor = connection.execute(
                """INSERT INTO employee_documents(
                    batch_id, nik, employee_name, employee_folder, source_path, source_sha256,
                    source_size, source_count, source_manifest_json, status,
                    reused_from_document_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    batch_id, source.nik, source.employee_name, str(source.employee_folder),
                    str(source.source_path), source.sha256, source.size_bytes,
                    int(getattr(source, "source_count", 1)),
                    getattr(source, "source_manifest_json", None),
                    "SUCCESS" if all(part["status"] == "SUCCESS" for part in reusable["parts"]) else "READY",
                    reusable["id"], now, now,
                ),
            )
            document_id = int(cursor.lastrowid)
            for part in reusable["parts"]:
                status = "SUCCESS" if part["status"] == "SUCCESS" else "READY"
                connection.execute(
                    """INSERT INTO document_parts(
                        document_id, nik, part_number, archive_path, file_size, page_from, page_to,
                        status, attempt_count, uploaded_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        document_id, source.nik, part["part_number"], part["archive_path"],
                        part["file_size"], part["page_from"], part["page_to"], status,
                        part["attempt_count"] if status == "SUCCESS" else 0,
                        part["uploaded_at"] if status == "SUCCESS" else None, now, now,
                    ),
                )
            return document_id

    def archive_prepared_upload_document(
        self,
        batch_id: int,
        source: Any,
        prepared_parts: Any,
        archive_folder: Path,
        *,
        part_status: str = "READY",
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> int:
        archive_folder.mkdir(parents=True, exist_ok=True)
        created_files: list[Path] = []
        temporary_files: list[Path] = []
        now = utc_now()
        try:
            with self.transaction() as connection:
                cursor = connection.execute(
                    """INSERT INTO employee_documents(
                        batch_id, nik, employee_name, employee_folder, source_path, source_sha256,
                        source_size, source_count, source_manifest_json, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PREPARING', ?, ?)""",
                    (
                        batch_id, source.nik, source.employee_name, str(source.employee_folder),
                        str(source.source_path), source.sha256, source.size_bytes,
                        int(getattr(source, "source_count", 1)),
                        getattr(source, "source_manifest_json", None), now, now,
                    ),
                )
                document_id = int(cursor.lastrowid)
                part_number = int(connection.execute(
                    "SELECT COALESCE(MAX(part_number), 0) FROM document_parts WHERE nik=?",
                    (source.nik,),
                ).fetchone()[0])
                for part in prepared_parts:
                    while True:
                        part_number += 1
                        target = archive_folder / f"{source.nik}_{part_number:03d}.pdf"
                        if target.exists():
                            continue
                        temporary = archive_folder / f".{target.name}.{uuid.uuid4().hex}.tmp"
                        temporary_files.append(temporary)
                        shutil.copyfile(part.path, temporary)
                        try:
                            # Hard-link publish is atomic and fails rather than overwriting
                            # if another process creates the same target concurrently.
                            os.link(temporary, target)
                        except FileExistsError:
                            temporary.unlink(missing_ok=True)
                            temporary_files.remove(temporary)
                            continue
                        temporary.unlink()
                        temporary_files.remove(temporary)
                        break
                    created_files.append(target)
                    connection.execute(
                        """INSERT INTO document_parts(
                            document_id, nik, part_number, archive_path, file_size, page_from,
                            page_to, status, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            document_id, source.nik, part_number, str(target), target.stat().st_size,
                            part.page_from, part.page_to, part_status, now, now,
                        ),
                    )
                connection.execute(
                    """UPDATE employee_documents
                       SET status=?, error_code=?, error_message=?, updated_at=? WHERE id=?""",
                    (part_status, error_code, error_message, now, document_id),
                )
                return document_id
        except Exception:
            for path in temporary_files:
                path.unlink(missing_ok=True)
            for path in created_files:
                path.unlink(missing_ok=True)
            raise

    def upload_queue(self, batch_id: int, statuses: set[str] | None = None) -> list[dict[str, Any]]:
        query = """SELECT p.*, d.batch_id, d.employee_name, d.source_path, d.source_sha256,
                          d.source_count, d.source_manifest_json
                   FROM document_parts p JOIN employee_documents d ON d.id=p.document_id
                   WHERE d.batch_id=?"""
        params: list[Any] = [batch_id]
        if statuses:
            placeholders = ",".join("?" for _ in statuses)
            query += f" AND p.status IN ({placeholders})"
            params.extend(sorted(statuses))
        query += " ORDER BY p.nik, p.part_number"
        with self.connect() as connection:
            return [dict(row) for row in connection.execute(query, params).fetchall()]

    def upload_stats(self, batch_id: int | None) -> dict[str, int]:
        keys = ("EMPLOYEES", "SOURCE PDFS", "PREPARED PARTS", "SUCCESS", "FAILED", "PENDING")
        result = {key: 0 for key in keys}
        if batch_id is None:
            return result
        with self.connect() as connection:
            result["EMPLOYEES"] = int(connection.execute(
                "SELECT COUNT(DISTINCT nik) FROM employee_documents WHERE batch_id=?", (batch_id,)
            ).fetchone()[0])
            result["SOURCE PDFS"] = int(connection.execute(
                "SELECT COALESCE(SUM(source_count), 0) FROM employee_documents WHERE batch_id=?",
                (batch_id,)
            ).fetchone()[0])
            counts = dict(connection.execute(
                """SELECT p.status, COUNT(*) FROM document_parts p
                   JOIN employee_documents d ON d.id=p.document_id WHERE d.batch_id=? GROUP BY p.status""",
                (batch_id,),
            ).fetchall())
            document_issues = int(connection.execute(
                """SELECT COUNT(*) FROM employee_documents
                   WHERE batch_id=? AND status IN ('NEEDS_REVIEW','FAILED')
                     AND NOT EXISTS (
                         SELECT 1 FROM document_parts p WHERE p.document_id=employee_documents.id
                     )""",
                (batch_id,),
            ).fetchone()[0])
            scan_issues = int(connection.execute(
                "SELECT COUNT(*) FROM upload_scan_issues WHERE batch_id=?",
                (batch_id,),
            ).fetchone()[0])
        result["PREPARED PARTS"] = sum(counts.values())
        result["SUCCESS"] = counts.get("SUCCESS", 0)
        result["FAILED"] = (
            counts.get("FAILED", 0) + counts.get("NEEDS_REVIEW", 0)
            + counts.get("VERIFY_REQUIRED", 0) + document_issues + scan_issues
        )
        result["PENDING"] = counts.get("READY", 0) + counts.get("PENDING", 0) + counts.get("UPLOADING", 0)
        return result

    def start_upload_part(self, part_id: int) -> int:
        now = utc_now()
        with self.transaction() as connection:
            row = connection.execute("SELECT attempt_count, status FROM document_parts WHERE id=?", (part_id,)).fetchone()
            if not row:
                raise ValueError(f"Upload part #{part_id} tidak ditemukan.")
            if row[1] == "SUCCESS":
                return int(row[0])
            attempt = int(row[0]) + 1
            connection.execute(
                """UPDATE document_parts SET status='UPLOADING', attempt_count=?, error_code=NULL,
                   error_message=NULL, updated_at=? WHERE id=?""",
                (attempt, now, part_id),
            )
            connection.execute(
                """INSERT INTO upload_attempts(part_id, attempt_number, status, started_at, created_at)
                   VALUES (?, ?, 'UPLOADING', ?, ?)""",
                (part_id, attempt, now, now),
            )
            document = connection.execute(
                """SELECT d.id, d.batch_id FROM document_parts p
                   JOIN employee_documents d ON d.id=p.document_id WHERE p.id=?""",
                (part_id,),
            ).fetchone()
            connection.execute(
                "UPDATE employee_documents SET status='UPLOADING', updated_at=? WHERE id=?",
                (now, int(document[0])),
            )
            connection.execute(
                "UPDATE upload_batches SET status='UPLOADING', updated_at=? WHERE id=?",
                (now, int(document[1])),
            )
            return attempt

    def finish_upload_part(
        self, part_id: int, attempt: int, status: str, error_code: str | None = None,
        error_message: str | None = None,
    ) -> None:
        now = utc_now()
        uploaded_at = now if status == "SUCCESS" else None
        with self.transaction() as connection:
            connection.execute(
                """UPDATE document_parts SET status=?, uploaded_at=?, error_code=?, error_message=?,
                   updated_at=? WHERE id=?""",
                (status, uploaded_at, error_code, error_message, now, part_id),
            )
            connection.execute(
                """UPDATE upload_attempts SET status=?, finished_at=?, error_code=?, error_message=?
                   WHERE part_id=? AND attempt_number=?""",
                (status, now, error_code, error_message, part_id, attempt),
            )
            document = connection.execute(
                """SELECT d.id, d.batch_id FROM document_parts p
                   JOIN employee_documents d ON d.id=p.document_id WHERE p.id=?""",
                (part_id,),
            ).fetchone()
            document_id, batch_id = int(document[0]), int(document[1])
            part_statuses = {
                row[0] for row in connection.execute(
                    "SELECT status FROM document_parts WHERE document_id=?", (document_id,)
                ).fetchall()
            }
            if "VERIFY_REQUIRED" in part_statuses:
                document_status = "VERIFY_REQUIRED"
            elif "UPLOADING" in part_statuses:
                document_status = "UPLOADING"
            elif "READY" in part_statuses or "PENDING" in part_statuses:
                document_status = "READY"
            elif "FAILED" in part_statuses:
                document_status = "FAILED"
            else:
                document_status = "SUCCESS"
            connection.execute(
                "UPDATE employee_documents SET status=?, updated_at=? WHERE id=?",
                (document_status, now, document_id),
            )
            document_statuses = {
                row[0] for row in connection.execute(
                    "SELECT status FROM employee_documents WHERE batch_id=?", (batch_id,)
                ).fetchall()
            }
            if "VERIFY_REQUIRED" in document_statuses:
                batch_status = "VERIFY_REQUIRED"
            elif "UPLOADING" in document_statuses:
                batch_status = "UPLOADING"
            elif "READY" in document_statuses or "PREPARING" in document_statuses:
                batch_status = "READY"
            elif document_statuses & {"FAILED", "NEEDS_REVIEW"}:
                batch_status = "COMPLETED_WITH_ERRORS"
            else:
                batch_status = "COMPLETED"
            connection.execute(
                "UPDATE upload_batches SET status=?, updated_at=? WHERE id=?",
                (batch_status, now, batch_id),
            )

    def retry_failed_uploads(self, batch_id: int) -> int:
        now = utc_now()
        with self.transaction() as connection:
            cursor = connection.execute(
                """UPDATE document_parts SET status='READY', error_code=NULL, error_message=NULL, updated_at=?
                   WHERE id IN (SELECT p.id FROM document_parts p JOIN employee_documents d ON d.id=p.document_id
                                WHERE d.batch_id=? AND p.status='FAILED')""",
                (now, batch_id),
            )
            return int(cursor.rowcount)

    def retryable_upload_count(self, batch_id: int) -> int:
        with self.connect() as connection:
            return int(connection.execute(
                """SELECT COUNT(*) FROM document_parts p
                   JOIN employee_documents d ON d.id=p.document_id
                   WHERE d.batch_id=? AND p.status='FAILED'""",
                (batch_id,),
            ).fetchone()[0])

    def recover_interrupted_uploads(self) -> int:
        now = utc_now()
        with self.transaction() as connection:
            cursor = connection.execute(
                """UPDATE document_parts SET status='VERIFY_REQUIRED', error_code='INTERRUPTED_UPLOAD',
                   error_message='Proses upload terhenti; verifikasi manual diperlukan sebelum retry.', updated_at=?
                   WHERE status='UPLOADING'""",
                (now,),
            )
            connection.execute(
                """UPDATE employee_documents SET status='FAILED', error_code='INTERRUPTED_PREPARATION',
                   error_message='Persiapan terhenti sebelum selesai.', updated_at=? WHERE status='PREPARING'""",
                (now,),
            )
            connection.execute(
                """UPDATE employee_documents SET status='VERIFY_REQUIRED', updated_at=?
                   WHERE id IN (SELECT document_id FROM document_parts WHERE status='VERIFY_REQUIRED')""",
                (now,),
            )
            connection.execute(
                """UPDATE upload_batches SET status='VERIFY_REQUIRED', updated_at=?
                   WHERE id IN (SELECT DISTINCT batch_id FROM employee_documents
                                WHERE status='VERIFY_REQUIRED')""",
                (now,),
            )
            return int(cursor.rowcount)

    def recover_known_safe_upload_errors(self) -> int:
        """Make the known pre-upload display-only NIK error explicitly retryable."""
        now = utc_now()
        with self.transaction() as connection:
            cursor = connection.execute(
                """UPDATE document_parts
                   SET status='FAILED', error_code='EMPLOYEE_SEARCH_INPUT_ERROR',
                       error_message='Field pencarian NIK sebelumnya display-only; aman untuk Retry Failed.',
                       updated_at=?
                   WHERE status='VERIFY_REQUIRED'
                     AND error_code='UNEXPECTED_UPLOAD_ERROR'
                     AND instr(error_message, 'SAG_LST_POSTN_EMPLID') > 0
                     AND instr(error_message, 'Element is not an <input>') > 0""",
                (now,),
            )
            recovered = int(cursor.rowcount)
            if recovered:
                connection.execute(
                    """UPDATE employee_documents SET status='FAILED', updated_at=?
                       WHERE id IN (
                           SELECT document_id FROM document_parts
                           WHERE status='FAILED' AND error_code='EMPLOYEE_SEARCH_INPUT_ERROR'
                       )""",
                    (now,),
                )
                connection.execute(
                    """UPDATE upload_batches SET status='READY', updated_at=?
                       WHERE id IN (
                           SELECT DISTINCT d.batch_id FROM employee_documents d
                           JOIN document_parts p ON p.document_id=d.id
                           WHERE p.status='FAILED' AND p.error_code='EMPLOYEE_SEARCH_INPUT_ERROR'
                       )""",
                    (now,),
                )
            return recovered

