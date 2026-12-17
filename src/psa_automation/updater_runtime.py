"""Transactional, offline updater runtime used by PSA_Updater.exe."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Callable

from .update_manifest import PackageValidation, UpdateValidationError, validate_update_package, verify_extracted_package
from .update_service import UpdateHistoryStore


Progress = Callable[[int, str], None]


def _safe_path(root: Path, relative: str) -> Path:
    target = (root / relative).resolve()
    if target != root.resolve() and root.resolve() not in target.parents:
        raise UpdateValidationError(f"Unsafe update path: {relative}")
    return target


def _wait_for_parent(pid: int | None, timeout: float = 90.0) -> None:
    if not pid or pid == os.getpid():
        return
    if os.name == "nt":
        import _winapi

        try:
            handle = _winapi.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        except OSError as exc:
            if exc.winerror == 87:  # process has already exited
                return
            raise
        try:
            if _winapi.WaitForSingleObject(handle, int(timeout * 1000)) != 0:
                raise RuntimeError("Proses induk belum berhenti.")
        finally:
            _winapi.CloseHandle(handle)
        return
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except (OSError, ProcessLookupError):
            return
        time.sleep(0.25)
    raise RuntimeError("Aplikasi utama belum berhenti setelah batas waktu.")


class UpdaterRuntime:
    def __init__(self, application_dir: Path, workspace_root: Path, package_path: Path, *, parent_pid: int | None = None,
                 restart_executable: Path | None = None, no_restart: bool = False) -> None:
        self.application_dir = Path(application_dir).resolve()
        self.workspace_root = Path(workspace_root).resolve()
        self.package_path = Path(package_path).resolve()
        self.parent_pid = parent_pid
        self.restart_executable = Path(restart_executable).resolve() if restart_executable else self.application_dir / "PSA_Automation.exe"
        self.no_restart = no_restart
        self.history = UpdateHistoryStore(self.workspace_root)
        self.run_id = uuid.uuid4().hex[:12]
        self.backup_dir = self.application_dir.parent / f"{self.application_dir.name}.backup-{self.run_id}"
        self.previous_dir = self.application_dir.parent / f"{self.application_dir.name}.previous-{self.run_id}"
        self.failed_dir = self.application_dir.parent / f"{self.application_dir.name}.failed-{self.run_id}"
        self.workspace_backup = self.workspace_root.parent / f"{self.workspace_root.name}.backup-{self.run_id}"

    def _extract(self, staging: Path, manifest: dict, progress: Progress) -> None:
        import zipfile

        files = manifest["files"]
        with zipfile.ZipFile(self.package_path, "r") as archive:
            for index, item in enumerate(files, start=1):
                relative = item["path"]
                destination = _safe_path(staging, relative)
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(relative, "r") as source, destination.open("wb") as target:
                    shutil.copyfileobj(source, target)
                progress(15 + int(index / max(len(files), 1) * 25), f"Extracting {relative}")
        verify_extracted_package(staging, manifest)

    @staticmethod
    def _remove_obsolete(root: Path, obsolete: list[str]) -> None:
        for relative in obsolete:
            target = _safe_path(root, relative)
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
            elif target.exists() or target.is_symlink():
                target.unlink()

    def _copy_workspace_backup(self) -> None:
        if self.workspace_root.exists():
            shutil.copytree(self.workspace_root, self.workspace_backup)

    def _startup_verify(self) -> None:
        if not self.restart_executable.is_file():
            raise RuntimeError(f"Executable PSA tidak ditemukan untuk startup verification: {self.restart_executable}")
        report = Path(tempfile.gettempdir()) / f"psa-startup-verification-{self.run_id}.json"
        command = [str(self.restart_executable), "--self-test-report", str(report), "--self-test-model"]
        result = subprocess.run(command, cwd=str(self.application_dir), timeout=180, check=False)
        try:
            payload = json.loads(report.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError("Startup verification tidak menghasilkan laporan valid.") from exc
        finally:
            report.unlink(missing_ok=True)
        if result.returncode != 0 or payload.get("status") != "PASS":
            raise RuntimeError(f"Startup verification gagal: {payload.get('error', payload.get('status', 'unknown'))}")

    def run(self, progress: Progress | None = None) -> dict[str, str]:
        progress = progress or (lambda _value, _message: None)
        validation: PackageValidation = validate_update_package(self.package_path, self.application_dir, self.workspace_root)
        if not validation.ok or validation.manifest is None:
            raise RuntimeError(validation.message)
        manifest = validation.manifest
        package_type = str(manifest["package_type"])
        target_version = str(manifest["target"]["application_version"])
        staging = self.application_dir.parent / f".psa-update-staging-{self.run_id}"
        candidate = self.application_dir.parent / f".psa-update-candidate-{self.run_id}"
        progress(5, "Paket dan signature valid")
        try:
            _wait_for_parent(self.parent_pid)
            progress(10, "Aplikasi utama sudah berhenti")
            staging.mkdir(parents=True, exist_ok=False)
            self._extract(staging, manifest, progress)
            progress(45, "Membuat backup Application Directory")
            shutil.copytree(self.application_dir, self.backup_dir)
            progress(55, "Membuat backup User Workspace")
            self._copy_workspace_backup()
            shutil.copytree(self.application_dir, candidate)
            self._remove_obsolete(candidate, list(manifest.get("obsolete_files", [])))
            for item in manifest["files"]:
                source = _safe_path(staging, item["path"])
                target = _safe_path(candidate, item["path"])
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
            verify_extracted_package(candidate, manifest)
            progress(75, "Validasi hasil staging berhasil")
            self.application_dir.rename(self.previous_dir)
            try:
                candidate.rename(self.application_dir)
            except Exception:
                self.previous_dir.rename(self.application_dir)
                raise
            try:
                progress(85, "Menjalankan startup verification")
                self._startup_verify()
            except Exception:
                if self.application_dir.exists():
                    self.application_dir.rename(self.failed_dir)
                self.previous_dir.rename(self.application_dir)
                raise
            self.history.append(status="SUCCESS", target_version=target_version, package_type=package_type, message="Update berhasil dan startup verification PASS")
            progress(100, "Update selesai")
            if not self.no_restart:
                subprocess.Popen([str(self.restart_executable)], cwd=str(self.application_dir), close_fds=True)
            return {"status": "SUCCESS", "target_version": target_version, "backup": str(self.backup_dir)}
        except Exception as exc:
            self.history.append(status="FAILED", target_version=target_version, package_type=package_type, message=str(exc))
            raise
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            shutil.rmtree(candidate, ignore_errors=True)
