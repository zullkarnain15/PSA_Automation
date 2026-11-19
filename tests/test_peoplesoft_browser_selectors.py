from __future__ import annotations

from pathlib import Path

import pytest

from psa_automation.peoplesoft.browser import PeopleSoftBrowserFactory
from psa_automation.peoplesoft.errors import AutomationError
from psa_automation.peoplesoft.selectors import (
    FIELD_SELECTORS,
    LOGIN_PASSWORD,
    LOGIN_SUBMIT,
    LOGIN_USERNAME,
    MENU_BPJS_COMPONENT,
    MENU_GLOBAL_PAYROLL,
    MENU_PAYEE_DATA,
    MENU_SOCIAL_SECURITY,
    SAVE_BUTTON,
)


class FakePage:
    pass


class FakeContext:
    def __init__(self):
        self.page = FakePage()
        self.timeout = None
        self.navigation_timeout = None

    def set_default_timeout(self, value): self.timeout = value
    def set_default_navigation_timeout(self, value): self.navigation_timeout = value
    def new_page(self): return self.page


class FakeBrowser:
    def __init__(self):
        self.context = FakeContext()
        self.events = {}

    def on(self, name, callback): self.events[name] = callback
    def new_context(self, **_kwargs): return self.context


class FakeChromium:
    def __init__(self):
        self.kwargs = None
        self.browser = FakeBrowser()

    def launch(self, **kwargs):
        self.kwargs = kwargs
        return self.browser


class FakePlaywright:
    def __init__(self): self.chromium = FakeChromium()


def test_browser_factory_uses_installed_edge_channel(tmp_path: Path) -> None:
    edge = tmp_path / "msedge.exe"
    edge.write_bytes(b"edge")
    playwright = FakePlaywright()
    factory = PeopleSoftBrowserFactory(headless=True, edge_finder=lambda: edge)
    resources = factory.launch(playwright)
    assert playwright.chromium.kwargs["channel"] == "msedge"
    assert playwright.chromium.kwargs["headless"] is True
    assert resources.page is playwright.chromium.browser.context.page


def test_edge_unavailable_error() -> None:
    factory = PeopleSoftBrowserFactory(edge_finder=lambda: None)
    with pytest.raises(AutomationError) as caught:
        factory.ensure_edge_available()
    assert caught.value.error_code == "EDGE_UNAVAILABLE"
    assert not caught.value.retryable


def test_known_menu_selectors() -> None:
    assert MENU_GLOBAL_PAYROLL == '[id="fldra_HC_GLOBAL_PAYROLL"]'
    assert MENU_PAYEE_DATA == '[id="fldra_HC_GP_PAYEE_DATA"]'
    assert MENU_SOCIAL_SECURITY == '[id="fldra_HC_GPCE_SOC_SEC"]'
    assert "SAG_BPJS_ADM" in MENU_BPJS_COMPONENT


def test_login_selectors_are_built_in() -> None:
    assert LOGIN_USERNAME == "#userid"
    assert LOGIN_PASSWORD == "#pwd"
    assert LOGIN_SUBMIT == 'button[name="submit"]'


def test_literal_special_character_selectors() -> None:
    assert FIELD_SELECTORS["no_kk"] == '[id="SAG_BPJS_SAG_NO_KK_BPJS$0"]'
    assert FIELD_SELECTORS["no_ktp"] == '[id="SAG_BPJS_SAG_NO_KTP$0"]'
    assert FIELD_SELECTORS["nama"] == '[id="SAG_BPJS_FULL_NAME$0"]'
    assert FIELD_SELECTORS["status_peserta"] == '[id="SAG_BPJS_SAG_KODE_HUBKEL$0"]'
    assert SAVE_BUTTON == '[id="#ICSave"]'


def test_repository_has_no_browser_install_command() -> None:
    root = Path(__file__).resolve().parents[1]
    inspected = [root / "README.md", root / "requirements.txt"]
    inspected.extend((root / "src").rglob("*.py"))
    text = "\n".join(path.read_text(encoding="utf-8") for path in inspected)
    forbidden = "playwright" + " install " + "chromium"
    assert forbidden.casefold() not in text.casefold()

