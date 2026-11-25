from __future__ import annotations

from pathlib import Path
import random

import pymupdf as fitz
import pytest
from openpyxl import Workbook
from PIL import Image

from psa_automation.employee_documents import (
    EXCEL_MAPPING,
    FIXED_PAGES,
    DocumentPreparationService,
    PdfSplitConfig,
    PdfSplitError,
    PdfSplitService,
    size_to_bytes,
)


def write_pdf(path: Path, pages: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with fitz.open() as document:
        for page_number in range(1, pages + 1):
            page = document.new_page()
            page.insert_text((72, 72), f"PAGE-{page_number}")
        document.save(path)
    return path


def write_mapping(path: Path, headers: list[str], rows: list[list[object]]) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    for cell in sheet["A"][1:]:
        cell.number_format = "@"
    workbook.save(path)
    return path


def write_large_employee_pdf(root: Path) -> Path:
    folder = root / "00100001_ANDI"
    folder.mkdir(parents=True)
    rng = random.Random(7)
    output = folder / "document.pdf"
    with fitz.open() as document:
        for index in range(2):
            image_path = root / f"noise-{index}.jpg"
            pixels = bytes(rng.randrange(256) for _ in range(800 * 1000 * 3))
            Image.frombytes("RGB", (800, 1000), pixels).save(image_path, "JPEG", quality=95)
            page = document.new_page(width=800, height=1000)
            page.insert_image(page.rect, filename=str(image_path))
            image_path.unlink()
        document.save(output)
    return output


def test_size_to_bytes_uses_explicit_decimal_units() -> None:
    assert size_to_bytes("1.05", "MB") == 1_050_000
    assert size_to_bytes("500", "KB") == 500_000
    with pytest.raises(PdfSplitError):
        size_to_bytes("0", "MB")
    with pytest.raises(PdfSplitError):
        size_to_bytes("abc", "KB")


def test_fixed_pages_without_mapping_creates_generic_non_upload_output(tmp_path: Path) -> None:
    source = write_pdf(tmp_path / "master.pdf", 5)
    output = tmp_path / "PDF_Split"
    output.mkdir()
    service = PdfSplitService()
    config = PdfSplitConfig(
        FIXED_PAGES, source, output, pages_per_file=2,
        use_employee_mapping=False, auto_compress=False,
    )

    plan = service.validate(config)
    assert plan.valid
    assert [(item.page_from, item.page_to) for item in plan.items] == [(1, 2), (3, 4), (5, 5)]
    assert plan.warnings

    result = service.process(plan)
    assert [item.path.name for item in result.outputs] == [
        "Pages_001-002.pdf", "Pages_003-004.pdf", "Page_005.pdf",
    ]
    assert all(item.upload_readiness == "NOT READY" for item in result.outputs)
    assert source.is_file()


def test_fixed_pages_mapping_preserves_nik_and_creates_scannable_folders(tmp_path: Path) -> None:
    source = write_pdf(tmp_path / "master.pdf", 4)
    mapping = write_mapping(
        tmp_path / "mapping.xlsx", ["NIK", "NAMA"],
        [["00100001", "ANDI"], ["00100002", "BUDI"]],
    )
    output = tmp_path / "PDF_Split"
    output.mkdir()
    service = PdfSplitService()
    plan = service.validate(PdfSplitConfig(
        FIXED_PAGES, source, output, pages_per_file=2,
        mapping_file=mapping, use_employee_mapping=True, auto_compress=False,
    ))

    assert plan.valid, plan.errors
    result = service.process(plan)
    assert {path.name for path in result.batch_folder.iterdir()} == {
        "00100001_ANDI", "00100002_BUDI",
    }
    assert [item.path.name for item in result.outputs] == ["00100001_001.pdf", "00100002_001.pdf"]
    assert all(item.upload_readiness == "READY" for item in result.outputs)


def test_excel_mapping_blocks_overlap_and_unmapped_pages_until_approved(tmp_path: Path) -> None:
    source = write_pdf(tmp_path / "master.pdf", 5)
    output = tmp_path / "PDF_Split"
    output.mkdir()
    service = PdfSplitService()
    overlap = write_mapping(
        tmp_path / "overlap.xlsx", ["NIK", "NAMA", "START_PAGE", "END_PAGE"],
        [["001", "ANDI", 1, 3], ["002", "BUDI", 3, 4]],
    )
    plan = service.validate(PdfSplitConfig(
        EXCEL_MAPPING, source, output, mapping_file=overlap,
        use_employee_mapping=True,
    ))
    assert not plan.valid
    assert any("overlap" in error for error in plan.errors)

    mapping = write_mapping(
        tmp_path / "unmapped.xlsx", ["NIK", "NAMA", "START_PAGE", "END_PAGE"],
        [["001", "ANDI", 1, 2], ["002", "BUDI", 4, 5]],
    )
    blocked = service.validate(PdfSplitConfig(
        EXCEL_MAPPING, source, output, mapping_file=mapping,
        use_employee_mapping=True, allow_unmapped_pages=False,
    ))
    approved = service.validate(PdfSplitConfig(
        EXCEL_MAPPING, source, output, mapping_file=mapping,
        use_employee_mapping=True, allow_unmapped_pages=True,
    ))
    assert not blocked.valid and blocked.unmapped_pages == (3,)
    assert approved.valid and approved.warnings


def test_mapping_rejects_numeric_and_duplicate_nik(tmp_path: Path) -> None:
    source = write_pdf(tmp_path / "master.pdf", 2)
    output = tmp_path / "PDF_Split"
    output.mkdir()
    numeric = write_mapping(
        tmp_path / "numeric.xlsx", ["NIK", "NAMA"], [[1001, "ANDI"], ["002", "BUDI"]],
    )
    duplicate = write_mapping(
        tmp_path / "duplicate.xlsx", ["NIK", "NAMA"], [["001", "ANDI"], ["001", "ANDI LAIN"]],
    )
    service = PdfSplitService()

    numeric_plan = service.validate(PdfSplitConfig(
        FIXED_PAGES, source, output, mapping_file=numeric,
        use_employee_mapping=True,
    ))
    duplicate_plan = service.validate(PdfSplitConfig(
        FIXED_PAGES, source, output, mapping_file=duplicate,
        use_employee_mapping=True,
    ))
    assert any("Text" in error for error in numeric_plan.errors)
    assert any("duplikat" in error for error in duplicate_plan.errors)


def test_processing_detects_source_changed_after_preview(tmp_path: Path) -> None:
    source = write_pdf(tmp_path / "master.pdf", 1)
    output = tmp_path / "PDF_Split"
    output.mkdir()
    service = PdfSplitService()
    plan = service.validate(PdfSplitConfig(FIXED_PAGES, source, output))
    source.write_bytes(source.read_bytes() + b"changed")

    with pytest.raises(PdfSplitError, match="berubah setelah preview"):
        service.process(plan)


def test_template_uses_text_nik_column(tmp_path: Path) -> None:
    output = PdfSplitService.create_template(tmp_path / "template.xlsx", include_ranges=True)
    from openpyxl import load_workbook

    workbook = load_workbook(output)
    try:
        sheet = workbook.active
        assert [cell.value for cell in sheet[1]] == ["NIK", "NAMA", "START_PAGE", "END_PAGE"]
        assert sheet["A2"].value == "00100001"
        assert sheet["A2"].number_format == "@"
    finally:
        workbook.close()


def test_configured_split_above_upload_limit_is_archived_but_not_queued_ready(
    database, tmp_path: Path,
) -> None:
    root = tmp_path / "source"
    source = write_large_employee_pdf(root)
    assert source.stat().st_size > 1_050_000

    summary = DocumentPreparationService(database).prepare(
        root, tmp_path / "Upload_Staging", "PREPARE_ONLY",
        attachment_description="Employee document",
        split_max_bytes=5_000_000,
    )
    queue = database.upload_queue(summary.batch_id)

    assert summary.ready_parts == 0
    assert summary.needs_review == 1
    assert len(queue) == 1
    assert queue[0]["status"] == "NEEDS_REVIEW"
    assert Path(queue[0]["archive_path"]).is_file()
