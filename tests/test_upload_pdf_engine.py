from __future__ import annotations

import random
from pathlib import Path

import pymupdf as fitz
from PIL import Image

from psa_automation.employee_documents import PdfPreparationEngine


def make_pdf(path: Path, pages: int, noisy: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random(42)
    with fitz.open() as document:
        for index in range(pages):
            page = document.new_page(width=420, height=520)
            if noisy:
                payload = bytes(rng.randrange(256) for _ in range(360 * 420 * 3))
                image = Image.frombytes("RGB", (360, 420), payload)
                image_path = path.parent / f"noise-{index}.jpg"
                image.save(image_path, "JPEG", quality=80)
                page.insert_image(page.rect, filename=str(image_path))
                image_path.unlink()
            page.insert_text((24, 24), f"PAGE-{index + 1}", fontsize=10, color=(1, 0, 0))
        document.save(path)
    return path


def test_small_pdf_is_copied_and_validated(tmp_path: Path) -> None:
    source = make_pdf(tmp_path / "source.pdf", 2)
    original = source.read_bytes()
    result = PdfPreparationEngine().prepare(source, tmp_path / "prepared")
    assert result.status == "READY" and len(result.parts) == 1
    assert result.parts[0].page_from == 1 and result.parts[0].page_to == 2
    assert source.read_bytes() == original


def test_large_pdf_splits_by_actual_size_without_losing_page_order(tmp_path: Path) -> None:
    source = make_pdf(tmp_path / "large.pdf", 5, noisy=True)
    engine = PdfPreparationEngine(max_bytes=180_000)
    result = engine.prepare(source, tmp_path / "parts")
    assert result.status == "READY"
    assert len(result.parts) > 1
    assert all(part.size_bytes <= 180_000 for part in result.parts)
    ranges = [(part.page_from, part.page_to) for part in result.parts]
    assert ranges[0][0] == 1 and ranges[-1][1] == 5
    assert sum(end - start + 1 for start, end in ranges) == 5
    extracted = []
    for part in result.parts:
        with fitz.open(part.path) as document:
            extracted.extend(page.get_text().strip() for page in document)
    assert extracted == [f"PAGE-{index}" for index in range(1, 6)]


def test_password_protection_uses_nik_and_preserves_size_and_pages(tmp_path: Path) -> None:
    source = make_pdf(tmp_path / "source.pdf", 2)
    password = "00001234567"

    result = PdfPreparationEngine().prepare(
        source, tmp_path / "protected", password=password
    )

    assert result.status == "READY" and len(result.parts) == 1
    part = result.parts[0]
    assert part.size_bytes <= 1_050_000
    with fitz.open(part.path) as document:
        assert document.needs_pass
        assert document.authenticate("wrong-password") == 0
        assert document.authenticate(password) > 0
        assert document.page_count == 2
        assert [page.get_text().strip() for page in document] == ["PAGE-1", "PAGE-2"]


def test_protected_split_checks_encrypted_size(tmp_path: Path) -> None:
    source = make_pdf(tmp_path / "large.pdf", 5, noisy=True)
    password = "90000000001"
    engine = PdfPreparationEngine(max_bytes=180_000)

    result = engine.prepare(source, tmp_path / "parts", password=password)

    assert result.status == "READY"
    assert len(result.parts) > 1
    assert all(part.size_bytes <= 180_000 for part in result.parts)
    for part in result.parts:
        with fitz.open(part.path) as document:
            assert document.needs_pass and document.authenticate(password) > 0


def test_corrupt_and_impossibly_small_limit_need_review(tmp_path: Path) -> None:
    corrupt = tmp_path / "corrupt.pdf"
    corrupt.write_bytes(b"not-pdf")
    assert PdfPreparationEngine().prepare(corrupt, tmp_path / "bad").status == "NEEDS_REVIEW"
    source = make_pdf(tmp_path / "single.pdf", 1, noisy=True)
    result = PdfPreparationEngine(max_bytes=1_000).prepare(source, tmp_path / "tiny")
    assert result.status == "NEEDS_REVIEW"


def test_empty_password_is_rejected(tmp_path: Path) -> None:
    source = make_pdf(tmp_path / "source.pdf", 1)
    result = PdfPreparationEngine().prepare(source, tmp_path / "parts", password="")
    assert result.status == "NEEDS_REVIEW"
    assert "tidak boleh kosong" in result.error
