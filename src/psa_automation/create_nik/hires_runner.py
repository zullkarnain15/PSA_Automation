from __future__ import annotations

import os
from pathlib import Path
import threading
import uuid

from .hires_browser import HireReviewRequired
from .hires_store import HireStore
from .hires_validation import prepare_review
from .photo import validate_photo


class HireSessionLock:
    """OS lock is released by the OS on crash; DB owners alone are not a lease."""
    def __init__(self, database_path: Path):
        self.path = database_path.with_suffix(".hires.lock")
        self.file = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.file = self.path.open("a+b")
        self.file.seek(0, 2)
        if self.file.tell() == 0:
            self.file.write(b"0")
            self.file.flush()
        self.file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.file.close()
            raise RuntimeError("Worker Create NIK lain masih aktif untuk database ini.") from exc
        return self

    def __exit__(self, *_):
        if self.file:
            self.file.close()


class HireRunner:
    def __init__(self, store: HireStore, adapter):
        self.store = store
        self.adapter = adapter

    def run(self, ids: list[int], photo: Path, stop: threading.Event, progress=lambda *_: None):
        validate_photo(photo)
        owner = str(uuid.uuid4())
        outcomes = []
        for hire_id in dict.fromkeys(ids):
            if stop.is_set():
                break
            if not self.store.claim(hire_id, owner):
                outcomes.append((hire_id, "DILEWATI"))
                continue
            try:
                hire = self.store.get(hire_id)
                detail = self.store.db.candidate_detail(hire["candidate_id"])
                values, errors = prepare_review(hire, detail)
                if errors:
                    raise HireReviewRequired("\n".join(errors))
                progress(hire_id, "Mencari kandidat Manage Hires")
                remote_id = self.adapter.open_candidate(hire)
                if remote_id:
                    if hire["checkpoint"] == "IMPORTED":
                        # This Person predates our workflow. Persist uncertainty
                        # before record_person so a second retry cannot treat its
                        # Job as fresh merely because the NIK was reconciled.
                        self.store.checkpoint(hire_id, "JOB_RECONCILIATION_REQUIRED",
                                              "NIK server sudah ada sebelum proses; keadaan Job perlu pemeriksaan.")
                    # Reconciliation after a crash between server commit and SQLite commit.
                    self.store.record_person(hire_id, remote_id)
                    progress(hire_id, "NIK tersimpan; Add Job belum selesai")
                elif hire["employee_id"] or detail["candidate"].get("employee_id") or hire["checkpoint"] != "IMPORTED":
                    raise HireReviewRequired("Save Person pernah dimulai atau NIK lokal sudah ada, tetapi NIK server belum dapat dipastikan. Jangan ulang Add Person.")
                else:
                    if stop.is_set():
                        self.store.status(hire_id, "DIHENTIKAN", "Stop sebelum Add Person.")
                        break
                    # Any crash after Add Person is opened is conservative: reconcile first.
                    self.store.checkpoint(hire_id, "PERSON_OPENING")
                    def before_save():
                        self.store.checkpoint(hire_id, "PERSON_SAVE_REQUESTED", "Save Person akan dikirim; retry wajib rekonsiliasi.")
                    nik = self.adapter.add_person(hire, values, before_save)
                    # Stop is deliberately not checked between server success and this commit.
                    self.store.record_person(hire_id, nik)
                    progress(hire_id, "NIK tersimpan; Add Job belum selesai")
                if stop.is_set():
                    self.store.status(hire_id, "NIK TERSIMPAN - ADD JOB BELUM SELESAI", "Stop aman setelah checkpoint Person.")
                    break
                # Only a fresh Job may be opened automatically. A prior Job action needs reconciliation.
                prior_job = hire["checkpoint"] not in {"IMPORTED", "PERSON_OPENING", "PERSON_SAVE_REQUESTED", "PERSON_SAVED"}
                if remote_id and hire["checkpoint"] == "IMPORTED":
                    prior_job = True
                if prior_job:
                    self.adapter.reconcile_job(hire)
                    raise HireReviewRequired("Rekonsiliasi Job belum memberikan bukti aman untuk melanjutkan.")
                current = self.store.get(hire_id)
                self.store.checkpoint(hire_id, "JOB_OPENING", "Checkpoint Person sudah commit; membuka Add Job.")
                progress(hire_id, "Add Job")
                def stage(checkpoint, message):
                    if checkpoint == "CONTRACT_READY":
                        self.store.record_contract(hire_id, message)
                        message = "Nomor kontrak tersimpan."
                    if stop.is_set() and checkpoint in {"CONTRACT_REQUESTED", "CALCULATE_REQUESTED", "PHOTO_REQUESTED", "JOB_SAVE_REQUESTED"}:
                        raise HireReviewRequired("Stop aman diminta. NIK tetap tersimpan; Job perlu rekonsiliasi sebelum lanjut.")
                    self.store.checkpoint(hire_id, checkpoint, message)
                    progress(hire_id, message or checkpoint)
                verified = self.adapter.add_job(current, values, photo, stage)
                if verified:
                    self.store.checkpoint(hire_id, "STEP1_DONE", "Hasil Job dan foto terverifikasi.", status="STEP 1 SELESAI")
                    outcomes.append((hire_id, "STEP 1 SELESAI"))
                else:
                    self.store.checkpoint(hire_id, "JOB_SAVE_UNVERIFIED", "Save dikirim; indikator persistensi Job/foto belum tersedia pada referensi.", status="PERLU VERIFIKASI HASIL SIMPAN")
                    outcomes.append((hire_id, "PERLU VERIFIKASI HASIL SIMPAN"))
                    break  # Do not navigate away from an uncertain save or start another candidate.
                progress(hire_id, self.store.get(hire_id)["status"])
            except Exception as exc:
                current = self.store.get(hire_id)
                status = "NIK TERSIMPAN - ADD JOB BELUM SELESAI" if current["employee_id"] else "PERLU PEMERIKSAAN"
                if current["checkpoint"] in {"JOB_SAVE_REQUESTED", "JOB_SAVE_UNVERIFIED"}:
                    status = "PERLU VERIFIKASI HASIL SIMPAN"
                self.store.status(hire_id, status, str(exc))
                outcomes.append((hire_id, status))
                progress(hire_id, str(exc))
                break  # Unknown component/modal state must not contaminate the next candidate.
            finally:
                self.store.release(hire_id, owner)
        return outcomes
