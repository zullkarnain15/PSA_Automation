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
    size_to_bytes,
)
from psa_automation.peoplesoft import CredentialPayload
from psa_automation.peoplesoft.browser import find_installed_edge
from psa_automation.settings import SettingsService
from psa_automation.workers import TaskEvent, TaskRunner

from ..login_panel import CredentialPanel
from ..pdf_split_dialog import PdfSplitDialog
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
        self.pdf_split_dialog: PdfSplitDialog | None = None

        PageHeader(
            self,
            "UPLOAD EMPLOYEE DOCUMENT",
            "Scan, split/compress, archive, queue, dan upload PDF employee secara aman",
            compact=True,
        ).pack(fill="x", padx=SPACING["lg"], pady=(SPACING["sm"], 4))

        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.pack(fill="x", padx=SPACING["lg"])
        self.cards: dict[str, StatCard] = {}
        labels = ("EMPLOYEES", "SOURCE PDFS", "PREPARED PARTS", "SUCCESS", "FAILED", "PENDING")
        accents = (COLORS["blue"], COLORS["blue"], COLORS["orange"], COLORS["success"], COLORS["danger"], COLORS["yellow"])
        for index, (label, accent) in enumerate(zip(labels, accents)):
            cards.grid_columnconfigure(index, weight=1)
            card = StatCard(cards, label, accent, compact=True)
            card.grid(row=0, column=index, sticky="nsew", padx=3)
            self.cards[label] = card

        settings = settings_service.load()
        source_bar = ctk.CTkFrame(self, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        source_bar.pack(fill="x", padx=SPACING["lg"], pady=(8, 4))
        self.source_var = ctk.StringVar(value=settings.upload_source_folder)
        self.archive_var = ctk.StringVar(value=settings.upload_archive_folder)
        self.mode_var = ctk.StringVar(value="Prepare & Upload")
        self.use_nik_password_var = ctk.BooleanVar(value=True)
        self.custom_pdf_password_var = ctk.StringVar()
        self.attachment_description_var = ctk.StringVar(
            value=settings.upload_attachment_description
        )
        self.split_size_var = ctk.StringVar(value=settings.upload_split_size_value)
        self.split_unit_var = ctk.StringVar(value=settings.upload_split_size_unit)
        field_height = 28
        field_label_font = (FONT_FAMILY, 9, "bold")
        field_button_font = (FONT_FAMILY, 10, "bold")
        ctk.CTkLabel(source_bar, text="SOURCE", font=field_label_font, text_color=COLORS["muted"]).grid(row=0, column=0, sticky="w", padx=10, pady=(4, 0))
        ctk.CTkEntry(source_bar, textvariable=self.source_var, height=field_height).grid(row=1, column=0, sticky="ew", padx=(10, 5), pady=(1, 5))
        secondary_button(source_bar, "PILIH", self.choose_source, width=72, height=field_height, font=field_button_font).grid(row=1, column=1, padx=4)
        ctk.CTkLabel(source_bar, text="ARCHIVE", font=field_label_font, text_color=COLORS["muted"]).grid(row=0, column=2, sticky="w", padx=8, pady=(4, 0))
        ctk.CTkEntry(source_bar, textvariable=self.archive_var, height=field_height).grid(row=1, column=2, sticky="ew", padx=5, pady=(1, 5))
        secondary_button(source_bar, "PILIH", self.choose_archive, width=72, height=field_height, font=field_button_font).grid(row=1, column=3, padx=4)
        ctk.CTkLabel(source_bar, text="MODE", font=field_label_font, text_color=COLORS["muted"]).grid(row=0, column=4, sticky="w", padx=8, pady=(4, 0))
        ctk.CTkOptionMenu(
            source_bar, variable=self.mode_var, values=list(MODE_MAP), width=180,
            height=field_height, font=field_button_font, dropdown_font=field_button_font,
            fg_color=COLORS["blue"], button_color=COLORS["blue_hover"],
        ).grid(row=1, column=4, padx=(5, 10), pady=(1, 5))
        document_options = ctk.CTkFrame(source_bar, fg_color="transparent")
        document_options.grid(row=2, column=0, columnspan=5, sticky="ew", padx=10, pady=(1, 6))
        ctk.CTkLabel(
            document_options,
            text="CUSTOM PDF PASSWORD",
            font=field_label_font,
            text_color=COLORS["muted"],
        ).grid(row=0, column=0, sticky="w", padx=(0, 8), pady=2)
        self.custom_pdf_password_entry = ctk.CTkEntry(
            document_options,
            textvariable=self.custom_pdf_password_var,
            placeholder_text="Enter a custom PDF password",
            show="*",
            width=390,
            height=field_height,
            state="disabled",
        )
        self.custom_pdf_password_entry.grid(row=0, column=1, sticky="w", pady=2)
        self.pdf_password_visibility_button = secondary_button(
            document_options,
            "LIHAT",
            self.toggle_pdf_password_visibility,
            width=72,
            height=field_height,
            font=field_button_font,
            state="disabled",
        )
        self.pdf_password_visibility_button.grid(row=0, column=2, padx=(6, 0), pady=2)
        self.protect_pdf_checkbox = ctk.CTkCheckBox(
            document_options,
            text="GUNAKAN NIK SEBAGAI PASSWORD PDF",
            variable=self.use_nik_password_var,
            command=self._sync_pdf_password_mode,
            font=field_label_font,
            text_color=COLORS["navy"],
            fg_color=COLORS["pink"],
            hover_color=COLORS["pink_hover"],
            checkbox_width=18,
            checkbox_height=18,
        )
        self.protect_pdf_checkbox.grid(row=0, column=3, sticky="w", padx=(16, 0), pady=2)
        self.pdf_password_error = ctk.CTkLabel(
            document_options,
            text="",
            font=(FONT_FAMILY, 9),
            text_color=COLORS["danger"],
        )
        self.pdf_password_error.grid(row=0, column=4, sticky="w", padx=(8, 0), pady=2)
        ctk.CTkLabel(
            document_options,
            text="ATTACHMENT DESCRIPTION",
            font=field_label_font,
            text_color=COLORS["muted"],
        ).grid(row=1, column=0, sticky="w", padx=(0, 8), pady=2)
        self.attachment_description_entry = ctk.CTkEntry(
            document_options,
            textvariable=self.attachment_description_var,
            placeholder_text="Description applied to every uploaded attachment",
            width=390,
            height=field_height,
        )
        self.attachment_description_entry.grid(row=1, column=1, sticky="w", pady=2)
        self.attachment_description_error = ctk.CTkLabel(
            document_options,
            text="",
            font=(FONT_FAMILY, 9),
            text_color=COLORS["danger"],
        )
        self.attachment_description_error.grid(
            row=1, column=2, columnspan=3, sticky="w", padx=(8, 0), pady=2
        )
        ctk.CTkLabel(
            document_options,
            text="MAXIMUM SPLIT SIZE",
            font=field_label_font,
            text_color=COLORS["muted"],
        ).grid(row=2, column=0, sticky="w", padx=(0, 8), pady=2)
        ctk.CTkEntry(
            document_options,
            textvariable=self.split_size_var,
            width=110,
            height=field_height,
        ).grid(row=2, column=1, sticky="w", pady=2)
        ctk.CTkOptionMenu(
            document_options,
            variable=self.split_unit_var,
            values=["KB", "MB"],
            width=78,
            height=field_height,
            fg_color=COLORS["blue"],
            button_color=COLORS["blue_hover"],
        ).grid(row=2, column=1, sticky="w", padx=(116, 0), pady=2)
        self.split_size_error = ctk.CTkLabel(
            document_options,
            text="",
            font=(FONT_FAMILY, 9),
            text_color=COLORS["danger"],
        )
        self.split_size_error.grid(row=2, column=2, sticky="w", padx=(8, 0), pady=2)
        secondary_button(
            document_options,
            "PDF SPLIT FIXED / EXCEL",
            self.open_pdf_split,
            width=190,
            height=field_height,
            font=field_button_font,
        ).grid(row=2, column=3, columnspan=2, sticky="e", padx=(16, 0), pady=2)
        source_bar.grid_columnconfigure(0, weight=2)
        source_bar.grid_columnconfigure(2, weight=2)

        self.credential_panel = CredentialPanel(
            self,
            settings_service,
            lambda _payload: None,
            compact=True,
            section_title="LOGIN PEOPLESOFT",
            always_remember_username=True,
        )
        self.credential_panel.process_button.grid_remove()
        self.credential_panel.pack(fill="x", padx=SPACING["lg"], pady=4)

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x", padx=SPACING["lg"], pady=3)
        compact_button = {"height": 34, "font": (FONT_FAMILY, 10, "bold")}
        self.scan_button = secondary_button(actions, "SCAN & PREVIEW", self.scan_preview, width=125, **compact_button)
        self.start_button = primary_button(actions, "START PROCESS", self.start_process, width=120, **compact_button)
        self.pause_button = secondary_button(actions, "PAUSE", self.pause_resume, width=78, state="disabled", **compact_button)
        self.stop_button = secondary_button(actions, "STOP", self.stop, width=68, state="disabled", **compact_button)
        self.retry_button = secondary_button(actions, "RETRY FAILED", self.retry_failed, width=108, state="disabled", **compact_button)
        self.export_button = secondary_button(actions, "EXPORT REPORT", self.export_report, width=116, state="disabled", **compact_button)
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

    def _persist_paths(self, attachment_description: str | None = None) -> None:
        settings = self.settings_service.load()
        description = (
            settings.upload_attachment_description
            if attachment_description is None
            else attachment_description
        )
        try:
            self.settings_service.save(replace(
                settings,
                upload_source_folder=self.source_var.get().strip(),
                upload_archive_folder=self.archive_var.get().strip(),
                upload_attachment_description=description,
                upload_split_size_value=self.split_size_var.get().strip(),
                upload_split_size_unit=self.split_unit_var.get(),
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

    def _sync_pdf_password_mode(self) -> None:
        use_nik = bool(self.use_nik_password_var.get())
        state = "disabled" if use_nik else "normal"
        self.custom_pdf_password_entry.configure(state=state, show="*")
        self.pdf_password_visibility_button.configure(state=state, text="LIHAT")
        self.pdf_password_error.configure(text="")
        if not use_nik:
            self.custom_pdf_password_entry.focus_set()

    def toggle_pdf_password_visibility(self) -> None:
        if bool(self.use_nik_password_var.get()):
            return
        hidden = self.custom_pdf_password_entry.cget("show") != ""
        self.custom_pdf_password_entry.configure(show="" if hidden else "*")
        self.pdf_password_visibility_button.configure(
            text="SEMBUNYIKAN" if hidden else "LIHAT"
        )

    def scan_preview(self) -> None:
        paths = self._paths()
        if not paths or self.task_runner.running:
            return
        self.task_kind = "scan"
        self._set_busy(True)
        self.task_runner.start(lambda progress, cancel: self.preparation.scan(paths[0]))

    def open_pdf_split(self) -> None:
        if self.pdf_split_dialog and self.pdf_split_dialog.winfo_exists():
            self.pdf_split_dialog.lift()
            self.pdf_split_dialog.focus_force()
            return
        archive_value = self.archive_var.get().strip()
        archive = Path(archive_value) if archive_value else Path.cwd() / "Upload_Staging"
        output_root = archive.parent / "PDF_Split"
        output_root.mkdir(parents=True, exist_ok=True)
        self.pdf_split_dialog = PdfSplitDialog(self, output_root, self._use_split_output)

    def _use_split_output(self, batch_folder: Path) -> None:
        self.source_var.set(str(batch_folder))
        self._persist_paths()
        self._append_log(f"PDF Split output dipasang sebagai Source Folder: {batch_folder}")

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
        use_nik_password = bool(self.use_nik_password_var.get())
        custom_password = None if use_nik_password else self.custom_pdf_password_var.get()
        if custom_password == "":
            self.pdf_password_error.configure(text="Custom password is required.")
            self.custom_pdf_password_entry.focus_set()
            return
        self.pdf_password_error.configure(text="")
        attachment_description = self.attachment_description_var.get().strip()
        if not attachment_description:
            self.attachment_description_error.configure(text="Description is required.")
            self.attachment_description_entry.focus_set()
            return
        if len(attachment_description) > 200:
            self.attachment_description_error.configure(text="Maximum 200 characters.")
            self.attachment_description_entry.focus_set()
            return
        self.attachment_description_error.configure(text="")
        try:
            split_max_bytes = size_to_bytes(
                self.split_size_var.get(), self.split_unit_var.get(),
            )
        except ValueError as exc:
            self.split_size_error.configure(text=str(exc))
            return
        self.split_size_error.configure(text="")
        credentials = self._credentials() if mode == "PREPARE_AND_UPLOAD" else None
        if mode == "PREPARE_AND_UPLOAD" and credentials is None:
            return
        self._persist_paths(attachment_description)
        self.credential_panel.persist_username_choice()
        self.pending_credentials = credentials
        self.task_kind = "prepare"
        self._set_busy(True)
        password_mode = "NIK" if use_nik_password else "custom password"
        self._append_log(f"Mulai {self.mode_var.get()}; password PDF menggunakan {password_mode}.")
        self.task_runner.start(lambda progress, cancel: self.preparation.prepare(
            paths[0], paths[1], mode, progress, cancel,
            protect_pdf=True, custom_password=custom_password,
            attachment_description=attachment_description,
            split_max_bytes=split_max_bytes,
        ))
        self.custom_pdf_password_var.set("")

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
                self._append_log(
                    f"Upload selesai: {summary.success} success, {summary.warnings} warning, "
                    f"{summary.failed} failed, {summary.verify_required} verify required."
                )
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
                source_label = Path(item["source_path"]).name
                if int(item.get("source_count", 1)) > 1:
                    source_label = f'{item["source_count"]} PDFs ({source_label})'
                rows.append([
                    item["nik"], item["employee_name"], source_label,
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
        self.protect_pdf_checkbox.configure(state="disabled" if busy else "normal")
        custom_state = (
            "disabled" if busy or bool(self.use_nik_password_var.get()) else "normal"
        )
        self.custom_pdf_password_entry.configure(state=custom_state, show="*")
        self.pdf_password_visibility_button.configure(state=custom_state, text="LIHAT")
        self.attachment_description_entry.configure(state="disabled" if busy else "normal")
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
        if self.pdf_split_dialog and self.pdf_split_dialog.winfo_exists():
            self.pdf_split_dialog.runner.token.cancel()
            self.pdf_split_dialog.destroy()

    def _clear_pending_credentials(self) -> None:
        if self.pending_credentials is not None:
            self.pending_credentials.clear()
            self.pending_credentials = None
