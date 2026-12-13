"""Manage Hires queue and transactional checkpoints in the existing review database."""
from __future__ import annotations

from dataclasses import asdict
import json
import re

from .database import CreateNikDatabase, utc_now
from .hires_import import ImportResult, name_key, normalize_date


class HireStore:
    def __init__(self, database: CreateNikDatabase):
        self.db = database

    def rows(self) -> list[dict]:
        with self.db.connect() as connection:
            return [dict(row) for row in connection.execute("SELECT * FROM create_nik_hires ORDER BY id DESC")]

    def get(self, hire_id: int) -> dict:
        with self.db.connect() as connection:
            row = connection.execute("SELECT * FROM create_nik_hires WHERE id=?", (hire_id,)).fetchone()
        if row is None:
            raise ValueError("Baris Manage Hires tidak ditemukan.")
        return dict(row)

    def import_rows(self, result: ImportResult) -> ImportResult:
        with self.db.transaction() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for item in result.rows:
                old = connection.execute(
                    "SELECT * FROM create_nik_hires WHERE name_key=? AND start_date=?", item.key
                ).fetchone()
                if old:
                    if old["owner"]:
                        raise ValueError("Import dibatalkan: kandidat sedang diproses worker Create NIK.")
                    differs = tuple(name_key(old[k]) for k in ("job", "location", "company")) != item.business_key
                    if differs:
                        conflicts = json.loads(old["conflict_json"])
                        alternative = asdict(item)
                        if alternative not in conflicts:
                            conflicts.append(alternative)
                        connection.execute(
                            "UPDATE create_nik_hires SET conflict_json=?, status='KONFLIK IMPORT', message=?, updated_at=? WHERE id=?",
                            (json.dumps(conflicts, ensure_ascii=False), "Detail bisnis berbeda untuk Nama + Start Date yang sama.", utc_now(), old["id"]),
                        )
                        result.conflicts += 1
                    else:
                        result.existing += 1
                    continue
                now = utc_now()
                connection.execute(
                    """INSERT INTO create_nik_hires(name,name_key,start_date,job,location,company,created_at,updated_at)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (item.name, *item.key, item.job, item.location, item.company, now, now),
                )
                result.new += 1
        self.match_reviews()
        return result

    def review_matches(self, hire: dict) -> list[int]:
        with self.db.connect() as connection:
            rows = connection.execute(
                """SELECT c.id, n.final_value AS name, d.final_value AS start_date
                   FROM create_nik_candidates c
                   JOIN create_nik_field_values n ON n.candidate_id=c.id AND n.field_name='nama_lengkap'
                   JOIN create_nik_field_values d ON d.candidate_id=c.id AND d.field_name='joint_date'"""
            ).fetchall()
        matches = []
        for row in rows:
            try:
                # Existing review dates use the documented Indonesian DD/MM/YYYY convention.
                start = normalize_date(row["start_date"], day_first=True)
            except ValueError:
                continue
            if name_key(row["name"]) == hire["name_key"] and start == hire["start_date"]:
                matches.append(int(row["id"]))
        return matches

    def match_reviews(self) -> None:
        for hire in self.rows():
            if hire["owner"] or hire["checkpoint"] != "IMPORTED" or hire["conflict_json"] != "[]":
                continue
            matches = self.review_matches(hire)
            if hire["candidate_id"] in matches:
                with self.db.connect() as connection:
                    manual = connection.execute("SELECT id FROM create_nik_hire_events WHERE hire_id=? AND checkpoint='REVIEW_LINKED' LIMIT 1", (hire["id"],)).fetchone()
                if manual:
                    continue
            candidate_id = matches[0] if len(matches) == 1 else None
            with self.db.transaction() as connection:
                occupied = candidate_id and connection.execute(
                    "SELECT id FROM create_nik_hires WHERE candidate_id=? AND id!=?", (candidate_id, hire["id"])
                ).fetchone()
                if occupied:
                    candidate_id = None
                message = "" if candidate_id else (
                    "Pencocokan review ambigu; pilih kandidat setelah pemeriksaan." if len(matches) > 1 or occupied
                    else "Belum ada review dengan Nama + Start Date yang sama."
                )
                connection.execute(
                    "UPDATE create_nik_hires SET candidate_id=?, status=?, message=?, updated_at=? WHERE id=? AND owner IS NULL",
                    (candidate_id, "SIAP VALIDASI" if candidate_id else "PERLU REVIEW", message, utc_now(), hire["id"]),
                )

    def link_review(self, hire_id: int, candidate_id: int) -> None:
        hire = self.get(hire_id)
        if candidate_id not in self.review_matches(hire):
            raise ValueError("Nama dan Start Date review harus cocok.")
        if hire["owner"] or hire["checkpoint"] != "IMPORTED":
            raise ValueError("Relasi kandidat yang sudah diproses tidak dapat diubah.")
        with self.db.transaction() as connection:
            connection.execute(
                "UPDATE create_nik_hires SET candidate_id=?, status='SIAP VALIDASI', message='', updated_at=? WHERE id=?",
                (candidate_id, utc_now(), hire_id),
            )
            self._event(connection, hire_id, "REVIEW_LINKED", f"Relasi review dipilih manual: {candidate_id}")

    def resolve_conflict(self, hire_id: int, keep_existing: bool) -> None:
        if not keep_existing:
            raise ValueError("Perbaiki sumber lalu import ulang; detail tidak ditimpa otomatis.")
        hire = self.get(hire_id)
        if hire["owner"]:
            raise ValueError("Kandidat sedang diproses.")
        with self.db.transaction() as connection:
            self._event(connection, hire_id, "IMPORT_CONFLICT_REVIEWED", hire["conflict_json"])
            connection.execute("UPDATE create_nik_hires SET conflict_json='[]', status='PERLU REVIEW', message='' WHERE id=?", (hire_id,))
        self.match_reviews()

    @staticmethod
    def _event(connection, hire_id: int, checkpoint: str, message: str) -> None:
        connection.execute(
            "INSERT INTO create_nik_hire_events(hire_id,checkpoint,message,created_at) VALUES (?,?,?,?)",
            (hire_id, checkpoint, message, utc_now()),
        )

    def claim(self, hire_id: int, owner: str) -> bool:
        with self.db.transaction() as connection:
            cursor = connection.execute(
                """UPDATE create_nik_hires SET owner=?, updated_at=? WHERE id=? AND owner IS NULL
                   AND checkpoint!='STEP1_DONE' AND conflict_json='[]' AND candidate_id IS NOT NULL
                   AND NOT EXISTS (SELECT 1 FROM create_nik_document_conflicts d
                       WHERE d.candidate_id=create_nik_hires.candidate_id AND d.resolved_at IS NULL)""",
                (owner, utc_now(), hire_id),
            )
            return cursor.rowcount == 1

    def release(self, hire_id: int, owner: str) -> None:
        with self.db.transaction() as connection:
            connection.execute("UPDATE create_nik_hires SET owner=NULL WHERE id=? AND owner=?", (hire_id, owner))

    def recover(self) -> None:
        """Only call after acquiring the OS session lock (never steal a live worker)."""
        with self.db.transaction() as connection:
            connection.execute(
                """UPDATE create_nik_hires SET owner=NULL, status='PERLU REKONSILIASI',
                   message='Proses terhenti; periksa keadaan PeopleSoft sebelum melanjutkan.' WHERE owner IS NOT NULL"""
            )

    def checkpoint(self, hire_id: int, stage: str, message: str = "", *, status: str = "DIPROSES") -> None:
        with self.db.transaction() as connection:
            connection.execute(
                "UPDATE create_nik_hires SET checkpoint=?,status=?,message=?,updated_at=? WHERE id=?",
                (stage, status, message, utc_now(), hire_id),
            )
            self._event(connection, hire_id, stage, message)

    def status(self, hire_id: int, status: str, message: str) -> None:
        with self.db.transaction() as connection:
            connection.execute("UPDATE create_nik_hires SET status=?,message=?,updated_at=? WHERE id=?", (status, message, utc_now(), hire_id))
            self._event(connection, hire_id, status, message)

    def record_person(self, hire_id: int, employee_id: str) -> None:
        employee_id = employee_id.strip()
        if not re.fullmatch(r"\d{1,11}", employee_id) or not int(employee_id):
            raise ValueError("Employee ID kosong, placeholder, atau tidak valid.")
        with self.db.transaction() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT * FROM create_nik_hires WHERE id=?", (hire_id,)).fetchone()
            if not row or not row["candidate_id"]:
                raise ValueError("Relasi kandidat belum tersedia.")
            candidate = connection.execute("SELECT * FROM create_nik_candidates WHERE id=?", (row["candidate_id"],)).fetchone()
            for old in (row["employee_id"], candidate["employee_id"]):
                if old and old != employee_id:
                    raise ValueError("NIK PeopleSoft berbeda dengan checkpoint lokal; perlu pemeriksaan.")
            duplicate = connection.execute("SELECT id FROM create_nik_candidates WHERE employee_id=? AND id!=?", (employee_id, row["candidate_id"])).fetchone()
            if duplicate:
                raise ValueError("NIK sudah terkait kandidat lain.")
            now = utc_now()
            timestamp = row["nik_created_at"] or candidate["nik_created_at"] or now
            connection.execute(
                """UPDATE create_nik_hires SET employee_id=?,nik_created_at=?,checkpoint='PERSON_SAVED',
                   status='NIK TERSIMPAN - ADD JOB BELUM SELESAI',updated_at=? WHERE id=?""",
                (employee_id, timestamp, now, hire_id),
            )
            connection.execute(
                "UPDATE create_nik_candidates SET employee_id=?,nik_created_at=?,updated_at=? WHERE id=?",
                (employee_id, timestamp, now, row["candidate_id"]),
            )
            self._event(connection, hire_id, "PERSON_SAVED", "NIK dan tanggal Create NIK tersimpan sebelum Add Job.")
            if row["checkpoint"] not in {"IMPORTED", "PERSON_OPENING", "PERSON_SAVE_REQUESTED", "PERSON_SAVED"}:
                connection.execute("UPDATE create_nik_hires SET checkpoint=? WHERE id=?", (row["checkpoint"], hire_id))

    def record_contract(self, hire_id: int, number: str) -> None:
        if not number.strip():
            raise ValueError("Nomor kontrak belum dapat diverifikasi.")
        with self.db.transaction() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT contract_number FROM create_nik_hires WHERE id=?", (hire_id,)).fetchone()
            if not row:
                raise ValueError("Baris Manage Hires tidak ditemukan.")
            if row["contract_number"] and row["contract_number"] != number.strip():
                raise ValueError("Nomor kontrak berbeda dengan checkpoint lokal; perlu pemeriksaan.")
            connection.execute("UPDATE create_nik_hires SET contract_number=? WHERE id=?", (number.strip(), hire_id))
            self._event(connection, hire_id, "CONTRACT_READY", "Nomor kontrak telah dibaca.")
