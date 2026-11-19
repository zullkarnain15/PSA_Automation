from __future__ import annotations

import time
from typing import Any

from .errors import AutomationError
from .selectors import BUSY_SELECTORS


class PeopleSoftWaitService:
    def __init__(self, timeout_ms: int = 60_000) -> None:
        self.timeout_ms = timeout_ms

    def frame_with(self, page: Any, selector: str) -> Any:
        scopes = [page, *page.frames]
        for scope in scopes:
            try:
                if scope.locator(selector).count() > 0:
                    return scope
            except Exception:
                continue
        raise AutomationError(
            "FIELD_NOT_FOUND", "Elemen PeopleSoft yang diperlukan tidak ditemukan.", selector, False
        )

    def wait_for_selector(self, page: Any, selector: str) -> Any:
        scope, _selector = self.wait_for_any_selector(page, (selector,))
        return scope

    def wait_for_any_selector(self, page: Any, selectors: tuple[str, ...]) -> tuple[Any, str]:
        deadline = time.monotonic() + self.timeout_ms / 1000
        while time.monotonic() < deadline:
            for scope in [page, *page.frames]:
                for selector in selectors:
                    try:
                        if scope.locator(selector).count() > 0:
                            return scope, selector
                    except Exception:
                        continue
            try:
                page.wait_for_timeout(100)
            except Exception as exc:
                raise AutomationError("BROWSER_DISCONNECTED", "Browser terputus saat menunggu halaman.", str(exc), True) from exc
        joined = " | ".join(selectors)
        raise AutomationError("NAVIGATION_TIMEOUT", "PeopleSoft tidak siap dalam batas waktu.", joined, True)

    def wait_for_any_visible_selector(
        self, page: Any, selectors: tuple[str, ...]
    ) -> tuple[Any, Any, str]:
        deadline = time.monotonic() + self.timeout_ms / 1000
        while time.monotonic() < deadline:
            for scope in [page, *page.frames]:
                for selector in selectors:
                    try:
                        matches = scope.locator(selector)
                        for index in range(matches.count()):
                            candidate = matches.nth(index)
                            if candidate.is_visible():
                                return scope, candidate, selector
                    except Exception:
                        continue
            try:
                page.wait_for_timeout(100)
            except Exception as exc:
                raise AutomationError(
                    "BROWSER_DISCONNECTED",
                    "Browser terputus saat menunggu halaman.",
                    str(exc),
                    True,
                ) from exc
        joined = " | ".join(selectors)
        raise AutomationError(
            "NAVIGATION_TIMEOUT",
            "Menu PeopleSoft yang terlihat tidak siap dalam batas waktu.",
            joined,
            True,
        )

    def wait_for_editable_selector(self, page: Any, selector: str) -> tuple[Any, Any]:
        deadline = time.monotonic() + self.timeout_ms / 1000
        while time.monotonic() < deadline:
            for scope in [page, *page.frames]:
                try:
                    matches = scope.locator(selector)
                    for index in range(matches.count()):
                        candidate = matches.nth(index)
                        if candidate.is_visible() and candidate.is_editable():
                            return scope, candidate
                except Exception:
                    continue
            try:
                page.wait_for_timeout(100)
            except Exception as exc:
                raise AutomationError(
                    "BROWSER_DISCONNECTED",
                    "Browser terputus saat menunggu field editable.",
                    str(exc),
                    True,
                ) from exc
        raise AutomationError(
            "FIELDS_REMAIN_READONLY",
            "Field PeopleSoft belum dapat diedit setelah Correct History.",
            selector,
            False,
        )

    def wait_until_stable(self, page: Any) -> None:
        try:
            page.wait_for_load_state("domcontentloaded", timeout=self.timeout_ms)
        except Exception:
            pass
        for scope in [page, *page.frames]:
            for selector in BUSY_SELECTORS:
                try:
                    scope.locator(selector).wait_for(state="hidden", timeout=min(self.timeout_ms, 10_000))
                except Exception:
                    pass

