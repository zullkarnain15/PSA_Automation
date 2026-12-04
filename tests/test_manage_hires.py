from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from pathlib import Path
import threading

import pytest
from openpyxl import Workbook
from PIL import Image

from psa_automation.create_nik.database import CreateNikDatabase
from psa_automation.create_nik.hires_import import HireImportRow, ImportResult, normalize_date, read_manage_hires
from psa_automation.create_nik.hires_store import HireStore
from psa_automation.create_nik.hires_runner import HireRunner, HireSessionLock
from psa_automation.create_nik.hires_validation import prepare_review
from psa_automation.create_nik.models import CandidatePackage
from psa_automation.create_nik.photo import copy_photo, default_photo, validate_photo
from psa_automation.settings import AppSettings


def values():
    return dict(nama_lengkap="Kandidat Sintetis", joint_date="2026-12-20", tanggal_lahir="1995-07-21",
                provinsi_lahir="Jawa Tengah", tempat_lahir="Kota Contoh", jenis_kelamin="Male",
                pendidikan="S1", status_perkawinan="Single", agama="Islam", nomor_telepon="081200000000",
                salary_admin_plan="08", salary_grade="08", compensation_rate="4500000.00", employee_class="CTR",
                name_effective_date="2026-12-20", personal_effective_date="2026-12-20",
                alamat_jalan_ktp="JL CONTOH 1", rt_rw_ktp="001/002", kelurahan_ktp="DESA CONTOH",
                kabupaten_kota_ktp="KOTA CONTOH", provinsi_ktp="Jawa Barat", kecamatan_ktp="KECAMATAN CONTOH")


@pytest.fixture
def store(tmp_path):
    database = CreateNikDatabase(tmp_path / "review.db")
    database.migrate()
    return HireStore(database)


def candidate(store, tmp_path, **changes):
    _, records = store.db.create_batch(tmp_path, "TEST", [CandidatePackage(tmp_path / "synthetic", "synthetic", (), "NEW")])
    cid = records[0][0]
    store.db.save_review(cid, values() | changes, "TEST")
    return cid


def imported(store, tmp_path):
    cid = candidate(store, tmp_path)
    result = ImportResult(rows=[HireImportRow("Kandidat Sintetis", "2026-12-20", "Staff", "Lokasi Contoh", "ABC", 3)])
    store.import_rows(result)
    return store.rows()[0]["id"], cid


def test_import_headers_filter_and_five_fields(tmp_path):
    book = Workbook()
    sheet = book.active
    sheet.append(["Manage Hires"])
    sheet.append(["Company", "EmplID", "Name", "Start Date", "Job Code Descr", "Location Descr", "Applicant ID"])
    for emplid in (None, "", "  ", 0, "0", "000123"):
        sheet.append(["ABC", emplid, "  Kandidat Sintetis  ", datetime(2026, 12, 20), "Staff", "Lokasi", "DO NOT IMPORT"])
    sheet.append([None] * 7)
    sheet.append(["ABC", None, "", datetime(2026, 12, 20)])
    sheet.append(["ABC", None, "Nama", "02/03/2026"])
    path = tmp_path / "import.xlsx"
    book.save(path)
    result = read_manage_hires(path)
    assert len(result.rows) == 3
    assert result.skipped_emplid == 3
    assert len(result.invalid) == 2
    assert "Baris 10" in result.invalid[0]
    assert result.rows[0].name == "Kandidat Sintetis"
    assert result.rows[0].start_date == "2026-12-20"
    assert not hasattr(result.rows[0], "applicant_id")
    assert "DO NOT IMPORT" not in str(result)


@pytest.mark.parametrize("value,expected", [(datetime(2026,12,20), "2026-12-20"), ("2026-12-20", "2026-12-20"), ("20/12/2026", "2026-12-20"), ("12/20/2026", "2026-12-20")])
def test_dates(value, expected):
    assert normalize_date(value) == expected


@pytest.mark.parametrize("value", [None, "02/03/2026", "32/12/2026", 46376, "3/4/26"])
def test_ambiguous_invalid_dates_rejected(value):
    with pytest.raises(ValueError):
        normalize_date(value)


def test_idempotent_import_links_existing_review_and_conflict(store, tmp_path):
    hid, cid = imported(store, tmp_path)
    assert store.get(hid)["candidate_id"] == cid
    again = ImportResult(rows=[HireImportRow(" kandidat   SINTETIS ", "2026-12-20", "staff", "lokasi contoh", "abc", 4)])
    assert store.import_rows(again).existing == 1
    conflict = ImportResult(rows=[replace(again.rows[0], company="DEF")])
    assert store.import_rows(conflict).conflicts == 1
    assert len(store.rows()) == 1
    assert store.get(hid)["company"] == "ABC"
    assert store.get(hid)["status"] == "KONFLIK IMPORT"
    assert not store.claim(hid, "worker")
    store.resolve_conflict(hid, True)
    assert store.claim(hid, "worker")
    with store.db.connect() as c:
        assert c.execute("SELECT count(*) FROM create_nik_candidates").fetchone()[0] == 1


def test_ambiguous_review_not_auto_selected(store, tmp_path):
    candidate(store, tmp_path)
    candidate(store, tmp_path)
    store.import_rows(ImportResult(rows=[HireImportRow("Kandidat Sintetis", "2026-12-20", "Staff", "Loc", "ABC", 3)]))
    assert store.rows()[0]["candidate_id"] is None
    assert "ambigu" in store.rows()[0]["message"]


def test_preflight_separate_province_no_postal_or_guessed_dates(store, tmp_path):
    hid, cid = imported(store, tmp_path)
    prepared, errors = prepare_review(store.get(hid), store.db.candidate_detail(cid))
    assert not errors
    assert prepared["provinsi_ktp_code"] == "JB"
    assert prepared["provinsi_lahir_code"] == "JT"
    assert prepared["salary_grade"] == "08"
    assert "kode_pos" not in prepared
    store.db.save_review(cid, {"employee_class": "Permanent", "salary_grade": "", "name_effective_date": ""}, "TEST")
    _, errors = prepare_review(store.get(hid), store.db.candidate_detail(cid))
    assert any("Contract" in error for error in errors)
    assert any("salary_grade" in error for error in errors)
    assert any("name_effective_date" in error for error in errors)


def test_photo_bundled_owned_copy_and_size(tmp_path):
    bundled = default_photo(AppSettings())
    assert bundled.stat().st_size <= 300000
    source = tmp_path / "source.jpg"
    Image.new("RGB", (100, 140), "white").save(source)
    owned = copy_photo(source, tmp_path / "owned")
    source.unlink()
    assert validate_photo(owned)
    assert default_photo(AppSettings(create_nik_default_photo=str(owned))) == owned
    source.write_bytes(b"x" * 300001)
    with pytest.raises(ValueError, match="300.000"):
        copy_photo(source, tmp_path / "owned")
    source.write_bytes(b"not jpeg")
    with pytest.raises(ValueError):
        copy_photo(source, tmp_path / "owned")
    Image.new("RGB", (10,10)).save(source, format="PNG")
    with pytest.raises(ValueError):
        validate_photo(source)


def test_photo_frozen_resource_and_packaging(monkeypatch, tmp_path):
    import sys
    target = tmp_path / "assets" / "create_nik" / "default-person.jpg"
    target.parent.mkdir(parents=True)
    target.write_bytes(default_photo(AppSettings()).read_bytes())
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert default_photo(AppSettings()) == target
    assert '("assets/create_nik", "assets/create_nik")' in (Path(__file__).parents[1] / "PSA_Automation.spec").read_text()


class FakeAdapter:
    def __init__(self, store, hid, stop=None):
        self.store, self.hid, self.stop = store, hid, stop
        self.remote = ""
        self.person_calls = self.job_calls = 0
        self.crash = False
        self.job_error = False

    def open_candidate(self, hire):
        return self.remote

    def add_person(self, hire, data, before_save):
        self.person_calls += 1
        before_save()
        self.remote = "00000012345"
        if self.crash:
            raise RuntimeError("server saved, client timed out")
        if self.stop:
            self.stop.set()
        return self.remote

    def add_job(self, hire, data, photo, stage):
        self.job_calls += 1
        current = self.store.get(self.hid)
        detail = self.store.db.candidate_detail(current["candidate_id"])
        assert current["employee_id"] == self.remote
        assert current["nik_created_at"]
        assert detail["candidate"]["employee_id"] == self.remote
        assert detail["candidate"]["nik_created_at"] == current["nik_created_at"]
        stage("CONTRACT_REQUESTED", "test")
        if self.job_error:
            raise RuntimeError("Job failed")
        stage("CONTRACT_READY", "CONTRACT-SYNTHETIC")
        stage("JOB_SAVE_REQUESTED", "test")
        return False

    def reconcile_job(self, hire):
        raise RuntimeError("Requires reconciliation")


def run(store, adapter, hid, stop=None):
    return HireRunner(store, adapter).run([hid], default_photo(AppSettings()), stop or threading.Event())


def test_checkpoint_before_job_timestamp_stable_and_unverified(store, tmp_path):
    hid, cid = imported(store, tmp_path)
    adapter = FakeAdapter(store, hid)
    run(store, adapter, hid)
    first = store.get(hid)
    assert first["status"] == "PERLU VERIFIKASI HASIL SIMPAN"
    assert first["checkpoint"] == "JOB_SAVE_UNVERIFIED"
    run(store, adapter, hid)
    assert store.get(hid)["nik_created_at"] == first["nik_created_at"]
    assert store.get(hid)["checkpoint"] == "JOB_SAVE_UNVERIFIED"
    assert adapter.person_calls == adapter.job_calls == 1
    with pytest.raises(ValueError):
        store.db.reset_candidate_history([cid])


def test_job_failure_never_repeats_person_or_contract(store, tmp_path):
    hid, _ = imported(store, tmp_path)
    adapter = FakeAdapter(store, hid)
    adapter.job_error = True
    run(store, adapter, hid)
    assert store.get(hid)["employee_id"] == "00000012345"
    assert store.get(hid)["checkpoint"] == "CONTRACT_REQUESTED"
    run(store, adapter, hid)
    assert adapter.person_calls == adapter.job_calls == 1


def test_crash_after_server_save_reconciles_before_job(store, tmp_path):
    hid, _ = imported(store, tmp_path)
    adapter = FakeAdapter(store, hid)
    adapter.crash = True
    run(store, adapter, hid)
    assert store.get(hid)["checkpoint"] == "PERSON_SAVE_REQUESTED"
    assert not store.get(hid)["employee_id"]
    adapter.crash = False
    run(store, adapter, hid)
    assert adapter.person_calls == 1
    assert adapter.job_calls == 1
    assert store.get(hid)["employee_id"] == adapter.remote


def test_stop_after_server_save_still_commits_nik(store, tmp_path):
    hid, _ = imported(store, tmp_path)
    stop = threading.Event()
    adapter = FakeAdapter(store, hid, stop)
    run(store, adapter, hid, stop)
    assert store.get(hid)["employee_id"]
    assert adapter.job_calls == 0


def test_atomic_claim_and_live_worker_lock(store, tmp_path):
    hid, cid = imported(store, tmp_path)
    assert store.claim(hid, "one")
    assert not store.claim(hid, "two")
    with pytest.raises(ValueError, match="worker"):
        store.db.save_review(cid, {"salary_grade": "09"}, "TEST")
    with HireSessionLock(store.db.path):
        with pytest.raises(RuntimeError, match="aktif"):
            with HireSessionLock(store.db.path):
                pass
    store.recover()
    assert store.get(hid)["owner"] is None
    assert store.get(hid)["status"] == "PERLU REKONSILIASI"


def test_checkpoint_commit_failure_prevents_job(store, tmp_path, monkeypatch):
    hid, _ = imported(store, tmp_path)
    adapter = FakeAdapter(store, hid)
    def fail(*args):
        raise RuntimeError("disk full")
    monkeypatch.setattr(store, "record_person", fail)
    run(store, adapter, hid)
    assert adapter.job_calls == 0
    assert store.get(hid)["checkpoint"] == "PERSON_SAVE_REQUESTED"


def test_finished_candidate_not_run_again(store, tmp_path):
    hid, _ = imported(store, tmp_path)
    store.checkpoint(hid, "STEP1_DONE", status="STEP 1 SELESAI")
    adapter = FakeAdapter(store, hid)
    run(store, adapter, hid)
    assert adapter.person_calls == adapter.job_calls == 0


def test_review_nik_blocks_duplicate_person_when_server_id_missing(store, tmp_path):
    hid, cid = imported(store, tmp_path)
    with store.db.transaction() as connection:
        connection.execute("UPDATE create_nik_candidates SET employee_id=? WHERE id=?", ("00000012345", cid))
    adapter = FakeAdapter(store, hid)
    run(store, adapter, hid)
    assert adapter.person_calls == adapter.job_calls == 0
    assert "Jangan ulang Add Person" in store.get(hid)["message"]


def test_partial_edit_name_rejected_before_browser_actions(store, tmp_path):
    hid, cid = imported(store, tmp_path)
    store.db.save_review(cid, {"middle_name": "Sintetis"}, "TEST")
    adapter = FakeAdapter(store, hid)
    run(store, adapter, hid)
    assert adapter.person_calls == adapter.job_calls == 0
    assert "Edit Name" in store.get(hid)["message"]


def test_import_cannot_modify_claimed_candidate(store, tmp_path):
    hid, _ = imported(store, tmp_path)
    assert store.claim(hid, "active-worker")
    result = ImportResult(rows=[HireImportRow("Kandidat Sintetis", "2026-12-20", "Changed", "Lokasi", "ABC", 3)])
    with pytest.raises(ValueError, match="worker"):
        store.import_rows(result)
    assert store.get(hid)["job"] == "Staff"
    assert store.get(hid)["conflict_json"] == "[]"


def test_contract_checkpoint_cannot_be_replaced(store, tmp_path):
    hid, _ = imported(store, tmp_path)
    store.record_contract(hid, "SYNTHETIC-01")
    with pytest.raises(ValueError, match="kontrak berbeda"):
        store.record_contract(hid, "SYNTHETIC-02")
    assert store.get(hid)["contract_number"] == "SYNTHETIC-01"


def test_preexisting_server_person_stays_blocked_across_retries(store, tmp_path):
    hid, _ = imported(store, tmp_path)
    adapter = FakeAdapter(store, hid)
    adapter.remote = "00000012345"
    run(store, adapter, hid)
    first = store.get(hid)
    run(store, adapter, hid)
    assert adapter.person_calls == adapter.job_calls == 0
    assert store.get(hid)["employee_id"] == adapter.remote
    assert store.get(hid)["nik_created_at"] == first["nik_created_at"]
