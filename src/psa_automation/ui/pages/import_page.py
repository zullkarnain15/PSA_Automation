from __future__ import annotations

import logging
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable

import customtkinter as ctk

from psa_automation.database import Database
from psa_automation.importers import ExcelImporter
from psa_automation.models import Module
from psa_automation.settings import SettingsService
from psa_automation.workers import TaskEvent, TaskRunner

from ..theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from ..widgets import DataTable, PageHeader, primary_button, secondary_button


class ImportPage(ctk.CTkFrame):
    def __init__(self, parent: Any, database: Database, settings_service: SettingsService, module: Module, sprint: int, on_changed: Callable[[], None]) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.database, self.settings_service, self.module, self.on_changed = database, settings_service, module, on_changed
        self.importer, self.runner = ExcelImporter(database), TaskRunner()
        title = "BPJS KESEHATAN" if module == Module.BPJS_KESEHATAN else "BPJS DATA IDN"
        PageHeader(self, title, "Import, validasi, dan peninjauan batch Excel").pack(fill="x", padx=SPACING["lg"], pady=(SPACING["lg"], 12))
        controls = ctk.CTkFrame(self, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        controls.pack(fill="x", padx=SPACING["lg"], pady=(0, 12))
        self.path_var = ctk.StringVar(value=self.settings_service.load().excel_source_path)
        path_box = ctk.CTkEntry(controls, textvariable=self.path_var, height=40, border_color=COLORS["border"], fg_color=COLORS["surface"], text_color=COLORS["text"])
        path_box.pack(side="left", fill="x", expand=True, padx=(SPACING["md"], 8), pady=SPACING["md"])
        secondary_button(controls, "PILIH FILE", self.choose_file, width=110).pack(side="left", padx=4)
        self.import_button = primary_button(controls, "IMPORT", lambda: self.start_import("Import"), width=105)
        self.import_button.pack(side="left", padx=(4, 8))
        self.validate_button = secondary_button(controls, "VALIDATE", lambda: self.start_import("Validasi"), width=105)
        self.validate_button.pack(side="left", padx=(0, 8))
        self.cancel_button = secondary_button(controls, "BATAL", self.cancel, width=80, state="disabled")
        self.cancel_button.pack(side="left", padx=(0, SPACING["md"]))
        status_frame = ctk.CTkFrame(self, fg_color="transparent")
        status_frame.pack(fill="x", padx=SPACING["lg"], pady=(0, 10))
        self.status_label = ctk.CTkLabel(status_frame, text="Siap memilih template Excel.", text_color=COLORS["muted"], font=(FONT_FAMILY, 11))
        self.status_label.pack(side="left")
        self.progress = ctk.CTkProgressBar(status_frame, width=360, height=9, progress_color=COLORS["orange"], fg_color=COLORS["surface_alt"])
        self.progress.set(0)
        self.progress.pack(side="right")
        summary = ctk.CTkFrame(self, fg_color="transparent")
        summary.pack(fill="x", padx=SPACING["lg"], pady=(0, 10))
        self.summary = ctk.CTkLabel(summary, text="Belum ada batch untuk modul ini.", text_color=COLORS["navy"], font=(FONT_FAMILY, 12, "bold"))
        self.summary.pack(side="left")
        process = secondary_button(summary, "PROSES", lambda: None, width=110, state="disabled")
        process.pack(side="right")
        ctk.CTkLabel(summary, text=f"Automasi Playwright tersedia pada Sprint {sprint}.", text_color=COLORS["muted"], font=(FONT_FAMILY, 10)).pack(side="right", padx=10)
        self.table = DataTable(self, [("row", "BARIS", 70), ("nik", "NIK", 150), ("name", "NAMA", 230), ("status", "STATUS", 160), ("reason", "ALASAN", 460)])
        self.table.pack(fill="both", expand=True, padx=SPACING["lg"], pady=(0, SPACING["lg"]))
        self.after(120, self.poll_events)
        self.refresh()

    def choose_file(self) -> None:
        selected = filedialog.askopenfilename(title="Pilih template Excel", filetypes=[("Excel Workbook", "*.xlsx *.xlsm")])
        if selected:
            self.path_var.set(selected)

    def start_import(self, activity: str = "Import") -> None:
        path = Path(self.path_var.get().strip())
        settings = self.settings_service.load()
        if not path.is_file():
            messagebox.showerror("File tidak tersedia", "Pilih file Excel yang tersedia sebelum import.")
            return
        self.import_button.configure(state="disabled", text="MEMPROSES…")
        self.validate_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.progress.set(0)
        self.status_label.configure(text=f"Menyiapkan {activity.lower()}…")
        self.runner.start(lambda progress, cancel: self.importer.import_file(path, settings.sheet_name, settings.header_row, self.module, settings.exact_national_id_length, progress, cancel))

    def cancel(self) -> None:
        self.runner.token.cancel()
        self.status_label.configure(text="Membatalkan setelah langkah aman saat ini…")
        self.cancel_button.configure(state="disabled")

    def poll_events(self) -> None:
        while not self.runner.events.empty():
            event: TaskEvent = self.runner.events.get_nowait()
            if event.kind == "progress":
                percent, message = event.payload
                self.progress.set(percent / 100)
                self.status_label.configure(text=message)
            elif event.kind == "success":
                result = event.payload
                self._finish()
                self.status_label.configure(text="File berhasil diimpor.")
                self.refresh()
                self.on_changed()
            elif event.kind == "error":
                error, technical = event.payload
                logging.getLogger("psa_automation").error("Import gagal: %s\n%s", error, technical)
                self._finish()
                self.status_label.configure(text="Import gagal. Periksa data lalu coba lagi.")
                messagebox.showerror("Import gagal", str(error))
                self.on_changed()
        self.after(120, self.poll_events)

    def _finish(self) -> None:
        self.import_button.configure(state="normal", text="IMPORT")
        self.validate_button.configure(state="normal")
        self.cancel_button.configure(state="disabled")

    def refresh(self) -> None:
        batches = [item for item in self.database.list_batches() if item["selected_module"] in {self.module.value, Module.BOTH.value}]
        if not batches:
            self.summary.configure(text="Belum ada batch untuk modul ini.")
            self.table.replace([])
            return
        batch = batches[0]
        self.summary.configure(text=f"{batch['source_filename']} · {batch['valid_rows']} valid / {batch['invalid_rows']} invalid")
        rows = self.database.batch_rows(batch["id"], self.module)
        self.table.replace([[item["source_row_number"], item.get("nik_value") or item["normalized_data"].get("nik", "-"), item["normalized_data"].get("nama", "—"), item["status"], item["error_message"] or "Valid untuk modul"] for item in rows])

