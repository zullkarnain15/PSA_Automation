from psa_automation.ui.main_window import MainWindow


def test_idcraft_display_name_keeps_existing_internal_page_id() -> None:
    assert MainWindow.IDCRAFT_PAGE_ID == "ID CARD GENERATOR"
    assert (MainWindow.IDCRAFT_PAGE_ID, "IDCraft Studio") in MainWindow.NAVIGATION


def test_legacy_name_is_not_used_as_navigation_label() -> None:
    labels = {label for _page_id, label in MainWindow.NAVIGATION}

    assert "ID CARD GENERATOR" not in labels
