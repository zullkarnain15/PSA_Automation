from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from psa_automation.database import Database
from psa_automation.database.repository import utc_now
from psa_automation.id_card.models import (
    PhotoAdjustment,
    PhotoProcessingConfig,
    PhotoRecord,
    PhotoScanItem,
    PhotoStatus,
)


class IdCardPhotoRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def upsert_scan_item(self, root: Path, item: PhotoScanItem) -> int:
        now = utc_now()
        with self.database.transaction() as connection:
            existing = connection.execute(
                "SELECT * FROM id_card_photos WHERE source_path=?",
                (str(item.source_path),),
            ).fetchone()
            if existing is None and item.status is not PhotoStatus.ERROR:
                relocated = connection.execute(
                    "SELECT * FROM id_card_photos WHERE source_sha256=? ORDER BY updated_at DESC LIMIT 1",
                    (item.source_hash,),
                ).fetchone()
                if relocated is not None and not Path(relocated["source_path"]).exists():
                    connection.execute(
                        "UPDATE id_card_photos SET source_path=?, scan_root=?, updated_at=? WHERE id=?",
                        (str(item.source_path), str(root), now, relocated["id"]),
                    )
                    existing = connection.execute(
                        "SELECT * FROM id_card_photos WHERE id=?", (relocated["id"],)
                    ).fetchone()
            if existing is not None:
                same_source = existing["source_sha256"] == item.source_hash
                status = existing["status"] if same_source and existing["status"] == "READY" else item.status.value
                notes = existing["notes"] if same_source and existing["status"] == "READY" else item.notes
                adjustment = existing["adjustment_json"] if same_source else PhotoAdjustment().to_json()
                config = existing["processing_config_json"] if same_source else PhotoProcessingConfig().to_json()
                alpha_key = existing["alpha_cache_key"] if same_source else None
                processed_path = existing["processed_path"] if same_source else None
                connection.execute(
                    """
                    UPDATE id_card_photos
                    SET scan_root=?, source_sha256=?, source_size=?, modified_ns=?, emplid=?,
                        employee_name=?, branch=?, original_width=?, original_height=?, status=?, notes=?,
                        adjustment_json=?, processing_config_json=?, alpha_cache_key=?, processed_path=?,
                        updated_at=?
                    WHERE id=?
                    """,
                    (
                        str(root), item.source_hash, item.source_size, item.modified_ns, item.emplid,
                        item.employee_name, item.branch, item.width, item.height, status, notes,
                        adjustment, config, alpha_key, processed_path,
                        now, existing["id"],
                    ),
                )
                return int(existing["id"])
            prior = connection.execute(
                "SELECT adjustment_json, processing_config_json FROM id_card_photos WHERE source_sha256=? ORDER BY updated_at DESC LIMIT 1",
                (item.source_hash,),
            ).fetchone()
            adjustment = prior["adjustment_json"] if prior else PhotoAdjustment().to_json()
            config = prior["processing_config_json"] if prior else PhotoProcessingConfig().to_json()
            cursor = connection.execute(
                """
                INSERT INTO id_card_photos(
                    scan_root, source_path, source_sha256, source_size, modified_ns, emplid,
                    employee_name, branch, original_width, original_height, status, notes,
                    adjustment_json, processing_config_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(root), str(item.source_path), item.source_hash, item.source_size,
                    item.modified_ns, item.emplid, item.employee_name, item.branch, item.width,
                    item.height, item.status.value, item.notes, adjustment, config, now, now,
                ),
            )
            return int(cursor.lastrowid)

    def list_records(self, root: Path | None = None) -> list[PhotoRecord]:
        sql = "SELECT * FROM id_card_photos"
        params: tuple[Any, ...] = ()
        if root is not None:
            sql += " WHERE scan_root=?"
            params = (str(root.resolve()),)
        sql += " ORDER BY employee_name COLLATE NOCASE, emplid"
        with self.database.connect() as connection:
            rows = connection.execute(sql, params).fetchall()
        return [PhotoRecord.from_row(dict(row)) for row in rows]

    def get(self, record_id: int) -> PhotoRecord:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM id_card_photos WHERE id=?", (record_id,)
            ).fetchone()
        if row is None:
            raise KeyError(f"Photo record not found: {record_id}")
        return PhotoRecord.from_row(dict(row))

    def delete_records(self, record_ids: Iterable[int]) -> int:
        ids = tuple(dict.fromkeys(int(record_id) for record_id in record_ids))
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        with self.database.transaction() as connection:
            cursor = connection.execute(
                f"DELETE FROM id_card_photos WHERE id IN ({placeholders})",
                ids,
            )
        return int(cursor.rowcount)

    def update_result(
        self,
        record_id: int,
        *,
        status: PhotoStatus,
        notes: str,
        config: PhotoProcessingConfig,
        adjustment: PhotoAdjustment,
        alpha_cache_key: str | None,
        processed_path: Path | None,
    ) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                """
                UPDATE id_card_photos
                SET status=?, notes=?, processing_config_json=?, adjustment_json=?,
                    alpha_cache_key=?, processed_path=?, updated_at=?
                WHERE id=?
                """,
                (
                    status.value, notes, config.to_json(), adjustment.to_json(),
                    alpha_cache_key, str(processed_path) if processed_path else None,
                    utc_now(), record_id,
                ),
            )

    def find_alpha_cache(self, cache_key: str) -> dict[str, Any] | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM id_card_alpha_cache WHERE cache_key=?", (cache_key,)
            ).fetchone()
        return dict(row) if row else None

    def save_alpha_cache(
        self,
        *,
        cache_key: str,
        source_hash: str,
        model_id: str,
        model_version: str,
        preprocessing_signature: str,
        alpha_path: Path,
        width: int,
        height: int,
    ) -> None:
        now = utc_now()
        with self.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO id_card_alpha_cache(
                    cache_key, source_sha256, model_id, model_version,
                    preprocessing_signature, alpha_path, width, height, created_at, last_used_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET alpha_path=excluded.alpha_path,
                    width=excluded.width, height=excluded.height, last_used_at=excluded.last_used_at
                """,
                (
                    cache_key, source_hash, model_id, model_version, preprocessing_signature,
                    str(alpha_path), width, height, now, now,
                ),
            )

    def touch_alpha_cache(self, cache_key: str) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                "UPDATE id_card_alpha_cache SET last_used_at=? WHERE cache_key=?",
                (utc_now(), cache_key),
            )

    def find_face_cache(self, cache_key: str) -> dict[str, Any] | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM id_card_face_cache WHERE cache_key=?", (cache_key,)
            ).fetchone()
        return dict(row) if row else None

    def save_face_cache(
        self,
        *,
        cache_key: str,
        source_hash: str,
        model_id: str,
        model_version: str,
        preprocessing_signature: str,
        detections: list[dict[str, Any]],
        inference_seconds: float,
    ) -> None:
        now = utc_now()
        with self.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO id_card_face_cache(
                    cache_key, source_sha256, model_id, model_version,
                    preprocessing_signature, detections_json, inference_seconds,
                    created_at, last_used_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    detections_json=excluded.detections_json,
                    inference_seconds=excluded.inference_seconds,
                    last_used_at=excluded.last_used_at
                """,
                (
                    cache_key, source_hash, model_id, model_version,
                    preprocessing_signature,
                    json.dumps(detections, separators=(",", ":")),
                    inference_seconds, now, now,
                ),
            )

    def touch_face_cache(self, cache_key: str) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                "UPDATE id_card_face_cache SET last_used_at=? WHERE cache_key=?",
                (utc_now(), cache_key),
            )

    def replace_source(self, record_id: int, item: PhotoScanItem) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                """
                UPDATE id_card_photos
                SET source_path=?, source_sha256=?, source_size=?, modified_ns=?,
                    original_width=?, original_height=?, status='REVIEW', notes=?,
                    adjustment_json='{}', processing_config_json='{}', alpha_cache_key=NULL,
                    processed_path=NULL, updated_at=?
                WHERE id=?
                """,
                (
                    str(item.source_path), item.source_hash, item.source_size, item.modified_ns,
                    item.width, item.height, "Foto pengganti siap diproses.", utc_now(), record_id,
                ),
            )

    def save_adjustment(
        self,
        record_id: int,
        adjustment: PhotoAdjustment,
        config: PhotoProcessingConfig,
        processed_path: Path,
        status: PhotoStatus,
        notes: str,
    ) -> None:
        adjustment.validate()
        config.validate()
        self.update_result(
            record_id,
            status=status,
            notes=notes,
            config=config,
            adjustment=adjustment,
            alpha_cache_key=self.get(record_id).alpha_cache_key,
            processed_path=processed_path,
        )
