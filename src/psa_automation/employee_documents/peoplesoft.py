from __future__ import annotations

from pathlib import Path
import re
import time
from typing import Any

from psa_automation.peoplesoft.errors import AutomationError
from psa_automation.peoplesoft.playwright_adapter import PlaywrightPeopleSoftAdapter


WORKFORCE_OPTIONS = (
    '[id="fldra_HC_WORKFORCE_ADMINISTRATION"]',
    'a[href*="pt_fname=HC_WORKFORCE_ADMINISTRATION"]',
    'a:text-is("Workforce Administration")',
)
JOB_INFO_OPTIONS = (
    '[id="fldra_HC_WORKFORCE_INFO"]',
    'a[href*="pt_fname=HC_WORKFORCE_INFO"]',
    'a:text-is("Job Information")',
)
DOC_MENU_OPTIONS = (
    'a[href*="SAG_ATTCH_DOC"]',
    'a:text-is("Upload Employee Document Files")',
)
NIK_INPUT = 'input[id="SAG_LST_POSTN_EMPLID"]'
ADD_ATTACHMENT_OPTIONS = (
    '[id="HRS_CE_LNK_WRK_ATTACHADD$10$"]',
    'a[id^="HRS_CE_LNK_WRK_ATTACHADD$"]',
    'a:text-is("Add Attachment")',
)
FILE_INPUT = 'input[type="file"][name="#ICOrigFileName"]'
UPLOAD_BUTTON = '[id="Upload"]'
SAVE_BUTTON = '[id="#ICSave"]'
RETURN_SEARCH = '[id="#ICList"]'
ATTACHMENT_LINK = 'a[id^="ATTACHVIEW$"]'
DESCRIPTION_PREFIX = "SAG_ATTCH_DOC_H_DESCR200$"


class EmployeeDocumentPeopleSoftAdapter(PlaywrightPeopleSoftAdapter):
    def _click_visible(self, selectors: tuple[str, ...]) -> None:
        _scope, target, _selector = self.waits.wait_for_any_visible_selector(self.page, selectors)
        target.scroll_into_view_if_needed()
        target.click()
        self.waits.wait_until_stable(self.page)
        self.errors.inspect(self.page)

    def navigate_to_employee_documents(self) -> None:
        last_error: Exception | None = None
        for _attempt in range(2):
            try:
                self._click_visible(WORKFORCE_OPTIONS)
                self._click_visible(JOB_INFO_OPTIONS)
                self._click_visible(DOC_MENU_OPTIONS)
                self.waits.wait_for_any_visible_selector(self.page, (NIK_INPUT,))
                return
            except Exception as exc:
                last_error = exc
                self.waits.wait_until_stable(self.page)
        raise AutomationError(
            "DOCUMENT_NAVIGATION_FAILED",
            "Menu Upload Employee Document Files tidak dapat dibuka.",
            str(last_error or ""),
            True,
        )

    def open_employee(self, nik: str) -> None:
        _scope, target, matched = self.waits.wait_for_any_visible_selector(
            self.page, (RETURN_SEARCH, NIK_INPUT)
        )
        if matched == RETURN_SEARCH:
            target.click()
            self.waits.wait_until_stable(self.page)
            self.errors.inspect(self.page)
        _scope, target = self.waits.wait_for_editable_selector(self.page, NIK_INPUT)
        target.click()
        target.press("Control+A")
        target.press("Backspace")
        target.fill(nik)
        target.press("Enter")
        self.waits.wait_until_stable(self.page)
        self.errors.inspect(self.page)
        self.waits.wait_for_any_visible_selector(self.page, ADD_ATTACHMENT_OPTIONS)
        if not self._page_contains_value(nik):
            raise AutomationError(
                "EMPLOYEE_VERIFICATION_FAILED",
                "NIK pada halaman attachment tidak dapat diverifikasi.",
                nik,
            )

    def upload_attachment(self, path: Path) -> None:
        if not path.is_file():
            raise AutomationError("ARCHIVE_FILE_MISSING", "File arsip upload tidak ditemukan.", str(path))
        self._click_visible(ADD_ATTACHMENT_OPTIONS)
        _scope, file_input, _selector = self.waits.wait_for_any_visible_selector(self.page, (FILE_INPUT,))
        file_input.set_input_files(str(path))
        _scope, upload, _selector = self.waits.wait_for_any_visible_selector(self.page, (UPLOAD_BUTTON,))
        upload.click()
        self._wait_until_hidden(FILE_INPUT, timeout_seconds=15)
        self.waits.wait_until_stable(self.page)
        self.errors.inspect(self.page)
        if not self._wait_for_attachment(path.name, timeout_seconds=30):
            raise AutomationError(
                "UPLOAD_RESULT_UNCERTAIN",
                "Upload selesai tetapi nama attachment belum dapat diverifikasi.",
                path.name,
            )

    def _wait_for_attachment(self, filename: str, timeout_seconds: float) -> bool:
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            if self._find_attachment(filename) is not None:
                return True
            self.page.wait_for_timeout(100)
        return False

    def _find_attachment(self, filename: str) -> tuple[Any, Any] | None:
        for scope in [self.page, *self.page.frames]:
            try:
                links = scope.locator(ATTACHMENT_LINK)
                for index in range(links.count()):
                    link = links.nth(index)
                    if link.is_visible() and link.inner_text().strip() == filename:
                        return scope, link
            except Exception:
                continue
        return None

    def fill_attachment_description(self, filename: str, description: str) -> bool:
        match = self._find_attachment(filename)
        if match is None:
            return False
        scope, link = match
        attachment_id = link.get_attribute("id") or ""
        row_match = re.fullmatch(r"ATTACHVIEW\$(\d+)", attachment_id)
        if row_match is None:
            return False
        row = row_match.group(1)
        selectors = (
            f'textarea[id="{DESCRIPTION_PREFIX}{row}"]',
            f'textarea[name="{DESCRIPTION_PREFIX}{row}"]',
        )
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            for selector in selectors:
                try:
                    fields = scope.locator(selector)
                    for index in range(fields.count()):
                        field = fields.nth(index)
                        if not field.is_visible() or not field.is_editable():
                            continue
                        field.fill(description)
                        field.press("Tab")
                        self.waits.wait_until_stable(self.page)
                        current = scope.locator(selector)
                        for current_index in range(current.count()):
                            candidate = current.nth(current_index)
                            if candidate.is_visible() and candidate.input_value() == description:
                                return True
                        return False
                except Exception:
                    continue
            self.page.wait_for_timeout(100)
        return False

    def save_and_verify_attachment(self, filename: str) -> bool:
        if not self._wait_for_attachment(filename, timeout_seconds=5):
            raise AutomationError(
                "ATTACHMENT_NOT_FOUND_BEFORE_SAVE",
                "Attachment belum terlihat sehingga Save tidak dijalankan.",
                filename,
            )
        _scope, save, _selector = self.waits.wait_for_any_visible_selector(self.page, (SAVE_BUTTON,))
        if not save.is_enabled():
            raise AutomationError("SAVE_BUTTON_NOT_FOUND", "Tombol Save attachment tidak aktif.")
        self._dialog_error = None
        save.click()
        self.waits.wait_until_stable(self.page)
        if self._dialog_error:
            raise AutomationError("PEOPLESOFT_SAVE_ERROR", "PeopleSoft menolak Save attachment.", self._dialog_error)
        self.errors.inspect(self.page, after_save=True)
        return True

    def _wait_until_hidden(self, selector: str, timeout_seconds: float) -> None:
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            visible = False
            for scope in [self.page, *self.page.frames]:
                try:
                    matches = scope.locator(selector)
                    visible = visible or any(
                        matches.nth(index).is_visible() for index in range(matches.count())
                    )
                except Exception:
                    continue
            if not visible:
                return
            self.page.wait_for_timeout(100)
        raise AutomationError(
            "UPLOAD_TIMEOUT",
            "Dialog upload belum selesai dalam batas waktu.",
            selector,
            True,
        )

    def _page_contains_value(self, value: str) -> bool:
        for scope in [self.page, *self.page.frames]:
            try:
                text = scope.get_by_text(value, exact=True)
                if any(text.nth(index).is_visible() for index in range(text.count())):
                    return True
                inputs = scope.locator("input")
                for index in range(inputs.count()):
                    candidate = inputs.nth(index)
                    if candidate.is_visible() and candidate.input_value() == value:
                        return True
            except Exception:
                continue
        return False
