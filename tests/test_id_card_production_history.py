from pathlib import Path

from openpyxl import load_workbook

from psa_automation.id_card.production_history import ProductionHistoryRepository


def test_production_history_persists_batch_details_and_duplicate_identity(database, tmp_path: Path) -> None:
    repository = ProductionHistoryRepository(database, tmp_path / "workspace")
    photo = tmp_path / "photo.png"
    photo.write_bytes(b"photo-content")
    batch = repository.create_batch(
        template_id=7,
        template_name="PSA ID Card",
        production_type="BATCH",
        total_employee=2,
        output_directory=tmp_path / "output",
    )
    repository.add_detail(
        batch["id"],
        nik="0001",
        employee_name="Budi Santoso",
        data={"company": "PSA", "branch": "AMBON", "jabatan": "Staff"},
        photo_reference=str(photo),
        status="SUCCESS",
        output_file_path=str(tmp_path / "output" / "0001.pdf"),
        snapshot={"template_version": "1"},
    )
    repository.add_detail(
        batch["id"],
        nik="0002",
        employee_name="Sari Gagal",
        data={"company": "PSA", "branch": "AMBON"},
        status="FAILED",
        error_message="Render gagal",
    )
    completed = repository.finish_batch(batch["id"])

    assert completed["production_id"].startswith("PRD-")
    assert completed["status"] == "PARTIAL"
    assert completed["total_success"] == 1
    assert completed["total_failed"] == 1
    detail_snapshot = repository.list_details(batch["id"])[0]["snapshot_json"]
    assert "photo_snapshot_path" in detail_snapshot
    assert repository.duplicate_productions([("PSA", "0001")])[0]["employee_name"] == "Budi Santoso"
    assert repository.duplicate_productions([("OTHER", "0001")]) == []
    assert repository.list_batches({"status": "PARTIAL"})[0]["production_id"] == completed["production_id"]
    assert repository.list_employees({"company": "PSA"})[0]["total_generated"] == 1

    reopened = ProductionHistoryRepository(database, tmp_path / "workspace")
    assert reopened.batch(batch["id"])["production_id"] == completed["production_id"]
    assert len(reopened.list_details(batch["id"])) == 2


def test_production_history_recovers_processing_and_exports_filtered_excel(database, tmp_path: Path) -> None:
    repository = ProductionHistoryRepository(database, tmp_path / "workspace")
    batch = repository.create_batch(
        template_id=None,
        template_name="Test",
        production_type="REPRINT",
        total_employee=1,
        output_directory=tmp_path / "missing-output",
    )
    assert repository.recover_interrupted() == 1
    assert repository.batch(batch["id"])["status"] == "INTERRUPTED"

    export = repository.export_excel(tmp_path / "history.xlsx", {"template": "Test"})
    workbook = load_workbook(export, read_only=True)
    assert workbook.sheetnames == ["Production Summary", "Batch History", "Employee Detail", "Failed Records"]
