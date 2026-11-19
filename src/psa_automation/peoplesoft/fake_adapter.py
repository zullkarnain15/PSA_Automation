from __future__ import annotations

from copy import deepcopy
from typing import Any

from .errors import AutomationError


class FakePeopleSoftAdapter:
    """Deterministic in-memory adapter used by unit and end-to-end tests."""

    def __init__(
        self,
        employees: dict[str, dict[str, str]] | None = None,
        *,
        ambiguous_niks: set[str] | None = None,
        failure: str | None = None,
        verification_override: dict[str, str] | None = None,
        login_failure: str | None = None,
        correct_history_failure: str | None = None,
    ) -> None:
        self.employees = deepcopy(employees or {})
        self.ambiguous_niks = ambiguous_niks or set()
        self.failure = failure
        self.verification_override = verification_override
        self.login_failure = login_failure
        self.correct_history_failure = correct_history_failure
        self.current_nik: str | None = None
        self.saved = False
        self.closed = False
        self.logged_in = False
        self.relationship_reload_count = 0
        self.login_password_cleared = False

    def open(self, base_url: str) -> None:
        if self.failure == "EDGE_UNAVAILABLE":
            raise AutomationError("EDGE_UNAVAILABLE", "Microsoft Edge tidak tersedia.", retryable=False)

    def navigate_to_bpjs_kesehatan(self) -> None:
        if self.failure == "SESSION_EXPIRED":
            raise AutomationError("SESSION_EXPIRED", "Sesi PeopleSoft berakhir.", retryable=True)
        if self.failure == "NAVIGATION_TIMEOUT":
            raise AutomationError("NAVIGATION_TIMEOUT", "Navigasi PeopleSoft timeout.", retryable=True)
        if self.failure == "BROWSER_DISCONNECTED":
            raise AutomationError("BROWSER_DISCONNECTED", "Browser terputus.", retryable=True)

    def login(self, payload: Any) -> Any:
        payload.validate()
        if self.login_failure == "INVALID_CREDENTIALS":
            raise AutomationError("INVALID_CREDENTIALS", "Username atau password tidak valid.")
        if self.login_failure == "MFA_REQUIRED":
            raise AutomationError("MFA_REQUIRED", "Login memerlukan MFA.")
        if self.login_failure == "LOGIN_TIMEOUT":
            raise AutomationError("LOGIN_TIMEOUT", "Login timeout.")
        self.logged_in = True
        from .login import LoginResult
        return LoginResult(True, payload.username)

    def confirm_manual_login(self) -> None:
        self.logged_in = True

    def clear_login_password(self) -> None:
        self.login_password_cleared = True

    def navigate_to_bpjs_data_idn(self) -> None:
        self.navigate_to_bpjs_kesehatan()

    def find_employee(self, nik: str) -> None:
        if nik in self.ambiguous_niks:
            raise AutomationError("AMBIGUOUS_SEARCH_RESULT", "Hasil pencarian employee ambigu.")
        if nik not in self.employees:
            raise AutomationError("EMPLOYEE_NOT_FOUND", "Employee tidak ditemukan.")
        self.current_nik = nik

    def read_bpjs_values(self) -> dict[str, str]:
        if not self.current_nik:
            raise AutomationError("EMPLOYEE_NOT_FOUND", "Employee belum dipilih.")
        return deepcopy(self.employees[self.current_nik])

    def apply_bpjs_values(self, changes: dict[str, str]) -> dict[str, str]:
        if self.failure == "FIELD_READONLY":
            raise AutomationError("FIELD_READONLY", "Field PeopleSoft readonly.")
        assert self.current_nik
        self.employees[self.current_nik].update(changes)
        return deepcopy(changes)

    def save(self) -> None:
        if self.failure == "SAVE_BUTTON_NOT_FOUND":
            raise AutomationError("SAVE_BUTTON_NOT_FOUND", "Tombol Save tidak ditemukan.")
        if self.failure == "PEOPLESOFT_SAVE_ERROR":
            raise AutomationError("PEOPLESOFT_SAVE_ERROR", "PeopleSoft menolak penyimpanan.")
        self.saved = True

    def read_verification_values(self) -> dict[str, str]:
        assert self.current_nik
        if self.verification_override is not None:
            return deepcopy(self.verification_override)
        return deepcopy(self.employees[self.current_nik])

    def find_employee_idn(self, nik: str) -> None:
        self.find_employee(nik)

    def enable_correct_history(self) -> None:
        if self.correct_history_failure == "CORRECT_HISTORY_NOT_FOUND":
            raise AutomationError("CORRECT_HISTORY_NOT_FOUND", "Tombol Correct History tidak ditemukan.")
        if self.correct_history_failure == "FIELDS_REMAIN_READONLY":
            raise AutomationError("FIELDS_REMAIN_READONLY", "Field tetap readonly setelah Correct History.")

    def read_data_idn_values(self) -> dict[str, str]:
        return self.read_bpjs_values()

    def apply_data_idn_values(self, changes: dict[str, str]) -> dict[str, str]:
        if "hubungan_keluarga" in changes:
            self.relationship_reload_count += 1
        return self.apply_bpjs_values(changes)

    def read_data_idn_verification_values(self) -> dict[str, str]:
        return self.read_verification_values()

    def screenshot(self, path: str) -> None:
        from pathlib import Path
        Path(path).write_bytes(b"fake-png")

    def close(self) -> None:
        self.closed = True

