from __future__ import annotations

from pathlib import Path
from typing import Any, Callable
from tkinter import filedialog, messagebox

import customtkinter as ctk

from psa_automation.update_manifest import PackageValidation
from psa_automation.update_service import ApplicationUpdateService

from ..theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from ..widgets import primary_button, secondary_button


class ApplicationUpdatePanel(ctk.CTkFrame):
    """Offline ZIP update workflow embedded in the existing Settings page."""

    def __init__(
        self,
        parent: Any,
        update_service: ApplicationUpdateService,
        has_active_jobs: Callable[[], bool],
        on_install_update: Callable[[Path], None],
    ) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.update_service = update_service
        self.has_active_jobs = has_active_jobs
        self.on_install_update = on_install_update
        self.selected_package: Path | None = None
        self.validation: PackageValidation | None = None

        card = ctk.CTkScrollableFrame(self, fg_color=COLORS["surface"], border_width=1,
                                     border_color=COLORS["border"], corner_radius=RADIUS["md"])
        card.pack(fill="both", expand=True, padx=SPACING["lg"], pady=(0, SPACING["lg"]))
        card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(card, text="APPLICATION UPDATE", text_color=COLORS["navy"],
                     font=(FONT_FAMILY, 18, "bold")).grid(row=0, column=0, columnspan=3,
                                                           sticky="w", padx=SPACING["md"], pady=(SPACING["md"], 4))
        ctk.CTkLabel(card, text="Pilih paket ZIP offline yang sudah ditandatangani untuk memperbarui Application Directory.",
                     text_color=COLORS["muted"], font=(FONT_FAMILY, 10)).grid(row=1, column=0, columnspan=3,
                                                                                sticky="w", padx=SPACING["md"], pady=(0, 14))

        self.installed_var = ctk.StringVar(value="Unknown")
        self.package_var = ctk.StringVar(value="No Package Selected")
        self.selected_version_var = ctk.StringVar(value="-")
        self.status_var = ctk.StringVar(value="No Package Selected")
        self._row_label(card, 2, "Installed Version", self.installed_var)
        self._row_label(card, 3, "Selected Package Version", self.selected_version_var)
        ctk.CTkLabel(card, text="Update Package ZIP", text_color=COLORS["text"], font=(FONT_FAMILY, 11, "bold")).grid(row=4, column=0, sticky="w", padx=SPACING["md"], pady=7)
        ctk.CTkEntry(card, textvariable=self.package_var, state="readonly", height=36,
                     border_color=COLORS["border"]).grid(row=4, column=1, sticky="ew", padx=8, pady=7)
        secondary_button(card, "BROWSE", self.browse, width=100, height=36).grid(row=4, column=2, padx=(0, SPACING["md"]), pady=7)
        self.status_label = ctk.CTkLabel(card, textvariable=self.status_var, text_color=COLORS["muted"],
                                         font=(FONT_FAMILY, 11, "bold"), anchor="w")
        self.status_label.grid(row=5, column=0, columnspan=3, sticky="ew", padx=SPACING["md"], pady=(3, 10))

        ctk.CTkLabel(card, text="Release Notes", text_color=COLORS["text"], font=(FONT_FAMILY, 11, "bold")).grid(row=6, column=0, columnspan=3, sticky="w", padx=SPACING["md"], pady=(3, 4))
        self.notes = ctk.CTkTextbox(card, height=110, border_width=1, border_color=COLORS["border"], fg_color=COLORS["surface"])
        self.notes.grid(row=7, column=0, columnspan=3, sticky="ew", padx=SPACING["md"], pady=(0, 12))
        self.notes.configure(state="disabled")

        ctk.CTkLabel(card, text="Installation Progress", text_color=COLORS["text"], font=(FONT_FAMILY, 11, "bold")).grid(row=8, column=0, sticky="w", padx=SPACING["md"], pady=7)
        self.progress = ctk.CTkProgressBar(card, progress_color=COLORS["blue"], height=12)
        self.progress.set(0)
        self.progress.grid(row=8, column=1, sticky="ew", padx=8, pady=7)
        self.progress_label = ctk.CTkLabel(card, text="Menunggu paket", text_color=COLORS["muted"], font=(FONT_FAMILY, 10))
        self.progress_label.grid(row=8, column=2, sticky="w", padx=(0, SPACING["md"]), pady=7)

        ctk.CTkLabel(card, text="Update History", text_color=COLORS["text"], font=(FONT_FAMILY, 11, "bold")).grid(row=9, column=0, columnspan=3, sticky="w", padx=SPACING["md"], pady=(10, 4))
        self.history = ctk.CTkTextbox(card, height=130, border_width=1, border_color=COLORS["border"], fg_color=COLORS["surface"])
        self.history.grid(row=10, column=0, columnspan=3, sticky="ew", padx=SPACING["md"], pady=(0, 14))
        self.history.configure(state="disabled")
        self.install_button = primary_button(card, "INSTALL UPDATE", self.install, width=170, height=40, state="disabled")
        self.install_button.grid(row=11, column=2, sticky="e", padx=SPACING["md"], pady=(0, SPACING["md"]))
        self.refresh()

    @staticmethod
    def _row_label(parent: Any, row: int, label: str, variable: ctk.StringVar) -> None:
        ctk.CTkLabel(parent, text=label, text_color=COLORS["text"], font=(FONT_FAMILY, 11, "bold")).grid(row=row, column=0, sticky="w", padx=SPACING["md"], pady=7)
        ctk.CTkLabel(parent, textvariable=variable, text_color=COLORS["text"], anchor="w").grid(row=row, column=1, columnspan=2, sticky="ew", padx=8, pady=7)

    def _set_notes(self, text: str) -> None:
        self.notes.configure(state="normal")
        self.notes.delete("1.0", "end")
        self.notes.insert("1.0", text or "Tidak ada release notes.")
        self.notes.configure(state="disabled")

    def refresh(self) -> None:
        self.installed_var.set(self.update_service.installed_version)
        entries = self.update_service.history.load()
        text = "\n".join(f"{item.get('timestamp', '')} | {item.get('status', '')} | {item.get('target_version', '')} | {item.get('message', '')}" for item in entries) or "Belum ada riwayat update."
        self.history.configure(state="normal")
        self.history.delete("1.0", "end")
        self.history.insert("1.0", text)
        self.history.configure(state="disabled")

    def browse(self) -> None:
        selected = filedialog.askopenfilename(title="Pilih paket update offline", filetypes=[("Update package", "*.zip")])
        if not selected:
            return
        path = Path(selected)
        result = self.update_service.validate(path)
        self.selected_package = path if result.ok else None
        self.validation = result
        if result.ok:
            self.package_var.set(str(path))
            self.selected_version_var.set(result.target_version or "Component Update")
            self.status_var.set("Update Available — paket valid")
            self.status_label.configure(text_color=COLORS["success"])
            self._set_notes(str((result.manifest or {}).get("release_notes", "")))
            self.install_button.configure(state="normal")
        else:
            self.package_var.set("No Package Selected")
            self.selected_version_var.set("-")
            self.status_var.set(f"Paket ditolak: {result.message}")
            self.status_label.configure(text_color=COLORS["danger"])
            self._set_notes("")
            self.install_button.configure(state="disabled")

    def install(self) -> None:
        if self.selected_package is None or self.validation is None or not self.validation.ok:
            return
        if self.has_active_jobs():
            messagebox.showwarning("Update ditunda", "Masih ada pekerjaan aktif. Selesaikan pekerjaan terlebih dahulu.")
            return
        if not messagebox.askyesno("Konfirmasi Install Update", "Aplikasi akan ditutup sementara untuk memasang update offline. Lanjutkan?"):
            return
        self.progress.set(0.15)
        self.progress_label.configure(text="Menjalankan updater…")
        self.install_button.configure(state="disabled")
        try:
            self.on_install_update(self.selected_package)
        except (OSError, RuntimeError, ValueError) as exc:
            self.install_button.configure(state="normal")
            self.progress_label.configure(text="Gagal menjalankan updater")
            messagebox.showerror("Update gagal dimulai", str(exc))
