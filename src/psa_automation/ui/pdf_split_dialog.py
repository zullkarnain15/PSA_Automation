from __future__ import annotations

import os
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable

import customtkinter as ctk

from psa_automation.employee_documents import (
    EXCEL_MAPPING,
    FIXED_PAGES,
    SPLIT_MODE_LABELS,
    PdfSplitConfig,
    PdfSplitPlan,
    PdfSplitResult,
    PdfSplitService,
)
from psa_automation.workers import TaskEvent, TaskRunner

from .theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from .widgets import DataTable, PageHeader, primary_button, secondary_button


class PdfSplitDialog(ctk.CTkToplevel):
    def __init__(
        self,
        parent: ctk.CTkFrame,
        default_output_root: Path,
        on_use_as_source: Callable[[Path], None],
    ) -> None:
        super().__init__(parent)
        self.title("PDF Split & Preparation")
        self.geometry("1120x730")
        self.minsize(980, 650)
        self.transient(parent.winfo_toplevel())
        self.configure(fg_color=COLORS["background"])
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.service = PdfSplitService()
        self.runner = TaskRunner()
        self.on_use_as_source = on_use_as_source
        self.plan: PdfSplitPlan | None = None
        self.result: PdfSplitResult | None = None

        self.mode_var = ctk.StringVar(value="Split by Fixed Pages")
        self.source_var = ctk.StringVar()
        self.output_var = ctk.StringVar(value=str(default_output_root))
        self.pages_var = ctk.StringVar(value="1")
        self.use_mapping_var = ctk.BooleanVar(value=True)
        self.mapping_var = ctk.StringVar()
        self.auto_compress_var = ctk.BooleanVar(value=True)
        self.allow_unmapped_var = ctk.BooleanVar(value=False)

        PageHeader(
            self,
            "PDF SPLIT & PREPARATION",
            "Fixed pages atau Excel page mapping; upload tetap melalui validasi Upload Document.",
            compact=True,
        ).pack(fill="x", padx=SPACING["lg"], pady=(SPACING["md"], 8))

        form = ctk.CTkFrame(
            self, fg_color=COLORS["surface"], border_width=1,
            border_color=COLORS["border"], corner_radius=RADIUS["md"],
        )
        form.pack(fill="x", padx=SPACING["lg"], pady=(0, 8))
        form.grid_columnconfigure(1, weight=1)
        label_options = {"text_color": COLORS["muted"], "font": (FONT_FAMILY, 9, "bold")}

        ctk.CTkLabel(form, text="SPLIT MODE", **label_options).grid(row=0, column=0, sticky="w", padx=(12, 8), pady=(10, 2))
        self.mode_menu = ctk.CTkOptionMenu(
            form, variable=self.mode_var, values=list(SPLIT_MODE_LABELS),
            command=lambda _value: self._sync_mode(), width=220, height=32,
            fg_color=COLORS["blue"], button_color=COLORS["blue_hover"],
        )
        self.mode_menu.grid(row=1, column=0, sticky="w", padx=(12, 8), pady=(0, 8))

        ctk.CTkLabel(form, text="SOURCE PDF", **label_options).grid(row=0, column=1, sticky="w", padx=8, pady=(10, 2))
        ctk.CTkEntry(form, textvariable=self.source_var, height=32).grid(row=1, column=1, sticky="ew", padx=8, pady=(0, 8))
        secondary_button(form, "PILIH PDF", self.choose_source, width=95, height=32).grid(row=1, column=2, padx=8, pady=(0, 8))

        ctk.CTkLabel(form, text="OUTPUT DIRECTORY", **label_options).grid(row=2, column=0, columnspan=2, sticky="w", padx=12, pady=(2, 2))
        ctk.CTkEntry(form, textvariable=self.output_var, height=32).grid(row=3, column=0, columnspan=2, sticky="ew", padx=(12, 8), pady=(0, 8))
        secondary_button(form, "PILIH FOLDER", self.choose_output, width=105, height=32).grid(row=3, column=2, padx=8, pady=(0, 8))

        self.dynamic = ctk.CTkFrame(form, fg_color="transparent")
        self.dynamic.grid(row=4, column=0, columnspan=3, sticky="ew", padx=12, pady=(0, 8))
        self.dynamic.grid_columnconfigure(3, weight=1)
        self._sync_mode()

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x", padx=SPACING["lg"], pady=4)
        self.template_button = secondary_button(actions, "DOWNLOAD TEMPLATE", self.download_template, width=145, height=34)
        self.validate_button = secondary_button(actions, "VALIDATE & PREVIEW", self.validate_preview, width=150, height=34)
        self.start_button = primary_button(actions, "START SPLIT", self.start_split, width=110, height=34, state="disabled")
        self.cancel_button = secondary_button(actions, "CANCEL", self.cancel, width=80, height=34, state="disabled")
        self.open_button = secondary_button(actions, "OPEN OUTPUT", self.open_output, width=110, height=34, state="disabled")
        self.use_button = secondary_button(actions, "USE AS UPLOAD SOURCE", self.use_as_source, width=170, height=34, state="disabled")
        for button in (
            self.template_button, self.validate_button, self.start_button,
            self.cancel_button, self.open_button, self.use_button,
        ):
            button.pack(side="left", padx=(0, 6))

        status = ctk.CTkFrame(self, fg_color="transparent")
        status.pack(fill="x", padx=SPACING["lg"], pady=(2, 5))
        self.status_label = ctk.CTkLabel(
            status, text="Pilih source dan jalankan Validate & Preview.",
            text_color=COLORS["muted"], font=(FONT_FAMILY, 10),
        )
        self.status_label.pack(side="left")
        self.progress = ctk.CTkProgressBar(status, width=320, height=8, progress_color=COLORS["orange"])
        self.progress.set(0)
        self.progress.pack(side="right")

        self.summary = ctk.CTkLabel(
            self, text="Belum ada preview.", anchor="w",
            text_color=COLORS["navy"], font=(FONT_FAMILY, 10, "bold"),
        )
        self.summary.pack(fill="x", padx=SPACING["lg"], pady=(0, 5))
        self.table = DataTable(self, [
            ("no", "NO", 50), ("pages", "PAGES", 90), ("nik", "NIK", 120),
            ("name", "NAMA", 180), ("file", "OUTPUT FILE", 210),
            ("size", "SIZE", 90), ("status", "STATUS", 110),
            ("ready", "UPLOAD", 105), ("notes", "NOTES", 300),
        ])
        self.table.pack(fill="both", expand=True, padx=SPACING["lg"], pady=(0, SPACING["md"]))
        self.after(120, self.poll_events)
        self.after(50, self.focus_force)

    def _sync_mode(self) -> None:
        for child in self.dynamic.winfo_children():
            child.destroy()
        label_options = {"text_color": COLORS["muted"], "font": (FONT_FAMILY, 9, "bold")}
        mode = SPLIT_MODE_LABELS[self.mode_var.get()]
        if mode == FIXED_PAGES:
            ctk.CTkLabel(self.dynamic, text="PAGES PER FILE", **label_options).grid(row=0, column=0, sticky="w")
            ctk.CTkEntry(self.dynamic, textvariable=self.pages_var, width=90, height=30).grid(row=1, column=0, sticky="w", padx=(0, 12))
            ctk.CTkCheckBox(
                self.dynamic, text="USE EMPLOYEE EXCEL MAPPING",
                variable=self.use_mapping_var, command=self._sync_mode,
                font=(FONT_FAMILY, 10, "bold"), fg_color=COLORS["pink"],
                hover_color=COLORS["pink_hover"],
            ).grid(row=1, column=1, sticky="w", padx=(0, 12))
        if mode == EXCEL_MAPPING or bool(self.use_mapping_var.get()):
            ctk.CTkLabel(self.dynamic, text="EMPLOYEE EXCEL MAPPING", **label_options).grid(row=0, column=2, sticky="w")
            ctk.CTkEntry(self.dynamic, textvariable=self.mapping_var, height=30).grid(row=1, column=2, columnspan=2, sticky="ew", padx=(0, 8))
            secondary_button(self.dynamic, "PILIH EXCEL", self.choose_mapping, width=100, height=30).grid(row=1, column=4, sticky="e")
        if mode == EXCEL_MAPPING:
            ctk.CTkCheckBox(
                self.dynamic, text="IZINKAN UNMAPPED PAGES",
                variable=self.allow_unmapped_var, font=(FONT_FAMILY, 10, "bold"),
                fg_color=COLORS["pink"], hover_color=COLORS["pink_hover"],
            ).grid(row=2, column=2, columnspan=2, sticky="w", pady=(6, 0))
        ctk.CTkCheckBox(
            self.dynamic, text="AUTO COMPRESS TO UPLOAD LIMIT",
            variable=self.auto_compress_var, font=(FONT_FAMILY, 10, "bold"),
            fg_color=COLORS["pink"], hover_color=COLORS["pink_hover"],
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self._invalidate_preview()

    def choose_source(self) -> None:
        selected = filedialog.askopenfilename(
            title="Pilih master PDF", filetypes=[("PDF", "*.pdf")], parent=self,
        )
        if selected:
            self.source_var.set(selected)
            self._invalidate_preview()

    def choose_output(self) -> None:
        selected = filedialog.askdirectory(title="Pilih output directory", parent=self)
        if selected:
            self.output_var.set(selected)
            self._invalidate_preview()

    def choose_mapping(self) -> None:
        selected = filedialog.askopenfilename(
            title="Pilih Excel mapping", filetypes=[("Excel", "*.xlsx *.xlsm")], parent=self,
        )
        if selected:
            self.mapping_var.set(selected)
            self._invalidate_preview()

    def download_template(self) -> None:
        include_ranges = SPLIT_MODE_LABELS[self.mode_var.get()] == EXCEL_MAPPING
        selected = filedialog.asksaveasfilename(
            title="Simpan Excel template", defaultextension=".xlsx",
            filetypes=[("Excel", "*.xlsx")],
            initialfile="PDF_Split_Excel_Mapping_Template.xlsx" if include_ranges else "PDF_Split_Employee_Template.xlsx",
            parent=self,
        )
        if not selected:
            return
        try:
            output = self.service.create_template(Path(selected), include_ranges)
        except Exception as exc:
            messagebox.showerror("Template gagal", str(exc), parent=self)
            return
        messagebox.showinfo("Template", f"Template tersimpan:\n{output}", parent=self)

    def _config(self) -> PdfSplitConfig:
        mode = SPLIT_MODE_LABELS[self.mode_var.get()]
        try:
            pages = int(self.pages_var.get().strip())
        except ValueError:
            pages = 0
        use_mapping = mode == EXCEL_MAPPING or bool(self.use_mapping_var.get())
        return PdfSplitConfig(
            mode=mode,
            source_pdf=Path(self.source_var.get().strip()),
            output_root=Path(self.output_var.get().strip()),
            pages_per_file=pages,
            mapping_file=Path(self.mapping_var.get().strip()) if use_mapping else None,
            use_employee_mapping=use_mapping,
            auto_compress=bool(self.auto_compress_var.get()),
            allow_unmapped_pages=bool(self.allow_unmapped_var.get()),
        )

    def validate_preview(self) -> None:
        if self.runner.running:
            return
        self.plan = self.service.validate(self._config())
        plan = self.plan
        self.result = None
        self.progress.set(0)
        self.open_button.configure(state="disabled")
        self.use_button.configure(state="disabled")
        self.table.replace([
            [
                item.number, f"{item.page_from}-{item.page_to}", item.nik or "-",
                item.employee_name or "-", "-", "-", item.status, "-", item.notes or "-",
            ]
            for item in plan.items
        ])
        summary = (
            f"Source {plan.total_pages} halaman | Mapped {plan.mapped_pages} | "
            f"Unmapped {len(plan.unmapped_pages)} | Valid {sum(item.status == 'VALID' for item in plan.items)} | "
            f"Invalid {sum(item.status != 'VALID' for item in plan.items)}"
        )
        self.summary.configure(text=summary)
        if plan.errors:
            self.status_label.configure(text=f"Validasi gagal: {plan.errors[0]}", text_color=COLORS["danger"])
            self.start_button.configure(state="disabled")
            messagebox.showerror("Validasi PDF Split", "\n".join(f"• {item}" for item in plan.errors), parent=self)
        else:
            warning = f" Warning: {plan.warnings[0]}" if plan.warnings else ""
            self.status_label.configure(text=f"Preview valid.{warning}", text_color=COLORS["success"])
            self.start_button.configure(state="normal")

    def start_split(self) -> None:
        if self.runner.running or not self.plan or not self.plan.valid:
            return
        if self._config() != self.plan.config:
            self._invalidate_preview()
            messagebox.showerror(
                "Preview berubah", "Konfigurasi berubah. Jalankan Validate & Preview kembali.", parent=self,
            )
            return
        if self.plan.warnings and not messagebox.askyesno(
            "Konfirmasi warning",
            "\n".join(self.plan.warnings) + "\n\nLanjutkan proses split?",
            parent=self,
        ):
            return
        self._set_busy(True)
        plan = self.plan
        self.runner.start(lambda progress, cancel: self.service.process(plan, progress, cancel))

    def cancel(self) -> None:
        if self.runner.running:
            self.runner.token.cancel()
            self.status_label.configure(text="Cancellation diminta; membersihkan output sementara.")

    def poll_events(self) -> None:
        while not self.runner.events.empty():
            event: TaskEvent = self.runner.events.get_nowait()
            if event.kind == "progress":
                self.progress.set(event.payload[0] / 100)
                self.status_label.configure(text=event.payload[1], text_color=COLORS["muted"])
            elif event.kind == "success":
                self.result = event.payload
                self._show_result(self.result)
                self._set_busy(False)
            elif event.kind == "error":
                exc, _trace = event.payload
                self.status_label.configure(text=f"Split gagal: {exc}", text_color=COLORS["danger"])
                self._set_busy(False)
                messagebox.showerror("PDF Split gagal", str(exc), parent=self)
        if self.winfo_exists():
            self.after(120, self.poll_events)

    def _show_result(self, result: PdfSplitResult) -> None:
        self.table.replace([
            [
                item.item_number, f"{item.page_from}-{item.page_to}", item.nik or "-",
                item.employee_name or "-", item.path.name,
                f"{item.size_bytes / 1000:.1f} KB", item.processing_status,
                item.upload_readiness, item.notes or "-",
            ]
            for item in result.outputs
        ])
        self.summary.configure(
            text=f"Output {len(result.outputs)} file | READY {result.ready_count} | NOT READY {result.review_count}"
        )
        self.status_label.configure(text=f"PDF Split selesai: {result.batch_folder}", text_color=COLORS["success"])
        self.progress.set(1)
        self.open_button.configure(state="normal")
        mapped = (
            bool(result.outputs)
            and all(item.nik for item in result.outputs)
            and all(item.processing_status == "SUCCESS" for item in result.outputs)
        )
        self.use_button.configure(state="normal" if mapped else "disabled")

    def use_as_source(self) -> None:
        if not self.result:
            return
        self.on_use_as_source(self.result.batch_folder)
        messagebox.showinfo(
            "Upload Source",
            "Folder hasil split sudah dipasang sebagai Source Folder.\n"
            "Lanjutkan dengan Scan & Preview pada halaman Upload Document.",
            parent=self,
        )
        self.close()

    def open_output(self) -> None:
        if self.result and self.result.batch_folder.is_dir():
            os.startfile(self.result.batch_folder)  # type: ignore[attr-defined]

    def _invalidate_preview(self) -> None:
        self.plan = None
        self.result = None
        if hasattr(self, "start_button"):
            self.start_button.configure(state="disabled")
            self.open_button.configure(state="disabled")
            self.use_button.configure(state="disabled")

    def _set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        self.mode_menu.configure(state=state)
        self.validate_button.configure(state=state)
        self.template_button.configure(state=state)
        self.start_button.configure(state="disabled" if busy else ("normal" if self.plan and self.plan.valid else "disabled"))
        self.cancel_button.configure(state="normal" if busy else "disabled")

    def close(self) -> None:
        if self.runner.running:
            if not messagebox.askyesno(
                "PDF Split berjalan", "Batalkan proses dan tutup jendela?", parent=self,
            ):
                return
            self.runner.token.cancel()
        self.destroy()
