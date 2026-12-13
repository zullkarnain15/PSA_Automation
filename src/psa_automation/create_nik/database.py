from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .models import DEFAULT_REQUIRED_FIELDS, EXTRACTION_VERSION, CandidatePackage, FieldValue


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


MIGRATIONS: tuple[tuple[int, str], ...] = (
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS create_nik_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_root TEXT NOT NULL,
            extraction_version TEXT NOT NULL,
            processing_mode TEXT NOT NULL,
            status TEXT NOT NULL,
            total_candidates INTEGER NOT NULL DEFAULT 0,
            processed_candidates INTEGER NOT NULL DEFAULT 0,
            error_message TEXT,
            created_at TEXT NOT NULL,
            completed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS create_nik_candidates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id INTEGER NOT NULL REFERENCES create_nik_batches(id) ON DELETE CASCADE,
            candidate_folder TEXT NOT NULL,
            candidate_name TEXT NOT NULL,
            employee_id TEXT,
            status TEXT NOT NULL,
            completeness REAL NOT NULL DEFAULT 0,
            source_summary TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            error_message TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS create_nik_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id INTEGER NOT NULL REFERENCES create_nik_candidates(id) ON DELETE CASCADE,
            file_path TEXT NOT NULL,
            file_name TEXT NOT NULL,
            file_hash_sha256 TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            modified_time TEXT NOT NULL,
            candidate_folder TEXT NOT NULL,
            document_type TEXT NOT NULL,
            extraction_version TEXT NOT NULL,
            processed_at TEXT,
            processing_status TEXT NOT NULL,
            error_message TEXT,
            reused_from_file_id INTEGER REFERENCES create_nik_files(id),
            UNIQUE(candidate_id, file_path)
        );
        CREATE TABLE IF NOT EXISTS create_nik_ocr_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id INTEGER NOT NULL REFERENCES create_nik_files(id) ON DELETE CASCADE,
            page_number INTEGER NOT NULL,
            document_type TEXT NOT NULL,
            extraction_method TEXT NOT NULL,
            raw_text TEXT NOT NULL,
            confidence REAL,
            fields_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            UNIQUE(file_id, page_number)
        );
        CREATE TABLE IF NOT EXISTS create_nik_field_values (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id INTEGER NOT NULL REFERENCES create_nik_candidates(id) ON DELETE CASCADE,
            field_name TEXT NOT NULL,
            raw_value TEXT NOT NULL DEFAULT '',
            final_value TEXT NOT NULL DEFAULT '',
            source_type TEXT NOT NULL DEFAULT '',
            source_file TEXT NOT NULL DEFAULT '',
            source_page INTEGER,
            confidence REAL,
            fallback_reason TEXT NOT NULL DEFAULT '',
            conflict_flag INTEGER NOT NULL DEFAULT 0,
            valid INTEGER NOT NULL DEFAULT 1,
            validation_message TEXT NOT NULL DEFAULT '',
            reviewed_by TEXT,
            reviewed_at TEXT,
            UNIQUE(candidate_id, field_name)
        );
        CREATE TABLE IF NOT EXISTS create_nik_review_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id INTEGER NOT NULL REFERENCES create_nik_candidates(id) ON DELETE CASCADE,
            field_name TEXT,
            old_value TEXT,
            new_value TEXT,
            action TEXT NOT NULL,
            reviewed_by TEXT NOT NULL,
            reviewed_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS create_nik_settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_create_nik_files_path_version
            ON create_nik_files(file_path, extraction_version, id DESC);
        CREATE INDEX IF NOT EXISTS idx_create_nik_files_hash_version
            ON create_nik_files(file_hash_sha256, extraction_version, id DESC);
        CREATE INDEX IF NOT EXISTS idx_create_nik_candidates_status
            ON create_nik_candidates(status, id DESC);
        """,
    ),
    (
        2,
        """
        ALTER TABLE create_nik_candidates
            ADD COLUMN pairing_key TEXT NOT NULL DEFAULT '';
        UPDATE create_nik_candidates
            SET pairing_key=candidate_name
            WHERE trim(pairing_key)='';
        """,
    ),
    (
        3,
        """
        SELECT 1; -- Retain historical fields even when no longer displayed.
        """,
    ),
    (
        4,
        """
        ALTER TABLE create_nik_candidates
            ADD COLUMN nik_created_at TEXT;
        CREATE INDEX IF NOT EXISTS idx_create_nik_candidates_created_at
            ON create_nik_candidates(nik_created_at);
        """,
    ),
    (
        5,
        """
        CREATE TABLE create_nik_hires (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, name_key TEXT NOT NULL, start_date TEXT NOT NULL,
            job TEXT NOT NULL, location TEXT NOT NULL, company TEXT NOT NULL,
            candidate_id INTEGER UNIQUE REFERENCES create_nik_candidates(id) ON DELETE RESTRICT,
            status TEXT NOT NULL DEFAULT 'PERLU REVIEW',
            checkpoint TEXT NOT NULL DEFAULT 'IMPORTED',
            message TEXT NOT NULL DEFAULT '', conflict_json TEXT NOT NULL DEFAULT '[]',
            employee_id TEXT, nik_created_at TEXT, contract_number TEXT,
            owner TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE(name_key, start_date)
        );
        CREATE TABLE create_nik_hire_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            hire_id INTEGER NOT NULL REFERENCES create_nik_hires(id),
            checkpoint TEXT NOT NULL, message TEXT NOT NULL, created_at TEXT NOT NULL
        );
        """,
    ),
    (6, """
        CREATE TABLE create_nik_workspace (
            candidate_id INTEGER PRIMARY KEY REFERENCES create_nik_candidates(id),
            hire_id INTEGER UNIQUE REFERENCES create_nik_hires(id),
            folder_path TEXT, folder_key TEXT UNIQUE,
            message TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE create_nik_document_conflicts (
            id INTEGER PRIMARY KEY,
            candidate_id INTEGER NOT NULL REFERENCES create_nik_candidates(id),
            fingerprint TEXT NOT NULL, field_name TEXT NOT NULL,
            old_value TEXT NOT NULL, new_value TEXT NOT NULL, source TEXT NOT NULL,
            resolved_at TEXT, resolution TEXT,
            UNIQUE(candidate_id, fingerprint, field_name, new_value)
        );
        CREATE TABLE create_nik_processed_documents (
            candidate_id INTEGER NOT NULL REFERENCES create_nik_candidates(id),
            fingerprint TEXT NOT NULL, source TEXT NOT NULL, processed_at TEXT NOT NULL,
            pages_json TEXT NOT NULL DEFAULT '[]',
            PRIMARY KEY(candidate_id, fingerprint)
        );
        INSERT INTO create_nik_workspace(candidate_id, hire_id)
            SELECT c.id, h.id FROM create_nik_candidates c
            LEFT JOIN create_nik_hires h ON h.candidate_id=c.id;
        INSERT OR IGNORE INTO create_nik_processed_documents(candidate_id,fingerprint,source,processed_at)
            SELECT candidate_id, file_hash_sha256, file_path, processed_at
            FROM create_nik_files WHERE processing_status='PROCESSED' AND processed_at IS NOT NULL;
    """),
)


class CreateNikDatabase:
    """Isolated SQLite store for Create Employee ID extraction and review."""

    def __init__(self, path: Path, busy_timeout_ms: int = 5000) -> None:
        self.path = Path(path)
        self.busy_timeout_ms = busy_timeout_ms

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=self.busy_timeout_ms / 1000)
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
                exists = source.execute("SELECT 1 FROM sqlite_master WHERE name='schema_version'").fetchone()
                applied = {row[0] for row in source.execute("SELECT version FROM schema_version")} if exists else set()
                if any(version not in applied for version, _ in MIGRATIONS):
                    backup = self.path.with_name(self.path.name + datetime.now().strftime('.backup-%Y%m%d-%H%M%S-%f'))
                    with sqlite3.connect(backup) as target:
                        source.backup(target)
        with self.transaction() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            applied = {int(row[0]) for row in connection.execute("SELECT version FROM schema_version")}
            for version, sql in MIGRATIONS:
                if version not in applied:
                    connection.executescript(sql)
                    connection.execute(
                        "INSERT INTO schema_version(version, applied_at) VALUES (?, ?)",
                        (version, utc_now()),
                    )
            connection.execute(
                "INSERT OR IGNORE INTO create_nik_settings(key, value_json, updated_at) VALUES ('required_fields', ?, ?)",
                (json.dumps(DEFAULT_REQUIRED_FIELDS), utc_now()),
            )

    def recover_interrupted(self) -> int:
        now = utc_now()
        with self.transaction() as connection:
            cursor = connection.execute(
                """UPDATE create_nik_candidates
                   SET status='ERROR', error_message='Ekstraksi terhenti sebelum selesai.', updated_at=?
                   WHERE status='SEDANG DIEKSTRAK'""",
                (now,),
            )
            connection.execute(
                """UPDATE create_nik_files
                   SET processing_status='ERROR', error_message='Ekstraksi terhenti sebelum selesai.'
                   WHERE processing_status='PROCESSING'"""
            )
            connection.execute(
                """UPDATE create_nik_batches SET status='ERROR', completed_at=?
                   WHERE status='PROCESSING'""",
                (now,),
            )
            return int(cursor.rowcount)

    def manifest_lookup(self, path: Path, fingerprint: str, version: str) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(
                """SELECT * FROM create_nik_files
                   WHERE extraction_version=? AND (file_path=? OR file_hash_sha256=?)
                   ORDER BY CASE WHEN file_path=? THEN 0 ELSE 1 END, id DESC LIMIT 1""",
                (version, str(path), fingerprint, str(path)),
            ).fetchone()
        return dict(row) if row else None

    def reusable_ocr(self, fingerprint: str, version: str = EXTRACTION_VERSION) -> dict[str, Any] | None:
        with self.connect() as connection:
            file_row = connection.execute(
                """SELECT * FROM create_nik_files
                   WHERE file_hash_sha256=? AND extraction_version=? AND processing_status='PROCESSED'
                   ORDER BY id DESC LIMIT 1""",
                (fingerprint, version),
            ).fetchone()
            if not file_row:
                return None
            pages = connection.execute(
                "SELECT * FROM create_nik_ocr_results WHERE file_id=? ORDER BY page_number",
                (int(file_row["id"]),),
            ).fetchall()
        if not pages:
            return None
        return {"file": dict(file_row), "pages": [dict(row) for row in pages]}

    def required_fields(self) -> tuple[str, ...]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT value_json FROM create_nik_settings WHERE key='required_fields'"
            ).fetchone()
        try:
            values = json.loads(row[0]) if row else list(DEFAULT_REQUIRED_FIELDS)
        except (TypeError, json.JSONDecodeError):
            values = list(DEFAULT_REQUIRED_FIELDS)
        return tuple(str(value) for value in values if str(value).strip())

    def set_required_fields(self, fields: list[str] | tuple[str, ...]) -> None:
        values = tuple(dict.fromkeys(str(item).strip() for item in fields if str(item).strip()))
        if not values:
            raise ValueError("Minimal satu field wajib harus dipilih.")
        with self.transaction() as connection:
            connection.execute(
                """INSERT INTO create_nik_settings(key, value_json, updated_at)
                   VALUES ('required_fields', ?, ?)
                   ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at""",
                (json.dumps(values), utc_now()),
            )

    def _delete_candidate_rows(self, connection: sqlite3.Connection, candidate_ids: set[int]) -> int:
        if not candidate_ids:
            return 0
        placeholders = ",".join("?" for _ in candidate_ids)
        ordered = sorted(candidate_ids)
        protected = connection.execute(
            f"""SELECT id FROM create_nik_candidates WHERE id IN ({placeholders})
                AND (trim(coalesce(employee_id,''))!='' OR id IN
                     (SELECT candidate_id FROM create_nik_hires WHERE candidate_id IS NOT NULL))""",
            ordered,
        ).fetchone()
        if protected:
            raise ValueError("Kandidat terkait Manage Hires/NIK tidak boleh dihapus atau di-reset.")
        cursor = connection.execute(
            f"DELETE FROM create_nik_candidates WHERE id IN ({placeholders})",
            ordered,
        )
        connection.execute(
            """DELETE FROM create_nik_batches
               WHERE NOT EXISTS (
                   SELECT 1 FROM create_nik_candidates c WHERE c.batch_id=create_nik_batches.id
               )"""
        )
        return int(cursor.rowcount)

    def reset_candidate_history(self, candidate_ids: list[int] | tuple[int, ...]) -> int:
        selected = {int(value) for value in candidate_ids if int(value) > 0}
        if not selected:
            return 0
        placeholders = ",".join("?" for _ in selected)
        with self.transaction() as connection:
            rows = connection.execute(
                f"""SELECT candidate_folder, pairing_key
                    FROM create_nik_candidates WHERE id IN ({placeholders})""",
                sorted(selected),
            ).fetchall()
            folders = {str(row[0]) for row in rows if str(row[0]).strip()}
            pairing_keys = {str(row[1]) for row in rows if str(row[1]).strip()}
            target_ids = set(selected)
            if folders:
                marks = ",".join("?" for _ in folders)
                target_ids.update(int(row[0]) for row in connection.execute(
                    f"SELECT id FROM create_nik_candidates WHERE candidate_folder IN ({marks})",
                    sorted(folders),
                ))
            if pairing_keys:
                marks = ",".join("?" for _ in pairing_keys)
                target_ids.update(int(row[0]) for row in connection.execute(
                    f"SELECT id FROM create_nik_candidates WHERE pairing_key IN ({marks})",
                    sorted(pairing_keys),
                ))
            return self._delete_candidate_rows(connection, target_ids)

    def reset_packages(self, packages: list[CandidatePackage]) -> int:
        folders = {str(package.folder) for package in packages}
        pairing_keys = {package.name for package in packages if package.name}
        hashes = {item.sha256 for package in packages for item in package.files if item.sha256}
        with self.transaction() as connection:
            target_ids: set[int] = set()
            if folders:
                marks = ",".join("?" for _ in folders)
                target_ids.update(int(row[0]) for row in connection.execute(
                    f"SELECT id FROM create_nik_candidates WHERE candidate_folder IN ({marks})",
                    sorted(folders),
                ))
            if pairing_keys:
                marks = ",".join("?" for _ in pairing_keys)
                target_ids.update(int(row[0]) for row in connection.execute(
                    f"SELECT id FROM create_nik_candidates WHERE pairing_key IN ({marks})",
                    sorted(pairing_keys),
                ))
            if hashes:
                marks = ",".join("?" for _ in hashes)
                target_ids.update(int(row[0]) for row in connection.execute(
                    f"SELECT DISTINCT candidate_id FROM create_nik_files WHERE file_hash_sha256 IN ({marks})",
                    sorted(hashes),
                ))
            return self._delete_candidate_rows(connection, target_ids)

    def create_batch(self, root: Path, mode: str, candidates: list[CandidatePackage]) -> tuple[int, list[tuple[int, CandidatePackage]]]:
        now = utc_now()
        with self.transaction() as connection:
            cursor = connection.execute(
                """INSERT INTO create_nik_batches(
                       source_root, extraction_version, processing_mode, status,
                       total_candidates, created_at
                   ) VALUES (?, ?, ?, 'PROCESSING', ?, ?)""",
                (str(root), EXTRACTION_VERSION, mode, len(candidates), now),
            )
            batch_id = int(cursor.lastrowid)
            records: list[tuple[int, CandidatePackage]] = []
            for package in candidates:
                candidate_cursor = connection.execute(
                    """INSERT INTO create_nik_candidates(
                           batch_id, candidate_folder, candidate_name, pairing_key,
                           status, notes, created_at, updated_at
                       ) VALUES (?, ?, '', ?, 'SEDANG DIEKSTRAK', ?, ?, ?)""",
                    (batch_id, str(package.folder), package.name, "; ".join(package.issues), now, now),
                )
                candidate_id = int(candidate_cursor.lastrowid)
                for item in package.files:
                    connection.execute(
                        """INSERT INTO create_nik_files(
                               candidate_id, file_path, file_name, file_hash_sha256, file_size,
                               modified_time, candidate_folder, document_type, extraction_version,
                               processing_status
                           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PROCESSING')""",
                        (
                            candidate_id,
                            str(item.path),
                            item.name,
                            item.sha256,
                            item.size,
                            item.modified_time,
                            str(package.folder),
                            item.document_type,
                            EXTRACTION_VERSION,
                        ),
                    )
                records.append((candidate_id, package))
        return batch_id, records

    def candidate_files(self, candidate_id: int) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM create_nik_files WHERE candidate_id=? ORDER BY document_type, file_name",
                (candidate_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_page_result(
        self,
        file_id: int,
        page_number: int,
        document_type: str,
        extraction_method: str,
        raw_text: str,
        confidence: float | None,
        fields: dict[str, str],
    ) -> None:
        with self.transaction() as connection:
            connection.execute(
                """INSERT INTO create_nik_ocr_results(
                       file_id, page_number, document_type, extraction_method, raw_text,
                       confidence, fields_json, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(file_id, page_number) DO UPDATE SET
                       document_type=excluded.document_type,
                       extraction_method=excluded.extraction_method,
                       raw_text=excluded.raw_text,
                       confidence=excluded.confidence,
                       fields_json=excluded.fields_json""",
                (
                    file_id,
                    page_number,
                    document_type,
                    extraction_method,
                    raw_text,
                    confidence,
                    json.dumps(fields, ensure_ascii=False),
                    utc_now(),
                ),
            )

    def clone_page_results(self, target_file_id: int, reusable: dict[str, Any]) -> None:
        source_id = int(reusable["file"]["id"])
        with self.transaction() as connection:
            for page in reusable["pages"]:
                connection.execute(
                    """INSERT INTO create_nik_ocr_results(
                           file_id, page_number, document_type, extraction_method, raw_text,
                           confidence, fields_json, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        target_file_id,
                        page["page_number"],
                        page["document_type"],
                        "CACHE",
                        page["raw_text"],
                        page["confidence"],
                        page["fields_json"],
                        utc_now(),
                    ),
                )
            connection.execute(
                """UPDATE create_nik_files SET reused_from_file_id=?, processing_status='PROCESSED',
                   processed_at=?, error_message=NULL WHERE id=?""",
                (source_id, utc_now(), target_file_id),
            )

    def page_results(self, candidate_id: int) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT r.*, f.file_path, f.file_name, f.document_type AS file_type
                   FROM create_nik_ocr_results r
                   JOIN create_nik_files f ON f.id=r.file_id
                   WHERE f.candidate_id=? ORDER BY f.id, r.page_number""",
                (candidate_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            try:
                item["fields"] = json.loads(item.pop("fields_json"))
            except (TypeError, json.JSONDecodeError):
                item["fields"] = {}
            result.append(item)
        return result

    def finish_file(self, file_id: int, status: str = "PROCESSED", error_message: str | None = None) -> None:
        with self.transaction() as connection:
            connection.execute(
                """UPDATE create_nik_files SET processing_status=?, processed_at=?, error_message=? WHERE id=?""",
                (status, utc_now(), error_message, file_id),
            )

    def save_fields(self, candidate_id: int, fields: dict[str, FieldValue]) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM create_nik_field_values WHERE candidate_id=?", (candidate_id,))
            connection.executemany(
                """INSERT INTO create_nik_field_values(
                       candidate_id, field_name, raw_value, final_value, source_type, source_file,
                       source_page, confidence, fallback_reason, conflict_flag, valid,
                       validation_message
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        candidate_id,
                        value.field_name,
                        value.raw_value,
                        value.final_value,
                        value.source_type,
                        value.source_file,
                        value.source_page,
                        value.confidence,
                        value.fallback_reason,
                        int(value.conflict_flag),
                        int(value.valid),
                        value.validation_message,
                    )
                    for value in fields.values()
                ],
            )

    def finish_candidate(
        self,
        candidate_id: int,
        status: str,
        completeness: float,
        source_summary: str,
        notes: str,
        error_message: str | None = None,
    ) -> None:
        with self.transaction() as connection:
            connection.execute(
                """UPDATE create_nik_candidates SET status=?, completeness=?, source_summary=?,
                   notes=?, error_message=?, updated_at=? WHERE id=?""",
                (status, completeness, source_summary, notes, error_message, utc_now(), candidate_id),
            )

    def finish_batch(self, batch_id: int, status: str = "COMPLETED", error_message: str | None = None) -> None:
        with self.transaction() as connection:
            count = int(connection.execute(
                "SELECT COUNT(*) FROM create_nik_candidates WHERE batch_id=? AND status!='SEDANG DIEKSTRAK'",
                (batch_id,),
            ).fetchone()[0])
            connection.execute(
                """UPDATE create_nik_batches SET status=?, processed_candidates=?, error_message=?,
                   completed_at=? WHERE id=?""",
                (status, count, error_message, utc_now(), batch_id),
            )

    def cancel_batch(self, batch_id: int) -> None:
        now = utc_now()
        message = "Proses dibatalkan oleh pengguna."
        with self.transaction() as connection:
            connection.execute(
                """UPDATE create_nik_candidates
                   SET status='ERROR', notes=?, error_message=?, updated_at=?
                   WHERE batch_id=? AND status='SEDANG DIEKSTRAK'""",
                (message, message, now, batch_id),
            )
            connection.execute(
                """UPDATE create_nik_files SET processing_status='ERROR', error_message=?
                   WHERE candidate_id IN (
                       SELECT id FROM create_nik_candidates WHERE batch_id=?
                   ) AND processing_status='PROCESSING'""",
                (message, batch_id),
            )
            connection.execute(
                """UPDATE create_nik_batches SET status='CANCELLED', error_message=?,
                   processed_candidates=(
                       SELECT COUNT(*) FROM create_nik_candidates WHERE batch_id=?
                   ), completed_at=? WHERE id=?""",
                (message, batch_id, now, batch_id),
            )

    def list_candidates(
        self,
        status: str = "",
        branch: str = "",
        search: str = "",
        date_from: str = "",
        date_to: str = "",
    ) -> list[dict[str, Any]]:
        query = """
            SELECT c.*,
                   COALESCE(name.final_value, '') AS display_name,
                   COALESCE(branch.final_value, '') AS branch,
                   COALESCE(position.final_value, '') AS position,
                   COALESCE(nik.final_value, '') AS nik_ktp
            FROM create_nik_candidates c
            LEFT JOIN create_nik_field_values name
              ON name.candidate_id=c.id AND name.field_name='nama_lengkap'
            LEFT JOIN create_nik_field_values branch
              ON branch.candidate_id=c.id AND branch.field_name='cabang'
            LEFT JOIN create_nik_field_values position
              ON position.candidate_id=c.id AND position.field_name='jabatan'
            LEFT JOIN create_nik_field_values nik
              ON nik.candidate_id=c.id AND nik.field_name='nik_ktp'
            WHERE c.id IN (
                SELECT MAX(c2.id) FROM create_nik_candidates c2 GROUP BY c2.candidate_folder
            )
        """
        params: list[Any] = []
        if status:
            query += " AND c.status=?"
            params.append(status)
        if branch:
            query += " AND COALESCE(branch.final_value, '')=?"
            params.append(branch)
        if search:
            pattern = f"%{search.casefold()}%"
            query += """ AND (
                lower(COALESCE(name.final_value, '')) LIKE ? OR
                lower(COALESCE(nik.final_value, '')) LIKE ? OR
                lower(c.candidate_folder) LIKE ? OR
                lower(c.pairing_key) LIKE ?
            )"""
            params.extend((pattern, pattern, pattern, pattern))
        if date_from:
            query += " AND date(c.nik_created_at) >= date(?)"
            params.append(date_from)
        if date_to:
            query += " AND date(c.nik_created_at) <= date(?)"
            params.append(date_to)
        query += " ORDER BY c.updated_at DESC, display_name COLLATE NOCASE"
        with self.connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def record_nik_created(
        self,
        candidate_id: int,
        employee_id: str,
        created_at: str | None = None,
    ) -> None:
        """Store the PeopleSoft result when the later create-NIK step succeeds."""
        timestamp = created_at or utc_now()
        with self.transaction() as connection:
            connection.execute(
                """UPDATE create_nik_candidates
                   SET employee_id=?, nik_created_at=coalesce(nik_created_at, ?), updated_at=?
                   WHERE id=?""",
                (employee_id.strip(), timestamp, utc_now(), candidate_id),
            )

    def branches(self) -> list[str]:
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT DISTINCT final_value FROM create_nik_field_values
                   WHERE field_name='cabang' AND trim(final_value)!='' ORDER BY final_value COLLATE NOCASE"""
            ).fetchall()
        return [str(row[0]) for row in rows]

    def candidate_detail(self, candidate_id: int) -> dict[str, Any] | None:
        with self.connect() as connection:
            candidate = connection.execute(
                "SELECT * FROM create_nik_candidates WHERE id=?", (candidate_id,)
            ).fetchone()
            if not candidate:
                return None
            fields = connection.execute(
                "SELECT * FROM create_nik_field_values WHERE candidate_id=? ORDER BY id",
                (candidate_id,),
            ).fetchall()
            files = connection.execute(
                "SELECT * FROM create_nik_files WHERE candidate_id=? ORDER BY document_type, file_name",
                (candidate_id,),
            ).fetchall()
            pages = connection.execute(
                """SELECT r.*, f.file_path, f.file_name FROM create_nik_ocr_results r
                   JOIN create_nik_files f ON f.id=r.file_id
                   WHERE f.candidate_id=? ORDER BY f.id, r.page_number""",
                (candidate_id,),
            ).fetchall()
        return {
            "candidate": dict(candidate),
            "fields": [dict(row) for row in fields],
            "files": [dict(row) for row in files],
            "pages": [dict(row) for row in pages],
        }

    def save_review(self, candidate_id: int, values: dict[str, str], reviewed_by: str) -> None:
        reviewer = reviewed_by.strip() or "LOCAL_USER"
        now = utc_now()
        with self.transaction() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute("SELECT id FROM create_nik_hires WHERE candidate_id=? AND owner IS NOT NULL", (candidate_id,)).fetchone():
                raise ValueError("Review tidak dapat diubah selama worker Create NIK aktif.")
            for field_name, new_value in values.items():
                row = connection.execute(
                    """SELECT final_value, conflict_flag FROM create_nik_field_values
                       WHERE candidate_id=? AND field_name=?""",
                    (candidate_id, field_name),
                ).fetchone()
                old_value = str(row[0]) if row else ""
                if row:
                    if old_value != str(new_value):
                        connection.execute(
                            """UPDATE create_nik_field_values SET final_value=?, source_type='MANUAL',
                               conflict_flag=0, reviewed_by=?, reviewed_at=?
                               WHERE candidate_id=? AND field_name=?""",
                            (str(new_value), reviewer, now, candidate_id, field_name),
                        )
                    else:
                        connection.execute(
                            """UPDATE create_nik_field_values SET conflict_flag=0,
                               reviewed_by=?, reviewed_at=?
                               WHERE candidate_id=? AND field_name=?""",
                            (reviewer, now, candidate_id, field_name),
                        )
                else:
                    connection.execute(
                        """INSERT INTO create_nik_field_values(
                               candidate_id, field_name, raw_value, final_value, source_type,
                               reviewed_by, reviewed_at
                           ) VALUES (?, ?, '', ?, 'MANUAL', ?, ?)""",
                        (candidate_id, field_name, str(new_value), reviewer, now),
                    )
                if old_value != str(new_value):
                    connection.execute(
                        """INSERT INTO create_nik_review_logs(
                               candidate_id, field_name, old_value, new_value, action,
                               reviewed_by, reviewed_at
                           ) VALUES (?, ?, ?, ?, 'FIELD_EDIT', ?, ?)""",
                        (candidate_id, field_name, old_value, str(new_value), reviewer, now),
                    )
                elif row and bool(row[1]):
                    connection.execute(
                        """INSERT INTO create_nik_review_logs(
                               candidate_id, field_name, old_value, new_value, action,
                               reviewed_by, reviewed_at
                           ) VALUES (?, ?, ?, ?, 'FIELD_CONFIRM', ?, ?)""",
                        (candidate_id, field_name, old_value, str(new_value), reviewer, now),
                    )
            connection.execute(
                """INSERT INTO create_nik_review_logs(
                       candidate_id, action, reviewed_by, reviewed_at
                   ) VALUES (?, 'SAVE_REVIEW', ?, ?)""",
                (candidate_id, reviewer, now),
            )

    def update_review_outcome(self, candidate_id: int, status: str, completeness: float, notes: str) -> None:
        with self.transaction() as connection:
            connection.execute(
                """UPDATE create_nik_candidates SET status=?, completeness=?, notes=?, updated_at=? WHERE id=?""",
                (status, completeness, notes, utc_now(), candidate_id),
            )

    def update_field_validation(self, candidate_id: int, fields: dict[str, FieldValue]) -> None:
        with self.transaction() as connection:
            connection.executemany(
                """UPDATE create_nik_field_values SET valid=?, validation_message=?
                   WHERE candidate_id=? AND field_name=?""",
                [
                    (int(value.valid), value.validation_message, candidate_id, field_name)
                    for field_name, value in fields.items()
                ],
            )
