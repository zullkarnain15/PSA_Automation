from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import load_workbook

from psa_automation.importers import ExcelImporter
from psa_automation.models import Module
from psa_automation.peoplesoft import CredentialPayload, format_effective_date
from psa_automation.peoplesoft.bpjs_data_idn import BPJSDataIDNService
from psa_automation.peoplesoft.errors import AutomationError
from psa_automation.peoplesoft.fake_adapter import FakePeopleSoftAdapter
from psa_automation.peoplesoft.operation_runner import OperationRunner
from psa_automation.peoplesoft.retry import RetryPolicy
from psa_automation.peoplesoft.screenshots import ScreenshotService
from psa_automation.services import ReportExportService
from psa_automation.settings import SettingsService

from conftest import VALID_ROW


NIK = "00001234567"
EXPECTED = {
    "hubungan_keluarga": "1", "nomor_registrasi_bpjs": "0000000000123",
    "status_data_idn": "A", "effective_date": "11/18/2026",
    "kelas_rawat": "1", "bpjs_number": "0000000000456",
}


def source() -> dict[str, str]:
    return {
        "nik": NIK, "hubungan_keluarga": "1", "nomor_registrasi_bpjs": "0000000000123",
        "status_data_idn": "A", "effective_date": "2026-11-18", "kelas_rawat": "1",
        "bpjs_number": "0000000000456",
    }


def test_credentials_required_trimmed_and_repr_is_safe() -> None:
    with pytest.raises(AutomationError, match="Username"):
        CredentialPayload("  ", "secret").validate()
    with pytest.raises(AutomationError, match="Password"):
        CredentialPayload("user", "").validate()
    payload = CredentialPayload(" user ", "top-secret")
    payload.validate()
    assert payload.username == "user" and "top-secret" not in repr(payload)
    payload.clear()
    assert payload.password == ""


def test_date_formatter_is_explicit_us_format() -> None:
    assert format_effective_date("2026-11-18") == "11/18/2026"
    with pytest.raises(AutomationError) as error:
        format_effective_date("18/11/2026")
    assert error.value.error_code == "FIELD_VALUE_REJECTED"


def test_data_idn_success_reload_leading_zero_and_verification() -> None:
    adapter = FakePeopleSoftAdapter({NIK: {key: "" for key in EXPECTED}})
    outcome = BPJSDataIDNService().process(source(), adapter)
    assert outcome.status == "SUCCESS" and adapter.saved
    assert adapter.relationship_reload_count == 1
    assert adapter.employees[NIK] == EXPECTED
    assert len(outcome.audits) == 6


def test_data_idn_conflict_and_no_change_do_not_save() -> None:
    conflict = dict(EXPECTED, bpjs_number="999")
    adapter = FakePeopleSoftAdapter({NIK: conflict})
    assert BPJSDataIDNService().process(source(), adapter).status == "CONFLICT"
    assert not adapter.saved
    adapter = FakePeopleSoftAdapter({NIK: EXPECTED})
    assert BPJSDataIDNService().process(source(), adapter).status == "NO_CHANGE"
    assert not adapter.saved


def test_data_idn_verification_failure() -> None:
    adapter = FakePeopleSoftAdapter({NIK: {key: "" for key in EXPECTED}}, verification_override=dict(EXPECTED, kelas_rawat="2"))
    with pytest.raises(AutomationError) as error:
        BPJSDataIDNService().process(source(), adapter)
    assert error.value.error_code == "SAVE_VERIFICATION_FAILED"


def test_fake_end_to_end_data_idn_and_export(database, workbook_factory, tmp_path: Path) -> None:
    batch_id = ExcelImporter(database).import_file(workbook_factory([VALID_ROW]), "Sheet0", 2, Module.BPJS_DATA_IDN).batch_id
    adapter = FakePeopleSoftAdapter({NIK: {key: "" for key in EXPECTED}})
    runner = OperationRunner(database, adapter, RetryPolicy(1), ScreenshotService(tmp_path / "screens", True), module=Module.BPJS_DATA_IDN)
    summary = runner.run(batch_id)
    assert summary.success == 1
    operation = database.list_operations(batch_id, Module.BPJS_DATA_IDN)[0]
    assert operation["status"] == "SUCCESS" and len(database.field_audits(operation["id"])) == 6
    output = ReportExportService(database).export_batch(batch_id, tmp_path, datetime(2026, 11, 18, 12, 0, 0))
    assert output.name == "PSA_Automation_Result_20261118_120000.xlsx"
    workbook = load_workbook(output, read_only=True)
    assert workbook.sheetnames == ["Summary", "Results"]
    results = list(workbook["Results"].values)
    assert results[0][0:4] == ("batch_id", "source_row", "nik_masked", "nama")
    assert results[1][2] != NIK
    assert "password" not in " ".join(str(cell).casefold() for row in results for cell in row)


def test_password_not_persisted_to_settings_database_or_log(database, tmp_path: Path, caplog) -> None:
    secret = "ephemeral-test-value"
    settings_path = tmp_path / "settings.json"
    service = SettingsService(settings_path)
    settings = service.load()
    service.save(settings)
    caplog.set_level(logging.DEBUG)
    payload = CredentialPayload("user", secret)
    logging.getLogger("psa_automation").info("credential payload accepted")
    assert secret not in settings_path.read_text(encoding="utf-8")
    assert secret not in caplog.text
    with database.connect() as connection:
        dump = " ".join(str(row) for row in connection.iterdump())
    assert secret not in dump
    payload.clear()


def test_invalid_credentials_and_mfa_are_not_retryable() -> None:
    policy = RetryPolicy(5)
    for code in ("INVALID_CREDENTIALS", "MFA_REQUIRED", "SAVE_VERIFICATION_FAILED"):
        assert not policy.should_retry(AutomationError(code, code, retryable=True), 1)


def test_ui_and_selectors_use_reusable_masked_login_and_no_jamsostek_or_add_row() -> None:
    root = Path(__file__).parents[1] / "src" / "psa_automation"
    page = (root / "ui" / "pages" / "bpjs_kesehatan_page.py").read_text(encoding="utf-8")
    panel = (root / "ui" / "login_panel.py").read_text(encoding="utf-8")
    selectors = (root / "peoplesoft" / "selectors.py").read_text(encoding="utf-8")
    adapter = (root / "peoplesoft" / "playwright_adapter.py").read_text(encoding="utf-8")
    assert "CredentialPanel" in page and "BPJSDataIDNPage" in page
    assert 'show="*"' in panel
    assert "LOGIN & PROSES" in panel
    assert "LOGIN SAJA" not in panel and "MANUAL LOGIN" not in panel
    assert "LOGIN SELESAI" not in page
    combined = (selectors + adapter).casefold()
    assert "sag_bpjs_pye" in combined and "sag_bpjs_srch_emplid" in combined
    assert "jamsostek" not in combined and "add row" not in combined and "addrow" not in combined
    assert '[id="#ICCorrection"]' in selectors and '$0' in selectors
