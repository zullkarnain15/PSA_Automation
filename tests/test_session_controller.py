from __future__ import annotations

import queue
from pathlib import Path

from psa_automation.importers import ExcelImporter
from psa_automation.models import Module
from psa_automation.peoplesoft.fake_adapter import FakePeopleSoftAdapter
from psa_automation.peoplesoft.session_controller import PeopleSoftSessionController
from psa_automation.settings import AppSettings, SettingsService

from conftest import VALID_ROW


def next_kind(controller: PeopleSoftSessionController, expected: str, attempts: int = 12):
    for _ in range(attempts):
        event = controller.events.get(timeout=2)
        if event.kind == expected:
            return event
    raise AssertionError(f"Event {expected} tidak diterima")


def test_session_controller_uses_event_queue_end_to_end(database, workbook_factory, tmp_path: Path) -> None:
    path = workbook_factory([VALID_ROW])
    batch_id = ExcelImporter(database).import_file(path, "Sheet0", 2, Module.BPJS_KESEHATAN).batch_id
    settings_service = SettingsService(tmp_path / "settings.json")
    settings_service.save(AppSettings(
        peoplesoft_base_url="https://peoplesoft.example.test",
        screenshot_folder=str(tmp_path), report_folder=str(tmp_path),
    ))
    adapter = FakePeopleSoftAdapter({"00001234567": {
        "no_kk": "", "no_ktp": "", "nama": "", "status_peserta": "",
    }})
    controller = PeopleSoftSessionController(database, settings_service, adapter_factory=lambda _settings: adapter)
    controller.start_login()
    assert next_kind(controller, "login_opened").payload == "manual"
    controller.confirm_login()
    next_kind(controller, "session_ready")
    assert controller.session_ready
    controller.process(batch_id)
    complete = next_kind(controller, "automation_complete")
    assert complete.payload.success == 1
    controller.close()
    next_kind(controller, "session_closed")
    assert adapter.closed


def test_production_login_always_uses_visible_edge(database, tmp_path: Path) -> None:
    settings_service = SettingsService(tmp_path / "settings.json")
    controller = PeopleSoftSessionController(database, settings_service)
    adapter = controller._real_adapter(AppSettings(browser_mode="headless"))
    assert adapter.browser_factory.headless is False


def test_login_and_process_closes_browser_after_queue(database, workbook_factory, tmp_path: Path) -> None:
    batch_id = ExcelImporter(database).import_file(
        workbook_factory([VALID_ROW]), "Sheet0", 2, Module.BPJS_KESEHATAN
    ).batch_id
    settings_service = SettingsService(tmp_path / "settings.json")
    settings_service.save(AppSettings(
        peoplesoft_base_url="https://peoplesoft.example.test",
        screenshot_folder=str(tmp_path),
        report_folder=str(tmp_path),
    ))
    adapter = FakePeopleSoftAdapter({"00001234567": {
        "no_kk": "", "no_ktp": "", "nama": "", "status_peserta": "",
    }})
    controller = PeopleSoftSessionController(
        database, settings_service, adapter_factory=lambda _settings: adapter
    )

    from psa_automation.peoplesoft.login import CredentialPayload

    controller.start_login_and_process(
        CredentialPayload("mock_user", "test123"), batch_id, Module.BPJS_KESEHATAN
    )
    assert next_kind(controller, "automation_complete").payload.success == 1
    next_kind(controller, "session_closed")
    assert adapter.closed

