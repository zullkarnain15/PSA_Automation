from __future__ import annotations

from typing import Any

from .browser import BrowserResources, PeopleSoftBrowserFactory
from .error_detector import PeopleSoftErrorDetector
from .errors import AutomationError
from .navigator import PeopleSoftNavigator
from .login import CredentialPayload, LoginSelectors, PeopleSoftLoginService
from .selectors import (
    CORRECT_HISTORY, DATA_IDN_EMPLOYEE_ID, DATA_IDN_FIELD_SELECTORS, EMPLOYEE_ID,
    FIELD_SELECTORS, RETURN_TO_SEARCH, SAVE_BUTTON, SAVE_CONFIRM_OK,
)
from .waits import PeopleSoftWaitService


class PlaywrightPeopleSoftAdapter:
    def __init__(
        self, browser_factory: PeopleSoftBrowserFactory, portal_ready_selector: str = "",
        login_selectors: LoginSelectors | None = None,
    ) -> None:
        self.browser_factory = browser_factory
        self.portal_ready_selector = portal_ready_selector
        self._playwright_manager: Any = None
        self.resources: BrowserResources | None = None
        self.waits = PeopleSoftWaitService(browser_factory.operation_timeout_ms)
        self.errors = PeopleSoftErrorDetector()
        selectors = login_selectors or LoginSelectors(portal_ready=portal_ready_selector)
        self.login_service = PeopleSoftLoginService(selectors, self.waits, self.errors)
        self._dialog_error: str | None = None
        self._accept_next_dialog = False

    @property
    def page(self) -> Any:
        if not self.resources:
            raise AutomationError("BROWSER_DISCONNECTED", "Sesi browser belum dibuka.", retryable=True)
        return self.resources.page

    def open(self, base_url: str) -> None:
        if not base_url:
            raise AutomationError("BASE_URL_REQUIRED", "PeopleSoft Base URL wajib diisi pada Settings.")
        from playwright.sync_api import sync_playwright
        # stop() belongs to the started Playwright runtime, not its context
        # manager. Keeping the manager leaked the loop into subsequent sessions.
        self._playwright_manager = sync_playwright().start()
        try:
            self.resources = self.browser_factory.launch(self._playwright_manager)
            self.page.on("dialog", self._handle_dialog)
        except Exception:
            self.close()
            raise
        try:
            self.page.goto(base_url, wait_until="domcontentloaded")
            self.waits.wait_until_stable(self.page)
        except Exception as exc:
            self.close()
            raise AutomationError("TEMPORARY_CONNECTION_ERROR", "PeopleSoft tidak dapat dibuka.", str(exc), True) from exc

    def _handle_dialog(self, dialog: Any) -> None:
        self._dialog_error = dialog.message
        try:
            if self._accept_next_dialog:
                dialog.accept()
                self._accept_next_dialog = False
            else:
                dialog.dismiss()
        except Exception:
            pass

    def confirm_manual_login(self) -> None:
        self.login_service.confirm_manual_login(self.page)

    def login(self, payload: CredentialPayload) -> Any:
        return self.login_service.login(self.page, payload)

    def clear_login_password(self) -> None:
        self.login_service.clear_password_field(self.page)

    def navigate_to_bpjs_kesehatan(self) -> None:
        PeopleSoftNavigator(self.page, self.waits, self.errors).navigate_to_bpjs_kesehatan()

    def navigate_to_bpjs_data_idn(self) -> None:
        PeopleSoftNavigator(self.page, self.waits, self.errors).navigate_to_bpjs_data_idn()

    def find_employee(self, nik: str) -> None:
        self._find_employee_with(EMPLOYEE_ID, FIELD_SELECTORS["no_kk"], nik)

    def _visible_locator(self, selector: str) -> tuple[Any, Any]:
        scope, locator, _matched_selector = self.waits.wait_for_any_visible_selector(
            self.page, (selector,)
        )
        return scope, locator

    def _find_employee_with(self, employee_selector: str, form_selector: str, nik: str) -> None:
        scope, field, matched_selector = self.waits.wait_for_any_visible_selector(
            self.page, (employee_selector, RETURN_TO_SEARCH)
        )
        if matched_selector == RETURN_TO_SEARCH:
            field.scroll_into_view_if_needed()
            field.click()
            self.waits.wait_until_stable(self.page)
            self.errors.inspect(self.page)
            scope, field = self._visible_locator(employee_selector)
        field.click()
        field.press("Control+A")
        field.press("Backspace")
        field.fill(nik)
        field.press("Enter")
        self.waits.wait_until_stable(self.page)
        self.errors.inspect(self.page)
        if self._has_form(form_selector):
            return
        matches = []
        for current in [self.page, *self.page.frames]:
            locator = current.get_by_text(nik, exact=True)
            for index in range(locator.count()):
                matches.append(locator.nth(index))
        if not matches:
            raise AutomationError("EMPLOYEE_NOT_FOUND", "Employee tidak ditemukan.")
        if len(matches) > 1:
            raise AutomationError("AMBIGUOUS_SEARCH_RESULT", "Hasil pencarian employee ambigu.")
        matches[0].click()
        self.waits.wait_until_stable(self.page)
        if not self._has_form(form_selector):
            raise AutomationError("EMPLOYEE_NOT_FOUND", "Form BPJS employee tidak ditemukan.")

    def _has_bpjs_form(self) -> bool:
        return self._has_form(FIELD_SELECTORS["no_kk"])

    def _has_form(self, selector: str) -> bool:
        try:
            self.waits.frame_with(self.page, selector)
            return True
        except AutomationError:
            return False

    def read_bpjs_values(self) -> dict[str, str]:
        values: dict[str, str] = {}
        for field_name, selector in FIELD_SELECTORS.items():
            _scope, locator = self._visible_locator(selector)
            values[field_name] = locator.input_value()
        return values

    def apply_bpjs_values(self, changes: dict[str, str]) -> dict[str, str]:
        applied: dict[str, str] = {}
        for field_name, value in changes.items():
            selector = FIELD_SELECTORS[field_name]
            _scope, locator = self._visible_locator(selector)
            if not locator.is_editable():
                raise AutomationError("FIELD_READONLY", f"Field {field_name} readonly.", selector)
            if field_name == "status_peserta":
                locator.select_option(value=value)
                self.waits.wait_until_stable(self.page)
                _scope, current = self._visible_locator(selector)
                actual = current.input_value()
            else:
                locator.click()
                locator.press("Control+A")
                locator.press("Backspace")
                locator.fill(value)
                locator.press("Tab")
                self.waits.wait_until_stable(self.page)
                _scope, current = self._visible_locator(selector)
                actual = current.input_value()
            if actual != value:
                raise AutomationError("FIELD_INPUT_MISMATCH", f"Nilai {field_name} tidak dapat diterapkan.")
            applied[field_name] = value
        return applied

    def save(self) -> None:
        try:
            _scope, button = self._visible_locator(SAVE_BUTTON)
        except AutomationError as exc:
            raise AutomationError("SAVE_BUTTON_NOT_FOUND", "Tombol Save tidak ditemukan.", str(exc)) from exc
        if not button.is_enabled():
            raise AutomationError("SAVE_BUTTON_NOT_FOUND", "Tombol Save tidak aktif.")
        self._dialog_error = None
        button.click()
        self.waits.wait_until_stable(self.page)
        if self._dialog_error:
            raise AutomationError("PEOPLESOFT_SAVE_ERROR", "PeopleSoft menampilkan dialog error saat Save.", self._dialog_error)
        self.errors.inspect(self.page, after_save=True)

    def read_verification_values(self) -> dict[str, str]:
        return self.read_bpjs_values()

    def confirm_bpjs_kesehatan_save(self) -> None:
        try:
            _scope, button = self._visible_locator(SAVE_CONFIRM_OK)
        except AutomationError as exc:
            raise AutomationError(
                "SAVE_CONFIRMATION_NOT_FOUND",
                "Popup konfirmasi Save BPJS Kesehatan tidak ditemukan.",
                str(exc),
            ) from exc
        if not button.is_enabled():
            raise AutomationError(
                "SAVE_CONFIRMATION_NOT_FOUND",
                "Tombol OK pada popup Save tidak aktif.",
            )
        button.focus()
        button.press("Enter")
        self.waits.wait_until_stable(self.page)
        self.errors.inspect(self.page)

    def find_employee_idn(self, nik: str) -> None:
        self._find_employee_with(DATA_IDN_EMPLOYEE_ID, DATA_IDN_FIELD_SELECTORS["effective_date"], nik)

    def enable_correct_history(self) -> None:
        try:
            _scope, button = self._visible_locator(CORRECT_HISTORY)
        except AutomationError as exc:
            if self._data_idn_fields_are_editable():
                return
            raise AutomationError("CORRECT_HISTORY_NOT_FOUND", "Tombol Correct History tidak ditemukan.", str(exc)) from exc
        if not button.is_enabled():
            if self._data_idn_fields_are_editable():
                return
            raise AutomationError("CORRECT_HISTORY_NOT_FOUND", "Tombol Correct History tidak aktif.")
        self._accept_next_dialog = True
        button.click()
        self.waits.wait_until_stable(self.page)
        self._accept_next_dialog = False
        for selector in DATA_IDN_FIELD_SELECTORS.values():
            self.waits.wait_for_editable_selector(self.page, selector)

    def _data_idn_fields_are_editable(self) -> bool:
        for selector in DATA_IDN_FIELD_SELECTORS.values():
            try:
                _scope, field = self._visible_locator(selector)
            except AutomationError:
                return False
            if not field.is_editable():
                return False
        return True

    def read_data_idn_values(self) -> dict[str, str]:
        values: dict[str, str] = {}
        for field_name, selector in DATA_IDN_FIELD_SELECTORS.items():
            _scope, locator = self._visible_locator(selector)
            values[field_name] = locator.input_value()
        return values

    def apply_data_idn_values(self, changes: dict[str, str]) -> dict[str, str]:
        order = (
            "hubungan_keluarga", "nomor_registrasi_bpjs", "effective_date",
            "status_data_idn", "kelas_rawat", "bpjs_number",
        )
        applied: dict[str, str] = {}
        for field_name in order:
            if field_name not in changes:
                continue
            value = changes[field_name]
            selector = DATA_IDN_FIELD_SELECTORS[field_name]
            _scope, locator = self._visible_locator(selector)
            if not locator.is_editable():
                raise AutomationError("FIELDS_REMAIN_READONLY", f"Field {field_name} readonly.", selector)
            if field_name in {"hubungan_keluarga", "status_data_idn", "kelas_rawat"}:
                locator.select_option(value=value)
                self.waits.wait_until_stable(self.page)
                _scope, current = self._visible_locator(selector)
                actual = current.input_value()
            else:
                locator.click()
                locator.press("Control+A")
                locator.press("Backspace")
                locator.fill(value)
                locator.press("Tab")
                self.waits.wait_until_stable(self.page)
                _scope, current = self._visible_locator(selector)
                actual = current.input_value()
            if actual != value:
                raise AutomationError("FIELD_VALUE_REJECTED", f"PeopleSoft menolak nilai {field_name}.")
            applied[field_name] = value
        return applied

    def read_data_idn_verification_values(self) -> dict[str, str]:
        return self.read_data_idn_values()

    def screenshot(self, path: str) -> None:
        self.page.screenshot(path=path, full_page=True)

    def close(self) -> None:
        if self.resources:
            self.resources.close()
            self.resources = None
        if self._playwright_manager:
            try:
                self._playwright_manager.stop()
            except Exception:
                pass
            self._playwright_manager = None

