from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable

import customtkinter as ctk

from psa_automation.database import Database
from psa_automation.employee_documents import (
    DocumentPreparationService,
    UploadReportService,
    UploadSessionController,
)
from psa_automation.peoplesoft import CredentialPayload
from psa_automation.peoplesoft.browser import find_installed_edge
from psa_automation.settings import SettingsService
from psa_automation.workers import TaskEvent, TaskRunner

from ..login_panel import CredentialPanel
from ..theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from ..widgets import DataTable, PageHeader, StatCard, primary_button, secondary_button


MODE_MAP = {
    "Prepare & Upload": "PREPARE_AND_UPLOAD",
    "Prepare Only": "PREPARE_ONLY",
    "Upload Prepared Files": "UPLOAD_PREPARED",
}


class UploadDocumentPage(ctk.CTkFrame):
    def __init__(
        self,
        parent: Any,
        database: Database,
        settings_service: SettingsService,
        on_changed: Callable[[], None],
    ) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.database = database
        self.settings_service = settings_service
        self.on_changed = on_changed
        self.preparation = DocumentPreparationService(database)
        self.reporter = UploadReportService(database)
        self.task_runner = TaskRunner()
        self.upload_session = UploadSessionController(database, settings_service)
        self.batch_id: int | None = None
        self.task_kind = ""
        self.pending_credentials: CredentialPayload | None = None
        self.paused = False

        PageHeader(
            self,
            "UPLOAD EMPLOYEE DOCUMENT",
            "Scan, split/compress, archive, queue, dan upload PDF employee secara aman",
        ).pack(fill="x", padx=SPACING["lg"], pady=(SPACING["md"], 8))

        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.pack(fill="x", padx=SPACING["lg"])
        self.cards: dict[str, StatCard] = {}
        labels = ("EMPLOYEES", "SOURCE PDFS", "PREPARED PARTS", "SUCCESS", "FAILED", "PENDING")
        accents = (COLORS["blue"], COLORS["blue"], COLORS["orange"], COLORS["success"], COLORS["danger"], COLORS["yellow"])
        for index, (label, accent) in enumerate(zip(labels, accents)):
            cards.grid_columnconfigure(index, weight=1)
            card = StatCard(cards, label, accent)
            card.grid(row=0, column=index, sticky="nsew", padx=3)
            self.cards[label] = card

        settings = settings_service.load()
        source_bar = ctk.CTkFrame(self, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        source_bar.pack(fill="x", padx=SPACING["lg"], pady=(8, 4))
        self.source_var = ctk.StringVar(value=settings.upload_source_folder)
        self.archive_var = ctk.StringVar(value=settings.upload_archive_folder)
        self.mode_var = ctk.StringVar(value="Prepare & Upload")
        ctk.CTkLabel(source_bar, text="SOURCE", font=(FONT_FAMILY, 10, "bold"), text_color=COLORS["muted"]).grid(row=0, column=0, sticky="w", padx=10, pady=(6, 0))
        ctk.CTkEntry(source_bar, textvariable=self.source_var, height=34).grid(row=1, column=0, sticky="ew", padx=(10, 5), pady=(2, 7))
        secondary_button(source_bar, "PILIH", self.choose_source, width=78, height=34).grid(row=1, column=1, padx=4)
        ctk.CTkLabel(source_bar, text="ARCHIVE", font=(FONT_FAMILY, 10, "bold"), text_color=COLORS["muted"]).grid(row=0, column=2, sticky="w", padx=8, pady=(6, 0))
        ctk.CTkEntry(source_bar, textvariable=self.archive_var, height=34).grid(row=1, column=2, sticky="ew", padx=5, pady=(2, 7))
        secondary_button(source_bar, "PILIH", self.choose_archive, width=78, height=34).grid(row=1, column=3, padx=4)
        ctk.CTkLabel(source_bar, text="MODE", font=(FONT_FAMILY, 10, "bold"), text_color=COLORS["muted"]).grid(row=0, column=4, sticky="w", padx=8, pady=(6, 0))
        ctk.CTkOptionMenu(source_bar, variable=self.mode_var, values=list(MODE_MAP), width=180, height=34, fg_color=COLORS["blue"], button_color=COLORS["blue_hover"]).grid(row=1, column=4, padx=(5, 10), pady=(2, 7))
        source_bar.grid_columnconfigure(0, weight=2)
        source_bar.grid_columnconfigure(2, weight=2)

        self.credential_panel = CredentialPanel(self, settings_service, lambda _payload: None)
        self.credential_panel.process_button.grid_remove()
        self.credential_panel.pack(fill="x", padx=SPACING["lg"], pady=4)

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x", padx=SPACING["lg"], pady=3)
        self.scan_button = secondary_button(actions, "SCAN & PREVIEW", self.scan_preview, width=135)
        self.start_button = primary_button(actions, "START PROCESS", self.start_process, width=130)
        self.pause_button = secondary_button(actions, "PAUSE", self.pause_resume, width=85, state="disabled")
        self.stop_button = secondary_button(actions, "STOP", self.stop, width=75, state="disabled")
        self.retry_button = secondary_button(actions, "RETRY FAILED", self.retry_failed, width=115, state="disabled")
        self.export_button = secondary_button(actions, "EXPORT REPORT", self.export_report, width=125, state="disabled")
        for button in (self.scan_button, self.start_button, self.pause_button, self.stop_button, self.retry_button, self.export_button):
            button.pack(side="left", padx=(0, 6))

        status = ctk.CTkFrame(self, fg_color="transparent")
        status.pack(fill="x", padx=SPACING["lg"], pady=2)
        self.status_label = ctk.CTkLabel(status, text="Siap.", text_color=COLORS["muted"], font=(FONT_FAMILY, 10))
        self.status_label.pack(side="left")
        self.progress = ctk.CTkProgressBar(status, width=320, height=8, progress_color=COLORS["orange"])
        self.progress.set(0)
        self.progress.pack(side="right")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=SPACING["lg"], pady=(3, 5))
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=4)
        body.grid_columnconfigure(1, weight=2)
        self.table = DataTable(body, [
            ("nik", "NIK", 105), ("name", "EMPLOYEE", 150), ("source", "SOURCE PDF", 180),
            ("part", "UPLOAD PART", 115), ("size", "SIZE", 85), ("status", "STATUS", 115),
            ("attempt", "ATTEMPT", 65), ("error", "ERROR", 220),
        ])
        self.table.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        log_frame = ctk.CTkFrame(body, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["sm"])
        log_frame.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        ctk.CTkLabel(log_frame, text="ACTIVITY LOG", text_color=COLORS["navy"], font=(FONT_FAMILY, 11, "bold")).pack(anchor="w", padx=10, pady=(8, 2))
        self.log = ctk.CTkTextbox(log_frame, fg_color=COLORS["surface_alt"], text_color=COLORS["text"], font=("Consolas", 10))
        self.log.pack(fill="both", expand=True, padx=8, pady=(2, 8))

        self.after(120, self.poll_events)
        self.refresh()

    def choose_source(self) -> None:
        selected = filedialog.askdirectory(title="Pilih root folder dokumen employee")
        if selected:
            self.source_var.set(selected)
            self._persist_paths()

    def choose_archive(self) -> None:
        selected = filedialog.askdirectory(title="Pilih folder arsip Upload Staging")
        if selected:
            self.archive_var.set(selected)
            self._persist_paths()

    def _persist_paths(self) -> None:
        settings = self.settings_service.load()
        try:
            self.settings_service.save(replace(
                settings,
                upload_source_folder=self.source_var.get().strip(),
                upload_archive_folder=self.archive_var.get().strip(),
            ))
        except ValueError:
            pass

    def _paths(self) -> tuple[Path, Path] | None:
        source, archive = Path(self.source_var.get().strip()), Path(self.archive_var.get().strip())
        if not source.is_dir():
            messagebox.showerror("Source Folder", "Pilih Source Folder yang tersedia.")
            return None
        if not archive.is_dir():
            messagebox.showerror("Archive Folder", "Pilih Archive Folder yang tersedia.")
            return None
        return source, archive

    def scan_preview(self) -> None:
        paths = self._paths()
        if not paths or self.task_runner.running:
            return
        self.task_kind = "scan"
        self._set_busy(True)
        self.task_runner.start(lambda progress, cancel: self.preparation.scan(paths[0]))

    def start_process(self) -> None:
        mode = MODE_MAP[self.mode_var.get()]
        if mode == "UPLOAD_PREPARED":
            batch = self.database.latest_upload_batch()
            if not batch:
                messagebox.showerror("Upload Queue", "Belum ada batch prepared.")
                return
            self.batch_id = int(batch["id"])
            self._start_upload(self._credentials())
            return
        paths = self._paths()
        if not paths or self.task_runner.running or self.upload_session.running:
            return
        credentials = self._credentials() if mode == "PREPARE_AND_UPLOAD" else None
        if mode == "PREPARE_AND_UPLOAD" and credentials is None:
            return
        self.pending_credentials = credentials
        self.task_kind = "prepare"
        self._set_busy(True)
        self._append_log(f"Mulai {self.mode_var.get()}")
        self.task_runner.start(lambda progress, cancel: self.preparation.prepare(
            paths[0], paths[1], mode, progress, cancel
        ))

    def _credentials(self) -> CredentialPayload | None:
        username = self.credential_panel.username_var.get().strip()
        password = self.credential_panel.password_var.get()
        if not username or not password:
            self.credential_panel.set_error("Username dan password wajib diisi untuk upload.")
            return None
        self.credential_panel.set_error("")
        return CredentialPayload(username, password)

    def _start_upload(self, credentials: CredentialPayload | None) -> None:
        if credentials is None or self.batch_id is None:
            return
        settings = self.settings_service.load()
        if not settings.peoplesoft_base_url or find_installed_edge() is None:
            credentials.clear()
            messagebox.showerror("PeopleSoft", "Base URL atau Microsoft Edge belum tersedia.")
            self._set_busy(False)
            return
        self._set_busy(True, upload=True)
        self.credential_panel.persist_username_choice()
        self.credential_panel.clear_password()
        self.upload_session.start(credentials, self.batch_id)

    def pause_resume(self) -> None:
        if not self.upload_session.running:
            return
        self.paused = not self.paused
        if self.paused:
            self.upload_session.pause()
            self.pause_button.configure(text="RESUME")
            self._append_log("Pause diminta; menunggu titik aman.")
        else:
            self.upload_session.resume()
            self.pause_button.configure(text="PAUSE")
            self._append_log("Proses dilanjutkan.")

    def stop(self) -> None:
        if self.task_runner.running:
            self.task_runner.token.cancel()
            self._clear_pending_credentials()
        if self.upload_session.running:
            self.upload_session.stop()
        self._append_log("Stop diminta; operasi aktif diselesaikan sampai titik aman.")

    def retry_failed(self) -> None:
        if self.batch_id is None:
            return
        count = self.database.retry_failed_uploads(self.batch_id)
        self._append_log(f"{count} part FAILED dikembalikan ke READY. VERIFY_REQUIRED tidak di-retry otomatis.")
        self.refresh()

    def export_report(self) -> None:
        if self.batch_id is None:
            return
        settings = self.settings_service.load()
        folder = Path(settings.report_folder) if settings.report_folder else Path.cwd() / "reports"
        try:
            output = self.reporter.export(self.batch_id, folder)
        except Exception as exc:
            messagebox.showerror("Export gagal", str(exc))
            return
        self._append_log(f"Report: {output}")
        messagebox.showinfo("Export Report", f"Report tersimpan:\n{output}")

    def poll_events(self) -> None:
        while not self.task_runner.events.empty():
            event: TaskEvent = self.task_runner.events.get_nowait()
            if event.kind == "progress":
                self.progress.set(event.payload[0] / 100)
                self.status_label.configure(text=event.payload[1])
                self._append_log(event.payload[1])
            elif event.kind == "success":
                if self.task_kind == "scan":
                    result = event.payload
                    self._append_log(f"Scan: {result.employee_count} employee, {result.pdf_count} PDF, {len(result.issues)} issue.")
                    self._show_scan(result)
                    self._set_busy(False)
                else:
                    summary = event.payload
                    self.batch_id = summary.batch_id
                    self._append_log(f"Prepared {summary.ready_parts} part; {summary.needs_review} needs review; {summary.reused_sources} reused.")
                    self.refresh()
                    if self.pending_credentials:
                        credentials, self.pending_credentials = self.pending_credentials, None
                        self._start_upload(credentials)
                    else:
                        self._set_busy(False)
            elif event.kind == "error":
                self._clear_pending_credentials()
                self._set_busy(False)
                self._append_log(f"ERROR: {event.payload[0]}")
                messagebox.showerror("Upload Document", str(event.payload[0]))
        while not self.upload_session.events.empty():
            event = self.upload_session.events.get_nowait()
            if event.kind == "automation_progress":
                self.progress.set(event.payload[0] / 100)
                self.status_label.configure(text=event.payload[1])
                self._append_log(event.payload[1])
                self.refresh()
            elif event.kind == "automation_complete":
                summary = event.payload
                self._append_log(f"Upload selesai: {summary.success} success, {summary.failed} failed, {summary.verify_required} verify required.")
                self.progress.set(1)
                self.refresh()
                self.on_changed()
            elif event.kind == "session_error":
                self._append_log(f"SESSION ERROR: {event.payload[0]}")
                messagebox.showerror("PeopleSoft", str(event.payload[0]))
            elif event.kind == "session_closed":
                self._set_busy(False)
                self.paused = False
                self.pause_button.configure(text="PAUSE")
                self.refresh()
        self.after(120, self.poll_events)

    def _show_scan(self, result: Any) -> None:
        rows = [[
            item.nik, item.employee_name, item.relative_path.as_posix(), "-",
            self._size(item.size_bytes), "SCANNED", 0, "",
        ] for item in result.documents]
        self.table.replace(rows)

    def refresh(self) -> None:
        if self.batch_id is None:
            batch = self.database.latest_upload_batch()
            self.batch_id = int(batch["id"]) if batch else None
        stats = self.database.upload_stats(self.batch_id)
        for label, card in self.cards.items():
            card.set(stats.get(label, 0))
        if self.batch_id is not None:
            rows = []
            for item in self.database.upload_queue(self.batch_id):
                rows.append([
                    item["nik"], item["employee_name"], Path(item["source_path"]).name,
                    Path(item["archive_path"]).name, self._size(item["file_size"]), item["status"],
                    item["attempt_count"], item["error_message"] or "",
                ])
            self.table.replace(rows)
        retryable = self.database.retryable_upload_count(self.batch_id) if self.batch_id else 0
        self.retry_button.configure(state="normal" if retryable else "disabled")
        self.export_button.configure(state="normal" if self.batch_id else "disabled")

    def _set_busy(self, busy: bool, upload: bool = False) -> None:
        self.scan_button.configure(state="disabled" if busy else "normal")
        self.start_button.configure(state="disabled" if busy else "normal")
        self.stop_button.configure(state="normal" if busy else "disabled")
        self.pause_button.configure(state="normal" if busy and upload else "disabled")
        if not busy:
            self.status_label.configure(text="Siap.")

    def _append_log(self, message: str) -> None:
        self.log.insert("end", message + "\n")
        self.log.see("end")

    @staticmethod
    def _size(value: int) -> str:
        return f"{value / 1024:.1f} KB"

    def shutdown(self) -> None:
        self._clear_pending_credentials()
        self.task_runner.token.cancel()
        self.upload_session.close()

    def _clear_pending_credentials(self) -> None:
        if self.pending_credentials is not None:
            self.pending_credentials.clear()
            self.pending_credentials = None
