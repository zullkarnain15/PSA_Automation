import json
from pathlib import Path

import pymupdf as fitz
from PIL import Image

from psa_automation.id_card.template_studio import (
    EmployeeMasterRepository,
    TemplateRepository,
    TemplateRenderer,
)


def test_template_repository_supports_crud_and_persistent_elements(database, tmp_path: Path) -> None:
    background = tmp_path / "background.png"
    Image.new("RGB", (856, 540), "#EAF2FF").save(background)
    repository = TemplateRepository(database, tmp_path / "workspace")

    created = repository.import_template(background, "Employee Card")
    assert created.width_mm == 85.60
    assert created.height_mm == 53.98
    assert created.thumbnail_path and created.thumbnail_path.exists()

    updated = repository.update(
        created.id,
        front_elements=[{"id": "name", "type": "text", "x": 1, "y": 2}],
        back_elements=[{"id": "back", "type": "shape", "x": 1, "y": 2}],
    )
    assert updated.front_elements[0]["id"] == "name"
    assert updated.back_elements[0]["id"] == "back"

    duplicate = repository.duplicate(created.id, "Employee Card Copy")
    repository.set_default(duplicate.id)
    assert repository.get(duplicate.id).is_default
    repository.rename(duplicate.id, "Renamed Card")
    assert repository.get(duplicate.id).name == "Renamed Card"
    repository.delete(created.id)
    assert [item.name for item in repository.list()] == ["Renamed Card"]


def test_employee_master_fields_are_discovered_from_existing_import_rows(database) -> None:
    with database.transaction() as connection:
        batch_id = connection.execute(
            """INSERT INTO import_batches(
                source_path, source_filename, source_sha256, sheet_name, header_row,
                selected_module, status, imported_at
            ) VALUES ('source.xlsx','source.xlsx','hash','Sheet0',2,'BOTH','IMPORTED','now')"""
        ).lastrowid
        connection.execute(
            """INSERT INTO import_rows(
                batch_id, source_row_number, nik_masked, nik_value, raw_data_json,
                normalized_data_json, validation_result_json, created_at
            ) VALUES (?,?,?,?,?,?,?,?)""",
            (
                batch_id, 2, "00000000001", "00000000001",
                json.dumps({"nama": "Budi Santoso", "custom_department": "Operations"}),
                json.dumps({"nik": "00000000001", "nama": "Budi Santoso"}),
                "{}", "now",
            ),
        )

    repository = EmployeeMasterRepository(database)
    records = repository.list()
    assert records[0].display_name == "Budi Santoso"
    assert records[0].values["custom_department"] == "Operations"
    assert "custom_department" in repository.fields()


def test_employee_master_card_fields_hide_operational_idn_columns(database) -> None:
    with database.transaction() as connection:
        batch_id = connection.execute(
            """INSERT INTO import_batches(
                source_path, source_filename, source_sha256, sheet_name, header_row,
                selected_module, status, imported_at
            ) VALUES ('source.xlsx','source.xlsx','hash-card-fields','Sheet0',2,'BOTH','IMPORTED','now')"""
        ).lastrowid
        connection.execute(
            """INSERT INTO import_rows(
                batch_id, source_row_number, nik_masked, nik_value, raw_data_json,
                normalized_data_json, validation_result_json, created_at
            ) VALUES (?,?,?,?,?,?,?,?)""",
            (
                batch_id, 2, "00000000002", "00000000002",
                json.dumps({
                    "nama": "Sari Card",
                    "jabatan": "Supervisor",
                    "status_data_idn": "A",
                    "kelas_rawat": 1,
                    "effective_date": "2026-12-13",
                }),
                json.dumps({"nik": "00000000002", "nama": "Sari Card"}),
                "{}", "now",
            ),
        )

    fields = EmployeeMasterRepository(database).card_fields()
    assert "nama" in fields
    assert "jabatan" in fields
    assert "status_data_idn" not in fields
    assert "kelas_rawat" not in fields
    assert "effective_date" not in fields


def test_renderer_shrinks_long_name_until_pdf_accepts_textbox(database, tmp_path: Path) -> None:
    background = tmp_path / "background.png"
    Image.new("RGB", (856, 540), "#EAF2FF").save(background)
    repository = TemplateRepository(database, tmp_path / "workspace")
    template = repository.import_template(background, "Long Name Card")
    template = repository.update(
        template.id,
        front_elements=[
            {
                "id": "employee_name",
                "type": "text",
                "x": 3,
                "y": 20,
                "width": 48.4,
                "height": 7,
                "z": 1,
                "visible": True,
                "binding": "nama",
                "font_family": "Segoe UI",
                "font_size": 11,
                "bold": True,
                "auto_shrink": True,
                "min_font_size": 7,
                "align": "center",
                "case": "uppercase",
                "color": "#000000",
            }
        ],
    )

    payload = TemplateRenderer().render_pdf(template, {"nama": "ABBRAR ANANDA SANTOSA"})
    with fitz.open(stream=payload, filetype="pdf") as document:
        assert "ABBRAR ANANDA SANTOSA" in document[0].get_text()
    assert TemplateRenderer().overflow_warnings(template, {"nama": "ABBRAR ANANDA SANTOSA"}) == []
