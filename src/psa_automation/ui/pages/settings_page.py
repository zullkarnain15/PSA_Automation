from __future__ import annotations

from dataclasses import asdict, replace
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable

import customtkinter as ctk
from PIL import Image

from psa_automation.create_nik.photo import copy_photo, default_photo

from psa_automation.settings import AppSettings, SettingsService
from psa_automation.update_service import ApplicationUpdateService

from ..theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from ..widgets import PageHeader, primary_button, secondary_button
from .update_panel import ApplicationUpdatePanel


class SettingsPage(ctk.CTkFrame):
    FIELD_SPECS = [
        ("excel_source_path", "Excel Source Path", "file"), ("sheet_name", "Sheet Name", "text"),
        ("header_row", "Header Row", "number"), ("peoplesoft_base_url", "PeopleSoft Base URL", "text"),
        ("navigation_timeout", "Navigation Timeout (detik)", "number"),
        ("operation_timeout", "Operation Timeout (detik)", "number"),
        ("report_folder", "Report Folder", "folder"), ("screenshot_folder", "Screenshot Folder", "folder"),
        ("upload_source_folder", "Upload Source Folder", "folder"),
        ("upload_archive_folder", "Upload Archive Folder", "folder"),
        ("conflict_policy", "Conflict Policy", ("stop_and_review", "skip", "overwrite")),
        ("default_module", "Default Module", ("BPJS_KESEHATAN", "BPJS_DATA_IDN", "BOTH")),
        ("max_retries", "Max Retries", "number"),
        ("portal_ready_selector", "Portal Ready Selector (opsional)", "text"),
        ("create_nik_date_format", "Format tanggal PeopleSoft Create NIK", ("%m/%d/%Y", "%d/%m/%Y")),
    ]

    def __init__(
        self,
        parent: Any,
        service: SettingsService,
        *,
        workspace_root: Path | None = None,
        on_workspace_changed: Callable[[Path], Path] | None = None,
        update_service: ApplicationUpdateService | None = None,
        has_active_jobs: Callable[[], bool] | None = None,
        on_install_update: Callable[[Path], None] | None = None,
    ) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.service = service
        self.on_workspace_changed = on_workspace_changed
        PageHeader(self, "SETTINGS", "Konfigurasi sumber data, browser, timeout, dan output").pack(fill="x", padx=SPACING["lg"], pady=(SPACING["lg"], 12))
        workspace = ctk.CTkFrame(
            self, fg_color=COLORS["surface"], border_width=1,
            border_color=COLORS["border"], corner_radius=RADIUS["md"],
        )
        workspace.pack(fill="x", padx=SPACING["lg"], pady=(0, 10))
        ctk.CTkLabel(
            workspace, text="FOLDER KERJA", text_color=COLORS["text"],
            font=(FONT_FAMILY, 11, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=SPACING["md"], pady=(9, 2))
        self.workspace_var = ctk.StringVar(value=str(workspace_root or "Tidak tersedia"))
        self.workspace_entry = ctk.CTkEntry(
            workspace, textvariable=self.workspace_var, height=36,
            state="readonly", border_color=COLORS["border"],
        )
        self.workspace_entry.grid(row=1, column=0, sticky="ew", padx=(SPACING["md"], 8), pady=(0, 3))
        self.workspace_button = secondary_button(
            workspace, "UBAH FOLDER", self.change_workspace, width=120, height=36,
            state="normal" if on_workspace_changed else "disabled",
        )
        self.workspace_button.grid(row=1, column=1, padx=(0, SPACING["md"]), pady=(0, 3))
        self.workspace_help = ctk.CTkLabel(
            workspace,
            text="Database dan file runtime disimpan di folder ini. Perubahan memerlukan restart aplikasi.",
            text_color=COLORS["muted"], font=(FONT_FAMILY, 10),
        )
        self.workspace_help.grid(row=2, column=0, columnspan=2, sticky="w", padx=SPACING["md"], pady=(0, 9))
        workspace.grid_columnconfigure(0, weight=1)
        self.tabs = ctk.CTkTabview(self, fg_color=COLORS["background"], segmented_button_fg_color=COLORS["navy"],
                                   segmented_button_selected_color=COLORS["blue"], segmented_button_selected_hover_color=COLORS["blue_hover"])
        self.tabs.pack(fill="both", expand=True, padx=SPACING["lg"], pady=(0, 12))
        general_tab = self.tabs.add("GENERAL")
        update_tab = self.tabs.add("APPLICATION UPDATE")
        body = ctk.CTkScrollableFrame(general_tab, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(1, weight=1)
        self.variables: dict[str, ctk.Variable] = {}
        for row, (key, label, kind) in enumerate(self.FIELD_SPECS):
            ctk.CTkLabel(body, text=label, text_color=COLORS["text"], font=(FONT_FAMILY, 11, "bold")).grid(row=row, column=0, sticky="w", padx=SPACING["md"], pady=7)
            variable = ctk.StringVar()
            self.variables[key] = variable
            if isinstance(kind, tuple):
                widget = ctk.CTkOptionMenu(body, variable=variable, values=list(kind), fg_color=COLORS["blue"], button_color=COLORS["blue_hover"], height=36)
            else:
                widget = ctk.CTkEntry(body, textvariable=variable, height=36, border_color=COLORS["border"], fg_color=COLORS["surface"], text_color=COLORS["text"])
            widget.grid(row=row, column=1, sticky="ew", padx=8, pady=7)
            if kind in {"file", "folder"}:
                secondary_button(body, "PILIH", lambda k=key, t=kind: self.pick(k, t), width=80, height=36).grid(row=row, column=2, padx=(0, SPACING["md"]), pady=7)
            variable.trace_add("write", self._mark_dirty)
        toggles_row = len(self.FIELD_SPECS)
        photo_row = ctk.CTkFrame(body, fg_color="transparent")
        photo_row.grid(row=toggles_row + 2, column=0, columnspan=3, sticky="ew", padx=16, pady=10)
        self.photo_preview = ctk.CTkLabel(photo_row, text="Foto Default Create NIK")
        self.photo_preview.pack(side="left", padx=8)
        secondary_button(photo_row, "GANTI FOTO JPG", self.pick_default_photo, width=150).pack(side="left", padx=8)
        ctk.CTkLabel(photo_row, text="Maksimal 300.000 byte. Salinan disimpan di data aplikasi.").pack(side="left")
        self.save_screenshot = ctk.BooleanVar()
        self.exact_length = ctk.BooleanVar()
        for offset, (label, var) in enumerate((("Save Screenshot on Failure", self.save_screenshot), ("Perketat KK/KTP tepat 16 digit", self.exact_length))):
            switch = ctk.CTkSwitch(body, text=label, variable=var, progress_color=COLORS["blue"], text_color=COLORS["text"], font=(FONT_FAMILY, 11))
            switch.grid(row=toggles_row + offset, column=1, sticky="w", padx=8, pady=8)
            var.trace_add("write", self._mark_dirty)
        footer = ctk.CTkFrame(general_tab, fg_color="transparent")
        footer.pack(fill="x", pady=(10, 0))
        self.dirty_label = ctk.CTkLabel(footer, text="Tersimpan", text_color=COLORS["success"], font=(FONT_FAMILY, 11, "bold"))
        self.dirty_label.pack(side="left")
        primary_button(footer, "SIMPAN", self.save, width=120).pack(side="right")
        secondary_button(footer, "RESET DEFAULT", self.reset, width=140).pack(side="right", padx=8)
        self.update_panel = ApplicationUpdatePanel(
            update_tab,
            update_service or ApplicationUpdateService(Path.cwd(), workspace_root or Path.cwd()),
            has_active_jobs or (lambda: False),
            on_install_update or (lambda _package: None),
        )
        self.update_panel.pack(fill="both", expand=True)
        self._loading = False
        self.load()

    def refresh(self) -> None:
        self.update_panel.refresh()

    def _mark_dirty(self, *_args: Any) -> None:
        if not getattr(self, "_loading", True):
            self.dirty_label.configure(text="Perubahan belum disimpan", text_color=COLORS["orange"])

    def load(self) -> None:
        self._loading = True
        settings = self.service.load()
        values = asdict(settings)
        for key, variable in self.variables.items():
            variable.set(str(values[key]))
        self.save_screenshot.set(settings.save_screenshot_on_failure)
        self.exact_length.set(settings.exact_national_id_length)
        self._show_default_photo(settings)
        self._loading = False
        self.dirty_label.configure(text="Tersimpan", text_color=COLORS["success"])

    def pick(self, key: str, kind: str) -> None:
        value = filedialog.askopenfilename(filetypes=[("Excel Workbook", "*.xlsx *.xlsm")]) if kind == "file" else filedialog.askdirectory()
        if value:
            self.variables[key].set(value)

    def _show_default_photo(self, settings: AppSettings) -> None:
        try:
            with Image.open(default_photo(settings)) as photo:
                self.default_photo_image = ctk.CTkImage(photo.copy(), size=(60, 80))
            self.photo_preview.configure(text="", image=self.default_photo_image)
        except (OSError, ValueError) as exc:
            self.photo_preview.configure(text=str(exc), image=None)

    def pick_default_photo(self) -> None:
        selected = filedialog.askopenfilename(title="Foto Default Create NIK", filetypes=[("JPEG", "*.jpg *.jpeg")])
        if not selected:
            return
        try:
            owned = copy_photo(Path(selected))
            settings = replace(self.service.load(), create_nik_default_photo=str(owned))
            self.service.save(settings)
            self._show_default_photo(settings)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Foto Default", str(exc))

    def change_workspace(self) -> None:
        if self.on_workspace_changed is None:
            return
        selected = filedialog.askdirectory(
            title="Pilih folder kerja PSA AUTOMATION",
            initialdir=self.workspace_var.get(),
        )
        if not selected:
            return
        target = Path(selected)
        if str(target.resolve()) == str(Path(self.workspace_var.get()).resolve()):
            return
        confirmed = messagebox.askyesno(
            "Ubah Folder Kerja",
            "Folder baru akan menggunakan database baru. Database lama tetap aman di folder sebelumnya.\n\nLanjutkan?",
        )
        if not confirmed:
            return
        try:
            workspace = self.on_workspace_changed(target)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Folder kerja tidak valid", str(exc))
            return
        self.workspace_var.set(str(workspace))
        self.workspace_help.configure(
            text="Folder kerja baru sudah disiapkan. Tutup dan buka kembali aplikasi untuk menggunakannya.",
            text_color=COLORS["orange"],
        )
        close_now = messagebox.askyesno(
            "Folder Kerja Tersimpan",
            "Folder kerja baru berhasil disiapkan. Tutup aplikasi sekarang agar perubahan berlaku?",
        )
        if close_now:
            self.winfo_toplevel().destroy()

    def _collect(self) -> AppSettings:
        data = {key: variable.get().strip() for key, variable in self.variables.items()}
        for key in ("header_row", "navigation_timeout", "operation_timeout", "max_retries"):
            try:
                data[key] = int(data[key])
            except ValueError as exc:
                raise ValueError(f"{key.replace('_', ' ').title()} harus berupa angka bulat.") from exc
        return replace(self.service.load(), **data, save_screenshot_on_failure=self.save_screenshot.get(), exact_national_id_length=self.exact_length.get())

    def save(self) -> None:
        try:
            self.service.save(self._collect())
        except ValueError as exc:
            messagebox.showerror("Settings belum valid", str(exc))
            return
        self.dirty_label.configure(text="Tersimpan", text_color=COLORS["success"])
        messagebox.showinfo("Settings", "Settings berhasil disimpan dan akan digunakan pada import berikutnya.")

    def reset(self) -> None:
        if messagebox.askyesno("Reset Settings", "Kembalikan seluruh settings ke nilai default?"):
            self.service.reset()
            self.load()

