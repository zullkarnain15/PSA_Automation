from types import SimpleNamespace

from psa_automation.ui.pages.id_card_generator_page import InteractiveCropDialog


def test_interactive_crop_release_clears_drag_state() -> None:
    dialog_state = SimpleNamespace(
        _drag_mode="move",
        _drag_start=(10, 20, (0.0, 0.0, 100.0, 100.0)),
    )

    InteractiveCropDialog._on_release(dialog_state)

    assert dialog_state._drag_mode is None
    assert dialog_state._drag_start is None
