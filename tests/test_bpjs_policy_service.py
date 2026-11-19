from __future__ import annotations

import pytest

from psa_automation.peoplesoft.bpjs_kesehatan import BPJSKesehatanService
from psa_automation.peoplesoft.errors import AutomationError
from psa_automation.peoplesoft.fake_adapter import FakePeopleSoftAdapter
from psa_automation.peoplesoft.policy import evaluate_existing_values, normalize_value


NIK = "00001234567"
SOURCE = {
    "nik": NIK,
    "no_kk": "0000000000001234",
    "no_ktp": "0000000000005678",
    "nama": "Budi Santoso",
    "status_peserta": "1",
}


def test_name_normalization_preserves_case_and_punctuation() -> None:
    assert normalize_value("nama", "  M.   Dwi O'Neil  ") == "M. Dwi O'Neil"


def test_existing_empty_is_filled_and_saved() -> None:
    adapter = FakePeopleSoftAdapter({NIK: {field: "" for field in ("no_kk", "no_ktp", "nama", "status_peserta")}})
    outcome = BPJSKesehatanService().process(SOURCE, adapter)
    assert outcome.status == "SUCCESS"
    assert outcome.applied_values == {key: SOURCE[key] for key in ("no_kk", "no_ktp", "nama", "status_peserta")}
    assert adapter.saved


def test_existing_same_is_no_change_without_save() -> None:
    adapter = FakePeopleSoftAdapter({NIK: {key: SOURCE[key] for key in ("no_kk", "no_ktp", "nama", "status_peserta")}})
    outcome = BPJSKesehatanService().process(SOURCE, adapter)
    assert outcome.status == "NO_CHANGE"
    assert not adapter.saved


def test_existing_difference_is_conflict_without_overwrite() -> None:
    existing = {key: SOURCE[key] for key in ("no_kk", "no_ktp", "nama", "status_peserta")}
    existing["no_ktp"] = "9999999999999999"
    adapter = FakePeopleSoftAdapter({NIK: existing})
    outcome = BPJSKesehatanService().process(SOURCE, adapter)
    assert outcome.status == "CONFLICT"
    assert not outcome.applied_values
    assert not adapter.saved
    assert any(a["field_name"] == "no_ktp" and a["result"] == "CONFLICT" for a in outcome.audits)


def test_policy_explicit_overwrite() -> None:
    decision = evaluate_existing_values(SOURCE, {"no_kk": "9"}, "overwrite")
    assert decision.status == "APPLY"
    assert decision.changes["no_kk"] == SOURCE["no_kk"]


def test_save_verification_failure() -> None:
    adapter = FakePeopleSoftAdapter(
        {NIK: {field: "" for field in ("no_kk", "no_ktp", "nama", "status_peserta")}},
        verification_override={**SOURCE, "nama": "Nama Berbeda"},
    )
    with pytest.raises(AutomationError) as caught:
        BPJSKesehatanService().process(SOURCE, adapter)
    assert caught.value.error_code == "SAVE_VERIFICATION_FAILED"
    assert not caught.value.retryable
    assert caught.value.context["verification_values"]["nama"] == "Nama Berbeda"


def test_employee_not_found_and_ambiguous() -> None:
    with pytest.raises(AutomationError) as missing:
        BPJSKesehatanService().process(SOURCE, FakePeopleSoftAdapter({}))
    assert missing.value.error_code == "EMPLOYEE_NOT_FOUND"
    with pytest.raises(AutomationError) as ambiguous:
        BPJSKesehatanService().process(SOURCE, FakePeopleSoftAdapter({}, ambiguous_niks={NIK}))
    assert ambiguous.value.error_code == "AMBIGUOUS_SEARCH_RESULT"


def test_status_participant_value_is_canonical_one() -> None:
    adapter = FakePeopleSoftAdapter({NIK: {field: "" for field in ("no_kk", "no_ktp", "nama", "status_peserta")}})
    outcome = BPJSKesehatanService().process(SOURCE, adapter)
    assert outcome.applied_values["status_peserta"] == "1"

