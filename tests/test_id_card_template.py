from pathlib import Path
from types import SimpleNamespace

import pymupdf as fitz
from PIL import Image

from psa_automation.id_card.template import (
    PAGE_HEIGHT_PT,
    PAGE_WIDTH_PT,
    IdCardTemplateService,
)


def test_generate_id_card_preserves_template_size_and_overlays_employee_data(tmp_path: Path) -> None:
    template = tmp_path / "template.pdf"
    with fitz.open() as document:
        document.new_page(width=PAGE_WIDTH_PT, height=PAGE_HEIGHT_PT)
        document.save(template)

    photo = tmp_path / "processed.png"
    Image.new("RGB", (254, 352), "#6486BF").save(photo)
    record = SimpleNamespace(
        id=7,
        emplid="20000012345",
        employee_name="Zulkarnain Shiddiq",
        processed_path=photo,
    )

    result = IdCardTemplateService().generate(record, template, tmp_path / "output")

    assert result.output_path.exists()
    with fitz.open(result.output_path) as document:
        page = document[0]
        assert page.rect.width == PAGE_WIDTH_PT
        assert page.rect.height == PAGE_HEIGHT_PT
        text = page.get_text("text")
        assert "ZULKARNAIN SHIDDIQ" in text
        assert "20000012345" in text
        assert len(page.get_images(full=True)) == 1
