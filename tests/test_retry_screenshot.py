from __future__ import annotations

from datetime import datetime

from psa_automation.peoplesoft.errors import AutomationError
from psa_automation.peoplesoft.retry import RetryPolicy
from psa_automation.peoplesoft.screenshots import safe_screenshot_filename


def test_retryable_and_non_retryable_errors() -> None:
    policy = RetryPolicy(max_retries=2)
    assert policy.should_retry(AutomationError("SESSION_EXPIRED", "expired", retryable=True), 1)
    assert not policy.should_retry(AutomationError("EMPLOYEE_NOT_FOUND", "missing"), 1)
    assert not policy.should_retry(AutomationError("SESSION_EXPIRED", "expired", retryable=True), 3)


def test_screenshot_filename_contains_no_identifier() -> None:
    filename = safe_screenshot_filename(12, 8, "BPJS Kesehatan", "NAVIGATION_TIMEOUT", datetime(2026, 11, 18, 15, 30, 45))
    assert filename == "batch_12_row_8_bpjs_kesehatan_navigation_timeout_20261118_153045.png"
    assert "517104" not in filename

