from types import SimpleNamespace

from psa_automation.ui.pages.id_card_generator_page import IdCardGeneratorPage


def _page(selected_ids: set[int], visible_ids: tuple[int, ...]) -> SimpleNamespace:
    page = SimpleNamespace(
        selected_ids=selected_ids,
        refresh_count=0,
        _filtered_records=lambda: [SimpleNamespace(id=value) for value in visible_ids],
    )

    def refresh() -> None:
        page.refresh_count += 1

    page._refresh_table = refresh
    return page


def test_select_all_keeps_hidden_selection_and_selects_every_visible_photo() -> None:
    page = _page({99}, (1, 2))

    IdCardGeneratorPage.select_all(page)

    assert page.selected_ids == {1, 2, 99}
    assert page.refresh_count == 1


def test_deselect_all_clears_visible_and_hidden_photo_selection() -> None:
    page = _page({1, 2, 99}, (1, 2))

    IdCardGeneratorPage.deselect_all(page)

    assert page.selected_ids == set()
    assert page.refresh_count == 1
