from __future__ import annotations

from typing import Any

from .error_detector import PeopleSoftErrorDetector
from .selectors import (
    MENU_BPJS_COMPONENT_OPTIONS,
    MENU_DATA_IDN_COMPONENT_OPTIONS,
    MENU_GLOBAL_PAYROLL_OPTIONS,
    MENU_PAYEE_DATA_OPTIONS,
    MENU_SOCIAL_SECURITY_OPTIONS,
)
from .waits import PeopleSoftWaitService


class PeopleSoftNavigator:
    def __init__(self, page: Any, waits: PeopleSoftWaitService, errors: PeopleSoftErrorDetector) -> None:
        self.page, self.waits, self.errors = page, waits, errors

    def _click(self, selector: str) -> None:
        _scope, target, _selector = self.waits.wait_for_any_visible_selector(
            self.page, (selector,)
        )
        target.scroll_into_view_if_needed()
        target.click()
        self.waits.wait_until_stable(self.page)
        self.errors.inspect(self.page)

    def _click_any(self, selectors: tuple[str, ...]) -> None:
        _scope, target, _selector = self.waits.wait_for_any_visible_selector(
            self.page, selectors
        )
        target.scroll_into_view_if_needed()
        target.click()
        self.waits.wait_until_stable(self.page)
        self.errors.inspect(self.page)

    def _open_folder_path(self) -> None:
        for selectors in (
            MENU_GLOBAL_PAYROLL_OPTIONS,
            MENU_PAYEE_DATA_OPTIONS,
            MENU_SOCIAL_SECURITY_OPTIONS,
        ):
            self._click_any(selectors)

    def navigate_to_bpjs_kesehatan(self) -> None:
        self._open_folder_path()
        self._click_any(MENU_BPJS_COMPONENT_OPTIONS)

    def navigate_to_bpjs_data_idn(self) -> None:
        self._open_folder_path()
        self._click_any(MENU_DATA_IDN_COMPONENT_OPTIONS)

