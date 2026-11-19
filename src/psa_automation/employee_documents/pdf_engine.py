from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pymupdf as fitz


MAX_UPLOAD_BYTES = 1_050_000


@dataclass(frozen=True, slots=True)
class PreparedPart:
    path: Path
    page_from: int
    page_to: int
    size_bytes: int


@dataclass(frozen=True, slots=True)
class PreparationResult:
    status: str
    parts: tuple[PreparedPart, ...] = ()
    error: str = ""


class PdfPreparationEngine:
    def __init__(self, max_bytes: int = MAX_UPLOAD_BYTES) -> None:
        self.max_bytes = max_bytes

    @staticmethod
    def validate_pdf(path: Path) -> tuple[bool, str, int]:
        try:
            with fitz.open(path) as document:
                if document.needs_pass:
                    return False, "PDF dilindungi password.", 0
                if document.page_count < 1:
                    return False, "PDF tidak memiliki halaman.", 0
                for page in document:
                    _ = page.rect
                return True, "", document.page_count
        except Exception as exc:
            return False, f"PDF corrupt/tidak dapat dibuka: {exc}", 0

    def prepare(self, source: Path, temporary_root: Path | None = None) -> PreparationResult:
        source = Path(source)
        valid, error, page_count = self.validate_pdf(source)
        if not valid:
            return PreparationResult("NEEDS_REVIEW", error=error)

        base = Path(temporary_root) if temporary_root else Path(tempfile.mkdtemp(prefix="psa-pdf-"))
        base.mkdir(parents=True, exist_ok=True)
        if source.stat().st_size <= self.max_bytes:
            output = base / "part-001.pdf"
            self._atomic_copy(source, output)
            if self._validate_part(output, page_count):
                return PreparationResult("READY", (PreparedPart(output, 1, page_count, output.stat().st_size),))
            return PreparationResult("NEEDS_REVIEW", error="Salinan PDF kecil gagal divalidasi.")

        parts: list[PreparedPart] = []
        with fitz.open(source) as document:
            start = 0
            part_index = 1
            while start < document.page_count:
                best_end = self._largest_fitting_end(document, start, base, part_index)
                if best_end is None:
                    optimized = base / f"part-{part_index:03d}.pdf"
                    if not self._optimize_single_page(document, start, optimized):
                        return PreparationResult(
                            "NEEDS_REVIEW",
                            tuple(parts),
                            f"Halaman {start + 1} tidak dapat diperkecil sampai batas aman tanpa menurunkan kualitas berlebihan.",
                        )
                    best_end = start
                output = base / f"part-{part_index:03d}.pdf"
                if not output.exists():
                    self._write_page_range(document, start, best_end, output)
                expected_pages = best_end - start + 1
                if not self._validate_part(output, expected_pages):
                    return PreparationResult("NEEDS_REVIEW", tuple(parts), f"Part {part_index} gagal divalidasi.")
                parts.append(PreparedPart(output, start + 1, best_end + 1, output.stat().st_size))
                start = best_end + 1
                part_index += 1

        if sum(part.page_to - part.page_from + 1 for part in parts) != page_count:
            return PreparationResult("NEEDS_REVIEW", tuple(parts), "Jumlah halaman hasil split tidak lengkap.")
        return PreparationResult("READY", tuple(parts))

    @staticmethod
    def _atomic_copy(source: Path, output: Path) -> None:
        temporary = output.with_suffix(".tmp")
        shutil.copyfile(source, temporary)
        os.replace(temporary, output)

    def _largest_fitting_end(self, document: fitz.Document, start: int, folder: Path, part_index: int) -> int | None:
        low, high, best = start, document.page_count - 1, None
        output = folder / f"part-{part_index:03d}.pdf"
        while low <= high:
            middle = (low + high) // 2
            candidate = folder / f"candidate-{part_index:03d}.pdf"
            self._write_page_range(document, start, middle, candidate)
            size = candidate.stat().st_size
            candidate.unlink(missing_ok=True)
            if size <= self.max_bytes:
                best = middle
                low = middle + 1
            else:
                high = middle - 1
        if best is not None:
            self._write_page_range(document, start, best, output)
        return best

    @staticmethod
    def _write_page_range(document: fitz.Document, start: int, end: int, output: Path) -> None:
        temporary = output.with_suffix(".tmp")
        with fitz.open() as result:
            result.insert_pdf(document, from_page=start, to_page=end)
            result.save(temporary, garbage=4, deflate=True, clean=True)
        os.replace(temporary, output)

    def _optimize_single_page(self, document: fitz.Document, page_index: int, output: Path) -> bool:
        page = document[page_index]
        for dpi, quality in ((150, 82), (120, 78), (96, 72)):
            pixmap = page.get_pixmap(dpi=dpi, alpha=False)
            image = pixmap.tobytes("jpeg", jpg_quality=quality)
            temporary = output.with_suffix(".tmp")
            with fitz.open() as result:
                target = result.new_page(width=page.rect.width, height=page.rect.height)
                target.insert_image(target.rect, stream=image, keep_proportion=True)
                result.save(temporary, garbage=4, deflate=True, clean=True)
            os.replace(temporary, output)
            if output.stat().st_size <= self.max_bytes and self._validate_part(output, 1):
                return True
            output.unlink(missing_ok=True)
        return False

    def _validate_part(self, path: Path, expected_pages: int) -> bool:
        if not path.is_file() or path.stat().st_size > self.max_bytes:
            return False
        valid, _error, pages = self.validate_pdf(path)
        return valid and pages == expected_pages
