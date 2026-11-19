from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from psa_automation.services.credentials import CredentialService

from .error_detector import PeopleSoftErrorDetector
from .errors import AutomationError
from .selectors import LOGIN_PASSWORD, LOGIN_SUBMIT, LOGIN_USERNAME
from .waits import PeopleSoftWaitService


@dataclass(frozen=True, slots=True)
class LoginSelectors:
    username: str = LOGIN_USERNAME
    password: str = LOGIN_PASSWORD
    submit: str = LOGIN_SUBMIT
    portal_ready: str = ""


@dataclass(slots=True)
class CredentialPayload:
    username: str
    password: str = field(repr=False)

    def validate(self) -> None:
        self.username = self.username.strip()
        if not self.username:
            raise AutomationError("USERNAME_REQUIRED", "Username wajib diisi.")
        if not self.password:
            raise AutomationError("PASSWORD_REQUIRED", "Password wajib diisi.")

    def clear(self) -> None:
        self.password = ""


@dataclass(frozen=True, slots=True)
class LoginResult:
    success: bool
    username: str
    manual_fallback_required: bool = False


class PeopleSoftLoginService:
    """Configurable login boundary; defaults to safe manual-login confirmation."""

    def __init__(
        self,
        selectors: LoginSelectors | None = None,
        waits: PeopleSoftWaitService | None = None,
        errors: PeopleSoftErrorDetector | None = None,
    ) -> None:
        self.selectors = selectors or LoginSelectors()
        self.waits = waits or PeopleSoftWaitService()
        self.errors = errors or PeopleSoftErrorDetector()

    def confirm_manual_login(self, page: Any) -> None:
        self.errors.inspect(page)
        if self.selectors.portal_ready:
            self.waits.wait_for_selector(page, self.selectors.portal_ready)

    def login_with_credentials(self, page: Any, credentials: CredentialService) -> None:
        if not all((self.selectors.username, self.selectors.password, self.selectors.submit)):
            raise AutomationError(
                "LOGIN_SELECTORS_REQUIRED",
                "Elemen login PeopleSoft tidak ditemukan. Gunakan Manual Login.",
            )
        username, password = credentials.get_username(), credentials.get_password()
        if not username or not password:
            raise AutomationError("CREDENTIALS_REQUIRED", "Credential PeopleSoft belum tersedia dengan aman.")
        page.locator(self.selectors.username).fill(username)
        page.locator(self.selectors.password).fill(password)
        page.locator(self.selectors.submit).click()
        if self.selectors.portal_ready:
            self.waits.wait_for_selector(page, self.selectors.portal_ready)
        self.errors.inspect(page)

    def login(self, page: Any, payload: CredentialPayload) -> LoginResult:
        payload.validate()
        if not all((self.selectors.username, self.selectors.password, self.selectors.submit)):
            raise AutomationError(
                "LOGIN_FIELDS_NOT_FOUND",
                "Elemen login PeopleSoft tidak ditemukan. Gunakan Manual Login.",
            )
        try:
            username = page.locator(self.selectors.username).first
            password = page.locator(self.selectors.password).first
            submit = page.locator(self.selectors.submit).first
            if not username.count() or not password.count() or not submit.count():
                raise AutomationError("LOGIN_FIELDS_NOT_FOUND", "Field login PeopleSoft tidak ditemukan.")
            username.fill(payload.username)
            password.fill(payload.password)
            submit.click()
            self.waits.wait_until_stable(page)
            body = page.locator("body").inner_text(timeout=3000).casefold()
            if any(value in body for value in ("invalid password", "invalid user", "authentication failed")):
                raise AutomationError("INVALID_CREDENTIALS", "Username atau password tidak valid.")
            if any(value in body for value in ("one-time password", "verification code", "multi-factor", "mfa", "captcha")):
                raise AutomationError("MFA_REQUIRED", "Login memerlukan OTP, MFA, atau CAPTCHA. Lanjutkan secara manual.")
            if self.selectors.portal_ready:
                self.waits.wait_for_selector(page, self.selectors.portal_ready)
            self.errors.inspect(page)
            return LoginResult(True, payload.username)
        except AutomationError:
            raise
        except Exception as exc:
            raise AutomationError("LOGIN_TIMEOUT", "Login PeopleSoft tidak selesai dalam batas waktu.", str(exc)) from exc

    def clear_password_field(self, page: Any) -> None:
        if not self.selectors.password:
            return
        try:
            locator = page.locator(self.selectors.password).first
            if locator.count():
                locator.fill("")
        except Exception:
            pass

