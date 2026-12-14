from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

import customtkinter as ctk
from PIL import Image, ImageOps, ImageTk
from tkinter import messagebox, ttk

from psa_automation.database import Database
from psa_automation.id_card.label_print import LABEL_PRESETS, LabelPrintService

from ..theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from ..widgets import PageHeader, primary_button, secondary_button


class LabelPrintDialog(ctk.CTkToplevel):
    def __init__(self, parent: Any, database: Database, workspace_root: Path, batch_id: int | None = None) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.service = LabelPrintService(database, workspace_root)
        self.workspace_root = Path(workspace_root).resolve()
        self.batches = self.service.batches()
        self.batch_map: dict[str, dict[str, Any]] = {}
        self.groups: list[Any] = []
        self.review_rows: list[dict[str, Any]] = []
        self.selected_branches: set[str] = set()
        self.position_buttons: list[ctk.CTkButton] = []
        self.preview_image: ImageTk.PhotoImage | None = None
        self.layout = None
        self.batch_var = ctk.StringVar()
        self.preset_var = ctk.StringVar(value="Tom & Jerry 103")
        self.search_var = ctk.StringVar()
        self.up_var = ctk.StringVar(value="AH")
        self.hal_var = ctk.StringVar(value="ID CARD")
        self.printer_var = ctk.StringVar(value="Default Printer")
        self.offset_x_var = ctk.StringVar(value="0.0")
        self.offset_y_var = ctk.StringVar(value="0.0")
        self.start_position_var = ctk.IntVar(value=0)
        self.summary_var = ctk.StringVar(value="0 cabang | 0 karyawan | 0 label | 0 lembar")
        self.status_var = ctk.StringVar(value="Pilih batch produksi.")
        self.title("Print Label - IDCraft Studio")
        self.geometry("1100x680")
        self.minsize(1000, 600)
        self.transient(parent)
        self.grab_set()
        self._build()
        self._load_batches(batch_id)

    def _build(self) -> None:
        PageHeader(self, "PRINT LABEL", "Cetak label cabang dari snapshot batch produksi.", compact=True).pack(fill="x", padx=SPACING["md"], pady=(SPACING["sm"], 4))
        top = ctk.CTkFrame(self, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        top.pack(fill="x", padx=SPACING["md"], pady=(0, 6))
        top.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(top, text="PRODUCTION BATCH", text_color=COLORS["muted"], font=(FONT_FAMILY, 8, "bold")).grid(row=0, column=0, padx=(10, 5), pady=7, sticky="w")
        self.batch_menu = ctk.CTkOptionMenu(top, variable=self.batch_var, values=["Belum ada batch"], command=lambda _value: self._load_selected_batch())
        self.batch_menu.grid(row=0, column=1, padx=5, pady=7, sticky="ew")
        ctk.CTkLabel(top, text="PRESET", text_color=COLORS["muted"], font=(FONT_FAMILY, 8, "bold")).grid(row=0, column=2, padx=(10, 5), pady=7)
        ctk.CTkOptionMenu(top, variable=self.preset_var, values=list(LABEL_PRESETS), command=lambda _value: self._preset_changed()).grid(row=0, column=3, padx=(0, 10), pady=7)
        ctk.CTkLabel(top, text="UP", text_color=COLORS["muted"], font=(FONT_FAMILY, 8, "bold")).grid(row=1, column=0, padx=(10, 5), pady=7)
        ctk.CTkEntry(top, textvariable=self.up_var, width=110).grid(row=1, column=1, padx=5, pady=7, sticky="w")
        ctk.CTkLabel(top, text="HAL", text_color=COLORS["muted"], font=(FONT_FAMILY, 8, "bold")).grid(row=1, column=2, padx=(10, 5), pady=7)
        ctk.CTkEntry(top, textvariable=self.hal_var, width=180).grid(row=1, column=3, padx=(0, 10), pady=7, sticky="w")
        for variable in (self.up_var, self.hal_var):
            variable.trace_add("write", lambda *_args: self.refresh_preview())

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=SPACING["md"], pady=(0, 6))
        body.grid_columnconfigure(0, weight=3)
        body.grid_columnconfigure(1, weight=2)
        body.grid_rowconfigure(1, weight=1)
        filter_bar = ctk.CTkFrame(body, fg_color="transparent")
        filter_bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        ctk.CTkEntry(filter_bar, textvariable=self.search_var, placeholder_text="Cari cabang...", width=220, height=28).pack(side="left")
        self.search_var.trace_add("write", lambda *_args: self._refresh_branch_table())
        secondary_button(filter_bar, "SELECT ALL", self.select_all, width=90, height=28).pack(side="left", padx=5)
        secondary_button(filter_bar, "DESELECT ALL", self.deselect_all, width=105, height=28).pack(side="left")
        ctk.CTkLabel(filter_bar, textvariable=self.status_var, text_color=COLORS["muted"], anchor="w").pack(side="left", padx=12)

        left = ctk.CTkFrame(body, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        left.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        self.branch_tree = ttk.Treeview(left, columns=("selected", "branch", "employees", "names", "labels"), show="headings", selectmode="extended")
        for key, title, width in (("selected", "", 34), ("branch", "CABANG", 150), ("employees", "KARYAWAN", 78), ("names", "NAMA DEPAN", 270), ("labels", "LABEL", 60)):
            self.branch_tree.heading(key, text=title)
            self.branch_tree.column(key, width=width, anchor="w")
        branch_scroll = ttk.Scrollbar(left, orient="vertical", command=self.branch_tree.yview)
        self.branch_tree.configure(yscrollcommand=branch_scroll.set)
        self.branch_tree.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        branch_scroll.pack(side="right", fill="y", padx=(0, 6), pady=6)
        self.branch_tree.bind("<Button-1>", self._branch_click)

        right = ctk.CTkFrame(body, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        right.grid(row=1, column=1, sticky="nsew", padx=(6, 0))
        right.grid_rowconfigure(0, weight=1)
        right.grid_columnconfigure(0, weight=1)
        self.preview_label = ctk.CTkLabel(right, text="Preview label", fg_color=COLORS["surface_alt"], corner_radius=RADIUS["sm"])
        self.preview_label.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)

        settings = ctk.CTkFrame(right, fg_color="transparent")
        settings.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))
        settings.grid_columnconfigure(1, weight=1)
        for row, label, variable in ((0, "PRINTER", self.printer_var), (1, "OFFSET X (mm)", self.offset_x_var), (2, "OFFSET Y (mm)", self.offset_y_var)):
            ctk.CTkLabel(settings, text=label, text_color=COLORS["muted"], font=(FONT_FAMILY, 8, "bold")).grid(row=row, column=0, padx=(0, 6), pady=3, sticky="w")
            ctk.CTkEntry(settings, textvariable=variable, height=25).grid(row=row, column=1, pady=3, sticky="ew")
        ctk.CTkLabel(settings, text="START POSITION", text_color=COLORS["muted"], font=(FONT_FAMILY, 8, "bold")).grid(row=3, column=0, padx=(0, 6), pady=(5, 2), sticky="nw")
        self.position_frame = ctk.CTkFrame(settings, fg_color="transparent")
        self.position_frame.grid(row=3, column=1, sticky="ew", pady=(5, 2))
        for variable in (self.offset_x_var, self.offset_y_var, self.printer_var):
            variable.trace_add("write", lambda *_args: self.refresh_preview())
        self.position_frame.bind("<Configure>", lambda _event: self._build_position_grid())

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=SPACING["md"], pady=(0, SPACING["md"]))
        ctk.CTkLabel(footer, textvariable=self.summary_var, text_color=COLORS["navy"], font=(FONT_FAMILY, 10, "bold")).pack(side="left")
        secondary_button(footer, "RESET CALIBRATION", self.reset_calibration, width=140, height=30).pack(side="right", padx=4)
        secondary_button(footer, "TEST PRINT", self.test_print, width=90, height=30).pack(side="right", padx=4)
        secondary_button(footer, "PRINT", self.print_labels, width=80, height=30).pack(side="right", padx=4)
        primary_button(footer, "EXPORT PDF", self.export_pdf, width=105, height=30).pack(side="right", padx=4)

    def _load_batches(self, batch_id: int | None) -> None:
        self.batch_map.clear()
        labels = []
        selected_label = ""
        for batch in self.batches:
            label = f"{batch['production_id']} | {batch['template_name']} | {batch['production_datetime']}"
            self.batch_map[label] = batch
            labels.append(label)
            if batch_id is not None and int(batch["id"]) == int(batch_id):
                selected_label = label
        self.batch_menu.configure(values=labels or ["Belum ada batch"])
        self.batch_var.set(selected_label or (labels[0] if labels else "Belum ada batch"))
        self._load_selected_batch()

    def _load_selected_batch(self) -> None:
        batch = self.batch_map.get(self.batch_var.get())
        if not batch:
            self.groups, self.review_rows = [], []
            self.selected_branches.clear()
        else:
            self.groups, self.review_rows = self.service.groups_for_batch(int(batch["id"]))
            self.selected_branches = {group.key for group in self.groups}
        self._refresh_branch_table()
        self._build_position_grid()
        self.refresh_preview()

    def _preset_changed(self) -> None:
        self._load_calibration()
        self._build_position_grid()
        self._refresh_branch_table()
        self.refresh_preview()

    def _refresh_branch_table(self) -> None:
        query = self.search_var.get().strip().casefold()
        for item in self.branch_tree.get_children():
            self.branch_tree.delete(item)
        preset = LABEL_PRESETS[self.preset_var.get()]
        for index, group in enumerate(self.groups):
            if query and query not in group.branch_name.casefold():
                continue
            names = [employee.first_name for employee in group.employees]
            label_count = len(self.service._pack_names(names, preset))
            iid = f"branch:{index}"
            self.branch_tree.insert("", "end", iid=iid, values=("[x]" if group.key in self.selected_branches else "[ ]", group.branch_name, len(group.employees), ", ".join(names), label_count))
        self.status_var.set(f"Review: {len(self.review_rows)} data" if self.review_rows else "Data siap dicetak")

    def _branch_click(self, event: Any) -> None:
        if self.branch_tree.identify_region(event.x, event.y) != "cell":
            return
        iid = self.branch_tree.identify_row(event.y)
        if not iid or self.branch_tree.identify_column(event.x) != "#1":
            return
        index = int(iid.split(":", 1)[1])
        key = self.groups[index].key
        if key in self.selected_branches:
            self.selected_branches.remove(key)
        else:
            self.selected_branches.add(key)
        self._refresh_branch_table()
        self.refresh_preview()

    def select_all(self) -> None:
        self.selected_branches = {group.key for group in self.groups}
        self._refresh_branch_table()
        self.refresh_preview()

    def deselect_all(self) -> None:
        self.selected_branches.clear()
        self._refresh_branch_table()
        self.refresh_preview()

    def _build_position_grid(self) -> None:
        if not hasattr(self, "position_frame"):
            return
        for child in self.position_frame.winfo_children():
            child.destroy()
        self.position_buttons.clear()
        preset = LABEL_PRESETS[self.preset_var.get()]
        for index in range(preset.capacity):
            button = ctk.CTkButton(self.position_frame, text=str(index + 1), width=28, height=24, fg_color=COLORS["blue"] if index == self.start_position_var.get() else COLORS["surface_alt"], text_color=COLORS["text"], hover_color=COLORS["blue_soft"], command=lambda value=index: self._set_start_position(value))
            button.grid(row=index // preset.columns, column=index % preset.columns, padx=2, pady=2)
            self.position_buttons.append(button)

    def _set_start_position(self, value: int) -> None:
        self.start_position_var.set(value)
        self._build_position_grid()
        self.refresh_preview()

    def _load_calibration(self) -> None:
        x, y = self.service.calibration.get(self.preset_var.get(), self.printer_var.get())
        self.offset_x_var.set(f"{x:.1f}")
        self.offset_y_var.set(f"{y:.1f}")

    def _numbers(self) -> tuple[float, float]:
        try:
            x, y = round(float(self.offset_x_var.get()), 1), round(float(self.offset_y_var.get()), 1)
        except ValueError as exc:
            raise ValueError("Offset X/Y harus berupa angka mm.") from exc
        return x, y

    def _current_layout(self):
        batch = self.batch_map.get(self.batch_var.get())
        if not batch:
            raise ValueError("Pilih batch produksi terlebih dahulu.")
        offset_x, offset_y = self._numbers()
        return int(batch["id"]), self.service.build_layout(
            int(batch["id"]),
            preset_name=self.preset_var.get(),
            selected_branches=self.selected_branches,
            up_text=self.up_var.get(),
            hal_text=self.hal_var.get(),
            offset_x_mm=offset_x,
            offset_y_mm=offset_y,
            start_position=self.start_position_var.get(),
        )

    def refresh_preview(self) -> None:
        try:
            _batch_id, layout = self._current_layout()
            self.layout = layout
            self.summary_var.set(f"{layout.selected_branch_count} cabang | {layout.selected_employee_count} karyawan | {layout.label_count} label | {layout.sheet_count} lembar" + (f" | Review {len(layout.review_rows)}" if layout.review_rows else ""))
            png = self.service.preview_png(layout)
            with Image.open(io.BytesIO(png)) as image:
                preview = ImageOps.contain(image.convert("RGB"), (520, 285))
            self.preview_image = ImageTk.PhotoImage(preview)
            self.preview_label.configure(image=self.preview_image, text="")
        except (ValueError, KeyError, OSError) as exc:
            self.layout = None
            self.summary_var.set("Belum ada layout label")
            self.preview_label.configure(image=None, text=str(exc))

    def _output_path(self, suffix: str = "") -> Path:
        batch = self.batch_map[self.batch_var.get()]
        safe_preset = re.sub(r"[^A-Za-z0-9_-]+", "_", self.preset_var.get()).strip("_")
        return self.workspace_root / "output" / "labels" / f"{batch['production_id']}_{safe_preset}{suffix}.pdf"

    def export_pdf(self) -> None:
        try:
            batch_id, layout = self._current_layout()
            if not layout.placements:
                raise ValueError("Pilih minimal satu cabang.")
            self.service.calibration.save(self.preset_var.get(), self.printer_var.get(), layout.offset_x_mm, layout.offset_y_mm)
            path = self.service.export_pdf(batch_id, layout, self._output_path(), printer_name=self.printer_var.get())
            messagebox.showinfo("Print Label", f"PDF label berhasil dibuat:\n{path}", parent=self)
        except Exception as exc:
            messagebox.showerror("Print Label", str(exc), parent=self)

    def print_labels(self) -> None:
        try:
            batch_id, layout = self._current_layout()
            if not layout.placements:
                raise ValueError("Pilih minimal satu cabang.")
            self.service.calibration.save(self.preset_var.get(), self.printer_var.get(), layout.offset_x_mm, layout.offset_y_mm)
            path = self.service.export_pdf(batch_id, layout, self._output_path(), printer_name=self.printer_var.get())
            self.service.print_pdf(path, self.printer_var.get())
        except Exception as exc:
            messagebox.showerror("Print Label", str(exc), parent=self)

    def test_print(self) -> None:
        try:
            _batch_id, layout = self._current_layout()
            path = self.service.test_print_pdf(layout, self._output_path("_TEST"))
            messagebox.showinfo("Test Print", f"Test print berhasil dibuat:\n{path}", parent=self)
        except Exception as exc:
            messagebox.showerror("Test Print", str(exc), parent=self)

    def reset_calibration(self) -> None:
        self.service.calibration.reset(self.preset_var.get(), self.printer_var.get())
        self.offset_x_var.set("0.0")
        self.offset_y_var.set("0.0")
        self.refresh_preview()
