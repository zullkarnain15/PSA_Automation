from __future__ import annotations

import os
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable

import customtkinter as ctk

from psa_automation.database import Database
from psa_automation.importers import ExcelImporter
from psa_automation.models import Module
from psa_automation.peoplesoft import CredentialPayload, PeopleSoftSessionController
from psa_automation.settings import SettingsService
from psa_automation.workers import TaskEvent, TaskRunner

from ..login_panel import CredentialPanel
from ..theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from ..widgets import DataTable, PageHeader, StatCard, primary_button, secondary_button


class BPJSKesehatanPage(ctk.CTkFrame):
    def __init__(self, parent: Any, database: Database, settings_service: SettingsService,
                 on_changed: Callable[[], None], module: Module = Module.BPJS_KESEHATAN) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.database, self.settings_service, self.on_changed = database, settings_service, on_changed
        self.module, self.importer, self.import_runner = module, ExcelImporter(database), TaskRunner()
        self.session = PeopleSoftSessionController(database, settings_service)
        self.batch_id: int | None = None
        self.automation_busy = False
        title = "BPJS KESEHATAN" if module == Module.BPJS_KESEHATAN else "BPJS DATA IDN"
        subtitle = "PeopleSoft - BPJS Kesehatan on Behalf Admin" if module == Module.BPJS_KESEHATAN else "PeopleSoft - Maintain BPJS Data IDN - Correct History"
        PageHeader(self, title, subtitle).pack(fill="x", padx=SPACING["lg"], pady=(SPACING["md"], 8))

        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.pack(fill="x", padx=SPACING["lg"])
        labels = (
            "TOTAL DATA", "PENDING", "PROCESSING", "SUCCESS", "NO CHANGE",
            "CONFLICT", "FAILED", "VALIDATION FAILED",
        )
        accents = (
            COLORS["blue"], COLORS["yellow"], COLORS["orange"], COLORS["success"],
            COLORS["success"], COLORS["yellow"], COLORS["danger"], COLORS["danger"],
        )
        self.cards: dict[str, StatCard] = {}
        for index, (label, accent) in enumerate(zip(labels, accents)):
            cards.grid_columnconfigure(index, weight=1)
            card = StatCard(cards, label, accent)
            card.grid(row=0, column=index, sticky="nsew", padx=3)
            self.cards[label] = card

        self.credential_panel = CredentialPanel(self, settings_service, self.credential_login)
        self.credential_panel.pack(fill="x", padx=SPACING["lg"], pady=(8, 2))
        import_bar = ctk.CTkFrame(self, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        import_bar.pack(fill="x", padx=SPACING["lg"], pady=4)
        self.path_var = ctk.StringVar(value=settings_service.load().excel_source_path)
        ctk.CTkEntry(import_bar, textvariable=self.path_var, height=34).pack(side="left", fill="x", expand=True, padx=(10, 5), pady=7)
        secondary_button(import_bar, "PILIH FILE", self.choose_file, width=100, height=34).pack(side="left", padx=4)
        self.import_button = primary_button(import_bar, "IMPORT", self.start_import, width=90, height=34)
        self.import_button.pack(side="left", padx=(4, 10))

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x", padx=SPACING["lg"], pady=3)
        self.selected_button = secondary_button(actions, "PROSES TERPILIH", self.process_selected, width=135, state="disabled")
        self.all_button = secondary_button(actions, "PROSES SEMUA PENDING", self.process_all, width=165, state="disabled")
        self.retry_button = secondary_button(actions, "ULANGI GAGAL", self.retry_failed, width=120, state="disabled")
        self.stop_button = secondary_button(actions, "STOP", self.stop, width=75, state="disabled")
        self.refresh_button = secondary_button(actions, "REFRESH", self.refresh, width=90)
        for button in (self.selected_button, self.all_button, self.retry_button, self.stop_button, self.refresh_button):
            button.pack(side="left", padx=(0, 6))
        self.session_label = ctk.CTkLabel(actions, text="SESSION: BELUM LOGIN", text_color=COLORS["muted"], font=(FONT_FAMILY, 10, "bold"))
        self.session_label.pack(side="right")

        status = ctk.CTkFrame(self, fg_color="transparent")
        status.pack(fill="x", padx=SPACING["lg"], pady=2)
        self.status_label = ctk.CTkLabel(status, text="Siap.", text_color=COLORS["muted"], font=(FONT_FAMILY, 10))
        self.status_label.pack(side="left")
        self.progress = ctk.CTkProgressBar(status, width=320, height=8, progress_color=COLORS["orange"])
        self.progress.set(0); self.progress.pack(side="right")
        columns = [("id", "OP", 55), ("row", "BARIS", 60), ("nik", "NIK", 140), ("name", "NAMA", 170)]
        if module == Module.BPJS_DATA_IDN: columns.append(("date", "EFF DATE", 100))
        columns += [("status", "STATUS", 110), ("attempt", "ATTEMPT", 70), ("error", "ERROR", 250), ("screenshot", "SCREENSHOT", 210)]
        self.table = DataTable(self, columns)
        self.table.pack(fill="both", expand=True, padx=SPACING["lg"], pady=(3, 5))
        self.table.tree.bind("<<TreeviewSelect>>", lambda _event: self._update_buttons())
        self.table.tree.bind("<Double-1>", self.open_screenshot)
        self.after(120, self.poll_events)
        self.refresh()

    def choose_file(self) -> None:
        selected = filedialog.askopenfilename(title="Pilih template Excel", filetypes=[("Excel Workbook", "*.xlsx *.xlsm")])
        if selected: self.path_var.set(selected)

    def start_import(self) -> None:
        path, settings = Path(self.path_var.get().strip()), self.settings_service.load()
        if not path.is_file(): messagebox.showerror("File tidak tersedia", "Pilih file Excel yang tersedia."); return
        self.import_button.configure(state="disabled", text="MEMPROSES...")
        self.import_runner.start(lambda progress, cancel: self.importer.import_file(
            path, settings.sheet_name, settings.header_row, self.module,
            settings.exact_national_id_length, progress, cancel,
        ))

    def credential_login(self, payload: CredentialPayload) -> None:
        if self.batch_id is None:
            payload.clear(); self.credential_panel.set_error("Import batch terlebih dahulu."); return
        self.automation_busy = True
        try:
            self.session.start_login_and_process(payload, self.batch_id, self.module)
        except RuntimeError as exc:
            payload.clear(); self.automation_busy = False; self.credential_panel.clear_password(); self.credential_panel.set_error(str(exc)); return
        self.session_label.configure(text="SESSION: LOGIN & PROSES", text_color=COLORS["orange"]); self._update_buttons()

    def process_all(self) -> None:
        if self.batch_id is not None: self._begin_automation(); self.session.process(self.batch_id, module=self.module)

    def process_selected(self) -> None:
        ids = self._selected_pending_ids()
        if self.batch_id is not None and ids: self._begin_automation(); self.session.process(self.batch_id, ids, module=self.module)

    def retry_failed(self) -> None:
        if self.batch_id is not None: self._begin_automation(); self.session.process(self.batch_id, include_failed=True, module=self.module)

    def _begin_automation(self) -> None:
        self.automation_busy = True; self.progress.set(0); self.status_label.configure(text="Memproses operasi..."); self._update_buttons()

    def stop(self) -> None:
        self.session.stop(); self.status_label.configure(text="Stop diminta; menunggu langkah aman selesai...")

    def open_screenshot(self, _event: Any = None) -> None:
        selected = self.table.tree.selection()
        if selected:
            path = str(self.table.tree.item(selected[0], "values")[-1])
            if path != "-" and Path(path).is_file(): os.startfile(path)  # type: ignore[attr-defined]

    def poll_events(self) -> None:
        while not self.import_runner.events.empty():
            event: TaskEvent = self.import_runner.events.get_nowait()
            if event.kind == "progress": self.progress.set(event.payload[0] / 100); self.status_label.configure(text=event.payload[1])
            elif event.kind == "success": self.import_button.configure(state="normal", text="IMPORT"); self.refresh(); self.on_changed()
            elif event.kind == "error": self.import_button.configure(state="normal", text="IMPORT"); messagebox.showerror("Import gagal", str(event.payload[0]))
        while not self.session.events.empty():
            event = self.session.events.get_nowait()
            if event.kind == "session_ready":
                self.credential_panel.persist_username_choice(); self.credential_panel.clear_password(); self.session_label.configure(text="SESSION: SIAP", text_color=COLORS["success"])
            elif event.kind == "automation_progress": self.progress.set(event.payload[0] / 100); self.status_label.configure(text=event.payload[1]); self.refresh()
            elif event.kind == "automation_complete":
                summary = event.payload; self.automation_busy = False; self.progress.set(1); self.status_label.configure(text=f"Selesai: {summary.success} success, {summary.no_change} no change, {summary.conflict} conflict, {summary.failed} failed."); self.refresh(); self.on_changed()
            elif event.kind == "session_error":
                error = event.payload[0]; self.automation_busy = False; self.credential_panel.clear_password(); self.credential_panel.set_error(str(error)); self.status_label.configure(text=str(error))
            elif event.kind in {"session_closed", "browser_disconnected"}:
                self.session_label.configure(text="SESSION: TERPUTUS", text_color=COLORS["danger"]); self.automation_busy = False
            self._update_buttons()
        self.after(120, self.poll_events)

    def _update_buttons(self) -> None:
        stats = self.database.operation_stats(self.batch_id, self.module) if self.batch_id else {}
        pending, failed = stats.get("PENDING", 0) > 0, stats.get("FAILED", 0) > 0
        ready = self.session.session_ready and not self.automation_busy and self.batch_id is not None
        self.all_button.configure(state="normal" if ready and pending else "disabled")
        self.selected_button.configure(state="normal" if ready and self._selected_pending_ids() else "disabled")
        self.retry_button.configure(state="normal" if ready and failed else "disabled")
        self.stop_button.configure(state="normal" if self.automation_busy else "disabled")
        settings = self.settings_service.load()
        self.credential_panel.set_context(
            can_process=bool(self.batch_id and pending), busy=self.automation_busy or self.session.running,
            edge_available=self.session.edge_available(),
            settings_ready=bool(settings.peoplesoft_base_url),
        )

    def _selected_pending_ids(self) -> list[int]:
        ids: list[int] = []
        for item in self.table.tree.selection():
            if self.table.tree.set(item, "status") == "PENDING":
                ids.append(int(self.table.tree.set(item, "id")))
        return ids

    def refresh(self) -> None:
        batches = [b for b in self.database.list_batches() if b["selected_module"] in {self.module.value, Module.BOTH.value}]
        if not batches:
            self.batch_id = None
            for card in self.cards.values(): card.set(0)
            self.table.replace([]); self._update_buttons(); return
        batch, self.batch_id = batches[0], batches[0]["id"]
        for label, value in self.database.operation_stats(self.batch_id, self.module).items():
            if label in self.cards: self.cards[label].set(value)
        output = []
        for row in self.database.batch_rows(self.batch_id, self.module):
            data = row["normalized_data"]
            item = [row["operation_id"], row["source_row_number"], row.get("nik_value") or data.get("nik", "-"), data.get("nama", "-")]
            if self.module == Module.BPJS_DATA_IDN: item.append(data.get("effective_date", data.get("eff_date", "-")))
            item += [row["status"], row["attempt_count"], row["error_code"] or row["error_message"] or "-", row["screenshot_path"] or "-"]
            output.append(item)
        self.table.replace(output); self._update_buttons()

    def shutdown(self) -> None:
        self.session.close()


class BPJSDataIDNPage(BPJSKesehatanPage):
    def __init__(self, parent: Any, database: Database, settings_service: SettingsService, on_changed: Callable[[], None]) -> None:
        super().__init__(parent, database, settings_service, on_changed, Module.BPJS_DATA_IDN)
