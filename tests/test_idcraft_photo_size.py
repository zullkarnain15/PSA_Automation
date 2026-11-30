import pytest

from psa_automation.id_card import (
    ID_PHOTO_DPI,
    ID_PHOTO_HEIGHT_MM,
    ID_PHOTO_HEIGHT_PX,
    ID_PHOTO_PIXEL_SIZE,
    ID_PHOTO_PRINT_SIZE_MM,
    ID_PHOTO_WIDTH_MM,
    ID_PHOTO_WIDTH_PX,
    PhotoProcessingConfig,
)


def test_shared_idcraft_photo_size_is_exact_at_254_dpi() -> None:
    assert ID_PHOTO_PRINT_SIZE_MM == (25.4, 35.2)
    assert ID_PHOTO_PIXEL_SIZE == (254, 352)
    assert ID_PHOTO_WIDTH_PX / ID_PHOTO_DPI * 25.4 == pytest.approx(ID_PHOTO_WIDTH_MM)
    assert ID_PHOTO_HEIGHT_PX / ID_PHOTO_DPI * 25.4 == pytest.approx(ID_PHOTO_HEIGHT_MM)


def test_photo_processing_defaults_use_shared_template_size() -> None:
    config = PhotoProcessingConfig()

    assert (config.output_width, config.output_height) == ID_PHOTO_PIXEL_SIZE
