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


class _RefreshTree:
    def __init__(self) -> None:
        self.rows = {"1", "2"}
        self.selected = {"2"}
        self.focused = None
        self.seen = None

    def selection(self):
        return tuple(self.selected)

    def get_children(self):
        return tuple(self.rows)

    def delete(self, *_items):
        self.rows.clear()
        self.selected.clear()

    def insert(self, _parent, _where, *, iid, values, tags):
        self.rows.add(iid)

    def tag_configure(self, *_args, **_kwargs):
        return None

    def exists(self, item):
        return item in self.rows

    def selection_set(self, items):
        self.selected = set(items)

    def focus(self, item):
        self.focused = item

    def see(self, item):
        self.seen = item


def test_refresh_table_restores_selection_and_refreshes_preview() -> None:
    tree = _RefreshTree()
    preview_calls = []
    page = SimpleNamespace(
        selected_ids={2},
        table=SimpleNamespace(tree=tree),
        _filtered_records=lambda: [
            SimpleNamespace(id=1, emplid="E1", employee_name="One", branch="A", status=SimpleNamespace(value="READY"), notes=""),
            SimpleNamespace(id=2, emplid="E2", employee_name="Two", branch="B", status=SimpleNamespace(value="READY"), notes=""),
        ],
        _show_preview=lambda: preview_calls.append(True),
    )

    IdCardGeneratorPage._refresh_table(page)

    assert tree.selection() == ("2",)
    assert tree.focused == "2"
    assert tree.seen == "2"
    assert preview_calls == [True]
