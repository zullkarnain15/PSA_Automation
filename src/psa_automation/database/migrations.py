MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS import_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_path TEXT NOT NULL,
            source_filename TEXT NOT NULL,
            source_sha256 TEXT NOT NULL,
            sheet_name TEXT NOT NULL,
            header_row INTEGER NOT NULL,
            selected_module TEXT NOT NULL,
            total_rows INTEGER NOT NULL DEFAULT 0,
            valid_rows INTEGER NOT NULL DEFAULT 0,
            invalid_rows INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            imported_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS import_rows (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id INTEGER NOT NULL REFERENCES import_batches(id) ON DELETE CASCADE,
            source_row_number INTEGER NOT NULL,
            nik_masked TEXT NOT NULL,
            nik_value TEXT,
            raw_data_json TEXT NOT NULL,
            normalized_data_json TEXT NOT NULL,
            validation_result_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(batch_id, source_row_number)
        );
        CREATE TABLE IF NOT EXISTS operations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id INTEGER NOT NULL REFERENCES import_batches(id) ON DELETE CASCADE,
            import_row_id INTEGER NOT NULL REFERENCES import_rows(id) ON DELETE CASCADE,
            module TEXT NOT NULL,
            status TEXT NOT NULL,
            attempt_count INTEGER NOT NULL DEFAULT 0,
            started_at TEXT,
            finished_at TEXT,
            error_code TEXT,
            error_message TEXT,
            existing_values_json TEXT,
            applied_values_json TEXT,
            UNIQUE(import_row_id, module)
        );
        CREATE TABLE IF NOT EXISTS field_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            operation_id INTEGER NOT NULL REFERENCES operations(id) ON DELETE CASCADE,
            field_name TEXT NOT NULL,
            source_value TEXT,
            existing_value TEXT,
            applied_value TEXT,
            verification_value TEXT,
            result TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_import_rows_batch ON import_rows(batch_id);
        CREATE INDEX IF NOT EXISTS idx_operations_status ON operations(status);
        """,
    ),
    (
        2,
        """
        ALTER TABLE operations ADD COLUMN verification_values_json TEXT;
        ALTER TABLE operations ADD COLUMN screenshot_path TEXT;
        CREATE TABLE IF NOT EXISTS operation_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            operation_id INTEGER NOT NULL REFERENCES operations(id) ON DELETE CASCADE,
            attempt_number INTEGER NOT NULL,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            error_code TEXT,
            error_message TEXT,
            screenshot_path TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(operation_id, attempt_number)
        );
        CREATE INDEX IF NOT EXISTS idx_operation_attempts_operation ON operation_attempts(operation_id);
        """,
    ),
    (
        3,
        """
        ALTER TABLE operations ADD COLUMN session_recovered INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE operations ADD COLUMN cancelled_at TEXT;
        """,
    ),
    (
        4,
        """
        CREATE TABLE IF NOT EXISTS upload_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_root TEXT NOT NULL,
            archive_root TEXT NOT NULL,
            processing_mode TEXT NOT NULL,
            status TEXT NOT NULL,
            total_employees INTEGER NOT NULL DEFAULT 0,
            total_sources INTEGER NOT NULL DEFAULT 0,
            total_parts INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS employee_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id INTEGER NOT NULL REFERENCES upload_batches(id) ON DELETE CASCADE,
            nik TEXT NOT NULL,
            employee_name TEXT NOT NULL,
            employee_folder TEXT NOT NULL,
            source_path TEXT NOT NULL,
            source_sha256 TEXT NOT NULL,
            source_size INTEGER NOT NULL,
            status TEXT NOT NULL,
            reused_from_document_id INTEGER REFERENCES employee_documents(id),
            error_code TEXT,
            error_message TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(batch_id, source_path)
        );
        CREATE TABLE IF NOT EXISTS document_parts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL REFERENCES employee_documents(id) ON DELETE CASCADE,
            nik TEXT NOT NULL,
            part_number INTEGER NOT NULL,
            archive_path TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            page_from INTEGER NOT NULL,
            page_to INTEGER NOT NULL,
            status TEXT NOT NULL,
            attempt_count INTEGER NOT NULL DEFAULT 0,
            uploaded_at TEXT,
            error_code TEXT,
            error_message TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(document_id, part_number)
        );
        CREATE TABLE IF NOT EXISTS upload_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            part_id INTEGER NOT NULL REFERENCES document_parts(id) ON DELETE CASCADE,
            attempt_number INTEGER NOT NULL,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            error_code TEXT,
            error_message TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(part_id, attempt_number)
        );
        CREATE INDEX IF NOT EXISTS idx_upload_documents_hash ON employee_documents(source_path, source_sha256);
        CREATE INDEX IF NOT EXISTS idx_document_parts_status ON document_parts(status);
        CREATE INDEX IF NOT EXISTS idx_document_parts_nik_number ON document_parts(nik, part_number);
        """,
    ),
    (
        5,
        """
        CREATE TABLE IF NOT EXISTS upload_scan_issues (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id INTEGER NOT NULL REFERENCES upload_batches(id) ON DELETE CASCADE,
            issue_code TEXT NOT NULL,
            source_path TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_upload_scan_issues_batch
            ON upload_scan_issues(batch_id);
        """,
    ),
    (
        6,
        """
        ALTER TABLE upload_batches
            ADD COLUMN protect_pdf INTEGER NOT NULL DEFAULT 0;
        """,
    ),
    (
        7,
        """
        ALTER TABLE upload_batches
            ADD COLUMN password_mode TEXT NOT NULL DEFAULT 'NONE';
        UPDATE upload_batches
            SET password_mode='NIK' WHERE protect_pdf=1;
        """,
    ),
    (
        8,
        """
        ALTER TABLE employee_documents
            ADD COLUMN source_count INTEGER NOT NULL DEFAULT 1;
        ALTER TABLE employee_documents
            ADD COLUMN source_manifest_json TEXT;
        """,
    ),
    (
        9,
        """
        ALTER TABLE upload_batches
            ADD COLUMN attachment_description TEXT NOT NULL DEFAULT '';
        """,
    ),
    (
        10,
        """
        CREATE TABLE IF NOT EXISTS id_card_photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scan_root TEXT NOT NULL,
            source_path TEXT NOT NULL UNIQUE,
            source_sha256 TEXT NOT NULL,
            source_size INTEGER NOT NULL,
            modified_ns INTEGER NOT NULL,
            emplid TEXT NOT NULL,
            employee_name TEXT NOT NULL,
            branch TEXT NOT NULL,
            original_width INTEGER NOT NULL,
            original_height INTEGER NOT NULL,
            status TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            adjustment_json TEXT NOT NULL DEFAULT '{}',
            processing_config_json TEXT NOT NULL DEFAULT '{}',
            alpha_cache_key TEXT,
            processed_path TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_id_card_photos_root ON id_card_photos(scan_root);
        CREATE INDEX IF NOT EXISTS idx_id_card_photos_hash ON id_card_photos(source_sha256);
        CREATE INDEX IF NOT EXISTS idx_id_card_photos_status ON id_card_photos(status);
        CREATE TABLE IF NOT EXISTS id_card_alpha_cache (
            cache_key TEXT PRIMARY KEY,
            source_sha256 TEXT NOT NULL,
            model_id TEXT NOT NULL,
            model_version TEXT NOT NULL,
            preprocessing_signature TEXT NOT NULL,
            alpha_path TEXT NOT NULL,
            width INTEGER NOT NULL,
            height INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            last_used_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_id_card_alpha_source ON id_card_alpha_cache(source_sha256);
        """,
    ),
    (
        11,
        """
        CREATE TABLE IF NOT EXISTS id_card_face_cache (
            cache_key TEXT PRIMARY KEY,
            source_sha256 TEXT NOT NULL,
            model_id TEXT NOT NULL,
            model_version TEXT NOT NULL,
            preprocessing_signature TEXT NOT NULL,
            detections_json TEXT NOT NULL,
            inference_seconds REAL NOT NULL,
            created_at TEXT NOT NULL,
            last_used_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_id_card_face_source
            ON id_card_face_cache(source_sha256);
        """,
    ),
    (
        12,
        """
        CREATE TABLE IF NOT EXISTS id_card_templates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            source_path TEXT NOT NULL DEFAULT '',
            asset_path TEXT NOT NULL,
            thumbnail_path TEXT,
            width_mm REAL NOT NULL,
            height_mm REAL NOT NULL,
            orientation TEXT NOT NULL,
            front_json TEXT NOT NULL DEFAULT '[]',
            back_json TEXT NOT NULL DEFAULT '[]',
            is_default INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_id_card_templates_default
            ON id_card_templates(is_default);
        """,
    ),
    (
        13,
        """
        CREATE TABLE IF NOT EXISTS id_card_production_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            production_id TEXT NOT NULL UNIQUE,
            production_datetime TEXT NOT NULL,
            template_id INTEGER,
            template_name TEXT NOT NULL,
            template_version TEXT NOT NULL DEFAULT '1',
            production_type TEXT NOT NULL,
            company TEXT NOT NULL DEFAULT '',
            total_employee INTEGER NOT NULL DEFAULT 0,
            total_success INTEGER NOT NULL DEFAULT 0,
            total_failed INTEGER NOT NULL DEFAULT 0,
            total_skipped INTEGER NOT NULL DEFAULT 0,
            output_directory TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,
            duration_seconds REAL,
            created_by TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            original_production_reference TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS id_card_production_details (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id INTEGER NOT NULL REFERENCES id_card_production_batches(id) ON DELETE CASCADE,
            nik TEXT NOT NULL,
            employee_name TEXT NOT NULL DEFAULT '',
            company TEXT NOT NULL DEFAULT '',
            branch TEXT NOT NULL DEFAULT '',
            department TEXT NOT NULL DEFAULT '',
            job_title TEXT NOT NULL DEFAULT '',
            photo_reference TEXT NOT NULL DEFAULT '',
            photo_hash TEXT NOT NULL DEFAULT '',
            output_file_path TEXT NOT NULL DEFAULT '',
            pdf_page_number INTEGER,
            card_position TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,
            error_message TEXT NOT NULL DEFAULT '',
            production_timestamp TEXT NOT NULL,
            original_production_reference TEXT,
            reprint_reason TEXT NOT NULL DEFAULT '',
            snapshot_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_id_card_production_batches_datetime
            ON id_card_production_batches(production_datetime);
        CREATE INDEX IF NOT EXISTS idx_id_card_production_batches_status
            ON id_card_production_batches(status);
        CREATE INDEX IF NOT EXISTS idx_id_card_production_batches_type
            ON id_card_production_batches(production_type);
        CREATE INDEX IF NOT EXISTS idx_id_card_production_details_batch
            ON id_card_production_details(batch_id);
        CREATE INDEX IF NOT EXISTS idx_id_card_production_details_nik
            ON id_card_production_details(nik);
        CREATE INDEX IF NOT EXISTS idx_id_card_production_details_company
            ON id_card_production_details(company);
        CREATE INDEX IF NOT EXISTS idx_id_card_production_details_status
            ON id_card_production_details(status);
        """,
    ),
    (
        14,
        """
        CREATE TABLE IF NOT EXISTS id_card_label_exports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id INTEGER NOT NULL REFERENCES id_card_production_batches(id) ON DELETE CASCADE,
            preset_name TEXT NOT NULL,
            output_path TEXT NOT NULL,
            printer_name TEXT NOT NULL DEFAULT '',
            offset_x_mm REAL NOT NULL DEFAULT 0,
            offset_y_mm REAL NOT NULL DEFAULT 0,
            start_position INTEGER NOT NULL DEFAULT 0,
            label_count INTEGER NOT NULL DEFAULT 0,
            sheet_count INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_id_card_label_exports_batch
            ON id_card_label_exports(batch_id);
        CREATE INDEX IF NOT EXISTS idx_id_card_label_exports_created
            ON id_card_label_exports(created_at);
        """,
    ),
]

