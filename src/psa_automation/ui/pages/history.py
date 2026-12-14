from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
from tkinter import messagebox
from typing import Any

import customtkinter as ctk
from PIL import Image

from psa_automation.database import Database
from psa_automation.services import HistoryExportService
from psa_automation.settings import SettingsService
from psa_automation.workers import TaskEvent, TaskRunner

from ..calendar_picker import CalendarPickerDialog
from ..theme import COLORS, FONT_FAMILY, SPACING
from ..widgets import DataTable, PageHeader, primary_button, secondary_button


ALL_OPTION = "SEMUA"
MODULE_OPTIONS = (ALL_OPTION, "BPJS_KESEHATAN", "BPJS_DATA_IDN", "UPLOAD_DOCUMENT")
STATUS_OPTIONS = (
    ALL_OPTION, "PENDING", "PROCESSING", "SUCCESS", "NO_CHANGE", "CONFLICT",
    "FAILED", "CANCELLED", "VALIDATION_FAILED", "PREPARING", "READY",
    "UPLOADING", "VERIFY_REQUIRED", "NEEDS_REVIEW",
)
HISTORY_TABLE_LIMIT = 1000


def selected_filter(value: str) -> str:
    return "" if value == ALL_OPTION else value


def validate_date_range(date_from: str, date_to: str) -> tuple[str, str]:
    start = "" if date_from == ALL_OPTION else date_from.strip()
    end = "" if date_to == ALL_OPTION else date_to.strip()
    start_date = date.fromisoformat(start) if start else None
    end_date = date.fromisoformat(end) if end else None
    if start_date and end_date and start_date > end_date:
        raise ValueError("Tanggal Mulai tidak boleh lebih besar dari Tanggal Akhir.")
    return start, end


class HistoryPage(ctk.CTkFrame):
    def __init__(
        self,
        parent: Any,
        database: Database,
        settings_service: SettingsService,
        calendar_icon_path: Path | None = None,
    ) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.database, self.settings_service = database, settings_service
        self.task_runner = TaskRunner()
        self.last_export_path: Path | None = None
        PageHeader(self, "HISTORY", "Filter, detail audit, attempt history, dan export hasil").pack(fill="x", padx=SPACING["lg"], pady=(SPACING["lg"], 8))
        filters = ctk.CTkFrame(self, fg_color="transparent")
        filters.pack(fill="x", padx=SPACING["lg"], pady=(0, 8))
        self.variables: dict[str, ctk.StringVar] = {}

        self.calendar_icon = None
        if calendar_icon_path and calendar_icon_path.is_file():
            with Image.open(calendar_icon_path) as icon_source:
                self.calendar_icon = ctk.CTkImage(icon_source.copy(), size=(20, 20))
        self.calendar_buttons: dict[str, ctk.CTkButton] = {}
        for key, label in (("date_from", "TANGGAL MULAI"), ("date_to", "TANGGAL AKHIR")):
            date_field = self._filter_field(filters, label)
            self.variables[key] = ctk.StringVar(value=ALL_OPTION)
            ctk.CTkEntry(
                date_field, textvariable=self.variables[key], placeholder_text="Semua tanggal",
                width=96, height=34, state="readonly",
            ).pack(side="left")
            button = secondary_button(
                date_field, "" if self.calendar_icon else "PILIH",
                lambda field_key=key: self.open_calendar(field_key),
                width=38 if self.calendar_icon else 58, height=34, image=self.calendar_icon,
            )
            button.pack(side="left", padx=(3, 0))
            self.calendar_buttons[key] = button

        for key, label, hint, width in (
            ("nik", "NIK", "Cari NIK", 105),
        ):
            field = ctk.CTkFrame(filters, fg_color="transparent")
            field.pack(side="left", padx=(0, 6))
            ctk.CTkLabel(
                field, text=label, text_color=COLORS["muted"],
                font=(FONT_FAMILY, 9, "bold"),
            ).pack(anchor="w")
            var = ctk.StringVar(); self.variables[key] = var
            ctk.CTkEntry(
                field, textvariable=var, placeholder_text=hint, width=width, height=34,
            ).pack()
        module_field = self._filter_field(filters, "MODUL")
        self.variables["module"] = ctk.StringVar(value=ALL_OPTION)
        ctk.CTkOptionMenu(
            module_field, variable=self.variables["module"], values=list(MODULE_OPTIONS),
            width=145, height=34, fg_color=COLORS["blue"], button_color=COLORS["blue_hover"],
        ).pack()
        status_field = self._filter_field(filters, "STATUS")
        self.variables["status"] = ctk.StringVar(value=ALL_OPTION)
        ctk.CTkOptionMenu(
            status_field, variable=self.variables["status"], values=list(STATUS_OPTIONS),
            width=125, height=34, fg_color=COLORS["blue"], button_color=COLORS["blue_hover"],
        ).pack()
        primary_button(filters, "FILTER", self.refresh, width=80).pack(side="left", padx=3)
        secondary_button(filters, "DETAIL", self.open_detail, width=80).pack(side="right", padx=3)
        self.export_button = secondary_button(
            filters, "EXPORT EXCEL", self.export, width=120,
        )
        self.export_button.pack(side="right", padx=3)
        self.open_output_button = secondary_button(
            filters, "LIHAT OUTPUT", self.open_output, width=105, state="disabled",
        )
        self.open_output_button.pack(side="right", padx=3)
        self.summary = ctk.CTkLabel(filters, text="0 operasi", text_color=COLORS["muted"], font=(FONT_FAMILY, 10))
        self.summary.pack(side="right", padx=12)
        self.table = DataTable(self, [("id", "ID", 70), ("file", "SOURCE FILE", 170), ("row", "ROW / PART", 75), ("nik", "NIK", 135), ("name", "NAMA", 160), ("module", "MODULE", 145), ("status", "STATUS", 125), ("attempt", "ATTEMPT", 65), ("started", "STARTED", 150), ("finished", "FINISHED", 150), ("code", "ERROR CODE", 150), ("message", "ERROR MESSAGE", 220), ("screenshot", "SCREENSHOT", 210)])
        self.table.pack(fill="both", expand=True, padx=SPACING["lg"], pady=(0, SPACING["lg"]))
        self.table.tree.bind("<Double-1>", lambda _event: self.open_detail())
        self.rows: list[dict[str, Any]] = []
        self.calendar_dialog: CalendarPickerDialog | None = None
        self.calendar_field = ""
        self.refresh()
        self.after(120, self.poll_events)

    @staticmethod
    def _filter_field(parent: Any, label: str) -> ctk.CTkFrame:
        field = ctk.CTkFrame(parent, fg_color="transparent")
        field.pack(side="left", padx=(0, 6))
        ctk.CTkLabel(
            field, text=label, text_color=COLORS["muted"],
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(anchor="w")
        return field

    def open_calendar(self, field_key: str) -> None:
        if self.calendar_dialog and self.calendar_dialog.winfo_exists():
            self.calendar_dialog.lift()
            self.calendar_dialog.focus_force()
            return
        self.calendar_field = field_key
        self.calendar_dialog = CalendarPickerDialog(
            self,
            self.variables[field_key].get(),
            lambda value, key=field_key: self.set_date_filter(key, value),
        )

    def set_date_filter(self, field_key: str, value: str) -> None:
        self.variables[field_key].set(value or ALL_OPTION)

    def _active_filters(self) -> dict[str, str]:
        date_from, date_to = validate_date_range(
            self.variables["date_from"].get(), self.variables["date_to"].get(),
        )
        return {
            "date_from": date_from,
            "date_to": date_to,
            "module": selected_filter(self.variables["module"].get().strip()),
            "status": selected_filter(self.variables["status"].get().strip()),
            "nik": self.variables["nik"].get().strip(),
        }

    def _search(self, limit: int | None) -> list[dict[str, Any]]:
        filters = self._active_filters()
        return self.database.search_history(
            date_from=filters["date_from"],
            date_to=filters["date_to"],
            module=filters["module"],
            status=filters["status"],
            nik_masked=filters["nik"],
            limit=limit,
        )

    def refresh(self) -> None:
        try:
            self.rows = self._search(HISTORY_TABLE_LIMIT)
        except ValueError as exc:
            messagebox.showerror("Filter tanggal", str(exc), parent=self)
            return
        suffix = "+" if len(self.rows) == HISTORY_TABLE_LIMIT else ""
        self.summary.configure(text=f"{len(self.rows)}{suffix} operasi")
        self.table.replace([[r["display_id"], r["source_filename"], r["row_or_part"], r["nik_display"], r["employee_name"], r["module"], r["status"], r["attempt_count"], r["started_at"] or "-", r["finished_at"] or "-", r["error_code"] or "-", r["error_message"] or "-", r["screenshot_path"] or "-"] for r in self.rows])

    def _selected(self) -> dict[str, Any] | None:
        selected = self.table.tree.selection()
        if not selected: return None
        values = self.table.tree.item(selected[0], "values")
        return next((item for item in self.rows if item["display_id"] == values[0]), None)

    def export(self) -> None:
        if self.task_runner.running:
            return
        try:
            filters = self._active_filters()
        except ValueError as exc:
            messagebox.showerror("Filter tanggal", str(exc), parent=self)
            return
        folder = Path(self.settings_service.load().report_folder or "reports")
        self.export_button.configure(state="disabled", text="EXPORTING...")
        self.summary.configure(text="Menyiapkan export...")

        def work(_progress: Any, _cancel: Any) -> tuple[Path, int]:
            rows = self.database.search_history(
                date_from=filters["date_from"],
                date_to=filters["date_to"],
                module=filters["module"],
                status=filters["status"],
                nik_masked=filters["nik"],
                limit=None,
            )
            path = HistoryExportService().export(rows, folder, filters)
            return path, len(rows)

        self.task_runner.start(work)

    def open_output(self) -> None:
        if not self.last_export_path or not self.last_export_path.is_file():
            messagebox.showinfo("Output", "Belum ada file export yang tersedia.", parent=self)
            return
        if hasattr(os, "startfile"):
            os.startfile(self.last_export_path)  # type: ignore[attr-defined]
        else:
            messagebox.showinfo("Output", str(self.last_export_path), parent=self)

    def poll_events(self) -> None:
        while not self.task_runner.events.empty():
            event: TaskEvent = self.task_runner.events.get_nowait()
            if event.kind == "success":
                path, count = event.payload
                self.last_export_path = Path(path)
                self.export_button.configure(state="normal", text="EXPORT EXCEL")
                self.open_output_button.configure(state="normal")
                self.refresh()
                messagebox.showinfo(
                    "Export selesai", f"{count} data tersimpan:\n{path}", parent=self,
                )
            elif event.kind == "error":
                exc, _trace = event.payload
                self.export_button.configure(state="normal", text="EXPORT EXCEL")
                self.refresh()
                if str(exc) == "Tidak ada data untuk diekspor.":
                    messagebox.showinfo("Export", str(exc), parent=self)
                else:
                    messagebox.showerror("Export gagal", str(exc), parent=self)
        if self.winfo_exists():
            self.after(120, self.poll_events)

    def shutdown(self) -> None:
        self.task_runner.token.cancel()

    def open_detail(self) -> None:
        chosen = self._selected()
        if not chosen: messagebox.showinfo("Detail", "Pilih satu operasi."); return
        if chosen["record_type"] != "BPJS":
            self._open_upload_detail(chosen)
            return
        operation_id = int(chosen["id"])
        detail = self.database.operation_detail(operation_id)
        if not detail: return
        dialog = ctk.CTkToplevel(self); dialog.title(f"Detail Operasi #{operation_id}"); dialog.geometry("1050x700")
        dialog.transient(self.winfo_toplevel())
        PageHeader(dialog, f"DETAIL OPERASI #{operation_id}", f"{detail['module']} - {detail['status']}").pack(fill="x", padx=SPACING["lg"], pady=SPACING["lg"])
        box = ctk.CTkTextbox(dialog, height=260, font=("Consolas", 10))
        box.pack(fill="x", padx=SPACING["lg"], pady=(0, 8))
        payload = {"source": detail["normalized_data"], "existing": detail["existing_values"], "applied": detail["applied_values"], "verification": detail["verification_values"]}
        box.insert("1.0", json.dumps(payload, ensure_ascii=False, indent=2)); box.configure(state="disabled")
        audits = DataTable(dialog, [("field", "FIELD", 180), ("before", "BEFORE", 220), ("after", "AFTER", 220), ("verified", "VERIFIED", 220), ("match", "MATCH", 70)])
        audits.pack(fill="both", expand=True, padx=SPACING["lg"], pady=4)
        audits.replace([
            [
                audit["field_name"], audit["existing_value"], audit["applied_value"],
                audit["verification_value"], audit["result"],
            ]
            for audit in detail["field_audit"]
        ])
        attempts = DataTable(dialog, [("attempt", "ATTEMPT", 80), ("start", "START", 170), ("finish", "FINISH", 170), ("result", "RESULT", 130), ("error", "ERROR", 360)])
        attempts.pack(fill="both", expand=True, padx=SPACING["lg"], pady=(4, SPACING["lg"]))
        attempts.replace([[a["attempt_number"], a["started_at"], a["finished_at"], a["status"], a["error_code"] or a["error_message"] or "-"] for a in detail["attempt_history"]])

    def _open_upload_detail(self, chosen: dict[str, Any]) -> None:
        detail = self.database.upload_history_detail(chosen["record_type"], int(chosen["id"]))
        if not detail:
            return
        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Detail Upload {chosen['display_id']}")
        dialog.geometry("1000x650")
        dialog.transient(self.winfo_toplevel())
        PageHeader(
            dialog,
            f"DETAIL UPLOAD {chosen['display_id']}",
            f"UPLOAD_DOCUMENT - {chosen['status']}",
        ).pack(fill="x", padx=SPACING["lg"], pady=SPACING["lg"])
        payload = dict(detail)
        payload["nik"] = chosen["nik_display"]
        attempts = payload.pop("attempt_history", [])
        box = ctk.CTkTextbox(dialog, height=330, font=("Consolas", 10))
        box.pack(fill="both", expand=True, padx=SPACING["lg"], pady=(0, 8))
        box.insert("1.0", json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        box.configure(state="disabled")
        attempt_table = DataTable(dialog, [
            ("attempt", "ATTEMPT", 80), ("start", "START", 170),
            ("finish", "FINISH", 170), ("result", "RESULT", 140),
            ("error", "ERROR", 360),
        ])
        attempt_table.pack(fill="both", expand=True, padx=SPACING["lg"], pady=(4, SPACING["lg"]))
        attempt_table.replace([
            [
                item["attempt_number"], item["started_at"], item["finished_at"] or "-",
                item["status"], item["error_code"] or item["error_message"] or "-",
            ]
            for item in attempts
        ])
