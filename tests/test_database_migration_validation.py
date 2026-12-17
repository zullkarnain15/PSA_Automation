from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

from psa_automation.create_nik.database import MIGRATIONS as CREATE_NIK_MIGRATIONS
from psa_automation.create_nik.database import CreateNikDatabase
from psa_automation.database.migrations import MIGRATIONS
from psa_automation.database.repository import Database


def _create_legacy_database(path: Path, migrations: list[tuple[int, str]], version: int) -> None:
    with sqlite3.connect(path) as connection:
        for migration_version, sql in migrations[:version]:
            connection.executescript(sql)
            connection.execute(
                "INSERT INTO schema_version(version, applied_at) VALUES (?, 'fixture')",
                (migration_version,),
            )


def test_main_database_migrates_13_to_14_with_backup_and_rollback(tmp_path: Path) -> None:
    path = tmp_path / "psa_automation.db"
    _create_legacy_database(path, MIGRATIONS, 13)
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT INTO app_settings(key, value_json, updated_at) VALUES ('fixture', '{\"keep\":true}', 'fixture')"
        )
        connection.execute(
            """INSERT INTO id_card_production_batches(
                production_id, production_datetime, template_name, production_type,
                status, created_at, updated_at
            ) VALUES ('FIXTURE-13', '2026-12-17T00:00:00Z', 'Fixture', 'STANDARD', 'SUCCESS', 'fixture', 'fixture')"""
        )

    Database(path).migrate()

    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 14
        assert connection.execute("SELECT value_json FROM app_settings WHERE key='fixture'").fetchone()[0] == '{"keep":true}'
        assert connection.execute("SELECT production_id FROM id_card_production_batches").fetchone()[0] == "FIXTURE-13"
        assert connection.execute("SELECT COUNT(*) FROM id_card_label_exports").fetchone()[0] == 0

    backups = sorted(tmp_path.glob("psa_automation.db.backup-*"))
    assert len(backups) == 1
    rollback = tmp_path / "rollback-main.db"
    shutil.copy2(backups[0], rollback)
    with sqlite3.connect(rollback) as connection:
        assert connection.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 13
        assert connection.execute("SELECT production_id FROM id_card_production_batches").fetchone()[0] == "FIXTURE-13"


def test_create_nik_database_migrates_5_to_6_with_backup_and_data_preservation(tmp_path: Path) -> None:
    path = tmp_path / "review_data.db"
    _create_legacy_database(path, CREATE_NIK_MIGRATIONS, 5)
    with sqlite3.connect(path) as connection:
        connection.execute(
            """INSERT INTO create_nik_candidates(
                batch_id, candidate_folder, candidate_name, status,
                created_at, updated_at
            ) VALUES (1, 'fixture', 'Fixture Person', 'READY', 'fixture', 'fixture')"""
        )
        connection.execute(
            """INSERT INTO create_nik_hires(
                name, name_key, start_date, job, location, company,
                candidate_id, created_at, updated_at
            ) VALUES ('Fixture Person', 'fixture person', '2026-12-17', 'QA', 'HQ', 'PSA', 1, 'fixture', 'fixture')"""
        )

    CreateNikDatabase(path).migrate()

    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 6
        assert connection.execute("SELECT name FROM create_nik_hires").fetchone()[0] == "Fixture Person"
        assert connection.execute("SELECT candidate_id, hire_id FROM create_nik_workspace").fetchone() == (1, 1)
        assert connection.execute("SELECT COUNT(*) FROM create_nik_processed_documents").fetchone()[0] == 0

    backups = sorted(tmp_path.glob("review_data.db.backup-*"))
    assert len(backups) == 1
    rollback = tmp_path / "rollback-create-nik.db"
    shutil.copy2(backups[0], rollback)
    with sqlite3.connect(rollback) as connection:
        assert connection.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 5
        assert connection.execute("SELECT name FROM create_nik_hires").fetchone()[0] == "Fixture Person"
