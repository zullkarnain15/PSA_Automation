from __future__ import annotations

import os
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable

import customtkinter as ctk
from PIL import Image, ImageDraw
from tkcalendar import Calendar

from psa_automation.create_nik import CreateNikDatabase, CreateNikService
from psa_automation.create_nik.models import FIELD_ORDER, CandidatePackage, ScanSummary
from psa_automation.ui.theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from psa_automation.ui.widgets import DataTable, StatCard, primary_button, secondary_button
from psa_automation.workers import TaskEvent, TaskRunner


STATUS_COLORS = {
    "SIAP DIBUAT": COLORS["status_ready_bg"],
    "PERLU REVIEW": COLORS["status_review_bg"],
    "TERBLOKIR": COLORS["status_blocked_bg"],
    "ERROR": COLORS["status_error_bg"],
    "SEDANG DIEKSTRAK": COLORS["status_working_bg"],
    "REVIEW DISIMPAN": COLORS["status_saved_bg"],
}


def candidate_can_be_selected(row: dict[str, Any]) -> bool:
    """Allow complete review rows into the future Create-NIK queue."""

    status = str(row.get("status") or "")
    if status in {"SIAP DIBUAT", "REVIEW DISIMPAN"}:
        return True
    try:
        completeness = float(row.get("completeness") or 0)
    except (TypeError, ValueError):
        completeness = 0
    return status == "PERLU REVIEW" and completeness >= 100


FIELD_LABELS = {
    **{name: name.replace("_", " ").title() for name in FIELD_ORDER},
    "provinsi_lahir": "Provinsi Lahir",
    "provinsi_lahir_code": "State Code PeopleSoft",
    "agama_code": "Religion Code PeopleSoft",
    "masa_kontrak_code": "Contract Type Code PeopleSoft",
    "jenis_kelamin": "Jenis Kelamin",
    "tax_status": "Tax Status",
    "nama_kontak_darurat": "Nama Kontak Darurat",
    "hubungan_kontak_darurat": "Hubungan Kontak",
    "telepon_kontak_darurat": "Telepon Darurat",
    "alamat_kontak_darurat": "Alamat Kontak Darurat",
    "alamat_jalan_ktp": "Alamat Jalan KTP",
    "rt_rw_ktp": "RT/RW KTP",
    "provinsi_ktp_code": "Kode Provinsi KTP",
    "salary_grade": "Salary Grade",
    "employee_class": "Employee Class (CTR)",
    "name_effective_date": "Effective Date Nama",
    "personal_effective_date": "Effective Date Personal",
}


class DatePickerField(ctk.CTkFrame):
    """Compact DD/MM/YYYY entry with a line-drawn calendar button."""

    def __init__(
        self,
        parent: Any,
        variable: tk.StringVar,
        on_change: Callable[[], None],
        width: int = 116,
    ) -> None:
        super().__init__(parent, width=width, height=32, fg_color="transparent")
        self.pack_propagate(False)
        self.variable = variable
        self.on_change = on_change
        self.popup: ctk.CTkToplevel | None = None
        self.entry = ctk.CTkEntry(
            self,
            textvariable=variable,
            placeholder_text="DD/MM/YYYY",
            height=32,
            font=(FONT_FAMILY, 9),
        )
        self.entry.bind("<Return>", lambda _event: self.on_change())
        icon_source = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
        draw = ImageDraw.Draw(icon_source)
        stroke = (255, 255, 255, 255)
        draw.rectangle((3, 4, 17, 17), outline=stroke, width=2)
        draw.line((3, 8, 17, 8), fill=stroke, width=2)
        draw.line((7, 2, 7, 6), fill=stroke, width=2)
        draw.line((13, 2, 13, 6), fill=stroke, width=2)
        for x in (7, 11, 15):
            for y in (11, 14):
                draw.ellipse((x - 1, y - 1, x + 1, y + 1), fill=stroke)
        self.calendar_icon = ctk.CTkImage(
            light_image=icon_source,
            dark_image=icon_source,
            size=(18, 18),
        )
        self.icon = ctk.CTkButton(
            self,
            text="",
            image=self.calendar_icon,
            command=self.open_calendar,
            width=32,
            height=32,
            corner_radius=RADIUS["sm"],
            fg_color=COLORS["blue"],
            hover_color=COLORS["blue_hover"],
        )
        self.icon.pack(side="right", padx=(4, 0))
        # Reserve the fixed-width action before the entry expands into the
        # remaining space; otherwise the button is clipped in compact rows.
        self.entry.pack(side="left", fill="both", expand=True)

    def open_calendar(self) -> None:
        if self.popup and self.popup.winfo_exists():
            self.popup.lift()
            return
        popup = ctk.CTkToplevel(self)
        self.popup = popup
        popup.title("Pilih Tanggal")
        popup.resizable(False, False)
        popup.transient(self.winfo_toplevel())
        popup.grab_set()
        popup.geometry(f"290x285+{self.winfo_rootx()}+{self.winfo_rooty() + 36}")
        calendar = Calendar(
            popup,
            selectmode="day",
            date_pattern="dd/mm/yyyy",
            font=(FONT_FAMILY, 9),
            background=COLORS["navy"],
            foreground=COLORS["surface"],
            headersbackground=COLORS["blue"],
            headersforeground=COLORS["surface"],
            selectbackground=COLORS["orange"],
            selectforeground=COLORS["navy"],
        )
        current = self.variable.get().strip()
        try:
            calendar.selection_set(datetime.strptime(current, "%d/%m/%Y").date())
        except ValueError:
            pass
        calendar.pack(fill="both", expand=True, padx=8, pady=8)
        actions = ctk.CTkFrame(popup, fg_color="transparent")
        actions.pack(fill="x", padx=8, pady=(0, 8))

        def choose() -> None:
            self.variable.set(calendar.get_date())
            popup.destroy()
            self.on_change()

        def clear() -> None:
            self.variable.set("")
            popup.destroy()
            self.on_change()

        secondary_button(actions, "HAPUS", clear, width=92, height=32).pack(side="left")
        primary_button(actions, "PILIH", choose, width=92, height=32).pack(side="right")


class ReviewDetailDialog(ctk.CTkToplevel):
    def __init__(
        self,
        parent: Any,
        service: CreateNikService,
        candidate_id: int,
        on_saved: Callable[[], None],
    ) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.service = service
        self.candidate_id = candidate_id
        self.on_saved = on_saved
        self.service.repair_review_fields(candidate_id)
        self.detail = service.database.candidate_detail(candidate_id)
        if not self.detail:
            self.destroy()
            raise ValueError("Kandidat tidak ditemukan.")
        pairing_key = self.detail["candidate"].get("pairing_key") or Path(
            self.detail["candidate"]["candidate_folder"]
        ).name
        self.title(f"Review Detail — Pairing: {pairing_key}")
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        window_width = min(1080, max(760, screen_width - 100))
        window_height = min(680, max(520, screen_height - 160))
        position_x = max(20, (screen_width - window_width) // 2)
        position_y = max(20, (screen_height - window_height) // 2 - 10)
        self.geometry(f"{window_width}x{window_height}+{position_x}+{position_y}")
        self.minsize(min(860, window_width), min(560, window_height))
        self.transient(parent.winfo_toplevel())
        self.grab_set()
        self.entries: dict[str, ctk.CTkEntry] = {}
        self._build()

    def _build(self) -> None:
        self._build_legacy()

    def _build_unified_unused(self) -> None:
        header = ctk.CTkFrame(self, fg_color=COLORS["surface"], corner_radius=0, height=48)
        header.pack(fill="x")
        header.pack_propagate(False)
        title_block = ctk.CTkFrame(header, fg_color="transparent")
        title_block.pack(side="left", padx=SPACING["md"], pady=5)
        ctk.CTkLabel(
            title_block,
            text="CREATE EMPLOYEE ID",
            anchor="w",
            text_color=COLORS["navy"],
            font=(FONT_FAMILY, 18, "bold"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_block,
            text="Extract & Review",
            anchor="w",
            text_color=COLORS["muted"],
            font=(FONT_FAMILY, 9),
        ).pack(anchor="w")
        self._build_action_bar(self)
        self._build_scan_section(self)
        self._build_review_section(self)

    def _build_scan_section(self, parent: Any) -> None:
        top = ctk.CTkFrame(parent, fg_color="transparent", height=148)
        top.pack(fill="x", padx=SPACING["md"], pady=(6, 5))
        top.grid_propagate(False)
        top.grid_columnconfigure(0, weight=7, uniform="top-section")
        top.grid_columnconfigure(1, weight=3, uniform="top-section")
        top.grid_rowconfigure(0, weight=1)

        controls = ctk.CTkFrame(top, fg_color="transparent")
        controls.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        source = ctk.CTkFrame(
            controls,
            fg_color=COLORS["surface"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=RADIUS["md"],
            height=44,
        )
        source.pack(fill="x")
        source.pack_propagate(False)
        ctk.CTkLabel(
            source,
            text="ROOT FOLDER",
            width=78,
            anchor="w",
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left", padx=(10, 4))
        ctk.CTkEntry(source, textvariable=self.root_var, height=30, font=(FONT_FAMILY, 9)).pack(
            side="left", fill="x", expand=True, pady=7
        )
        self.select_button = secondary_button(
            source,
            "BROWSE",
            self.choose_root,
            width=78,
            height=30,
            font=(FONT_FAMILY, 9, "bold"),
        )
        self.select_button.pack(side="left", padx=6, pady=7)
        self.scan_button = primary_button(
            source,
            "SCAN",
            self.scan_folder,
            width=70,
            height=30,
            font=(FONT_FAMILY, 9, "bold"),
        )
        self.scan_button.pack(side="left", padx=(0, 8), pady=7)

        cards_frame = ctk.CTkFrame(controls, fg_color="transparent")
        cards_frame.pack(fill="x", pady=(6, 0))
        self.cards: dict[str, StatCard] = {}
        for index, (label, accent) in enumerate((
            ("KANDIDAT BARU", COLORS["blue"]),
            ("SUDAH DIPROSES", COLORS["success"]),
            ("FILE BERUBAH", COLORS["orange"]),
            ("PAKET BERMASALAH", COLORS["danger"]),
        )):
            cards_frame.grid_columnconfigure(index, weight=1)
            card = StatCard(cards_frame, label, accent, compact=True)
            card.grid(row=0, column=index, sticky="ew", padx=3)
            self.cards[label] = card

        activity = ctk.CTkFrame(
            top,
            fg_color=COLORS["surface"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=RADIUS["md"],
        )
        activity.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        ctk.CTkLabel(
            activity,
            text="SCAN ACTIVITY",
            anchor="w",
            text_color=COLORS["navy"],
            font=(FONT_FAMILY, 10, "bold"),
        ).pack(fill="x", padx=8, pady=(5, 2))
        self.preview_table = DataTable(activity, [
            ("name", "Pairing", 135),
            ("files", "PDF/XLSX", 70),
            ("status", "Status", 100),
        ])
        self.preview_table.pack(fill="both", expand=True, padx=5, pady=(0, 5))
        self.preview_table.tree.configure(selectmode="extended")

    def _build_action_bar(self, parent: Any) -> None:
        actions = ctk.CTkFrame(parent, fg_color=COLORS["surface"], corner_radius=0, height=48)
        actions.pack(fill="x", side="bottom")
        actions.pack_propagate(False)
        button_font = (FONT_FAMILY, 9, "bold")
        self.start_button = primary_button(
            actions, "START EXTRACTION", self.start_extraction, width=126, height=32, font=button_font
        )
        self.start_button.pack(side="left", padx=(8, 4), pady=8)
        self.new_button = secondary_button(
            actions,
            "PROCESS NEW / CHANGED",
            self.process_new_changed,
            width=164,
            height=32,
            font=button_font,
        )
        self.new_button.pack(side="left", padx=4, pady=8)
        self.force_button = secondary_button(
            actions, "FORCE REPROCESS", self.force_reprocess, width=126, height=32, font=button_font
        )
        self.force_button.pack(side="left", padx=4, pady=8)
        self.delete_button = secondary_button(
            actions,
            "DELETE / RESET",
            self.delete_selected,
            width=120,
            height=32,
            font=button_font,
            fg_color=COLORS["danger"],
            hover_color="#8F1D14",
        )
        self.delete_button.pack(side="left", padx=4, pady=8)
        self.cancel_button = secondary_button(
            actions,
            "CANCEL",
            self.cancel,
            width=76,
            height=32,
            font=button_font,
            fg_color=COLORS["danger"],
            hover_color="#8F1D14",
            state="disabled",
        )
        self.cancel_button.pack(side="left", padx=4, pady=8)
        self.progress = ctk.CTkProgressBar(actions, width=130, progress_color=COLORS["blue"])
        self.progress.set(0)
        self.progress.pack(side="right", padx=(4, 10))
        self.status_label = ctk.CTkLabel(
            actions, text="Siap.", text_color=COLORS["muted"], font=(FONT_FAMILY, 9)
        )
        self.status_label.pack(side="right", padx=4)

    def _build_review_section(self, parent: Any) -> None:
        review = ctk.CTkFrame(
            parent,
            fg_color=COLORS["surface"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=RADIUS["md"],
        )
        review.pack(fill="both", expand=True, padx=SPACING["md"], pady=(0, 6))
        title_row = ctk.CTkFrame(review, fg_color="transparent", height=28)
        title_row.pack(fill="x", padx=8, pady=(3, 0))
        ctk.CTkLabel(
            title_row,
            text="EXTRACT & REVIEW",
            text_color=COLORS["navy"],
            font=(FONT_FAMILY, 13, "bold"),
        ).pack(side="left")
        ctk.CTkLabel(
            title_row,
            text="Double-click baris untuk Review Detail",
            text_color=COLORS["muted"],
            font=(FONT_FAMILY, 8),
        ).pack(side="right")

        filters = ctk.CTkFrame(review, fg_color=COLORS["surface_alt"], corner_radius=RADIUS["sm"])
        filters.pack(fill="x", padx=7, pady=(1, 5))
        ctk.CTkLabel(filters, text="STATUS", font=(FONT_FAMILY, 9, "bold")).pack(
            side="left", padx=(8, 4)
        )
        self.status_filter = ctk.CTkComboBox(
            filters,
            values=list(self.STATUSES),
            variable=self.status_var,
            command=lambda _value: self.refresh(),
            width=112,
            height=32,
            font=(FONT_FAMILY, 9),
        )
        self.status_filter.pack(side="left", padx=(0, 6), pady=5)
        ctk.CTkLabel(filters, text="CABANG", font=(FONT_FAMILY, 9, "bold")).pack(
            side="left", padx=4
        )
        self.branch_filter = ctk.CTkComboBox(
            filters,
            values=["ALL"],
            variable=self.branch_var,
            command=lambda _value: self.refresh(),
            width=108,
            height=32,
            font=(FONT_FAMILY, 9),
        )
        self.branch_filter.pack(side="left", padx=(0, 6), pady=5)
        ctk.CTkLabel(filters, text="DARI", font=(FONT_FAMILY, 9, "bold")).pack(
            side="left", padx=4
        )
        self.date_from_picker = DatePickerField(
            filters, self.date_from_var, self.apply_date_filters, width=118
        )
        self.date_from_picker.pack(side="left", padx=(0, 5), pady=5)
        ctk.CTkLabel(filters, text="SAMPAI", font=(FONT_FAMILY, 9, "bold")).pack(
            side="left", padx=4
        )
        self.date_to_picker = DatePickerField(filters, self.date_to_var, self.apply_date_filters, width=118)
        self.date_to_picker.pack(side="left", padx=(0, 5), pady=5)
        self.search_entry = ctk.CTkEntry(
            filters,
            textvariable=self.search_var,
            placeholder_text="Cari nama, NIK, atau folder...",
            width=180,
            height=32,
            font=(FONT_FAMILY, 9),
        )
        self.search_entry.pack(side="left", fill="x", expand=True, padx=5, pady=5)
        self.search_entry.bind("<Return>", lambda _event: self.refresh())
        secondary_button(
            filters,
            "FILTER",
            self.apply_date_filters,
            width=68,
            height=32,
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left", padx=(0, 5), pady=5)
        secondary_button(
            filters,
            "RESET",
            self.clear_filters,
            width=62,
            height=32,
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left", padx=(0, 7), pady=5)

        self.review_table = DataTable(review, [
            ("selected", "Pilih", 55),
            ("employee_id", "Employee ID", 90),
            ("nik_created_at", "Tanggal Create NIK", 115),
            ("name", "Nama", 155),
            ("branch", "Cabang", 95),
            ("position", "Jabatan", 120),
            ("complete", "Kelengkapan", 90),
            ("source", "Sumber", 125),
            ("notes", "Catatan", 210),
            ("status", "Status", 115),
        ])
        self.review_table.pack(fill="both", expand=True, padx=7, pady=(0, 7))
        self.review_table.tree.configure(selectmode="extended")
        self.review_table.tree.bind("<Button-1>", self._review_click, add="+")
        self.review_table.tree.bind("<Double-1>", self._open_review, add="+")

    def _build_legacy(self) -> None:
        header = ctk.CTkFrame(self, fg_color=COLORS["surface"], corner_radius=0, height=64)
        header.pack(fill="x")
        header.pack_propagate(False)
        ctk.CTkLabel(
            header,
            text="REVIEW DETAIL",
            text_color=COLORS["navy"],
            font=(FONT_FAMILY, 20, "bold"),
        ).pack(side="left", padx=SPACING["lg"])
        ctk.CTkLabel(
            header,
            text=f"Pairing key: {self.detail['candidate'].get('pairing_key') or '—'}",
            text_color=COLORS["muted"],
            font=(FONT_FAMILY, 11),
        ).pack(side="left", padx=SPACING["md"])

        actions = ctk.CTkFrame(self, fg_color=COLORS["surface"], corner_radius=0, height=62)
        actions.pack(fill="x", side="bottom")
        actions.pack_propagate(False)
        secondary_button(actions, "CANCEL", self.destroy, width=120).pack(
            side="right", padx=(SPACING["sm"], SPACING["lg"]), pady=11
        )
        primary_button(actions, "SAVE REVIEW", self._save, width=150).pack(
            side="right", padx=SPACING["sm"], pady=11
        )

        # Pack the fixed footer before the expanding form so Windows taskbar
        # and smaller displays can never cover the action buttons.
        self._build_form(self)

    def _build_form(self, parent: Any) -> None:
        container = ctk.CTkFrame(
            parent,
            fg_color=COLORS["surface"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=RADIUS["md"],
        )
        container.pack(fill="both", expand=True, padx=SPACING["md"], pady=SPACING["md"])
        ctk.CTkLabel(
            container,
            text="FINAL DATA",
            text_color=COLORS["navy"],
            font=(FONT_FAMILY, 13, "bold"),
        ).pack(anchor="w", padx=SPACING["md"], pady=(SPACING["md"], SPACING["sm"]))
        form = ctk.CTkScrollableFrame(container, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=SPACING["sm"], pady=(0, SPACING["md"]))
        form.grid_columnconfigure(0, weight=1, uniform="review-column")
        form.grid_columnconfigure(1, weight=1, uniform="review-column")
        field_map = {item["field_name"]: item for item in self.detail["fields"]}
        split_at = (len(FIELD_ORDER) + 1) // 2
        for index, field_name in enumerate(FIELD_ORDER):
            item = field_map.get(field_name, {})
            row = ctk.CTkFrame(form, fg_color=COLORS["surface_alt"], corner_radius=RADIUS["sm"])
            column = 0 if index < split_at else 1
            row_index = index if column == 0 else index - split_at
            row.grid(
                row=row_index,
                column=column,
                sticky="ew",
                padx=(2, 6) if column == 0 else (6, 2),
                pady=3,
            )
            row.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(
                row,
                text=FIELD_LABELS[field_name],
                width=135,
                anchor="w",
                text_color=COLORS["text"],
                font=(FONT_FAMILY, 10, "bold"),
            ).grid(row=0, column=0, rowspan=2, sticky="nw", padx=(9, 5), pady=8)
            entry = ctk.CTkEntry(
                row,
                height=32,
                border_color=COLORS["danger"] if item.get("conflict_flag") else COLORS["border"],
                font=(FONT_FAMILY, 10),
            )
            entry.insert(0, str(item.get("final_value") or ""))
            if field_name in {"provinsi_lahir_code", "provinsi_ktp_code", "agama_code", "masa_kontrak_code"}:
                entry.configure(state="disabled")
            entry.grid(row=0, column=1, sticky="ew", padx=(0, 9), pady=(6, 1))
            self.entries[field_name] = entry
            confidence = item.get("confidence")
            confidence_text = "—" if confidence is None else f"{float(confidence) * 100:.0f}%"
            meta_parts = [
                f"Source: {item.get('source_type') or '—'}",
                f"Confidence: {confidence_text}",
            ]
            if item.get("source_page"):
                meta_parts.append(f"Page: {item['source_page']}")
            if item.get("fallback_reason"):
                meta_parts.append(f"Fallback: {item['fallback_reason']}")
            if item.get("conflict_flag"):
                meta_parts.append("CONFLICT — verify before saving")
            ctk.CTkLabel(
                row,
                text="  •  ".join(meta_parts),
                anchor="w",
                text_color=COLORS["danger"] if item.get("conflict_flag") else COLORS["muted"],
                font=(FONT_FAMILY, 8),
            ).grid(row=1, column=1, sticky="ew", padx=(1, 9), pady=(0, 6))

    def _save(self) -> None:
        values = {name: entry.get().strip() for name, entry in self.entries.items()}
        try:
            status = self.service.save_review(self.candidate_id, values, os.environ.get("USERNAME", "LOCAL_USER"))
        except Exception as exc:
            messagebox.showerror("Save Review", str(exc), parent=self)
            return
        self.on_saved()
        messagebox.showinfo("Save Review", f"Review tersimpan dengan status {status}.", parent=self)
        self.destroy()


class CreateNikPage(ctk.CTkFrame):
    STATUSES = ("ALL", "SIAP DIBUAT", "PERLU REVIEW", "TERBLOKIR", "REVIEW DISIMPAN", "ERROR")

    def __init__(
        self,
        parent: Any,
        workspace_root: Path,
        on_changed: Callable[[], None] | None = None,
        settings_service=None,
    ) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.workspace_root = Path(workspace_root)
        from psa_automation.settings import SettingsService
        self.settings_service = settings_service or SettingsService(self.workspace_root / "config" / "settings.json")
        self.hires_dialog = None
        self.database = CreateNikDatabase(self.workspace_root / "data" / "review_data.db")
        self.database.migrate()
        self.database.recover_interrupted()
        self.service = CreateNikService(self.database, self.workspace_root / "reports")
        self.on_changed = on_changed or (lambda: None)
        self.runner = TaskRunner()
        self.scan_result: ScanSummary | None = None
        self.task_kind = ""
        self.pending_packages: list[CandidatePackage] = []
        self.preview_packages: dict[str, CandidatePackage] = {}
        self.review_rows: dict[str, dict[str, Any]] = {}
        self.checked_ids: set[int] = set()
        self.root_var = tk.StringVar()
        self.status_var = tk.StringVar(value="ALL")
        self.branch_var = tk.StringVar(value="ALL")
        self.search_var = tk.StringVar()
        self.date_from_var = tk.StringVar()
        self.date_to_var = tk.StringVar()
        self.active_date_from = ""
        self.active_date_to = ""
        self._build()
        self.after(120, self.poll_events)
        self.refresh()

    def _build(self) -> None:
        header = ctk.CTkFrame(self, fg_color=COLORS["surface"], corner_radius=0, height=48)
        header.pack(fill="x")
        header.pack_propagate(False)
        secondary_button(header, "MANAGE HIRES / CREATE NIK", self.open_manage_hires, width=210, height=32).pack(
            side="right", padx=SPACING["md"], pady=8
        )
        title_block = ctk.CTkFrame(header, fg_color="transparent")
        title_block.pack(side="left", padx=SPACING["md"], pady=5)
        ctk.CTkLabel(
            title_block,
            text="CREATE EMPLOYEE ID",
            anchor="w",
            text_color=COLORS["navy"],
            font=(FONT_FAMILY, 18, "bold"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_block,
            text="Extract & Review",
            anchor="w",
            text_color=COLORS["muted"],
            font=(FONT_FAMILY, 9),
        ).pack(anchor="w")
        self._build_page_action_bar(self)
        self._build_page_scan_section(self)
        self._build_page_review_section(self)

    def _build_page_scan_section(self, parent: Any) -> None:
        top = ctk.CTkFrame(parent, fg_color="transparent", height=148)
        top.pack(fill="x", padx=SPACING["md"], pady=(6, 5))
        top.grid_propagate(False)
        top.grid_columnconfigure(0, weight=7, uniform="top-section")
        top.grid_columnconfigure(1, weight=3, uniform="top-section")
        top.grid_rowconfigure(0, weight=1)
        controls = ctk.CTkFrame(top, fg_color="transparent")
        controls.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        source = ctk.CTkFrame(
            controls,
            fg_color=COLORS["surface"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=RADIUS["md"],
            height=44,
        )
        source.pack(fill="x")
        source.pack_propagate(False)
        ctk.CTkLabel(
            source, text="ROOT FOLDER", width=78, anchor="w", font=(FONT_FAMILY, 9, "bold")
        ).pack(side="left", padx=(10, 4))
        ctk.CTkEntry(source, textvariable=self.root_var, height=30, font=(FONT_FAMILY, 9)).pack(
            side="left", fill="x", expand=True, pady=7
        )
        self.select_button = secondary_button(
            source, "BROWSE", self.choose_root, width=78, height=30, font=(FONT_FAMILY, 9, "bold")
        )
        self.select_button.pack(side="left", padx=6, pady=7)
        self.scan_button = primary_button(
            source, "SCAN", self.scan_folder, width=70, height=30, font=(FONT_FAMILY, 9, "bold")
        )
        self.scan_button.pack(side="left", padx=(0, 8), pady=7)
        cards_frame = ctk.CTkFrame(controls, fg_color="transparent")
        cards_frame.pack(fill="both", expand=True, pady=(6, 0))
        self.cards = {}
        for index, (label, accent) in enumerate((
            ("KANDIDAT BARU", COLORS["blue"]),
            ("SUDAH DIPROSES", COLORS["success"]),
            ("FILE BERUBAH", COLORS["orange"]),
            ("PAKET BERMASALAH", COLORS["danger"]),
        )):
            cards_frame.grid_columnconfigure(index, weight=1)
            card = StatCard(cards_frame, label, accent, compact=True)
            card.grid(row=0, column=index, sticky="ew", padx=3)
            self.cards[label] = card
        self.activity_label = ctk.CTkLabel(
            controls, text="Siap diproses.", anchor="w", height=18,
            text_color=COLORS["muted"], font=(FONT_FAMILY, 9),
        )
        self.activity_label.pack(fill="x", padx=3, pady=(4, 2))
        self.activity_progress = ctk.CTkProgressBar(
            controls, height=6, mode="indeterminate",
            fg_color=COLORS["border"], progress_color=COLORS["yellow"],
        )
        self.activity_progress.set(0)
        self.activity_progress.pack(fill="x", padx=3, pady=(0, 4))
        activity = ctk.CTkFrame(
            top,
            fg_color=COLORS["surface"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=RADIUS["md"],
        )
        activity.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        ctk.CTkLabel(
            activity,
            text="SCAN ACTIVITY",
            anchor="w",
            text_color=COLORS["navy"],
            font=(FONT_FAMILY, 10, "bold"),
        ).pack(fill="x", padx=8, pady=(5, 2))
        self.preview_table = DataTable(activity, [
            ("name", "Pairing", 135),
            ("files", "PDF/XLSX", 70),
            ("status", "Status", 100),
        ])
        self.preview_table.pack(fill="both", expand=True, padx=5, pady=(0, 5))
        self.preview_table.tree.configure(selectmode="extended")

    def _build_page_action_bar(self, parent: Any) -> None:
        actions = ctk.CTkFrame(parent, fg_color=COLORS["surface"], corner_radius=0, height=48)
        actions.pack(fill="x", side="bottom")
        actions.pack_propagate(False)
        button_font = (FONT_FAMILY, 9, "bold")
        self.start_button = primary_button(
            actions, "START EXTRACTION", self.start_extraction, width=126, height=32, font=button_font
        )
        self.start_button.pack(side="left", padx=(8, 4), pady=8)
        self.new_button = secondary_button(
            actions, "PROCESS NEW / CHANGED", self.process_new_changed, width=164, height=32, font=button_font
        )
        self.new_button.pack(side="left", padx=4, pady=8)
        self.force_button = secondary_button(
            actions, "FORCE REPROCESS", self.force_reprocess, width=126, height=32, font=button_font
        )
        self.force_button.pack(side="left", padx=4, pady=8)
        self.delete_button = secondary_button(
            actions,
            "DELETE / RESET",
            self.delete_selected,
            width=120,
            height=32,
            font=button_font,
            fg_color=COLORS["danger"],
            hover_color="#8F1D14",
        )
        self.delete_button.pack(side="left", padx=4, pady=8)
        self.cancel_button = secondary_button(
            actions,
            "CANCEL",
            self.cancel,
            width=76,
            height=32,
            font=button_font,
            fg_color=COLORS["danger"],
            hover_color="#8F1D14",
            state="disabled",
        )
        self.cancel_button.pack(side="left", padx=4, pady=8)
        self.progress = ctk.CTkProgressBar(actions, width=130, progress_color=COLORS["blue"])
        self.progress.set(0)
        self.progress.pack(side="right", padx=(4, 10))
        self.status_label = ctk.CTkLabel(
            actions, text="Siap.", text_color=COLORS["muted"], font=(FONT_FAMILY, 9)
        )
        self.status_label.pack(side="right", padx=4)

    def _build_page_review_section(self, parent: Any) -> None:
        review = ctk.CTkFrame(
            parent,
            fg_color=COLORS["surface"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=RADIUS["md"],
        )
        review.pack(fill="both", expand=True, padx=SPACING["md"], pady=(0, 6))
        title_row = ctk.CTkFrame(review, fg_color="transparent", height=28)
        title_row.pack(fill="x", padx=8, pady=(3, 0))
        ctk.CTkLabel(
            title_row, text="EXTRACT & REVIEW", text_color=COLORS["navy"], font=(FONT_FAMILY, 13, "bold")
        ).pack(side="left")
        ctk.CTkLabel(
            title_row,
            text="Double-click baris untuk Review Detail",
            text_color=COLORS["muted"],
            font=(FONT_FAMILY, 8),
        ).pack(side="right")
        filters = ctk.CTkFrame(review, fg_color=COLORS["surface_alt"], corner_radius=RADIUS["sm"])
        filters.pack(fill="x", padx=7, pady=(1, 5))
        ctk.CTkLabel(filters, text="STATUS", font=(FONT_FAMILY, 9, "bold")).pack(side="left", padx=(8, 3))
        self.status_filter = ctk.CTkComboBox(
            filters, values=list(self.STATUSES), variable=self.status_var,
            command=lambda _value: self.refresh(), width=98, height=32, font=(FONT_FAMILY, 9)
        )
        self.status_filter.pack(side="left", padx=(0, 4), pady=5)
        ctk.CTkLabel(filters, text="CABANG", font=(FONT_FAMILY, 9, "bold")).pack(side="left", padx=3)
        self.branch_filter = ctk.CTkComboBox(
            filters, values=["ALL"], variable=self.branch_var,
            command=lambda _value: self.refresh(), width=92, height=32, font=(FONT_FAMILY, 9)
        )
        self.branch_filter.pack(side="left", padx=(0, 4), pady=5)
        ctk.CTkLabel(filters, text="DARI", font=(FONT_FAMILY, 9, "bold")).pack(side="left", padx=3)
        self.date_from_picker = DatePickerField(filters, self.date_from_var, self.apply_date_filters, width=108)
        self.date_from_picker.pack(side="left", padx=(0, 4), pady=5)
        ctk.CTkLabel(filters, text="SAMPAI", font=(FONT_FAMILY, 9, "bold")).pack(side="left", padx=3)
        self.date_to_picker = DatePickerField(filters, self.date_to_var, self.apply_date_filters, width=108)
        self.date_to_picker.pack(side="left", padx=(0, 4), pady=5)
        self.search_entry = ctk.CTkEntry(
            filters, textvariable=self.search_var, placeholder_text="Cari nama, NIK, atau folder...",
            width=125, height=32, font=(FONT_FAMILY, 9)
        )
        self.search_entry.pack(side="left", fill="x", expand=True, padx=4, pady=5)
        self.search_entry.bind("<Return>", lambda _event: self.refresh())
        secondary_button(
            filters, "FILTER", self.apply_date_filters, width=58, height=32, font=(FONT_FAMILY, 9, "bold")
        ).pack(side="left", padx=(0, 4), pady=5)
        secondary_button(
            filters, "RESET", self.clear_filters, width=54, height=32, font=(FONT_FAMILY, 9, "bold")
        ).pack(side="left", padx=(0, 6), pady=5)
        self.review_table = DataTable(review, [
            ("selected", "Pilih", 55),
            ("employee_id", "Employee ID", 90),
            ("nik_created_at", "Tanggal Create NIK", 115),
            ("name", "Nama", 155),
            ("branch", "Cabang", 95),
            ("position", "Jabatan", 120),
            ("complete", "Kelengkapan", 90),
            ("source", "Sumber", 125),
            ("notes", "Catatan", 210),
            ("status", "Status", 115),
        ])
        self.review_table.pack(fill="both", expand=True, padx=7, pady=(0, 7))
        self.review_table.tree.configure(selectmode="extended")
        self.review_table.tree.bind("<Button-1>", self._review_click, add="+")
        self.review_table.tree.bind("<Double-1>", self._open_review, add="+")

    def _build_tabs_legacy(self) -> None:
        PageHeader(
            self,
            "Create Employee ID — Extract & Review",
            "Scan paket kandidat, ekstrak PDF/Excel secara lokal, lalu validasi sebelum proses PeopleSoft.",
            compact=True,
        ).pack(fill="x", padx=SPACING["lg"], pady=(SPACING["md"], SPACING["sm"]))
        self.tabs = ctk.CTkTabview(
            self,
            fg_color=COLORS["background"],
            segmented_button_fg_color=COLORS["surface_alt"],
            segmented_button_selected_color=COLORS["blue"],
            segmented_button_selected_hover_color=COLORS["blue_hover"],
            text_color=COLORS["text"],
        )
        self.tabs.pack(fill="both", expand=True, padx=SPACING["md"], pady=(0, SPACING["md"]))
        scan_tab = self.tabs.add("SCAN PREVIEW")
        review_tab = self.tabs.add("EXTRACT & REVIEW")
        self._build_scan_tab(scan_tab)
        self._build_review_tab(review_tab)

    def _build_scan_tab(self, parent: Any) -> None:
        source = ctk.CTkFrame(parent, fg_color=COLORS["surface"], corner_radius=RADIUS["md"])
        source.pack(fill="x", pady=(SPACING["sm"], SPACING["sm"]))
        ctk.CTkLabel(source, text="ROOT FOLDER", width=100, anchor="w", font=(FONT_FAMILY, 11, "bold")).pack(
            side="left", padx=(SPACING["md"], SPACING["sm"])
        )
        ctk.CTkEntry(source, textvariable=self.root_var, height=38).pack(
            side="left", fill="x", expand=True, pady=SPACING["sm"]
        )
        self.select_button = secondary_button(source, "SELECT ROOT FOLDER", self.choose_root, width=145, height=38)
        self.select_button.pack(side="left", padx=SPACING["sm"], pady=SPACING["sm"])
        self.scan_button = primary_button(source, "SCAN FOLDER", self.scan_folder, width=120, height=38)
        self.scan_button.pack(side="left", padx=(0, SPACING["md"]), pady=SPACING["sm"])

        cards_frame = ctk.CTkFrame(parent, fg_color="transparent")
        cards_frame.pack(fill="x", pady=SPACING["sm"])
        self.cards: dict[str, StatCard] = {}
        for index, (label, accent) in enumerate((
            ("KANDIDAT BARU", COLORS["blue"]),
            ("SUDAH DIPROSES", COLORS["success"]),
            ("FILE BERUBAH", COLORS["orange"]),
            ("PAKET BERMASALAH", COLORS["danger"]),
        )):
            cards_frame.grid_columnconfigure(index, weight=1)
            card = StatCard(cards_frame, label, accent, compact=True)
            card.grid(row=0, column=index, sticky="ew", padx=4)
            self.cards[label] = card

        self.preview_table = DataTable(parent, [
            ("folder", "Candidate Folder", 250),
            ("name", "Nama Kandidat", 180),
            ("pdf", "Jumlah PDF", 85),
            ("excel", "Jumlah Excel", 90),
            ("status", "Status File", 135),
            ("processed", "Last Processed", 145),
            ("action", "Action", 120),
        ])
        self.preview_table.pack(fill="both", expand=True, pady=SPACING["sm"])
        self.preview_table.tree.configure(selectmode="extended")

        actions = ctk.CTkFrame(parent, fg_color="transparent")
        actions.pack(fill="x", pady=(SPACING["sm"], 0))
        self.start_button = primary_button(actions, "START EXTRACTION", self.start_extraction, width=145)
        self.start_button.pack(side="left", padx=(0, SPACING["sm"]))
        self.new_button = secondary_button(
            actions, "PROCESS NEW AND CHANGED ONLY", self.process_new_changed, width=225
        )
        self.new_button.pack(side="left", padx=SPACING["sm"])
        self.force_button = secondary_button(actions, "FORCE REPROCESS", self.force_reprocess, width=145)
        self.force_button.pack(side="left", padx=SPACING["sm"])
        self.scan_reset_button = secondary_button(
            actions,
            "DELETE / RESET",
            self.delete_scan_selected,
            width=135,
            fg_color=COLORS["danger"],
            hover_color="#8F1D14",
        )
        self.scan_reset_button.pack(side="left", padx=SPACING["sm"])
        self.cancel_button = secondary_button(
            actions,
            "CANCEL",
            self.cancel,
            width=100,
            fg_color=COLORS["danger"],
            hover_color="#8F1D14",
            state="disabled",
        )
        self.cancel_button.pack(side="left", padx=SPACING["sm"])
        self.progress = ctk.CTkProgressBar(actions, width=220, progress_color=COLORS["blue"])
        self.progress.set(0)
        self.progress.pack(side="right", padx=SPACING["sm"])
        self.status_label = ctk.CTkLabel(
            actions, text="Siap.", text_color=COLORS["muted"], font=(FONT_FAMILY, 10)
        )
        self.status_label.pack(side="right", padx=SPACING["sm"])

    def _build_review_tab(self, parent: Any) -> None:
        filters = ctk.CTkFrame(parent, fg_color=COLORS["surface"], corner_radius=RADIUS["md"])
        filters.pack(fill="x", pady=(SPACING["sm"], SPACING["sm"]))
        ctk.CTkLabel(filters, text="STATUS", font=(FONT_FAMILY, 10, "bold")).pack(
            side="left", padx=(SPACING["md"], 5)
        )
        self.status_filter = ctk.CTkComboBox(
            filters, values=list(self.STATUSES), variable=self.status_var, command=lambda _value: self.refresh(), width=145
        )
        self.status_filter.pack(side="left", padx=(0, SPACING["sm"]), pady=SPACING["sm"])
        ctk.CTkLabel(filters, text="CABANG", font=(FONT_FAMILY, 10, "bold")).pack(side="left", padx=5)
        self.branch_filter = ctk.CTkComboBox(
            filters, values=["ALL"], variable=self.branch_var, command=lambda _value: self.refresh(), width=145
        )
        self.branch_filter.pack(side="left", padx=(0, SPACING["sm"]), pady=SPACING["sm"])
        self.search_entry = ctk.CTkEntry(
            filters,
            textvariable=self.search_var,
            placeholder_text="Cari nama, NIK KTP, atau folder…",
            width=290,
            height=36,
        )
        self.search_entry.pack(side="left", padx=SPACING["sm"], pady=SPACING["sm"])
        self.search_entry.bind("<Return>", lambda _event: self.refresh())
        secondary_button(filters, "SEARCH", self.refresh, width=90, height=36).pack(
            side="left", padx=(0, SPACING["md"]), pady=SPACING["sm"]
        )
        ctk.CTkLabel(
            filters,
            text="Double-click a row to review details",
            text_color=COLORS["muted"],
            font=(FONT_FAMILY, 10),
        ).pack(side="right", padx=SPACING["md"])

        self.review_table = DataTable(parent, [
            ("selected", "Checkbox", 70),
            ("employee_id", "Employee ID", 90),
            ("name", "Nama", 175),
            ("branch", "Cabang", 110),
            ("position", "Jabatan", 135),
            ("complete", "Kelengkapan", 95),
            ("source", "Sumber", 145),
            ("notes", "Catatan", 250),
            ("status", "Status", 125),
        ])
        self.review_table.pack(fill="both", expand=True)
        self.review_table.tree.configure(selectmode="extended")
        self.review_table.tree.bind("<Button-1>", self._review_click, add="+")
        self.review_table.tree.bind("<Double-1>", self._open_review, add="+")
        review_actions = ctk.CTkFrame(parent, fg_color="transparent")
        review_actions.pack(fill="x", pady=(SPACING["sm"], 0))
        self.review_delete_button = secondary_button(
            review_actions,
            "DELETE SELECTED / RESET FOR RESCAN",
            self.delete_review_selected,
            width=255,
            fg_color=COLORS["danger"],
            hover_color="#8F1D14",
        )
        self.review_delete_button.pack(side="right")

    @staticmethod
    def _parse_filter_date(value: str) -> str:
        return datetime.strptime(value.strip(), "%d/%m/%Y").strftime("%Y-%m-%d")

    @staticmethod
    def _display_created_date(value: Any) -> str:
        text = str(value or "").strip()
        if not text:
            return "—"
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).strftime("%d/%m/%Y")
        except ValueError:
            return text[:10]

    def apply_date_filters(self) -> None:
        try:
            date_from = self._parse_filter_date(self.date_from_var.get()) if self.date_from_var.get().strip() else ""
            date_to = self._parse_filter_date(self.date_to_var.get()) if self.date_to_var.get().strip() else ""
        except ValueError:
            messagebox.showerror("Filter Tanggal", "Gunakan format tanggal DD/MM/YYYY.")
            return
        if date_from and date_to and date_from > date_to:
            messagebox.showerror("Filter Tanggal", "Tanggal Dari tidak boleh melewati tanggal Sampai.")
            return
        self.active_date_from = date_from
        self.active_date_to = date_to
        self.refresh()

    def clear_filters(self) -> None:
        self.status_var.set("ALL")
        self.branch_var.set("ALL")
        self.search_var.set("")
        self.date_from_var.set("")
        self.date_to_var.set("")
        self.active_date_from = ""
        self.active_date_to = ""
        self.refresh()

    def delete_selected(self) -> None:
        if self.review_table.tree.selection():
            self.delete_review_selected()
        elif self.preview_table.tree.selection():
            self.delete_scan_selected()
        else:
            messagebox.showinfo(
                "Delete / Reset",
                "Pilih kandidat pada tabel Extract & Review atau Scan Activity terlebih dahulu.",
            )

    def choose_root(self) -> None:
        selected = filedialog.askdirectory(title="Pilih root folder Request NIK")
        if selected:
            self.root_var.set(selected)

    def open_manage_hires(self) -> None:
        if self.runner.running:
            messagebox.showinfo("Create NIK", "Tunggu ekstraksi selesai sebelum membuka Manage Hires.")
            return
        if self.hires_dialog and self.hires_dialog.winfo_exists():
            self.hires_dialog.lift()
            return
        from psa_automation.ui.hires_dialog import ManageHiresDialog
        self.hires_dialog = ManageHiresDialog(self, self.settings_service)

    def scan_folder(self) -> None:
        root = Path(self.root_var.get().strip())
        if not root.is_dir():
            messagebox.showerror("Scan Folder", "Pilih root folder yang tersedia.")
            return
        if self.runner.running:
            return
        self.task_kind = "scan"
        self._set_busy(True)
        self.progress.set(0)
        self.runner.start(lambda progress, cancel: self.service.scan(root))

    def _start(self, packages: list[CandidatePackage], mode: str) -> None:
        if not self.scan_result:
            messagebox.showwarning("Start Extraction", "Jalankan Scan Folder terlebih dahulu.")
            return
        if not packages:
            messagebox.showinfo("Start Extraction", "Tidak ada kandidat yang sesuai untuk diproses.")
            return
        self.pending_packages = packages
        self.task_kind = "extract"
        self._set_busy(True)
        self.progress.set(0)
        self.runner.start(
            lambda progress, cancel: self.service.process(
                self.scan_result, packages, mode, progress, cancel
            )
        )

    def start_extraction(self) -> None:
        if self.scan_result:
            self._start(
                [item for item in self.scan_result.candidates if item.status != "ALREADY PROCESSED"],
                "STANDARD",
            )

    def process_new_changed(self) -> None:
        if self.scan_result:
            self._start(
                [item for item in self.scan_result.candidates if item.status in {"NEW", "CHANGED"}],
                "NEW_CHANGED_ONLY",
            )

    def force_reprocess(self) -> None:
        selected = self.preview_table.tree.selection()
        packages = [self.preview_packages[iid] for iid in selected if iid in self.preview_packages]
        if not packages:
            messagebox.showinfo("Force Reprocess", "Pilih satu atau beberapa baris pada Scan Preview.")
            return
        self._start(packages, "FORCE")

    def delete_scan_selected(self) -> None:
        selected = self.preview_table.tree.selection()
        packages = [self.preview_packages[iid] for iid in selected if iid in self.preview_packages]
        if not packages:
            messagebox.showinfo("Delete / Reset", "Pilih kandidat pada Scan Preview terlebih dahulu.")
            return
        if not messagebox.askyesno(
            "Delete / Reset",
            f"Hapus riwayat ekstraksi untuk {len(packages)} kandidat?\n\n"
            "PDF dan Excel asli tidak akan dihapus. Kandidat akan muncul sebagai NEW setelah scan ulang.",
        ):
            return
        try:
            deleted = self.database.reset_packages(packages)
        except ValueError as exc:
            messagebox.showerror("Delete / Reset", str(exc))
            return
        messagebox.showinfo(
            "Delete / Reset",
            f"{deleted} record kandidat dihapus. File sumber tetap aman.",
        )
        self.scan_folder()

    def delete_review_selected(self) -> None:
        selected = self.review_table.tree.selection()
        candidate_ids = [
            int(self.review_rows[iid]["id"])
            for iid in selected
            if iid in self.review_rows
        ]
        if not candidate_ids:
            messagebox.showinfo("Delete Review", "Pilih satu atau beberapa baris review terlebih dahulu.")
            return
        if not messagebox.askyesno(
            "Delete Review",
            f"Hapus seluruh riwayat review/ekstraksi untuk {len(candidate_ids)} kandidat?\n\n"
            "PDF dan Excel asli tidak akan dihapus. Setelah itu kandidat dapat di-scan dan diproses ulang.",
        ):
            return
        try:
            deleted = self.database.reset_candidate_history(candidate_ids)
        except ValueError as exc:
            messagebox.showerror("Delete Review", str(exc))
            return
        self.checked_ids.difference_update(candidate_ids)
        self.refresh()
        messagebox.showinfo(
            "Delete Review",
            f"{deleted} record kandidat dihapus. File sumber tetap aman.",
        )
        if Path(self.root_var.get().strip()).is_dir():
            self.scan_folder()

    def cancel(self) -> None:
        if self.runner.running:
            self.runner.token.cancel()
            self.activity_label.configure(text="Membatalkan di titik aman…")
            self.status_label.configure(text="Membatalkan di titik aman…")

    def poll_events(self) -> None:
        while not self.runner.events.empty():
            event: TaskEvent = self.runner.events.get_nowait()
            if event.kind == "progress":
                self.progress.set(event.payload[0] / 100)
                self.status_label.configure(text=event.payload[1])
            elif event.kind == "success":
                self._set_busy(False)
                if self.task_kind == "scan":
                    self.scan_result = event.payload
                    self._show_scan(event.payload)
                else:
                    summary = event.payload
                    self.status_label.configure(
                        text=f"Selesai: {summary.processed} kandidat, {summary.errors} error."
                    )
                    self.refresh()
                    messagebox.showinfo(
                        "Extraction Complete",
                        f"Diproses: {summary.processed}\n"
                        f"Siap dibuat: {summary.ready}\n"
                        f"Perlu review: {summary.review}\n"
                        f"Terblokir: {summary.blocked}\n"
                        f"Error: {summary.errors}\n\n"
                        f"Log: {summary.report_path}",
                    )
                    self.on_changed()
            elif event.kind == "error":
                self._set_busy(False)
                self.activity_label.configure(text="Proses gagal.")
                self.status_label.configure(text="Proses gagal.")
                messagebox.showerror("Create Employee ID", str(event.payload[0]))
        self.after(120, self.poll_events)

    def _show_scan(self, result: ScanSummary) -> None:
        self.preview_table.tree.delete(*self.preview_table.tree.get_children())
        self.preview_packages.clear()
        for index, package in enumerate(result.candidates):
            iid = f"candidate-{index}"
            self.preview_table.tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    package.name,
                    f"{package.pdf_count}/{package.excel_count}",
                    package.status,
                ),
                tags=("even" if index % 2 == 0 else "odd",),
            )
            self.preview_packages[iid] = package
        self.preview_table.tree.tag_configure("even", background=COLORS["surface"])
        self.preview_table.tree.tag_configure("odd", background=COLORS["surface_alt"])
        self.cards["KANDIDAT BARU"].set(result.new_count)
        self.cards["SUDAH DIPROSES"].set(result.processed_count)
        self.cards["FILE BERUBAH"].set(result.changed_count)
        self.cards["PAKET BERMASALAH"].set(result.issue_count)
        self.status_label.configure(text=f"Scan selesai: {len(result.candidates)} kandidat ditemukan.")

    def refresh(self) -> None:
        branches = ["ALL", *self.database.branches()]
        self.branch_filter.configure(values=branches)
        if self.branch_var.get() not in branches:
            self.branch_var.set("ALL")
        rows = self.database.list_candidates(
            status="" if self.status_var.get() == "ALL" else self.status_var.get(),
            branch="" if self.branch_var.get() == "ALL" else self.branch_var.get(),
            search=self.search_var.get().strip(),
            date_from=self.active_date_from,
            date_to=self.active_date_to,
        )
        tree = self.review_table.tree
        tree.delete(*tree.get_children())
        self.review_rows.clear()
        for status, color in STATUS_COLORS.items():
            tree.tag_configure(status, background=color, foreground=COLORS["text"])
        for row in rows:
            candidate_id = int(row["id"])
            iid = f"review-{candidate_id}"
            eligible = candidate_can_be_selected(row)
            checked = candidate_id in self.checked_ids and eligible
            if not eligible:
                self.checked_ids.discard(candidate_id)
            tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    "[x]" if checked else "[ ]" if eligible else "—",
                    row["employee_id"] or "—",
                    self._display_created_date(row.get("nik_created_at")),
                    row["display_name"],
                    row["branch"] or "—",
                    row["position"] or "—",
                    f"{float(row['completeness']):.0f}%",
                    row["source_summary"] or "—",
                    row["notes"] or "—",
                    row["status"],
                ),
                tags=(row["status"],),
            )
            self.review_rows[iid] = row

    def _review_click(self, event: tk.Event) -> None:
        tree = self.review_table.tree
        iid = tree.identify_row(event.y)
        column = tree.identify_column(event.x)
        if not iid or column != "#1" or iid not in self.review_rows:
            return
        row = self.review_rows[iid]
        if not candidate_can_be_selected(row):
            return
        candidate_id = int(row["id"])
        if candidate_id in self.checked_ids:
            self.checked_ids.remove(candidate_id)
        else:
            self.checked_ids.add(candidate_id)
        tree.set(iid, "selected", "[x]" if candidate_id in self.checked_ids else "[ ]")

    def _open_review(self, event: tk.Event) -> None:
        iid = self.review_table.tree.identify_row(event.y)
        row = self.review_rows.get(iid)
        if not row:
            return
        try:
            ReviewDetailDialog(self, self.service, int(row["id"]), self.refresh)
        except Exception as exc:
            messagebox.showerror("Review Detail", str(exc))

    def _set_busy(self, busy: bool) -> None:
        if busy:
            self.activity_progress.configure(mode="indeterminate")
            self.activity_progress.start()
            self.activity_label.configure(
                text="Memindai folder…" if self.task_kind == "scan" else "Ekstraksi sedang berjalan…"
            )
        else:
            self.activity_progress.stop()
            self.activity_progress.configure(mode="determinate")
            self.activity_progress.set(0)
            self.activity_label.configure(
                text="Proses dibatalkan." if self.runner.token.cancelled else "Proses selesai."
            )
        state = "disabled" if busy else "normal"
        for button in (
            self.select_button,
            self.scan_button,
            self.start_button,
            self.new_button,
            self.force_button,
            self.delete_button,
        ):
            button.configure(state=state)
        self.cancel_button.configure(state="normal" if busy else "disabled")
        if not busy and self.status_label.cget("text") not in {"Proses gagal."}:
            self.progress.set(0)

    def shutdown(self) -> None:
        if self.hires_dialog and self.hires_dialog.winfo_exists():
            self.hires_dialog.session.stop()
        self.activity_progress.stop()
        self.runner.token.cancel()
