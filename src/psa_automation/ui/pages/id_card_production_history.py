from __future__ import annotations

import os
import tkinter as tk
from datetime import date
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

import customtkinter as ctk

from psa_automation.database import Database
from psa_automation.id_card.production_history import ProductionHistoryRepository
from ..calendar_picker import CalendarPickerDialog
from .id_card_label_print import LabelPrintDialog

from ..theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from ..widgets import PageHeader, primary_button, secondary_button


class ProductionHistoryTab(ctk.CTkFrame):
    def __init__(self, parent: Any, database: Database, workspace_root: Path, reprint_callback: Any = None) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.repository = ProductionHistoryRepository(database, workspace_root)
        self.reprint_callback = reprint_callback
        self.repository.recover_interrupted()
        self.batch_rows: dict[str, dict[str, Any]] = {}
        self.employee_rows: dict[str, dict[str, Any]] = {}
        self.filter_vars = {
            key: ctk.StringVar()
            for key in ("search", "date_from", "date_to", "company", "branch", "template")
        }
        self.type_var = ctk.StringVar(value="")
        self.status_var = ctk.StringVar(value="")
        self.calendar_dialog: CalendarPickerDialog | None = None
        self.summary_vars = {key: ctk.StringVar(value="0") for key in ("generated", "batches", "reprint", "failed", "this_month")}
        self._build()
        self.refresh()

    def _build(self) -> None:
        PageHeader(
            self,
            "PRODUCTION HISTORY",
            "Audit produksi ID card, status export, dan riwayat karyawan.",
            compact=True,
        ).pack(fill="x", padx=SPACING["md"], pady=(SPACING["sm"], 4))
        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.pack(fill="x", padx=SPACING["md"], pady=(0, 6))
        labels = (("generated", "ID CARD GENERATED"), ("batches", "PRODUCTION BATCH"), ("reprint", "REPRINT"), ("failed", "FAILED"), ("this_month", "THIS MONTH"))
        for index, (key, label) in enumerate(labels):
            cards.grid_columnconfigure(index, weight=1)
            card = ctk.CTkFrame(cards, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
            card.grid(row=0, column=index, sticky="ew", padx=3)
            ctk.CTkLabel(card, text=label, text_color=COLORS["muted"], font=(FONT_FAMILY, 8, "bold")).pack(anchor="w", padx=10, pady=(8, 1))
            ctk.CTkLabel(card, textvariable=self.summary_vars[key], text_color=COLORS["navy"], font=(FONT_FAMILY, 17, "bold")).pack(anchor="w", padx=10, pady=(0, 8))

        filters = ctk.CTkFrame(self, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        filters.pack(fill="x", padx=SPACING["md"], pady=(0, 6))
        fields = (("SEARCH", "search", "NIK / nama / Production ID"), ("FROM", "date_from", "YYYY-MM-DD"), ("TO", "date_to", "YYYY-MM-DD"), ("COMPANY", "company", "Company"), ("BRANCH", "branch", "Branch"), ("TEMPLATE", "template", "Template"))
        for index, (label, key, placeholder) in enumerate(fields):
            column = index % 3
            row = index // 3
            filters.grid_columnconfigure(column * 2 + 1, weight=1)
            ctk.CTkLabel(filters, text=label, text_color=COLORS["muted"], font=(FONT_FAMILY, 8, "bold")).grid(row=row, column=column * 2, padx=(8, 4), pady=5, sticky="w")
            if key in {"date_from", "date_to"}:
                date_field = ctk.CTkFrame(filters, fg_color="transparent")
                date_field.grid(row=row, column=column * 2 + 1, padx=(0, 8), pady=5, sticky="ew")
                date_field.grid_columnconfigure(0, weight=1)
                ctk.CTkEntry(
                    date_field, textvariable=self.filter_vars[key], placeholder_text=placeholder,
                    height=26, state="readonly",
                ).grid(row=0, column=0, sticky="ew")
                secondary_button(
                    date_field, "PILIH", lambda field_key=key: self.open_calendar(field_key),
                    width=54, height=26,
                ).grid(row=0, column=1, padx=(4, 0))
            else:
                ctk.CTkEntry(filters, textvariable=self.filter_vars[key], placeholder_text=placeholder, height=26).grid(row=row, column=column * 2 + 1, padx=(0, 8), pady=5, sticky="ew")
        ctk.CTkLabel(filters, text="TYPE", text_color=COLORS["muted"], font=(FONT_FAMILY, 8, "bold")).grid(row=2, column=0, padx=(8, 4), pady=5, sticky="w")
        ctk.CTkOptionMenu(filters, variable=self.type_var, values=["", "BATCH", "MANUAL", "REPRINT"], height=26).grid(row=2, column=1, padx=(0, 8), pady=5, sticky="ew")
        ctk.CTkLabel(filters, text="STATUS", text_color=COLORS["muted"], font=(FONT_FAMILY, 8, "bold")).grid(row=2, column=2, padx=(8, 4), pady=5, sticky="w")
        ctk.CTkOptionMenu(filters, variable=self.status_var, values=["", "PROCESSING", "COMPLETED", "PARTIAL", "FAILED", "CANCELLED", "INTERRUPTED"], height=26).grid(row=2, column=3, padx=(0, 8), pady=5, sticky="ew")
        secondary_button(filters, "RESET", self.reset_filters, width=80, height=26).grid(row=2, column=4, padx=4, pady=5)
        primary_button(filters, "APPLY", self.refresh, width=80, height=26).grid(row=2, column=5, padx=(0, 8), pady=5)

        self.tabs = ctk.CTkTabview(self, fg_color=COLORS["background"], segmented_button_fg_color=COLORS["surface_alt"], segmented_button_selected_color=COLORS["blue"])
        self.tabs.pack(fill="both", expand=True, padx=SPACING["md"], pady=(0, SPACING["md"]))
        batch_tab = self.tabs.add("Batch History")
        employee_tab = self.tabs.add("Employee History")
        self._build_batch_tab(batch_tab)
        self._build_employee_tab(employee_tab)

    @staticmethod
    def _tree(parent: Any, columns: tuple[tuple[str, str, int], ...]) -> ttk.Treeview:
        frame = ctk.CTkFrame(parent, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=[item[0] for item in columns], show="headings", selectmode="extended")
        for key, title, width in columns:
            tree.heading(key, text=title)
            tree.column(key, width=width, anchor="w")
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        tree.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        scrollbar.pack(side="right", fill="y", padx=(0, 6), pady=6)
        return tree

    def _build_batch_tab(self, parent: Any) -> None:
        actions = ctk.CTkFrame(parent, fg_color="transparent")
        actions.pack(fill="x", pady=(0, 5))
        secondary_button(actions, "VIEW DETAIL", self.view_batch_detail, width=105, height=28).pack(side="left")
        secondary_button(actions, "OPEN OUTPUT", self.open_output, width=105, height=28).pack(side="left", padx=5)
        secondary_button(actions, "REFRESH", self.refresh, width=90, height=28).pack(side="left", padx=5)
        secondary_button(actions, "PRINT LABEL", self.print_label, width=105, height=28).pack(side="left", padx=5)
        secondary_button(actions, "RETRY FAILED", self.retry_failed, width=105, height=28).pack(side="left", padx=5)
        secondary_button(actions, "EXPORT EXCEL", self.export_excel, width=110, height=28).pack(side="left")
        self.batch_tree = self._tree(parent, (
            ("production_id", "PRODUCTION ID", 125), ("datetime", "DATE & TIME", 145), ("template", "TEMPLATE", 125),
            ("type", "TYPE", 80), ("company", "COMPANY", 100), ("total", "TOTAL", 60), ("success", "SUCCESS", 65),
            ("failed", "FAILED", 60), ("skipped", "SKIPPED", 65), ("status", "STATUS", 95), ("duration", "DURATION", 75),
        ))
        self.batch_tree.bind("<Double-1>", lambda _event: self.view_batch_detail())

    def _build_employee_tab(self, parent: Any) -> None:
        actions = ctk.CTkFrame(parent, fg_color="transparent")
        actions.pack(fill="x", pady=(0, 5))
        secondary_button(actions, "VIEW TIMELINE", self.view_employee_timeline, width=120, height=28).pack(side="left")
        secondary_button(actions, "REPRINT SELECTED", self.reprint_selected, width=125, height=28).pack(side="left", padx=5)
        self.employee_tree = self._tree(parent, (
            ("nik", "NIK", 110), ("name", "EMPLOYEE NAME", 180), ("company", "COMPANY", 100), ("branch", "BRANCH", 100),
            ("department", "DEPARTMENT", 110), ("job_title", "JOB TITLE", 120), ("last_date", "LAST PRODUCTION", 145),
            ("generated", "GENERATED", 75), ("reprint", "REPRINT", 70), ("template", "LAST TEMPLATE", 120), ("status", "STATUS", 90),
        ))
        self.employee_tree.bind("<Double-1>", lambda _event: self.view_employee_timeline())

    def _filters(self) -> dict[str, str]:
        values = {key: variable.get().strip() for key, variable in self.filter_vars.items()}
        try:
            date_from = date.fromisoformat(values["date_from"]) if values["date_from"] else None
            date_to = date.fromisoformat(values["date_to"]) if values["date_to"] else None
        except ValueError as exc:
            raise ValueError("Tanggal harus dipilih dari kalender dengan format YYYY-MM-DD.") from exc
        if date_from and date_to and date_from > date_to:
            raise ValueError("Tanggal Mulai tidak boleh lebih besar dari Tanggal Akhir.")
        values["production_type"] = self.type_var.get().strip()
        values["status"] = self.status_var.get().strip()
        return values

    def open_calendar(self, field_key: str) -> None:
        if self.calendar_dialog and self.calendar_dialog.winfo_exists():
            self.calendar_dialog.lift()
            self.calendar_dialog.focus_force()
            return
        self.calendar_dialog = CalendarPickerDialog(
            self,
            self.filter_vars[field_key].get(),
            lambda value, key=field_key: self.filter_vars[key].set(value),
        )

    def reset_filters(self) -> None:
        for variable in self.filter_vars.values():
            variable.set("")
        self.type_var.set("")
        self.status_var.set("")
        self.refresh()

    def refresh(self) -> None:
        try:
            filters = self._filters()
        except ValueError as exc:
            messagebox.showerror("Filter tanggal", str(exc), parent=self)
            return
        stats = self.repository.summary(filters)
        for key, variable in self.summary_vars.items():
            variable.set(f"{stats[key]:,}")
        self.batch_rows.clear()
        for item in self.batch_tree.get_children():
            self.batch_tree.delete(item)
        for row in self.repository.list_batches(filters, limit=500):
            iid = f"batch:{row['id']}"
            self.batch_rows[iid] = row
            duration = f"{float(row.get('duration_seconds') or 0):.1f}s"
            self.batch_tree.insert("", "end", iid=iid, values=(row["production_id"], row["production_datetime"], row["template_name"], row["production_type"], row["company"], row["total_employee"], row["total_success"], row["total_failed"], row["total_skipped"], row["status"], duration))
        self.employee_rows.clear()
        for item in self.employee_tree.get_children():
            self.employee_tree.delete(item)
        for row in self.repository.list_employees(filters, limit=500):
            iid = f"employee:{len(self.employee_rows)}"
            self.employee_rows[iid] = row
            self.employee_tree.insert("", "end", iid=iid, values=(row["nik"], row["employee_name"], row["company"], row["branch"], row["department"], row["job_title"], row["last_production_date"], row["total_generated"], row["total_reprint"], row["last_template"], row["last_status"]))

    def _selected_batch(self) -> dict[str, Any] | None:
        selected = self.batch_tree.selection()
        return self.batch_rows.get(selected[0]) if selected else None

    def view_batch_detail(self) -> None:
        batch = self._selected_batch()
        if not batch:
            return
        details = self.repository.list_details(int(batch["id"]))
        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Batch Detail - {batch['production_id']}")
        dialog.geometry("980x480")
        dialog.transient(self.winfo_toplevel())
        ctk.CTkLabel(dialog, text=f"{batch['production_id']}  |  {batch['template_name']}  |  {batch['status']}", text_color=COLORS["navy"], font=(FONT_FAMILY, 14, "bold")).pack(anchor="w", padx=14, pady=10)
        tree = self._tree(dialog, (("nik", "NIK", 110), ("name", "NAME", 180), ("company", "COMPANY", 100), ("branch", "BRANCH", 100), ("status", "STATUS", 80), ("output", "OUTPUT", 300), ("error", "ERROR", 180)))
        for row in details:
            tree.insert("", "end", values=(row["nik"], row["employee_name"], row["company"], row["branch"], row["status"], row["output_file_path"], row["error_message"]))

    def view_employee_timeline(self) -> None:
        selected = self.employee_tree.selection()
        if not selected:
            return
        row = self.employee_rows[selected[0]]
        timeline = self.repository.employee_timeline(row["company"], row["nik"])
        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Employee Timeline - {row['nik']}")
        dialog.geometry("900x430")
        dialog.transient(self.winfo_toplevel())
        ctk.CTkLabel(dialog, text=f"{row['nik']} - {row['employee_name']}", text_color=COLORS["navy"], font=(FONT_FAMILY, 14, "bold")).pack(anchor="w", padx=14, pady=10)
        tree = self._tree(dialog, (("date", "DATE", 145), ("production", "PRODUCTION ID", 125), ("type", "TYPE", 80), ("template", "TEMPLATE", 120), ("status", "STATUS", 80), ("reason", "REPRINT REASON", 160), ("output", "OUTPUT", 240)))
        for item in timeline:
            tree.insert("", "end", values=(item["production_datetime"], item["production_id"], item["production_type"], item["template_name"], item["detail_status"], item["reprint_reason"], item["output_file_path"]))

    def _ask_reprint(self) -> tuple[str, bool] | None:
        reason = ctk.CTkInputDialog(
            text="Alasan reprint (Lost, Damaged, Data Correction, Job/Branch Change, Design Update, Printing Error, Other):",
            title="Reprint Reason",
        ).get_input()
        if not reason or not reason.strip():
            return None
        use_original = messagebox.askyesno(
            "Reprint Version",
            "Gunakan snapshot produksi lama?\n\nYES = Original Version\nNO = Latest Data",
            parent=self,
        )
        return reason.strip(), use_original

    def reprint_selected(self) -> None:
        if not self.reprint_callback:
            return
        selected = self.employee_tree.selection()
        if not selected:
            messagebox.showinfo("Reprint", "Pilih minimal satu karyawan.", parent=self)
            return
        choice = self._ask_reprint()
        if not choice:
            return
        details = []
        for iid in selected:
            row = self.employee_rows[iid]
            timeline = self.repository.employee_timeline(row["company"], row["nik"], limit=1)
            if timeline:
                details.append(timeline[0])
        self.reprint_callback(details, choice[0], choice[1])

    def retry_failed(self) -> None:
        if not self.reprint_callback:
            return
        batch = self._selected_batch()
        if not batch:
            return
        failed = [item for item in self.repository.list_details(int(batch["id"])) if item["status"] == "FAILED"]
        if not failed:
            messagebox.showinfo("Retry Failed", "Batch ini tidak memiliki detail gagal.", parent=self)
            return
        for item in failed:
            item.update({"production_id": batch["production_id"], "template_id": batch["template_id"], "template_name": batch["template_name"]})
        self.reprint_callback(failed, "Retry Failed", False)

    def open_output(self) -> None:
        batch = self._selected_batch()
        if not batch:
            return
        folder = Path(batch["output_directory"])
        if not folder.is_dir():
            messagebox.showinfo("Open Output", "Folder output tidak ditemukan. History tetap dipertahankan.", parent=self)
            return
        if hasattr(os, "startfile"):
            os.startfile(folder)  # type: ignore[attr-defined]
        else:
            messagebox.showinfo("Open Output", str(folder), parent=self)

    def print_label(self) -> None:
        batch = self._selected_batch()
        if not batch:
            messagebox.showinfo("Print Label", "Pilih batch produksi terlebih dahulu.", parent=self)
            return
        LabelPrintDialog(self, self.repository.database, self.repository.workspace_root, int(batch["id"]))

    def export_excel(self) -> None:
        selected = filedialog.asksaveasfilename(parent=self, title="Export Production History", defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")], initialfile="production_history.xlsx")
        if not selected:
            return
        try:
            filters = self._filters()
            self.repository.export_excel(Path(selected), filters)
            messagebox.showinfo("Export Excel", "Production History berhasil diekspor.", parent=self)
        except ValueError as exc:
            messagebox.showerror("Filter tanggal", str(exc), parent=self)
        except Exception as exc:
            messagebox.showerror("Export Excel", str(exc), parent=self)
