from __future__ import annotations

from typing import Any

from .errors import AutomationError


class PeopleSoftErrorDetector:
    SESSION_TEXT = ("your session has expired", "session expired", "sign in to peoplesoft")
    ACCESS_TEXT = ("not authorized", "access denied", "you are not authorized")
    SAVE_TEXT = ("error saving component", "data being added conflicts", "validation error")

    def inspect(self, page: Any, *, after_save: bool = False) -> None:
        try:
            body = page.locator("body").inner_text(timeout=3000).casefold()
        except Exception as exc:
            if page.is_closed():
                raise AutomationError("BROWSER_DISCONNECTED", "Microsoft Edge ditutup atau terputus.", str(exc), True)
            return
        if any(text in body for text in self.SESSION_TEXT):
            raise AutomationError("SESSION_EXPIRED", "Sesi PeopleSoft berakhir. Login ulang diperlukan.", retryable=True)
        if any(text in body for text in self.ACCESS_TEXT):
            raise AutomationError("ACCESS_DENIED", "User tidak memiliki akses ke halaman PeopleSoft ini.")
        if after_save and any(text in body for text in self.SAVE_TEXT):
            raise AutomationError("PEOPLESOFT_SAVE_ERROR", "PeopleSoft menampilkan error saat Save.")

