from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Callable, Iterable

import pymupdf as fitz

from psa_automation.id_card.models import (
    ID_PHOTO_HEIGHT_MM,
    ID_PHOTO_WIDTH_MM,
    PhotoRecord,
)


DEFAULT_ID_CARD_TEMPLATE = Path(r"D:\PSA_DATA\TMPL_ID_CARD_PSA.pdf")

# Coordinates are measured from the supplied finished-card example. The page
# itself is kept at the template's native size: 154.20 x 243.78 points.
PAGE_WIDTH_PT = 154.2047119140625
PAGE_HEIGHT_PT = 243.77952575683594
_PT_PER_MM = 72.0 / 25.4
_PHOTO_CENTER_X_PT = (41.8799629 + 112.3247528) / 2
_PHOTO_TOP_PT = 65.914199
_PHOTO_WIDTH_PT = ID_PHOTO_WIDTH_MM * _PT_PER_MM
_PHOTO_HEIGHT_PT = ID_PHOTO_HEIGHT_MM * _PT_PER_MM
PHOTO_RECT = fitz.Rect(
    _PHOTO_CENTER_X_PT - _PHOTO_WIDTH_PT / 2,
    _PHOTO_TOP_PT,
    _PHOTO_CENTER_X_PT + _PHOTO_WIDTH_PT / 2,
    _PHOTO_TOP_PT + _PHOTO_HEIGHT_PT,
)
NAME_RECT = fitz.Rect(8.0, 174.0, 146.0, 196.0)
NIK_RECT = fitz.Rect(20.0, 190.0, 134.0, 210.0)
ProgressCallback = Callable[[int, str], None]


@dataclass(frozen=True, slots=True)
class TemplateGenerationResult:
    record_id: int
    output_path: Path


def _safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._ -]+", "", str(value)).strip(" .")
    return cleaned or "ID_CARD"


class IdCardTemplateService:
    """Overlay processed employee data on the fixed PSA ID card template."""

    @staticmethod
    def _validate_template(template_path: Path) -> None:
        if not template_path.is_file():
            raise ValueError(f"Template PDF tidak ditemukan: {template_path}")
        try:
            with fitz.open(template_path) as document:
                if document.page_count != 1:
                    raise ValueError("Template ID card harus memiliki tepat satu halaman.")
                page = document[0]
                if abs(page.rect.width - PAGE_WIDTH_PT) > 0.5 or abs(page.rect.height - PAGE_HEIGHT_PT) > 0.5:
                    raise ValueError(
                        "Ukuran template tidak sesuai ukuran ID card PSA "
                        f"({page.rect.width:.2f} x {page.rect.height:.2f} pt)."
                    )
        except (OSError, fitz.FileDataError) as exc:
            raise ValueError(f"Template PDF tidak dapat dibuka: {exc}") from exc

    @staticmethod
    def _fit_font_size(text: str, maximum: float, minimum: float, width: float) -> float:
        font = fitz.Font(fontname="hebo")
        size = maximum
        while size > minimum and font.text_length(text, fontsize=size) > width:
            size -= 0.25
        return max(minimum, size)

    @classmethod
    def _draw_card(cls, page: fitz.Page, photo_path: Path, nik: str, employee_name: str) -> None:
        if not photo_path.is_file():
            raise ValueError(f"Foto hasil proses tidak ditemukan: {photo_path}")

        page.insert_image(PHOTO_RECT, filename=str(photo_path), keep_proportion=False, overlay=True)

        display_name = str(employee_name).strip().upper()
        name_size = cls._fit_font_size(display_name, 11.0, 7.5, NAME_RECT.width - 4)
        page.insert_textbox(
            NAME_RECT,
            display_name,
            fontname="hebo",
            fontsize=name_size,
            align=fitz.TEXT_ALIGN_CENTER,
            color=(0, 0, 0),
            overlay=True,
        )
        page.insert_textbox(
            NIK_RECT,
            str(nik).strip(),
            fontname="helv",
            fontsize=10.0,
            align=fitz.TEXT_ALIGN_CENTER,
            color=(0, 0, 0),
            overlay=True,
        )

    def generate(
        self,
        record: PhotoRecord,
        template_path: Path,
        output_dir: Path,
    ) -> TemplateGenerationResult:
        template_path = Path(template_path).expanduser().resolve()
        output_dir = Path(output_dir).expanduser().resolve()
        self._validate_template(template_path)
        if not record.processed_path:
            raise ValueError(f"Foto {record.employee_name} belum diproses.")

        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / (
            f"{_safe_filename(record.emplid)}_{_safe_filename(record.employee_name)}.pdf"
        )
        with fitz.open(template_path) as document:
            self._draw_card(document[0], record.processed_path, record.emplid, record.employee_name)
            document.save(output_path, garbage=4, deflate=True)
        return TemplateGenerationResult(record.id, output_path)

    def generate_many(
        self,
        records: Iterable[PhotoRecord],
        template_path: Path,
        output_dir: Path,
        progress: ProgressCallback | None = None,
        cancel: Event | None = None,
    ) -> tuple[TemplateGenerationResult, ...]:
        items = tuple(records)
        results: list[TemplateGenerationResult] = []
        for index, record in enumerate(items, 1):
            if cancel and cancel.is_set():
                break
            result = self.generate(record, template_path, output_dir)
            results.append(result)
            if progress:
                progress(
                    round(index * 100 / max(1, len(items))),
                    f"Membuat ID card {index}/{len(items)}: {record.employee_name}",
                )
        return tuple(results)
