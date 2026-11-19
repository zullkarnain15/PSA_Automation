from __future__ import annotations

from dataclasses import dataclass

from .errors import AutomationError


RETRYABLE_CODES = {
    "NAVIGATION_TIMEOUT",
    "TEMPORARY_CONNECTION_ERROR",
    "SESSION_EXPIRED",
    "BROWSER_DISCONNECTED",
}


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_retries: int = 2

    def should_retry(self, error: AutomationError, attempt: int) -> bool:
        return error.retryable and error.error_code in RETRYABLE_CODES and attempt <= self.max_retries

