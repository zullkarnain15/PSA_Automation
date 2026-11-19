from __future__ import annotations

import os

import pytest

from psa_automation.peoplesoft.browser import PeopleSoftBrowserFactory
from psa_automation.peoplesoft.playwright_adapter import PlaywrightPeopleSoftAdapter


pytestmark = [pytest.mark.integration, pytest.mark.manual, pytest.mark.peoplesoft]


def test_open_configured_peoplesoft_in_installed_edge() -> None:
    """Opt-in smoke test; never runs in the default suite."""
    base_url = os.environ.get("PSA_PEOPLESOFT_TEST_URL")
    if not base_url:
        pytest.skip("Set PSA_PEOPLESOFT_TEST_URL for the opt-in PeopleSoft smoke test.")
    adapter = PlaywrightPeopleSoftAdapter(PeopleSoftBrowserFactory(headless=False))
    try:
        adapter.open(base_url)
        assert adapter.page.url
    finally:
        adapter.close()

