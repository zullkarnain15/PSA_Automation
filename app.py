"""PSA AUTOMATION desktop entry point."""

from __future__ import annotations

import sys
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from psa_automation.bootstrap import create_application, prepare_workspace  # noqa: E402
from psa_automation.paths import WorkspaceLocationService  # noqa: E402


def select_workspace(service: WorkspaceLocationService) -> Path | None:
    existing = service.load()
    if existing:
        return existing
    chooser = ctk.CTk()
    chooser.withdraw()
    messagebox.showinfo(
        "Folder Kerja PSA AUTOMATION",
        "Pilih satu folder lokal untuk menyimpan database, settings, log, report, dan screenshot.",
        parent=chooser,
    )
    while True:
        selected = filedialog.askdirectory(
            title="Pilih folder kerja PSA AUTOMATION",
            parent=chooser,
        )
        if not selected:
            chooser.destroy()
            return None
        try:
            workspace = service.validate(Path(selected))
            prepare_workspace(workspace)
            service.save(workspace)
            chooser.destroy()
            return workspace
        except (OSError, ValueError) as exc:
            messagebox.showerror("Folder kerja tidak valid", str(exc), parent=chooser)


def main() -> None:
    workspace_service = WorkspaceLocationService()
    workspace = select_workspace(workspace_service)
    if workspace is None:
        return
    bundle_root = Path(getattr(sys, "_MEIPASS", ROOT))
    create_application(
        workspace,
        asset_root=bundle_root,
        workspace_service=workspace_service,
    ).mainloop()


if __name__ == "__main__":
    main()

