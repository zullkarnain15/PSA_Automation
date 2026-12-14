from pathlib import Path

import pymupdf as fitz

from psa_automation.id_card.label_print import LABEL_PRESETS, LabelPrintService


def _batch_with_details(repository, total: int = 0):
    return repository.create_batch(
        template_id=1,
        template_name="PSA ID Card",
        production_type="BATCH",
        total_employee=total,
        output_directory=Path("output"),
    )


def test_label_groups_by_branch_preserves_same_first_name_and_deduplicates_nik(database, tmp_path: Path) -> None:
    service = LabelPrintService(database, tmp_path / "workspace")
    batch = _batch_with_details(service.history, total=4)
    for nik, name, branch in (
        ("100", "Budi Santoso", " Bandung 01 "),
        ("101", "Budi Pratama", "BANDUNG 01"),
        ("102", "Siti Rahma", "Jakarta"),
        ("100", "Budi Duplikat", "Jakarta"),
    ):
        service.history.add_detail(batch["id"], nik=nik, employee_name=name, data={"branch": branch}, status="SUCCESS")

    groups, review = service.groups_for_batch(batch["id"])
    assert not review
    assert [group.branch_name for group in groups] == ["BANDUNG 01", "JAKARTA"]
    assert [employee.first_name for employee in groups[0].employees] == ["Budi", "Budi"]
    assert sum(len(group.employees) for group in groups) == 3


def test_label_layout_supports_multilabel_both_presets_and_exact_page_size(database, tmp_path: Path) -> None:
    service = LabelPrintService(database, tmp_path / "workspace")
    batch = _batch_with_details(service.history, total=50)
    for index in range(50):
        service.history.add_detail(
            batch["id"],
            nik=str(index + 1),
            employee_name=f"Employee{index + 1:03d} Santoso",
            data={"branch": "CABANG DENGAN NAMA PANJANG"},
            status="SUCCESS",
        )
    for preset_name, preset in LABEL_PRESETS.items():
        layout = service.build_layout(batch["id"], preset_name=preset_name, selected_branches={"CABANG DENGAN NAMA PANJANG"})
        assert layout.label_count == 1
        assert layout.selected_employee_count == 50
        output = service.export_pdf(batch["id"], layout, tmp_path / f"{preset_name}.pdf")
        with fitz.open(output) as document:
            assert abs(document[0].rect.width - preset.page_width_mm * 72 / 25.4) < 0.1
            assert abs(document[0].rect.height - preset.page_height_mm * 72 / 25.4) < 0.1
            text = "\n".join(page.get_text() for page in document)
            assert "CABANG DENGAN NAMA PANJANG" in text
            assert "Employee" in text or "EMPLOYEE" in text
            assert "dst." in text
    assert len(service.history.label_exports(batch["id"])) == 2


def test_label_summarizes_more_than_three_names_per_branch(database, tmp_path: Path) -> None:
    service = LabelPrintService(database, tmp_path / "workspace")
    batch = _batch_with_details(service.history, total=5)
    for index in range(5):
        service.history.add_detail(
            batch["id"],
            nik=str(index + 1),
            employee_name=f"Employee {index + 1}",
            data={"branch": "CABANG A"},
            status="SUCCESS",
        )

    layout = service.build_layout(batch["id"], preset_name="Tom & Jerry 103")

    assert layout.selected_employee_count == 5
    assert layout.label_count == 1
    assert layout.placements[0].names == ("Employee", "Employee", "Employee", "dst.")


def test_label_missing_branch_is_reviewed_and_not_printed(database, tmp_path: Path) -> None:
    service = LabelPrintService(database, tmp_path / "workspace")
    batch = _batch_with_details(service.history, total=1)
    service.history.add_detail(batch["id"], nik="999", employee_name="No Branch", data={}, status="SUCCESS")
    groups, review = service.groups_for_batch(batch["id"])
    assert groups == []
    assert review[0]["reason"]


def test_print_pdf_targets_named_windows_printer(monkeypatch, tmp_path: Path) -> None:
    calls: list[tuple[Path, str, str]] = []

    monkeypatch.setattr(
        "os.startfile",
        lambda path, operation="open", arguments="": calls.append(
            (Path(path), operation, arguments)
        ),
        raising=False,
    )

    output = tmp_path / "labels.pdf"
    LabelPrintService.print_pdf(output, "Front Desk Printer")

    assert calls == [(output, "printto", "Front Desk Printer")]
