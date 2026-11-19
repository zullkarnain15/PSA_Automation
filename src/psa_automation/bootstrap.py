from __future__ import annotations

from pathlib import Path

import customtkinter as ctk

from psa_automation.database import Database
from psa_automation.paths import AppPaths, WorkspaceLocationService
from psa_automation.services.logging_service import configure_logging
from psa_automation.settings import AppSettings, SettingsService
from psa_automation.ui import MainWindow


def prepare_workspace(root: Path) -> tuple[AppPaths, Database, SettingsService]:
    paths = AppPaths.from_root(root)
    paths.ensure_runtime_dirs()
    database = Database(paths.data / "psa_automation.db")
    database.migrate()
    defaults = AppSettings(
        report_folder=str(paths.reports),
        screenshot_folder=str(paths.screenshots),
        upload_archive_folder=str(paths.root / "Upload_Staging"),
    )
    (paths.root / "Upload_Staging").mkdir(parents=True, exist_ok=True)
    settings_service = SettingsService(paths.config / "settings.json", defaults)
    if not settings_service.settings_path.exists():
        settings_service.save(defaults)
    return paths, database, settings_service


def create_application(
    root: Path,
    *,
    asset_root: Path | None = None,
    workspace_service: WorkspaceLocationService | None = None,
) -> MainWindow:
    paths, database, settings_service = prepare_workspace(root)
    configure_logging(paths.logs)
    database.recover_interrupted_operations()
    database.recover_interrupted_uploads()
    database.recover_known_safe_upload_errors()

    def change_workspace(new_root: Path) -> Path:
        if workspace_service is None:
            raise ValueError("Pengaturan lokasi folder kerja tidak tersedia.")
        workspace = workspace_service.validate(new_root)
        prepare_workspace(workspace)
        workspace_service.save(workspace)
        return workspace

    ctk.set_appearance_mode("light")
    ctk.set_default_color_theme("blue")
    assets = AppPaths.from_root(asset_root or root).assets
    return MainWindow(
        database,
        settings_service,
        assets / "branding" / "psa-automation-logo-v3.png",
        workspace_root=paths.root,
        on_workspace_changed=change_workspace if workspace_service else None,
    )

