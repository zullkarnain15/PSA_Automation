from __future__ import annotations

import json
import queue
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

import customtkinter as ctk
import pymupdf as fitz
import tkinter as tk
from PIL import Image, ImageOps, ImageTk
from tkinter import filedialog, messagebox, ttk

from psa_automation.database import Database
from psa_automation.id_card import (
    DEFAULT_CARD_HEIGHT_MM,
    DEFAULT_CARD_WIDTH_MM,
    DEFAULT_ID_CARD_TEMPLATE,
    EmployeeMasterRecord,
    EmployeeMasterRepository,
    ProductionHistoryRepository,
    TemplateRecord,
    TemplateRenderer,
    TemplateRepository,
)
from psa_automation.id_card.production_history import file_sha256
from .id_card_label_print import LabelPrintDialog
from psa_automation.workers import TaskRunner

from ..theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from ..widgets import PageHeader, primary_button, secondary_button


def _copy_element(element: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(element))


class TemplateSizeDialog(ctk.CTkToplevel):
    def __init__(self, parent: Any, name: str, on_apply: Callable[[str, float, float, str], None]) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.name, self.on_apply = name, on_apply
        self.title("Template Size")
        self.geometry("330x250")
        self.transient(parent)
        self.grab_set()
        ctk.CTkLabel(self, text="NEW TEMPLATE SIZE", font=(FONT_FAMILY, 12, "bold"), text_color=COLORS["navy"]).pack(pady=(16, 8))
        form = ctk.CTkFrame(self, fg_color="transparent")
        form.pack(fill="x", padx=20)
        self.width_var = ctk.StringVar(value=f"{DEFAULT_CARD_WIDTH_MM:g}")
        self.height_var = ctk.StringVar(value=f"{DEFAULT_CARD_HEIGHT_MM:g}")
        self.orientation_var = ctk.StringVar(value="landscape")
        for row, label, variable in ((0, "WIDTH (mm)", self.width_var), (1, "HEIGHT (mm)", self.height_var)):
            ctk.CTkLabel(form, text=label, text_color=COLORS["muted"]).grid(row=row, column=0, sticky="w", pady=5)
            ctk.CTkEntry(form, textvariable=variable, width=120).grid(row=row, column=1, sticky="e", pady=5)
        ctk.CTkLabel(form, text="ORIENTATION", text_color=COLORS["muted"]).grid(row=2, column=0, sticky="w", pady=5)
        ctk.CTkOptionMenu(form, variable=self.orientation_var, values=["landscape", "portrait"], width=120).grid(row=2, column=1, sticky="e", pady=5)
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x", padx=20, pady=14)
        secondary_button(actions, "CANCEL", self.destroy, width=90, height=30).pack(side="right")
        primary_button(actions, "CREATE", self.apply, width=90, height=30).pack(side="right", padx=5)

    def apply(self) -> None:
        try:
            width, height = float(self.width_var.get()), float(self.height_var.get())
            if width <= 0 or height <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Template Size", "Ukuran harus berupa angka lebih besar dari nol.", parent=self)
            return
        self.on_apply(self.name, width, height, self.orientation_var.get())
        self.destroy()


class TemplateManagerTab(ctk.CTkFrame):
    def __init__(self, parent: Any, database: Database, workspace_root: Path) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.repository = TemplateRepository(database, workspace_root)
        self.master_repository = EmployeeMasterRepository(database)
        self.renderer = TemplateRenderer()
        self.templates: list[TemplateRecord] = []
        self.selected_id: int | None = None
        self.thumbnail_images: list[ctk.CTkImage] = []
        self._build()
        self.refresh()

    def _build(self) -> None:
        PageHeader(
            self,
            "TEMPLATE MANAGER",
            "Kelola desain ID card dan buka Creative Canvas untuk mengatur elemen.",
            compact=True,
        ).pack(fill="x", padx=SPACING["md"], pady=(SPACING["sm"], 4))
        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=SPACING["md"], pady=(0, 5))
        primary_button(toolbar, "NEW TEMPLATE", self.create_blank, width=120, height=30).pack(side="left")
        secondary_button(toolbar, "IMPORT DESIGN", self.import_template, width=120, height=30).pack(side="left", padx=5)
        secondary_button(toolbar, "REFRESH", self.refresh, width=85, height=30).pack(side="left")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=SPACING["md"], pady=(0, SPACING["md"]))
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=2)
        body.grid_rowconfigure(0, weight=1)

        gallery_frame = ctk.CTkFrame(
            body, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"],
        )
        gallery_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        ctk.CTkLabel(gallery_frame, text="TEMPLATE LIBRARY", font=(FONT_FAMILY, 10, "bold"), text_color=COLORS["muted"]).pack(anchor="w", padx=10, pady=(8, 2))
        self.gallery = ctk.CTkScrollableFrame(gallery_frame, fg_color="transparent")
        self.gallery.pack(fill="both", expand=True, padx=5, pady=5)

        self.details = ctk.CTkFrame(
            body, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"],
        )
        self.details.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        self.details.grid_columnconfigure(0, weight=1)
        self.details.grid_rowconfigure(2, weight=1)
        self.details_title = ctk.CTkLabel(self.details, text="Pilih template", font=(FONT_FAMILY, 16, "bold"), text_color=COLORS["navy"])
        self.details_title.grid(row=0, column=0, sticky="w", padx=14, pady=(14, 2))
        self.details_meta = ctk.CTkLabel(self.details, text="", text_color=COLORS["muted"], justify="left", anchor="w")
        self.details_meta.grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        self.details_preview = ctk.CTkLabel(self.details, text="Pilih template dari library", fg_color=COLORS["surface_alt"], corner_radius=RADIUS["md"])
        self.details_preview.grid(row=2, column=0, sticky="nsew", padx=14, pady=8)
        actions = ctk.CTkFrame(self.details, fg_color="transparent")
        actions.grid(row=3, column=0, sticky="ew", padx=14, pady=(4, 14))
        self.edit_button = primary_button(actions, "OPEN CANVAS", self.open_canvas, width=120, height=30, state="disabled")
        self.edit_button.pack(side="left")
        self.default_button = secondary_button(actions, "SET DEFAULT", self.set_default, width=105, height=30, state="disabled")
        self.default_button.pack(side="left", padx=5)
        self.duplicate_button = secondary_button(actions, "DUPLICATE", self.duplicate, width=92, height=30, state="disabled")
        self.duplicate_button.pack(side="left")
        self.rename_button = secondary_button(actions, "RENAME", self.rename, width=80, height=30, state="disabled")
        self.rename_button.pack(side="left", padx=5)
        self.delete_button = secondary_button(actions, "DELETE", self.delete, width=75, height=30, state="disabled", fg_color=COLORS["danger"])
        self.delete_button.pack(side="right")

    def _select(self, template_id: int) -> None:
        self.selected_id = template_id
        template = self.repository.get(template_id)
        self.details_title.configure(text=f"{template.name}{'  • DEFAULT' if template.is_default else ''}")
        self.details_meta.configure(text=f"{template.orientation.upper()}  •  {template.width_mm:.2f} × {template.height_mm:.2f} mm  •  {len(template.front_elements)} front / {len(template.back_elements)} back elements")
        if template.thumbnail_path and template.thumbnail_path.is_file():
            with Image.open(template.thumbnail_path) as image:
                preview = ImageOps.contain(image.convert("RGB"), (420, 360))
            image = ctk.CTkImage(preview, size=preview.size)
            self.thumbnail_images.append(image)
            self.details_preview.configure(text="", image=image)
        else:
            self.details_preview.configure(text="Blank canvas", image=None)
        for button in (self.edit_button, self.default_button, self.duplicate_button, self.rename_button, self.delete_button):
            button.configure(state="normal")
        self.default_button.configure(state="disabled" if template.is_default else "normal")

    def refresh(self) -> None:
        try:
            if not self.templates and DEFAULT_ID_CARD_TEMPLATE.is_file():
                self.repository.ensure_seed_template(DEFAULT_ID_CARD_TEMPLATE)
            self.templates = self.repository.list()
        except Exception as exc:
            messagebox.showerror("Template Manager", str(exc), parent=self)
            return
        for child in self.gallery.winfo_children():
            child.destroy()
        self.thumbnail_images.clear()
        for template in self.templates:
            card = ctk.CTkFrame(self.gallery, fg_color=COLORS["surface_alt"], corner_radius=RADIUS["sm"])
            card.pack(fill="x", pady=4)
            thumbnail = None
            if template.thumbnail_path and template.thumbnail_path.is_file():
                with Image.open(template.thumbnail_path) as image:
                    preview = ImageOps.contain(image.convert("RGB"), (150, 95))
                thumbnail = ctk.CTkImage(preview, size=preview.size)
                self.thumbnail_images.append(thumbnail)
            button = ctk.CTkButton(
                card,
                text=f"{template.name}{'  • default' if template.is_default else ''}",
                image=thumbnail,
                compound="top",
                anchor="center",
                fg_color="transparent",
                hover_color=COLORS["blue_soft"],
                text_color=COLORS["text"],
                command=lambda item=template.id: self._select(item),
            )
            button.pack(fill="x", padx=5, pady=5)
        if self.selected_id and any(item.id == self.selected_id for item in self.templates):
            self._select(self.selected_id)
        elif self.templates:
            self._select(self.templates[0].id)

    def _selected(self) -> TemplateRecord | None:
        return self.repository.get(self.selected_id) if self.selected_id else None

    def create_blank(self) -> None:
        name = ctk.CTkInputDialog(text="Nama template baru:", title="New Template").get_input()
        if not name:
            return
        TemplateSizeDialog(self, name, self._create_blank_with_size)

    def _create_blank_with_size(self, name: str, width: float, height: float, orientation: str) -> None:
        try:
            template = self.repository.create_blank(name, width, height, orientation)
            self.selected_id = template.id
            self.refresh()
            self.open_canvas()
        except Exception as exc:
            messagebox.showerror("New Template", str(exc), parent=self)

    def import_template(self) -> None:
        selected = filedialog.askopenfilename(
            parent=self, title="Import background design", filetypes=[("Design", "*.pdf *.png *.jpg *.jpeg")],
        )
        if not selected:
            return
        name = ctk.CTkInputDialog(text="Nama template:", title="Import Design").get_input() or Path(selected).stem
        try:
            template = self.repository.import_template(Path(selected), name)
            self.selected_id = template.id
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Import Design", str(exc), parent=self)

    def open_canvas(self) -> None:
        template = self._selected()
        if template:
            CanvasEditorDialog(self, self.repository, self.master_repository, self.renderer, template)

    def set_default(self) -> None:
        template = self._selected()
        if template:
            self.repository.set_default(template.id)
            self.refresh()

    def duplicate(self) -> None:
        template = self._selected()
        if not template:
            return
        name = ctk.CTkInputDialog(text="Nama salinan:", title="Duplicate Template").get_input()
        if name:
            self.selected_id = self.repository.duplicate(template.id, name).id
            self.refresh()

    def rename(self) -> None:
        template = self._selected()
        if not template:
            return
        name = ctk.CTkInputDialog(text="Nama template baru:", title="Rename Template").get_input()
        if name:
            self.repository.rename(template.id, name)
            self.refresh()

    def delete(self) -> None:
        template = self._selected()
        if not template:
            return
        if messagebox.askyesno("Delete Template", f'Hapus template "{template.name}"?', parent=self):
            self.repository.delete(template.id)
            self.selected_id = None
            self.refresh()


class TemplateOutputTab(ctk.CTkFrame):
    def __init__(self, parent: Any, database: Database, workspace_root: Path, records_provider: Callable[[], list[Any]], selected_ids_provider: Callable[[], set[int]], status_callback: Callable[[str], None] | None = None) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.database = database
        self.repository = TemplateRepository(database, workspace_root)
        self.master_repository = EmployeeMasterRepository(database)
        self.production_history = ProductionHistoryRepository(database, workspace_root)
        self.production_history.recover_interrupted()
        self.renderer = TemplateRenderer()
        self.workspace_root = Path(workspace_root).resolve()
        self.records_provider = records_provider
        self.selected_ids_provider = selected_ids_provider
        self.status_callback = status_callback
        self.runner = TaskRunner()
        self.templates: list[TemplateRecord] = []
        self.template_map: dict[str, TemplateRecord] = {}
        self.last_batch_id: int | None = None
        self.last_output_path: Path | None = None
        self._build()
        self.refresh()
        self.after(120, self._poll)

    def _build(self) -> None:
        PageHeader(self, "GENERATE & PRINT", "Render template tersimpan ke PDF dan PNG kualitas cetak.", compact=True).pack(fill="x", padx=SPACING["md"], pady=(SPACING["sm"], 4))
        form = ctk.CTkFrame(self, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        form.pack(fill="x", padx=SPACING["md"], pady=5)
        form.grid_columnconfigure(1, weight=1)
        self.template_var = ctk.StringVar(value="")
        self.output_var = ctk.StringVar(value=str(self.workspace_root / "output" / "id_cards"))
        ctk.CTkLabel(form, text="TEMPLATE", text_color=COLORS["muted"], font=(FONT_FAMILY, 9, "bold")).grid(row=0, column=0, padx=10, pady=10, sticky="w")
        self.template_menu = ctk.CTkOptionMenu(form, variable=self.template_var, values=["Belum ada template"], width=260)
        self.template_menu.grid(row=0, column=1, padx=5, pady=10, sticky="w")
        ctk.CTkLabel(form, text="OUTPUT", text_color=COLORS["muted"], font=(FONT_FAMILY, 9, "bold")).grid(row=1, column=0, padx=10, pady=10, sticky="w")
        ctk.CTkEntry(form, textvariable=self.output_var).grid(row=1, column=1, padx=5, pady=10, sticky="ew")
        secondary_button(form, "BROWSE", self.browse_output, width=82, height=28).grid(row=1, column=2, padx=10, pady=10)
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x", padx=SPACING["md"], pady=5)
        primary_button(actions, "EXPORT SELECTED", lambda: self.generate(False), width=140, height=32).pack(side="left")
        secondary_button(actions, "EXPORT ALL", lambda: self.generate(True), width=105, height=32).pack(side="left", padx=5)
        secondary_button(actions, "PRINT LABEL", self.open_label_print, width=105, height=32).pack(side="left", padx=5)
        secondary_button(actions, "REFRESH TEMPLATES", self.refresh, width=145, height=32).pack(side="left")
        self.status_var = ctk.StringVar(value="Siap")
        ctk.CTkLabel(actions, textvariable=self.status_var, text_color=COLORS["muted"]).pack(side="left", padx=12)

    def refresh(self) -> None:
        self.templates = self.repository.list()
        self.template_map = {template.name: template for template in self.templates}
        names = list(self.template_map) or ["Belum ada template"]
        self.template_menu.configure(values=names)
        if self.template_var.get() not in self.template_map:
            self.template_var.set(names[0])

    def browse_output(self) -> None:
        selected = filedialog.askdirectory(parent=self, title="Pilih output folder")
        if selected:
            self.output_var.set(selected)

    def open_label_print(self) -> None:
        if self.runner.running:
            messagebox.showinfo("Print Label", "Tunggu export ID Card selesai sebelum membuka Print Label.", parent=self)
            return
        LabelPrintDialog(self, self.database, self.workspace_root, self.last_batch_id)

    def _data_for(self, record: Any, master: dict[str, Any]) -> dict[str, Any]:
        values = dict(master)
        values.update({
            "nik": str(getattr(record, "emplid", "")),
            "nama": str(getattr(record, "employee_name", "")),
            "employee_name": str(getattr(record, "employee_name", "")),
            "branch": str(getattr(record, "branch", "")),
            "photo_path": str(getattr(record, "processed_path", "") or ""),
        })
        return values

    def _report_generate_error(self, error: Exception) -> None:
        self.status_var.set("Gagal")
        if self.status_callback:
            self.status_callback(f"Export gagal: {error}")
        messagebox.showerror("Generate ID Card", str(error), parent=self)

    def generate(self, all_records: bool) -> None:
        if self.runner.running:
            return
        template = self.template_map.get(self.template_var.get())
        if not template:
            messagebox.showinfo("Generate ID Card", "Buat atau import template terlebih dahulu.", parent=self)
            return
        records = self.records_provider()
        if not all_records:
            selected = self.selected_ids_provider()
            records = [record for record in records if record.id in selected]
        if not records:
            messagebox.showinfo("Generate ID Card", "Pilih minimal satu foto pada tab Photo Processing.", parent=self)
            return
        missing = [record.employee_name for record in records if not getattr(record, "processed_path", None)]
        if missing:
            messagebox.showinfo("Generate ID Card", "Foto belum diproses:\n" + "\n".join(missing[:12]), parent=self)
            return
        master = {item.record_id: item.values for item in self.master_repository.list()}
        duplicate_keys = {
            (
                str(self._data_for(record, master.get(str(record.emplid), {})).get("company")
                    or self._data_for(record, master.get(str(record.emplid), {})).get("perusahaan")
                    or ""),
                str(record.emplid),
            )
            for record in records
        }
        try:
            duplicates = self.production_history.duplicate_productions(duplicate_keys)
        except Exception as exc:
            self._report_generate_error(exc)
            return
        production_type = "BATCH" if all_records else "MANUAL"
        if duplicates:
            preview = "\n".join(
                f"{item['nik']} - {item['employee_name']} | {item['last_production_date']} | {item['last_template']}"
                for item in duplicates[:8]
            )
            choice = messagebox.askyesnocancel(
                "Duplicate Production",
                "Sebagian karyawan sudah pernah berhasil diproduksi.\n\n"
                "YES = lanjut sebagai REPRINT\n"
                "NO = skip yang sudah pernah diproduksi\n"
                "CANCEL = batalkan\n\n" + preview,
                parent=self,
            )
            if choice is None:
                return
            if choice:
                production_type = "REPRINT"
            else:
                duplicate_set = {(item["company"], item["nik"]) for item in duplicates}
                records = [
                    record for record in records
                    if (
                        str(self._data_for(record, master.get(str(record.emplid), {})).get("company")
                            or self._data_for(record, master.get(str(record.emplid), {})).get("perusahaan")
                            or ""),
                        str(record.emplid),
                    ) not in duplicate_set
                ]
                if not records:
                    messagebox.showinfo("Generate ID Card", "Semua karyawan sudah pernah diproduksi.", parent=self)
                    return
        output = Path(self.output_var.get().strip())
        self.status_var.set("Rendering...")
        try:
            self.runner.start(lambda progress, cancel: self._work(records, template, master, output, production_type, progress, cancel))
        except Exception as exc:
            self._report_generate_error(exc)

    def _work(self, records: list[Any], template: TemplateRecord, master: dict[str, dict[str, Any]], output: Path, production_type: str, progress: Callable[[int, str], None], cancel: Any) -> int:
        folder_name = template.name.replace("/", "_").replace("\\", "_").replace(":", "_")
        self.last_output_path = output / folder_name
        companies = {
            str(self._data_for(record, master.get(str(record.emplid), {})).get("company") or "")
            for record in records
        }
        companies.discard("")
        batch = self.production_history.create_batch(
            template_id=template.id,
            template_name=template.name,
            production_type=production_type,
            total_employee=len(records),
            output_directory=output / folder_name,
            company=next(iter(companies)) if len(companies) == 1 else ("MULTI" if companies else ""),
        )
        batch_id = int(batch["id"])
        self.last_batch_id = batch_id
        completed = 0
        for index, record in enumerate(records, 1):
            if cancel.is_set():
                break
            data = self._data_for(record, master.get(str(record.emplid), {}))
            path = output / folder_name / f"{record.emplid}_{record.employee_name}.pdf"
            snapshot = {
                "template_id": template.id,
                "template_name": template.name,
                "template_asset": str(template.asset_path),
                "template_asset_hash": file_sha256(template.asset_path),
                "front_elements": list(template.front_elements),
                "back_elements": list(template.back_elements),
            }
            try:
                self.renderer.render_pdf(template, data, path, include_back=True)
                self.production_history.add_detail(
                    batch_id,
                    nik=str(record.emplid),
                    employee_name=str(record.employee_name),
                    data=data,
                    photo_reference=str(record.processed_path or ""),
                    output_file_path=str(path),
                    status="SUCCESS",
                    snapshot=snapshot,
                )
            except Exception as exc:
                self.production_history.add_detail(
                    batch_id,
                    nik=str(record.emplid),
                    employee_name=str(record.employee_name),
                    data=data,
                    photo_reference=str(record.processed_path or ""),
                    output_file_path=str(path),
                    status="FAILED",
                    error_message=str(exc),
                    snapshot=snapshot,
                )
            completed += 1
            progress(round(index * 100 / len(records)), f"Export {index}/{len(records)}")
        self.production_history.finish_batch(batch_id, cancelled=cancel.is_set())
        return completed

    def reprint_details(self, details: list[dict[str, Any]], reason: str, use_original: bool = False) -> None:
        if self.runner.running or not details:
            return
        if use_original:
            unavailable = []
            for item in details:
                try:
                    snapshot = json.loads(item.get("snapshot_json") or "{}")
                except json.JSONDecodeError:
                    snapshot = {}
                photo = Path(str(snapshot.get("photo_snapshot_path") or item.get("photo_reference") or ""))
                asset_value = str(snapshot.get("template_snapshot_path") or snapshot.get("template_asset") or "").strip()
                asset = Path(asset_value) if asset_value else None
                if not photo.is_file() or (asset is not None and not asset.is_file()):
                    unavailable.append(str(item.get("nik", "")))
            if unavailable:
                messagebox.showinfo("Reprint", "Snapshot original tidak tersedia untuk: " + ", ".join(unavailable[:12]), parent=self)
                return
        template_id = details[0].get("template_id")
        try:
            template = self.repository.get(int(template_id)) if template_id else self.templates[0]
        except (KeyError, ValueError, IndexError):
            messagebox.showerror("Reprint", "Template untuk reprint tidak ditemukan.", parent=self)
            return
        self.status_var.set("Reprint rendering...")
        self.runner.start(lambda progress, cancel: self._work_reprint(details, template, reason, use_original, progress, cancel))

    def _work_reprint(self, details: list[dict[str, Any]], template: TemplateRecord, reason: str, use_original: bool, progress: Callable[[int, str], None], cancel: Any) -> int:
        master = {item.record_id: item.values for item in self.master_repository.list()}
        current_records = {str(record.emplid): record for record in self.records_provider()}
        first_snapshot = json.loads(details[0].get("snapshot_json") or "{}") if use_original else {}
        render_template = template
        if use_original and first_snapshot:
            asset = Path(str(first_snapshot.get("template_snapshot_path") or first_snapshot.get("template_asset") or template.asset_path))
            render_template = replace(
                template,
                asset_path=asset,
                front_elements=tuple(first_snapshot.get("front_elements") or template.front_elements),
                back_elements=tuple(first_snapshot.get("back_elements") or template.back_elements),
            )
        folder_name = template.name.replace("/", "_").replace("\\", "_").replace(":", "_")
        output = self.workspace_root / "output" / "id_cards" / folder_name / "reprint"
        batch = self.production_history.create_batch(
            template_id=render_template.id,
            template_name=render_template.name,
            production_type="REPRINT",
            total_employee=len(details),
            output_directory=output,
            original_production_reference=str(details[0].get("production_id") or ""),
        )
        completed = 0
        for index, item in enumerate(details, 1):
            if cancel.is_set():
                break
            try:
                snapshot = json.loads(item.get("snapshot_json") or "{}")
            except json.JSONDecodeError:
                snapshot = {}
            if use_original:
                data = dict(snapshot.get("data") or {})
                data["photo_path"] = str(snapshot.get("photo_snapshot_path") or item.get("photo_reference") or "")
                item_template = replace(
                    template,
                    asset_path=Path(str(snapshot.get("template_snapshot_path") or snapshot.get("template_asset") or template.asset_path)),
                    front_elements=tuple(snapshot.get("front_elements") or template.front_elements),
                    back_elements=tuple(snapshot.get("back_elements") or template.back_elements),
                )
            else:
                record = current_records.get(str(item.get("nik")))
                data = dict(master.get(str(item.get("nik")), {}))
                if record:
                    data.update({"nik": record.emplid, "nama": record.employee_name, "employee_name": record.employee_name, "branch": record.branch, "photo_path": str(record.processed_path or "")})
                data.setdefault("nik", item.get("nik", ""))
                data.setdefault("nama", item.get("employee_name", ""))
                data.setdefault("employee_name", item.get("employee_name", ""))
                data.setdefault("photo_path", item.get("photo_reference", ""))
                item_template = template
            name = str(data.get("nama") or item.get("employee_name") or item.get("nik") or "employee")
            path = output / f"{item.get('nik', 'employee')}_{name}.pdf"
            error = ""
            status = "SUCCESS"
            try:
                self.renderer.render_pdf(item_template, data, path, include_back=True)
            except Exception as exc:
                status, error = "FAILED", str(exc)
            self.production_history.add_detail(
                int(batch["id"]),
                nik=str(item.get("nik", "")),
                employee_name=name,
                data=data,
                photo_reference=str(data.get("photo_path") or ""),
                output_file_path=str(path),
                status=status,
                error_message=error,
                original_production_reference=str(item.get("production_id") or ""),
                reprint_reason=reason,
                snapshot={"reprint_mode": "ORIGINAL" if use_original else "LATEST", "source_detail_id": item.get("detail_id"), "data": data},
            )
            completed += 1
            progress(round(index * 100 / len(details)), f"Reprint {index}/{len(details)}")
        self.production_history.finish_batch(int(batch["id"]), cancelled=cancel.is_set())
        return completed

    def _poll(self) -> None:
        try:
            while True:
                event = self.runner.events.get_nowait()
                if event.kind == "progress":
                    self.status_var.set(event.payload[1])
                    if self.status_callback:
                        self.status_callback(event.payload[1])
                elif event.kind == "success":
                    self.status_var.set(f"Selesai: {event.payload} PDF")
                    if self.status_callback:
                        self.status_callback(f"Export selesai: {event.payload} PDF")
                elif event.kind == "error":
                    self.status_var.set("Gagal")
                    if self.status_callback:
                        self.status_callback("Export gagal")
                    messagebox.showerror("Generate ID Card", str(event.payload[0]), parent=self)
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(120, self._poll)

    def shutdown(self) -> None:
        if self.runner.running:
            self.runner.token.cancel()


class CanvasEditorDialog(ctk.CTkToplevel):
    def __init__(self, parent: Any, repository: TemplateRepository, master_repository: EmployeeMasterRepository, renderer: TemplateRenderer, template: TemplateRecord) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.repository, self.master_repository, self.renderer = repository, master_repository, renderer
        self.template = template
        self.elements = template.elements("front")
        self.back_elements = template.elements("back")
        self.side = "front"
        self.selected: set[str] = set()
        self.history: list[str] = [self._snapshot()]
        self.history_index = 0
        self.clipboard_elements: list[dict[str, Any]] = []
        self.dirty = False
        self.zoom = 2.3 if template.width_mm < 70 else 1.7
        self.drag_origin: tuple[float, float] | None = None
        self.drag_values: dict[str, tuple[float, float, float, float]] = {}
        self.drag_mode = "move"
        self.guide_x = False
        self.guide_y = False
        self.current_records = self.master_repository.list()
        self.visible_records = list(self.current_records)
        self.current_index = 0
        self._canvas_image: ImageTk.PhotoImage | None = None
        self._background_image: Image.Image | None = None
        self.title(f"Creative Canvas - {template.name}")
        self.geometry("1180x700")
        self.minsize(1000, 620)
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._build()
        self._load_background()
        self._draw()

    @property
    def active_elements(self) -> list[dict[str, Any]]:
        return self.elements if self.side == "front" else self.back_elements

    def _snapshot(self) -> str:
        return json.dumps({"front": self.elements, "back": self.back_elements}, sort_keys=True)

    def _commit_history(self) -> None:
        snapshot = self._snapshot()
        if self.history[self.history_index] == snapshot:
            return
        self.history = self.history[: self.history_index + 1] + [snapshot]
        self.history_index += 1
        self.dirty = True

    def _restore_snapshot(self, snapshot: str) -> None:
        state = json.loads(snapshot)
        self.elements = state["front"]
        self.back_elements = state["back"]
        self.selected.clear()
        self._draw()

    def _build(self) -> None:
        toolbar = ctk.CTkFrame(self, fg_color=COLORS["navy"], corner_radius=0, height=42)
        toolbar.pack(fill="x")
        toolbar.pack_propagate(False)
        primary_button(toolbar, "SAVE", self.save, width=76, height=28).pack(side="left", padx=(8, 3), pady=7)
        secondary_button(toolbar, "UNDO", self.undo, width=65, height=28).pack(side="left", padx=3, pady=7)
        secondary_button(toolbar, "REDO", self.redo, width=65, height=28).pack(side="left", padx=3, pady=7)
        secondary_button(toolbar, "PREVIEW", self.preview, width=80, height=28).pack(side="left", padx=3, pady=7)
        secondary_button(toolbar, "EXPORT", self.export, width=76, height=28).pack(side="left", padx=3, pady=7)
        secondary_button(toolbar, "-", self.zoom_out, width=35, height=28).pack(side="right", padx=3, pady=7)
        self.zoom_label = ctk.CTkLabel(toolbar, text="100%", text_color=COLORS["surface"])
        self.zoom_label.pack(side="right", padx=3)
        secondary_button(toolbar, "+", self.zoom_in, width=35, height=28).pack(side="right", padx=3, pady=7)
        secondary_button(toolbar, "FIT", self.fit, width=45, height=28).pack(side="right", padx=3, pady=7)
        self.side_menu = ctk.CTkOptionMenu(toolbar, values=["Front", "Back"], command=self.change_side, width=82)
        self.side_menu.set("Front")
        self.side_menu.pack(side="left", padx=10)
        secondary_button(toolbar, "LEFT", self.toggle_left, width=55, height=28).pack(side="left", padx=2)
        secondary_button(toolbar, "RIGHT", self.toggle_right, width=65, height=28).pack(side="left", padx=2)

        body = ctk.CTkFrame(self, fg_color=COLORS["background"])
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)
        self._build_left(body)
        center = ctk.CTkFrame(body, fg_color=COLORS["surface_alt"])
        center.grid(row=0, column=1, sticky="nsew")
        center.grid_rowconfigure(0, weight=1)
        center.grid_columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(center, background=COLORS["surface_alt"], highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", lambda _event: self._commit_history())
        self.canvas.bind("<Delete>", lambda _event: self.delete_selected())
        self.canvas.bind("<Control-d>", lambda _event: self.duplicate_selected())
        self.canvas.bind("<Control-c>", lambda _event: self.copy_selected())
        self.canvas.bind("<Control-v>", lambda _event: self.paste_selected())
        self.canvas.bind("<Left>", lambda _event: self.nudge(-1, 0))
        self.canvas.bind("<Right>", lambda _event: self.nudge(1, 0))
        self.canvas.bind("<Up>", lambda _event: self.nudge(0, -1))
        self.canvas.bind("<Down>", lambda _event: self.nudge(0, 1))
        self._build_right(body)

    def _build_left(self, body: Any) -> None:
        left = ctk.CTkFrame(body, width=190, fg_color=COLORS["surface"], corner_radius=0)
        self.left_panel = left
        left.grid(row=0, column=0, sticky="nsew")
        left.grid_propagate(False)
        ctk.CTkLabel(left, text="ELEMENTS", font=(FONT_FAMILY, 10, "bold"), text_color=COLORS["muted"]).pack(anchor="w", padx=10, pady=(10, 4))
        for text, command in (("PHOTO FRAME", self.add_photo), ("TEXT", self.add_text), ("SHAPE", self.add_shape)):
            secondary_button(left, text, command, width=160, height=28).pack(padx=10, pady=3)
        ctk.CTkLabel(left, text="DYNAMIC FIELDS", font=(FONT_FAMILY, 10, "bold"), text_color=COLORS["muted"]).pack(anchor="w", padx=10, pady=(15, 4))
        fields = ctk.CTkScrollableFrame(left, height=170, fg_color="transparent")
        fields.pack(fill="x", padx=5)
        for field in self.master_repository.card_fields() or ["nik", "nama", "jabatan", "branch"]:
            secondary_button(fields, field.upper(), lambda item=field: self.add_text(item), width=160, height=25, font=(FONT_FAMILY, 8, "bold")).pack(pady=2)
        ctk.CTkLabel(left, text="LAYERS", font=(FONT_FAMILY, 10, "bold"), text_color=COLORS["muted"]).pack(anchor="w", padx=10, pady=(15, 4))
        self.layers = tk.Listbox(left, height=8, borderwidth=0, highlightthickness=0, bg=COLORS["surface"], fg=COLORS["text"], selectbackground=COLORS["purple"])
        self.layers.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.layers.bind("<<ListboxSelect>>", self._layer_select)

    def _build_right(self, body: Any) -> None:
        right = ctk.CTkFrame(body, width=255, fg_color=COLORS["surface"], corner_radius=0)
        self.right_panel = right
        right.grid(row=0, column=2, sticky="nsew")
        right.grid_propagate(False)
        ctk.CTkLabel(right, text="ELEMENT PROPERTIES", font=(FONT_FAMILY, 10, "bold"), text_color=COLORS["muted"]).pack(anchor="w", padx=10, pady=(10, 5))
        self.property_vars: dict[str, Any] = {key: ctk.StringVar() for key in ("x", "y", "width", "height", "binding", "text", "font_family", "font_size", "color", "align", "case", "min_font_size", "shape", "fit_mode")}
        form = ctk.CTkScrollableFrame(right, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=5)
        for label, key in (("X (mm)", "x"), ("Y (mm)", "y"), ("WIDTH (mm)", "width"), ("HEIGHT (mm)", "height"), ("BINDING", "binding"), ("TEXT", "text"), ("FONT", "font_family"), ("FONT SIZE", "font_size"), ("COLOR", "color"), ("ALIGN", "align"), ("CASE", "case"), ("MIN SIZE", "min_font_size"), ("SHAPE", "shape"), ("FIT MODE", "fit_mode")):
            ctk.CTkLabel(form, text=label, text_color=COLORS["muted"], font=(FONT_FAMILY, 8, "bold")).pack(anchor="w", padx=5, pady=(4, 0))
            ctk.CTkEntry(form, textvariable=self.property_vars[key], height=25).pack(fill="x", padx=5)
        self.bold_var = ctk.BooleanVar(value=False)
        self.italic_var = ctk.BooleanVar(value=False)
        self.lock_var = ctk.BooleanVar(value=False)
        self.visible_var = ctk.BooleanVar(value=True)
        self.shrink_var = ctk.BooleanVar(value=True)
        for text, variable in (("BOLD", self.bold_var), ("ITALIC", self.italic_var), ("LOCK", self.lock_var), ("VISIBLE", self.visible_var), ("AUTO SHRINK", self.shrink_var)):
            ctk.CTkCheckBox(form, text=text, variable=variable, height=24, checkbox_width=16, checkbox_height=16, fg_color=COLORS["blue"]).pack(anchor="w", padx=5)
        self.warning_var = ctk.StringVar(value="")
        ctk.CTkLabel(form, textvariable=self.warning_var, text_color=COLORS["danger"], justify="left", wraplength=220).pack(fill="x", padx=5, pady=4)
        secondary_button(form, "APPLY PROPERTIES", self.apply_properties, width=170, height=28).pack(anchor="w", padx=5, pady=7)
        secondary_button(form, "DUPLICATE", self.duplicate_selected, width=100, height=28).pack(anchor="w", padx=5, pady=2)
        secondary_button(form, "DELETE", self.delete_selected, width=100, height=28, fg_color=COLORS["danger"]).pack(anchor="w", padx=5, pady=2)
        secondary_button(form, "BRING FORWARD", lambda: self.change_z(1), width=130, height=28).pack(anchor="w", padx=5, pady=2)
        secondary_button(form, "SEND BACKWARD", lambda: self.change_z(-1), width=130, height=28).pack(anchor="w", padx=5, pady=2)
        ctk.CTkLabel(right, text="LIVE DATA", font=(FONT_FAMILY, 10, "bold"), text_color=COLORS["muted"]).pack(anchor="w", padx=10, pady=(5, 2))
        self.employee_search_var = ctk.StringVar()
        ctk.CTkEntry(right, textvariable=self.employee_search_var, placeholder_text="Search NIK / nama", height=28).pack(fill="x", padx=10, pady=3)
        self.employee_search_var.trace_add("write", lambda *_args: self._refresh_employees())
        self.employee_var = ctk.StringVar(value="Sample data")
        self.employee_menu = ctk.CTkOptionMenu(right, variable=self.employee_var, values=["Sample data"], command=self._select_employee, width=220, height=28)
        self.employee_menu.pack(padx=10, pady=3)
        nav = ctk.CTkFrame(right, fg_color="transparent")
        nav.pack(fill="x", padx=10, pady=(0, 8))
        secondary_button(nav, "PREV", self.previous_employee, width=70, height=26).pack(side="left")
        secondary_button(nav, "NEXT", self.next_employee, width=70, height=26).pack(side="right")
        self._refresh_employees()

    def _refresh_employees(self) -> None:
        query = self.employee_search_var.get().strip().casefold()
        self.visible_records = [
            record for record in self.current_records
            if not query or query in record.record_id.casefold() or query in record.display_name.casefold()
        ]
        labels = [f"{record.record_id} - {record.display_name}" for record in self.visible_records]
        self.employee_menu.configure(values=labels or ["Sample data"])
        if labels:
            self.current_index = 0
            self.employee_var.set(labels[0])
        else:
            self.employee_var.set("Sample data")

    def _select_employee(self, value: str) -> None:
        self.current_index = max(0, next((index for index, record in enumerate(self.visible_records) if f"{record.record_id} - {record.display_name}" == value), 0))
        self._draw()

    def previous_employee(self) -> None:
        if not self.visible_records:
            return
        self.current_index = (self.current_index - 1) % len(self.visible_records)
        record = self.visible_records[self.current_index]
        self.employee_var.set(f"{record.record_id} - {record.display_name}")
        self._draw()

    def next_employee(self) -> None:
        if not self.visible_records:
            return
        self.current_index = (self.current_index + 1) % len(self.visible_records)
        record = self.visible_records[self.current_index]
        self.employee_var.set(f"{record.record_id} - {record.display_name}")
        self._draw()

    def _sample_data(self) -> dict[str, Any]:
        if self.visible_records:
            return self.visible_records[self.current_index].values
        return {"nik": "00000000000", "nama": "SAMPLE EMPLOYEE", "jabatan": "Jabatan", "photo_path": ""}

    def _load_background(self) -> None:
        if self.template.asset_path and self.template.asset_path.is_file():
            if self.template.asset_path.suffix.lower() == ".pdf":
                with fitz.open(self.template.asset_path) as document:
                    pixmap = document[0].get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                    self._background_image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
            else:
                with Image.open(self.template.asset_path) as image:
                    self._background_image = image.convert("RGB").copy()

    def _draw(self) -> None:
        self.canvas.delete("all")
        width = max(80, round(self.template.width_mm * self.zoom))
        height = max(80, round(self.template.height_mm * self.zoom))
        left = max(20, (self.canvas.winfo_width() - width) // 2)
        top = max(20, (self.canvas.winfo_height() - height) // 2)
        if self._background_image:
            background = ImageOps.fit(self._background_image, (width, height), method=Image.Resampling.LANCZOS)
            self._canvas_image = ImageTk.PhotoImage(background)
            self.canvas.create_image(left, top, image=self._canvas_image, anchor="nw")
        else:
            self.canvas.create_rectangle(left, top, left + width, top + height, fill="#FFFFFF", outline="#CBD5E1")
        self.canvas.page_origin = (left, top)  # type: ignore[attr-defined]
        if self.guide_x:
            self.canvas.create_line(left + width / 2, top, left + width / 2, top + height, fill=COLORS["purple"], dash=(5, 3))
        if self.guide_y:
            self.canvas.create_line(left, top + height / 2, left + width, top + height / 2, fill=COLORS["purple"], dash=(5, 3))
        for element in sorted(self.active_elements, key=lambda item: int(item.get("z", 0))):
            if not element.get("visible", True):
                continue
            x = left + float(element.get("x", 0)) * self.zoom
            y = top + float(element.get("y", 0)) * self.zoom
            w = float(element.get("width", 0)) * self.zoom
            h = float(element.get("height", 0)) * self.zoom
            selected = element.get("id") in self.selected
            if element.get("type") == "text":
                text = str(element.get("text", element.get("binding", "Text")))
                if element.get("binding"):
                    text = str(self._sample_data().get(element["binding"], text) or text)
                if element.get("case") == "uppercase": text = text.upper()
                self.canvas.create_text(x + w / 2, y + h / 2, text=text[:34], fill=element.get("color", "#10223E"), font=(element.get("font_family", "Gill Sans"), max(8, round(float(element.get("font_size", 10)) * 0.9)), "bold" if element.get("bold") else "normal"), anchor="center")
            elif element.get("type") == "photo":
                self.canvas.create_rectangle(x, y, x + w, y + h, fill="#CBD5E1", outline="#1E40AF", width=2)
                self.canvas.create_text(x + w / 2, y + h / 2, text="PHOTO", fill="#1E3A5F", font=(FONT_FAMILY, 9, "bold"))
            else:
                self.canvas.create_rectangle(x, y, x + w, y + h, fill=element.get("fill", "#EAF2FF"), outline="#1E40AF")
            if selected:
                self.canvas.create_rectangle(x - 2, y - 2, x + w + 2, y + h + 2, outline=COLORS["purple"], width=2, dash=(4, 2))
                self.canvas.create_rectangle(x + w - 5, y + h - 5, x + w + 5, y + h + 5, fill=COLORS["purple"], outline="")
        self.zoom_label.configure(text=f"{round(self.zoom * 100 / 2)}%")
        warnings = self.renderer.overflow_warnings(self._current_template(), self._sample_data(), self.side)
        self.warning_var.set("; ".join(warnings) if warnings else "")
        self._refresh_layers()

    def _refresh_layers(self) -> None:
        self.layers.delete(0, tk.END)
        for element in sorted(self.active_elements, key=lambda item: int(item.get("z", 0)), reverse=True):
            self.layers.insert(tk.END, f"{'[LOCK] ' if element.get('locked') else ''}{element.get('id', element.get('type'))}")

    def _canvas_to_mm(self, x: float, y: float) -> tuple[float, float]:
        left, top = self.canvas.page_origin  # type: ignore[attr-defined]
        return (x - left) / self.zoom, (y - top) / self.zoom

    def _hit(self, x: float, y: float) -> dict[str, Any] | None:
        mm_x, mm_y = self._canvas_to_mm(x, y)
        for element in sorted(self.active_elements, key=lambda item: int(item.get("z", 0)), reverse=True):
            if not element.get("visible", True): continue
            if float(element.get("x", 0)) <= mm_x <= float(element.get("x", 0)) + float(element.get("width", 0)) and float(element.get("y", 0)) <= mm_y <= float(element.get("y", 0)) + float(element.get("height", 0)):
                return element
        return None

    def _press(self, event: Any) -> None:
        self.canvas.focus_set()
        element = self._hit(event.x, event.y)
        if not element:
            self.selected.clear(); self._draw(); return
        if event.state & 0x0001:
            if element["id"] in self.selected: self.selected.remove(element["id"])
            else: self.selected.add(element["id"])
        else:
            self.selected = {element["id"]}
        self.drag_origin = (event.x, event.y)
        self.drag_mode = "resize" if abs(event.x - (self.canvas.page_origin[0] + (element["x"] + element["width"]) * self.zoom)) < 12 and abs(event.y - (self.canvas.page_origin[1] + (element["y"] + element["height"]) * self.zoom)) < 12 else "move"  # type: ignore[attr-defined]
        self.drag_values = {item["id"]: (float(item.get("x", 0)), float(item.get("y", 0)), float(item.get("width", 0)), float(item.get("height", 0))) for item in self.active_elements if item["id"] in self.selected}
        self._load_properties(element)
        self._draw()

    def _drag(self, event: Any) -> None:
        if not self.drag_origin: return
        dx = (event.x - self.drag_origin[0]) / self.zoom
        dy = (event.y - self.drag_origin[1]) / self.zoom
        self.guide_x = False
        self.guide_y = False
        for element in self.active_elements:
            if element["id"] not in self.selected or element.get("locked"): continue
            x, y, width, height = self.drag_values[element["id"]]
            if self.drag_mode == "resize" and len(self.selected) == 1:
                element["width"] = max(5, width + dx); element["height"] = max(5, height + dy)
            else:
                element["x"] = max(0, min(self.template.width_mm - width, x + dx)); element["y"] = max(0, min(self.template.height_mm - height, y + dy))
                for key in ("x", "y"):
                    value = float(element[key]); center = self.template.width_mm / 2 if key == "x" else self.template.height_mm / 2
                    if abs(value + (width if key == "x" else height) / 2 - center) < 1.2:
                        element[key] = center - (width if key == "x" else height) / 2
                        if key == "x": self.guide_x = True
                        if key == "y": self.guide_y = True
        self._draw()

    def toggle_left(self) -> None:
        if self.left_panel.winfo_ismapped(): self.left_panel.grid_remove()
        else: self.left_panel.grid()

    def toggle_right(self) -> None:
        if self.right_panel.winfo_ismapped(): self.right_panel.grid_remove()
        else: self.right_panel.grid()

    def _layer_select(self, _event: Any = None) -> None:
        selection = self.layers.curselection()
        if not selection: return
        ordered = sorted(self.active_elements, key=lambda item: int(item.get("z", 0)), reverse=True)
        self.selected = {ordered[selection[0]]["id"]}
        self._draw()

    def _load_properties(self, element: dict[str, Any]) -> None:
        for key, variable in self.property_vars.items():
            variable.set(str(element.get(key, "")))
        self.bold_var.set(bool(element.get("bold"))); self.italic_var.set(bool(element.get("italic")))
        self.lock_var.set(bool(element.get("locked"))); self.visible_var.set(bool(element.get("visible", True)))
        self.shrink_var.set(bool(element.get("auto_shrink", True)))

    def apply_properties(self) -> None:
        selected = next((item for item in self.active_elements if item["id"] in self.selected), None)
        if not selected: return
        for key, variable in self.property_vars.items():
            value = variable.get()
            if key in {"x", "y", "width", "height", "font_size", "min_font_size"}:
                try: value = float(value)
                except ValueError: continue
            selected[key] = value
        selected.update({"bold": self.bold_var.get(), "italic": self.italic_var.get(), "locked": self.lock_var.get(), "visible": self.visible_var.get(), "auto_shrink": self.shrink_var.get()})
        self._commit_history(); self._draw()

    def add_photo(self) -> None:
        element = {"id": f"photo_{len(self.active_elements)+1}", "type": "photo", "x": 6, "y": 8, "width": 25.4, "height": 35.2, "z": len(self.active_elements) + 1, "visible": True, "locked": False, "binding": "photo_path", "shape": "rectangle", "fit_mode": "cover", "radius": 8}
        self.active_elements.append(element); self.selected = {element["id"]}; self._commit_history(); self._draw()

    def add_text(self, binding: str | None = None) -> None:
        element = {"id": f"text_{len(self.active_elements)+1}", "type": "text", "x": 8, "y": 8 + len(self.active_elements) * 3, "width": self.template.width_mm - 16, "height": 7, "z": len(self.active_elements) + 1, "visible": True, "locked": False, "binding": binding or "", "text": binding or "Text", "font_family": "Gill Sans", "font_size": 10, "bold": False, "italic": False, "underline": False, "color": "#10223E", "align": "left", "case": "normal", "auto_shrink": True, "min_font_size": 6}
        self.active_elements.append(element); self.selected = {element["id"]}; self._commit_history(); self._draw()

    def add_shape(self) -> None:
        element = {"id": f"shape_{len(self.active_elements)+1}", "type": "shape", "x": 8, "y": 8, "width": 30, "height": 12, "z": len(self.active_elements) + 1, "visible": True, "locked": False, "shape": "rectangle", "fill": "#EAF2FF"}
        self.active_elements.append(element); self.selected = {element["id"]}; self._commit_history(); self._draw()

    def delete_selected(self) -> None:
        self.active_elements[:] = [element for element in self.active_elements if element["id"] not in self.selected or element.get("locked")]
        self.selected.clear(); self._commit_history(); self._draw()

    def duplicate_selected(self) -> None:
        additions = []
        for element in self.active_elements:
            if element["id"] in self.selected:
                copy = _copy_element(element); copy["id"] = f"{copy['id']}_copy_{len(self.active_elements)+len(additions)}"; copy["x"] = float(copy.get("x", 0)) + 2; copy["y"] = float(copy.get("y", 0)) + 2; additions.append(copy)
        self.active_elements.extend(additions); self.selected = {item["id"] for item in additions}; self._commit_history(); self._draw()

    def copy_selected(self) -> None:
        self.clipboard_elements = [_copy_element(item) for item in self.active_elements if item["id"] in self.selected]

    def paste_selected(self) -> None:
        additions = []
        for element in self.clipboard_elements:
            copy = _copy_element(element); copy["id"] = f"{copy['id']}_paste_{len(self.active_elements)+len(additions)}"; copy["x"] = float(copy.get("x", 0)) + 3; copy["y"] = float(copy.get("y", 0)) + 3; additions.append(copy)
        self.active_elements.extend(additions); self.selected = {item["id"] for item in additions}; self._commit_history(); self._draw()

    def nudge(self, dx: float, dy: float) -> str:
        for element in self.active_elements:
            if element["id"] in self.selected and not element.get("locked"):
                element["x"] = max(0, min(self.template.width_mm - float(element.get("width", 0)), float(element.get("x", 0)) + dx))
                element["y"] = max(0, min(self.template.height_mm - float(element.get("height", 0)), float(element.get("y", 0)) + dy))
        self._draw(); return "break"

    def change_z(self, delta: int) -> None:
        for element in self.active_elements:
            if element["id"] in self.selected: element["z"] = max(0, int(element.get("z", 0)) + delta)
        self._commit_history(); self._draw()

    def change_side(self, value: str) -> None:
        self.side = "back" if value.casefold() == "back" else "front"; self.selected.clear(); self._draw()

    def undo(self) -> None:
        if self.history_index > 0:
            self.history_index -= 1; self._restore_snapshot(self.history[self.history_index])

    def redo(self) -> None:
        if self.history_index + 1 < len(self.history):
            self.history_index += 1; self._restore_snapshot(self.history[self.history_index])

    def zoom_in(self) -> None:
        self.zoom = min(6, self.zoom * 1.15); self._draw()

    def zoom_out(self) -> None:
        self.zoom = max(0.6, self.zoom / 1.15); self._draw()

    def fit(self) -> None:
        self.zoom = 2.3 if self.template.width_mm < 70 else 1.7; self._draw()

    def _current_template(self) -> TemplateRecord:
        return replace(self.template, front_elements=tuple(self.elements), back_elements=tuple(self.back_elements))

    def _current_data(self) -> dict[str, Any]:
        return self._sample_data()

    def save(self) -> None:
        self.template = self.repository.update(self.template.id, front_elements=self.elements, back_elements=self.back_elements)
        self.dirty = False
        self.history = [self._snapshot()]; self.history_index = 0

    def preview(self) -> None:
        PreviewDialog(self, self.renderer, self._current_template(), self._current_data())

    def export(self) -> None:
        template = self._current_template(); data = self._current_data()
        pdf_path = filedialog.asksaveasfilename(parent=self, title="Export sample PDF", defaultextension=".pdf", filetypes=[("PDF", "*.pdf")])
        if not pdf_path: return
        png_path = Path(pdf_path).with_suffix(".png")
        self.renderer.render_pdf(template, data, Path(pdf_path), include_back=True)
        self.renderer.render_png(template, data, png_path)
        messagebox.showinfo("Export", f"PDF dan PNG berhasil disimpan di:\n{Path(pdf_path).parent}", parent=self)

    def _close(self) -> None:
        if self.dirty:
            choice = messagebox.askyesnocancel("Unsaved changes", "Simpan perubahan template sebelum keluar?", parent=self)
            if choice is None: return
            if choice: self.save()
        self.destroy()


class PreviewDialog(ctk.CTkToplevel):
    def __init__(self, parent: Any, renderer: TemplateRenderer, template: TemplateRecord, data: dict[str, Any]) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.renderer, self.template, self.data = renderer, template, data
        self.title("ID Card Preview")
        self.geometry("520x640")
        self.transient(parent)
        payload = renderer.render_png(template, data, dpi=180)
        with Image.open(__import__("io").BytesIO(payload)) as image:
            preview = ImageOps.contain(image.convert("RGBA"), (440, 520))
        self.image = ctk.CTkImage(preview, size=preview.size)
        ctk.CTkLabel(self, text="LIVE PREVIEW", font=(FONT_FAMILY, 12, "bold"), text_color=COLORS["navy"]).pack(pady=8)
        ctk.CTkLabel(self, image=self.image, text="", fg_color=COLORS["surface_alt"]).pack(fill="both", expand=True, padx=16, pady=8)
        secondary_button(self, "CLOSE", self.destroy, width=90, height=30).pack(pady=10)
