"""Application-side offline update selection, validation, and handoff."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .update_manifest import PackageValidation, validate_update_package


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class UpdateHistoryStore:
    def __init__(self, workspace_root: Path) -> None:
        self.path = Path(workspace_root) / "config" / "update_history.json"

    def load(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            return [item for item in payload if isinstance(item, dict)] if isinstance(payload, list) else []
        except (OSError, TypeError, json.JSONDecodeError):
            return []

    def append(self, *, status: str, target_version: str, package_type: str, message: str) -> None:
        entries = self.load()
        entries.insert(
            0,
            {
                "timestamp": utc_now(),
                "status": status,
                "target_version": target_version,
                "package_type": package_type,
                "message": message,
            },
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(entries[:50], indent=2), encoding="utf-8")
        temporary.replace(self.path)


class ApplicationUpdateService:
    def __init__(
        self,
        application_dir: Path,
        workspace_root: Path,
        *,
        updater_path: Path | None = None,
    ) -> None:
        self.application_dir = Path(application_dir).resolve()
        self.workspace_root = Path(workspace_root).resolve()
        self.updater_path = Path(updater_path).resolve() if updater_path else self.application_dir / "PSA_Updater.exe"
        self.history = UpdateHistoryStore(self.workspace_root)

    @property
    def installed_version(self) -> str:
        try:
            payload = json.loads((self.application_dir / "version.json").read_text(encoding="utf-8"))
            return str(payload.get("application_version", "Unknown"))
        except (OSError, TypeError, json.JSONDecodeError):
            return "Unknown"

    def validate(self, package_path: Path) -> PackageValidation:
        return validate_update_package(package_path, self.application_dir, self.workspace_root)

    def launch_updater(self, package_path: Path, *, has_active_jobs: Callable[[], bool]) -> None:
        if has_active_jobs():
            raise RuntimeError("Pekerjaan aktif masih berjalan. Selesaikan semua pekerjaan sebelum update.")
        package_path = Path(package_path).resolve()
        if not self.updater_path.is_file():
            raise FileNotFoundError(f"PSA_Updater.exe tidak ditemukan: {self.updater_path}")
        args = [
            str(self.updater_path),
            "--package",
            str(package_path),
            "--application-dir",
            str(self.application_dir),
            "--workspace",
            str(self.workspace_root),
            "--parent-pid",
            str(os.getpid()),
            "--restart-executable",
            str(self.application_dir / "PSA_Automation.exe"),
        ]
        subprocess.Popen(args, cwd=str(self.application_dir), close_fds=True)
