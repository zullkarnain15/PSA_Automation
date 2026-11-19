from __future__ import annotations

import hashlib
from pathlib import Path

import pymupdf as fitz
import pytest

from psa_automation.employee_documents import (
    EmployeeDocumentScanner,
    FolderNameError,
    parse_employee_folder_name,
)


def write_file(path: Path, payload: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def write_pdf(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with fitz.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), text)
        document.save(path)
    return path


def test_folder_parser_preserves_leading_zero_and_splits_first_underscore() -> None:
    assert parse_employee_folder_name("00001234567_BUDI_SANTOSO") == (
        "00001234567",
        "BUDI_SANTOSO",
    )


@pytest.mark.parametrize(
    "folder_name",
    (
        "90000000001",
        "_BUDI SANTOSO",
        "ABC_BUDI SANTOSO",
        "900000000010_BUDI SANTOSO",
        "90000000001_",
        "１２３_BUDI SANTOSO",
    ),
)
def test_folder_parser_rejects_invalid_folder_names(folder_name: str) -> None:
    with pytest.raises(FolderNameError):
        parse_employee_folder_name(folder_name)


def test_scanner_finds_multiple_case_insensitive_pdfs_in_deterministic_order(tmp_path: Path) -> None:
    budi = tmp_path / "90000000001_BUDI SANTOSO"
    siti = tmp_path / "90000000002_SITI AMINAH"
    write_pdf(budi / "z_KONTRAK.PDF", "contract")
    write_pdf(budi / "a_IJAZAH.pdf", "certificate")
    write_file(budi / "notes.txt", b"ignored")
    write_pdf(siti / "nested" / "DOCUMENT.PdF", "document")

    result = EmployeeDocumentScanner().scan(tmp_path)

    assert result.employee_count == 2
    assert result.pdf_count == 3
    assert [(item.nik, item.relative_path.as_posix()) for item in result.documents] == [
        ("90000000001", "a_IJAZAH.pdf"),
        ("90000000001", "z_KONTRAK.PDF"),
        ("90000000002", "nested/DOCUMENT.PdF"),
    ]
    assert not any(item.source_path.name == "notes.txt" for item in result.documents)


def test_scanner_reports_invalid_empty_and_duplicate_nik_folders(tmp_path: Path) -> None:
    write_pdf(tmp_path / "folder salah" / "document.pdf", "invalid")
    (tmp_path / "90000000001_BUDI SANTOSO").mkdir()
    write_pdf(tmp_path / "90000000001_BUDI LAIN" / "document.pdf", "duplicate")

    result = EmployeeDocumentScanner().scan(tmp_path)
    codes = [issue.code for issue in result.issues]

    assert "INVALID_FOLDER" in codes
    assert "NO_PDF" in codes
    assert "DUPLICATE_NIK" in codes


def test_sha256_detects_source_change_without_modifying_original(tmp_path: Path) -> None:
    source = write_pdf(tmp_path / "00001234567_BUDI SANTOSO" / "document.pdf", "original")
    before = source.read_bytes()
    first = EmployeeDocumentScanner().scan(tmp_path).documents[0]

    assert first.sha256 == hashlib.sha256(before).hexdigest()
    assert first.size_bytes == len(before)
    assert source.read_bytes() == before

    source.unlink()
    write_pdf(source, "changed")
    second = EmployeeDocumentScanner().scan(tmp_path).documents[0]
    assert second.sha256 != first.sha256


def test_scan_requires_existing_directory(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Source folder"):
        EmployeeDocumentScanner().scan(tmp_path / "missing")
