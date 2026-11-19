from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class AppPaths:
    root: Path
    config: Path
    data: Path
    logs: Path
    reports: Path
    screenshots: Path
    assets: Path

    @classmethod
    def from_root(cls, root: Path) -> "AppPaths":
        root = root.resolve()
        return cls(
            root=root,
            config=root / "config",
            data=root / "data",
            logs=root / "logs",
            reports=root / "reports",
            screenshots=root / "screenshots",
            assets=root / "assets",
        )

    def ensure_runtime_dirs(self) -> None:
        for folder in (self.config, self.data, self.logs, self.reports, self.screenshots):
            folder.mkdir(parents=True, exist_ok=True)


class WorkspaceLocationService:
    """Persists the user-selected local workspace outside the workspace itself."""

    def __init__(self, pointer_path: Path | None = None) -> None:
        if pointer_path is None:
            local_app_data = os.environ.get("LOCALAPPDATA")
            base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
            pointer_path = base / "PSA Automation" / "bootstrap.json"
        self.pointer_path = pointer_path

    def load(self) -> Path | None:
        if not self.pointer_path.is_file():
            return None
        try:
            payload = json.loads(self.pointer_path.read_text(encoding="utf-8"))
            value = payload.get("workspace_folder", "")
            workspace = Path(value).expanduser().resolve() if value else None
            return workspace if workspace and workspace.is_dir() else None
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            return None

    def validate(self, folder: Path) -> Path:
        raw = str(folder).strip()
        if not raw:
            raise ValueError("Folder kerja wajib dipilih.")
        if raw.startswith("\\\\"):
            raise ValueError("Folder kerja harus berada di disk lokal, bukan network share.")
        resolved = folder.expanduser().resolve()
        if os.name == "nt" and not resolved.drive:
            raise ValueError("Folder kerja harus berada di drive lokal Windows.")
        return resolved

    def save(self, folder: Path) -> Path:
        workspace = self.validate(folder)
        self.pointer_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.pointer_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps({"workspace_folder": str(workspace)}, indent=2),
            encoding="utf-8",
        )
        temporary.replace(self.pointer_path)
        return workspace

