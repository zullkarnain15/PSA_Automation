from psa_automation.id_card import PhotoProcessingConfig, PhotoRenderer
from psa_automation.ui.pages.id_card_generator_page import BACKGROUND_PRESETS


def test_idcraft_default_background_uses_requested_blue() -> None:
    config = PhotoProcessingConfig(output_width=120, output_height=120)

    assert config.background == "#6486BF"
    assert BACKGROUND_PRESETS["Biru"] == "#6486BF"
    assert PhotoRenderer._background(config).getpixel((0, 0)) == (100, 134, 191, 255)
