from __future__ import annotations

import json
import queue
import os
import tkinter as tk
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any

import customtkinter as ctk
from PIL import Image, ImageOps, ImageTk

from psa_automation.database import Database
from psa_automation.id_card import (
    ID_PHOTO_HEIGHT_MM,
    ID_PHOTO_HEIGHT_PX,
    ID_PHOTO_DPI,
    ID_PHOTO_WIDTH_MM,
    ID_PHOTO_WIDTH_PX,
    IdCardPhotoService,
    PhotoAdjustment,
    PhotoProcessingConfig,
    PhotoRecord,
    PhotoStatus,
    DEFAULT_ID_CARD_TEMPLATE,
    IdCardTemplateService,
)
from psa_automation.id_card.crop import CROP_ASPECT_RATIO, coerce_fixed_crop, largest_fixed_crop
from psa_automation.workers import TaskRunner

from ..theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from ..widgets import DataTable, PageHeader, StatCard, primary_button, secondary_button
from .id_card_template_studio import TemplateManagerTab, TemplateOutputTab
from .id_card_production_history import ProductionHistoryTab


BACKGROUND_PRESETS = {
    "Putih": "#FFFFFF",
    "Biru": "#6486BF",
    "Merah": "#DC2626",
    "Transparan": "TRANSPARENT",
    "Custom HEX": "CUSTOM",
}

class InteractiveCropDialog(ctk.CTkToplevel):
    HANDLE_SIZE = 12
    MIN_CROP_WIDTH = 72

    def __init__(
        self,
        parent: Any,
        source_path: Path,
        crop_box: tuple[float, float, float, float] | None,
        on_apply: Any,
    ) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.on_apply = on_apply
        with Image.open(source_path) as image:
            self.source_image = ImageOps.exif_transpose(image).convert("RGB").copy()
        self.crop_box = coerce_fixed_crop(crop_box, *self.source_image.size)
        self._image_bounds = (0.0, 0.0, 1.0, 1.0)
        self._drag_mode: str | None = None
        self._drag_start: tuple[float, float, tuple[float, float, float, float]] | None = None
        self._redraw_after: str | None = None
        self.title("IDCraft Studio — Interactive Crop Foto ID")
        # CustomTkinter's geometry values are logical units while Tk reports
        # the screen in physical pixels. Convert first so high-DPI scaling
        # cannot enlarge the dialog (and its footer) beyond the work area.
        screen_width = round(self._reverse_window_scaling(self.winfo_screenwidth()))
        screen_height = round(self._reverse_window_scaling(self.winfo_screenheight()))
        dialog_width = min(760, max(600, screen_width - 40))
        dialog_height = min(580, max(380, screen_height - 80))
        dialog_x = max(0, (screen_width - dialog_width) // 2)
        dialog_y = max(0, (screen_height - dialog_height) // 2)
        self.geometry(f"{dialog_width}x{dialog_height}+{dialog_x}+{dialog_y}")
        self.minsize(min(600, dialog_width), min(380, dialog_height))
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._cancel)

        PageHeader(
            self,
            "INTERACTIVE CROP FOTO ID",
            "Geser bingkai atau tarik handle sudut; rasio selalu terkunci",
            compact=True,
        ).pack(fill="x", padx=SPACING["md"], pady=(SPACING["sm"], 4))
        self.canvas = tk.Canvas(
            self,
            background=COLORS["navy"],
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            cursor="crosshair",
            takefocus=True,
        )
        self.canvas.pack(fill="both", expand=True, padx=SPACING["md"], pady=4)
        self.canvas.bind("<Configure>", self._schedule_redraw)
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Left>", lambda _event: self._nudge(-5, 0))
        self.canvas.bind("<Right>", lambda _event: self._nudge(5, 0))
        self.canvas.bind("<Up>", lambda _event: self._nudge(0, -5))
        self.canvas.bind("<Down>", lambda _event: self._nudge(0, 5))
        self.canvas.bind("<Shift-Left>", lambda _event: self._resize_center(-10))
        self.canvas.bind("<Shift-Up>", lambda _event: self._resize_center(-10))
        self.canvas.bind("<Shift-Right>", lambda _event: self._resize_center(10))
        self.canvas.bind("<Shift-Down>", lambda _event: self._resize_center(10))
        self.bind("<Escape>", lambda _event: self._cancel())
        self.bind("<Return>", lambda _event: self._apply())

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=SPACING["md"], pady=(3, SPACING["sm"]))
        ctk.CTkLabel(
            footer,
            text="Mouse: drag/resize  •  Arrow: geser  •  Shift+Arrow: ubah ukuran",
            text_color=COLORS["muted"],
            font=(FONT_FAMILY, 9),
        ).pack(side="left")
        secondary_button(footer, "CANCEL", self._cancel, width=80, height=30).pack(side="right")
        secondary_button(footer, "RESET CROP", self._reset, width=105, height=30).pack(side="right", padx=5)
        primary_button(footer, "APPLY CROP", self._apply, width=110, height=30).pack(side="right")
        self.after(80, self._redraw)

    def _schedule_redraw(self, _event: Any = None) -> None:
        if self._redraw_after:
            self.after_cancel(self._redraw_after)
        self._redraw_after = self.after(60, self._redraw)

    def _redraw(self) -> None:
        self._redraw_after = None
        width = max(100, self.canvas.winfo_width() - 20)
        height = max(100, self.canvas.winfo_height() - 20)
        preview = ImageOps.contain(self.source_image, (width, height), Image.Resampling.LANCZOS)
        left = (self.canvas.winfo_width() - preview.width) / 2
        top = (self.canvas.winfo_height() - preview.height) / 2
        self._image_bounds = (left, top, left + preview.width, top + preview.height)
        self.canvas.delete("all")
        self._canvas_image = ImageTk.PhotoImage(preview)
        self.canvas.create_image(left, top, image=self._canvas_image, anchor="nw")
        crop = self._crop_canvas_box()
        self._draw_overlay(crop)

    def _crop_canvas_box(self) -> tuple[float, float, float, float]:
        image_left, image_top, image_right, image_bottom = self._image_bounds
        width, height = image_right - image_left, image_bottom - image_top
        left, top, right, bottom = self.crop_box
        return (
            image_left + left * width,
            image_top + top * height,
            image_left + right * width,
            image_top + bottom * height,
        )

    def _set_canvas_box(self, box: tuple[float, float, float, float]) -> None:
        image_left, image_top, image_right, image_bottom = self._image_bounds
        width, height = image_right - image_left, image_bottom - image_top
        left, top, right, bottom = box
        self.crop_box = (
            (left - image_left) / width,
            (top - image_top) / height,
            (right - image_left) / width,
            (bottom - image_top) / height,
        )
        self._redraw()

    def _draw_overlay(self, crop: tuple[float, float, float, float]) -> None:
        image_left, image_top, image_right, image_bottom = self._image_bounds
        left, top, right, bottom = crop
        overlay = {"fill": COLORS["navy"], "stipple": "gray50", "outline": ""}
        for rectangle in (
            (image_left, image_top, image_right, top),
            (image_left, bottom, image_right, image_bottom),
            (image_left, top, left, bottom),
            (right, top, image_right, bottom),
        ):
            self.canvas.create_rectangle(*rectangle, **overlay)
        self.canvas.create_rectangle(left, top, right, bottom, outline=COLORS["yellow"], width=2)
        for fraction in (1 / 3, 2 / 3):
            x = left + (right - left) * fraction
            y = top + (bottom - top) * fraction
            self.canvas.create_line(x, top, x, bottom, fill=COLORS["surface"], dash=(4, 4))
            self.canvas.create_line(left, y, right, y, fill=COLORS["surface"], dash=(4, 4))
        radius = self.HANDLE_SIZE / 2
        for x, y in ((left, top), (right, top), (left, bottom), (right, bottom)):
            self.canvas.create_rectangle(
                x - radius, y - radius, x + radius, y + radius,
                fill=COLORS["orange"], outline=COLORS["surface"], width=1,
            )

    def _hit_handle(self, x: float, y: float) -> str | None:
        left, top, right, bottom = self._crop_canvas_box()
        handles = {"nw": (left, top), "ne": (right, top), "sw": (left, bottom), "se": (right, bottom)}
        for name, (handle_x, handle_y) in handles.items():
            if abs(x - handle_x) <= self.HANDLE_SIZE and abs(y - handle_y) <= self.HANDLE_SIZE:
                return name
        return None

    def _on_press(self, event: Any) -> None:
        self.canvas.focus_set()
        box = self._crop_canvas_box()
        handle = self._hit_handle(event.x, event.y)
        if handle:
            self._drag_mode = handle
        elif box[0] <= event.x <= box[2] and box[1] <= event.y <= box[3]:
            self._drag_mode = "move"
        else:
            self._drag_mode = None
        self._drag_start = (event.x, event.y, box)

    def _on_drag(self, event: Any) -> None:
        if not self._drag_mode or not self._drag_start:
            return
        start_x, start_y, box = self._drag_start
        image_left, image_top, image_right, image_bottom = self._image_bounds
        if self._drag_mode == "move":
            delta_x, delta_y = event.x - start_x, event.y - start_y
            width, height = box[2] - box[0], box[3] - box[1]
            left = min(max(box[0] + delta_x, image_left), image_right - width)
            top = min(max(box[1] + delta_y, image_top), image_bottom - height)
            updated = (left, top, left + width, top + height)
        else:
            updated = self._resize_from_handle(self._drag_mode, event.x, event.y, box)
        self._set_canvas_box(updated)
        self._drag_start = (event.x, event.y, self._crop_canvas_box())

    def _on_release(self, _event: Any = None) -> None:
        """Finish a pointer gesture so later motion cannot reuse stale drag state."""
        self._drag_mode = None
        self._drag_start = None

    def _resize_from_handle(
        self,
        handle: str,
        pointer_x: float,
        pointer_y: float,
        box: tuple[float, float, float, float],
    ) -> tuple[float, float, float, float]:
        image_left, image_top, image_right, image_bottom = self._image_bounds
        anchors = {
            "nw": (box[2], box[3], -1, -1), "ne": (box[0], box[3], 1, -1),
            "sw": (box[2], box[1], -1, 1), "se": (box[0], box[1], 1, 1),
        }
        anchor_x, anchor_y, direction_x, direction_y = anchors[handle]
        desired_width = max(
            abs(pointer_x - anchor_x),
            abs(pointer_y - anchor_y) * CROP_ASPECT_RATIO,
        )
        available_width = anchor_x - image_left if direction_x < 0 else image_right - anchor_x
        available_height = anchor_y - image_top if direction_y < 0 else image_bottom - anchor_y
        width = min(max(self.MIN_CROP_WIDTH, desired_width), available_width, available_height * CROP_ASPECT_RATIO)
        height = width / CROP_ASPECT_RATIO
        left = anchor_x - width if direction_x < 0 else anchor_x
        right = anchor_x if direction_x < 0 else anchor_x + width
        top = anchor_y - height if direction_y < 0 else anchor_y
        bottom = anchor_y if direction_y < 0 else anchor_y + height
        return left, top, right, bottom

    def _nudge(self, delta_x: float, delta_y: float) -> str:
        left, top, right, bottom = self._crop_canvas_box()
        image_left, image_top, image_right, image_bottom = self._image_bounds
        width, height = right - left, bottom - top
        left = min(max(left + delta_x, image_left), image_right - width)
        top = min(max(top + delta_y, image_top), image_bottom - height)
        self._set_canvas_box((left, top, left + width, top + height))
        return "break"

    def _resize_center(self, delta_width: float) -> str:
        left, top, right, bottom = self._crop_canvas_box()
        image_left, image_top, image_right, image_bottom = self._image_bounds
        center_x, center_y = (left + right) / 2, (top + bottom) / 2
        max_width = min(
            (center_x - image_left) * 2,
            (image_right - center_x) * 2,
            (center_y - image_top) * 2 * CROP_ASPECT_RATIO,
            (image_bottom - center_y) * 2 * CROP_ASPECT_RATIO,
        )
        width = min(max(self.MIN_CROP_WIDTH, right - left + delta_width), max_width)
        height = width / CROP_ASPECT_RATIO
        self._set_canvas_box((center_x - width / 2, center_y - height / 2, center_x + width / 2, center_y + height / 2))
        return "break"

    def _reset(self) -> None:
        self.crop_box = largest_fixed_crop(*self.source_image.size)
        self._redraw()

    def _apply(self) -> None:
        self.on_apply(self.crop_box)
        self.destroy()

    def _cancel(self) -> None:
        self.destroy()


class ManualPhotoEditor(ctk.CTkToplevel):
    def __init__(self, parent: Any, service: IdCardPhotoService, record_id: int, on_saved: Any) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.service, self.record_id, self.on_saved = service, record_id, on_saved
        self.record = service.repository.get(record_id)
        self.adjustment = replace(self.record.adjustment)
        if self.adjustment.crop_box:
            # Migrate older saved 3:4 selections when the editor is opened so
            # their preview uses the current output aspect without padding.
            self.adjustment.crop_box = coerce_fixed_crop(
                self.adjustment.crop_box,
                self.record.original_width,
                self.record.original_height,
            )
        self.config = replace(self.record.processing_config)
        self.title(f"IDCraft Studio — Manual Photo Editor — {self.record.emplid}")
        # Keep the preview and adjustment actions visible on Windows display
        # scaling; the dialog remains smaller than the main production window.
        self.geometry("900x650")
        self.minsize(840, 600)
        self.transient(parent.winfo_toplevel())
        self.grab_set()
        self.bind("<Escape>", lambda _event: self.destroy())
        self.bind("<Control-s>", lambda _event: self._save())
        self._preview_after: str | None = None
        self._drag_origin: tuple[int, int, float, float] | None = None
        self._build()
        self._load_before()
        self._schedule_preview()

    def _build(self) -> None:
        PageHeader(
            self, "MANUAL PHOTO EDITOR",
            "Zoom atau drag hasil foto untuk crop dan posisi non-destructive",
        ).pack(fill="x", padx=SPACING["md"], pady=(SPACING["sm"], 4))
        preview = ctk.CTkFrame(self, fg_color="transparent")
        preview.pack(fill="both", expand=True, padx=SPACING["md"])
        preview.grid_columnconfigure((0, 1), weight=1)
        preview.grid_rowconfigure(1, weight=1)
        for column, text in enumerate(("BEFORE", "AFTER — drag untuk posisi")):
            ctk.CTkLabel(preview, text=text, text_color=COLORS["navy"], font=(FONT_FAMILY, 10, "bold")).grid(row=0, column=column, pady=(0, 3))
        self.before_label = ctk.CTkLabel(preview, text="", fg_color=COLORS["surface_alt"], corner_radius=RADIUS["md"])
        self.after_label = ctk.CTkLabel(preview, text="Memuat preview...", fg_color=COLORS["surface_alt"], corner_radius=RADIUS["md"])
        self.before_label.grid(row=1, column=0, sticky="nsew", padx=(0, 4))
        self.after_label.grid(row=1, column=1, sticky="nsew", padx=(4, 0))
        self.after_label.bind("<ButtonPress-1>", self._drag_start)
        self.after_label.bind("<B1-Motion>", self._drag_move)
        self.after_label.bind("<MouseWheel>", self._mouse_zoom)

        controls = ctk.CTkFrame(self, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        controls.pack(fill="x", padx=SPACING["md"], pady=6)
        self.zoom_var = ctk.DoubleVar(value=self.adjustment.zoom)
        self.rotate_var = ctk.DoubleVar(value=self.adjustment.rotation)
        self.x_var = ctk.DoubleVar(value=self.adjustment.offset_x)
        self.y_var = ctk.DoubleVar(value=self.adjustment.offset_y)
        for column, (label, variable, low, high) in enumerate((
            ("ZOOM", self.zoom_var, 0.5, 3.0),
            ("ROTATE", self.rotate_var, -180, 180),
            ("POSISI X", self.x_var, -1, 1),
            ("POSISI Y", self.y_var, -1, 1),
        )):
            controls.grid_columnconfigure(column, weight=1)
            ctk.CTkLabel(controls, text=label, font=(FONT_FAMILY, 9, "bold"), text_color=COLORS["muted"]).grid(row=0, column=column, pady=(6, 0))
            ctk.CTkSlider(controls, variable=variable, from_=low, to=high, command=lambda _value: self._schedule_preview()).grid(row=1, column=column, sticky="ew", padx=6, pady=(2, 6))

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x", padx=SPACING["md"], pady=(0, SPACING["sm"]))
        self.background_var = ctk.StringVar(value=self.config.background)
        ctk.CTkLabel(actions, text="BACKGROUND", font=(FONT_FAMILY, 9, "bold"), text_color=COLORS["muted"]).pack(side="left")
        ctk.CTkEntry(actions, textvariable=self.background_var, width=105).pack(side="left", padx=5)
        secondary_button(actions, "APPLY", self._schedule_preview, width=60).pack(side="left")
        secondary_button(actions, "CROP FOTO ID", self._open_crop, width=100).pack(side="left", padx=(5, 0))
        secondary_button(actions, "REPLACE PHOTO", self._replace_photo, width=112).pack(side="left", padx=5)
        secondary_button(actions, "RESET", self._reset, width=70).pack(side="right", padx=5)
        primary_button(actions, "SAVE ADJUSTMENT", self._save, width=140).pack(side="right")

    def _current_adjustment(self) -> PhotoAdjustment:
        return PhotoAdjustment(
            zoom=float(self.zoom_var.get()), offset_x=float(self.x_var.get()),
            offset_y=float(self.y_var.get()), rotation=float(self.rotate_var.get()),
            crop_box=self.adjustment.crop_box,
            manual_override=True,
        )

    def _current_config(self) -> PhotoProcessingConfig:
        return replace(
            self.config,
            output_width=ID_PHOTO_WIDTH_PX,
            output_height=ID_PHOTO_HEIGHT_PX,
            background=self.background_var.get().strip().upper(),
        )

    def _load_before(self) -> None:
        try:
            with Image.open(self.record.source_path) as image:
                preview = ImageOps.contain(ImageOps.exif_transpose(image).convert("RGB"), (300, 320))
            self.before_image = ctk.CTkImage(preview, size=preview.size)
            self.before_label.configure(image=self.before_image)
        except OSError as exc:
            self.before_label.configure(text=f"Foto tidak dapat dibuka:\n{exc}")

    def _schedule_preview(self) -> None:
        if self._preview_after:
            self.after_cancel(self._preview_after)
        self._preview_after = self.after(180, self._render_preview)

    def _render_preview(self) -> None:
        self._preview_after = None
        try:
            rendered = self.service.render_preview(
                self.record_id, self._current_config(), self._current_adjustment()
            )
            preview = ImageOps.contain(rendered, (260, 300))
            self.after_image = ctk.CTkImage(preview, size=preview.size)
            self.after_label.configure(text="", image=self.after_image)
        except Exception as exc:
            self.after_label.configure(text=str(exc), image=None)

    def _drag_start(self, event: Any) -> None:
        self._drag_origin = (event.x, event.y, self.x_var.get(), self.y_var.get())

    def _drag_move(self, event: Any) -> None:
        if not self._drag_origin:
            return
        x, y, old_x, old_y = self._drag_origin
        self.x_var.set(max(-1, min(1, old_x + (event.x - x) / 260)))
        self.y_var.set(max(-1, min(1, old_y + (event.y - y) / 320)))
        self._schedule_preview()

    def _mouse_zoom(self, event: Any) -> None:
        value = self.zoom_var.get() + (0.08 if event.delta > 0 else -0.08)
        self.zoom_var.set(max(0.5, min(3.0, value)))
        self._schedule_preview()

    def _open_crop(self) -> None:
        InteractiveCropDialog(
            self,
            self.record.source_path,
            self.adjustment.crop_box,
            self._apply_crop,
        )

    def _apply_crop(self, crop_box: tuple[float, float, float, float]) -> None:
        self.adjustment.crop_box = crop_box
        self._schedule_preview()

    def _reset(self) -> None:
        self.adjustment = PhotoAdjustment()
        self.zoom_var.set(1.0); self.rotate_var.set(0.0)
        self.x_var.set(0.0); self.y_var.set(0.0)
        self.background_var.set(self.record.processing_config.background)
        self._schedule_preview()

    def _replace_photo(self) -> None:
        selected = filedialog.askopenfilename(parent=self, filetypes=[("Foto", "*.jpg *.jpeg *.png")])
        if not selected:
            return
        try:
            self.record = self.service.replace_photo(self.record_id, Path(selected))
            self._load_before()
            messagebox.showinfo("Replace Photo", "Foto pengganti disimpan non-destructive. Proses ulang foto untuk membuat alpha mask.", parent=self)
            self.on_saved()
            self.destroy()
        except Exception as exc:
            messagebox.showerror("Replace Photo", str(exc), parent=self)

    def _save(self) -> None:
        try:
            self.service.rerender(
                self.record_id, self._current_config(), self._current_adjustment(),
                save_adjustment=True,
            )
            self.on_saved()
            self.destroy()
        except Exception as exc:
            messagebox.showerror("Manual Photo Editor", str(exc), parent=self)


class IdCardGeneratorPage(ctk.CTkFrame):
    def __init__(self, parent: Any, database: Database, workspace_root: Path) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.database = database
        self.workspace_root = Path(workspace_root).resolve()
        self.service = IdCardPhotoService(database, workspace_root)
        self.template_service = IdCardTemplateService()
        self.task_runner = TaskRunner()
        self.task_kind = ""
        self.workspace_root = Path(workspace_root).resolve()
        self.current_root: Path | None = None
        self.records: list[PhotoRecord] = []
        self.selected_ids: set[int] = set()
        self._preview_images: list[ctk.CTkImage] = []
        self.source_folder_preference_path = self.workspace_root / "data" / "id_card_source_folder.json"
        self.source_var = ctk.StringVar()
        self.remember_source_var = ctk.BooleanVar(value=False)
        self._load_source_folder_preference()

        PageHeader(
            self, "IDCraft Studio",
            "Batch photo processing berbasis MODNet FP32 — offline dan non-destructive",
            compact=True,
        ).pack(fill="x", padx=SPACING["lg"], pady=(3, 1))
        self.tabs = ctk.CTkTabview(
            self, fg_color=COLORS["background"], segmented_button_fg_color=COLORS["surface_alt"],
            segmented_button_selected_color=COLORS["blue"], segmented_button_selected_hover_color=COLORS["blue_hover"],
        )
        self.tabs.pack(fill="both", expand=True, padx=SPACING["lg"], pady=(0, 3))
        photo_tab = self.tabs.add("Photo Processing")
        for name in ("Template Manager", "Generate & Print", "Production History"):
            tab = self.tabs.add(name)
            if name == "Template Manager":
                self.template_manager_tab = TemplateManagerTab(tab, database, self.workspace_root)
                self.template_manager_tab.pack(fill="both", expand=True)
            elif name == "Generate & Print":
                self.template_output_tab = TemplateOutputTab(
                    tab,
                    database,
                    self.workspace_root,
                    lambda: self.records,
                    lambda: self.selected_ids,
                    status_callback=self._set_photo_export_status,
                )
                self.template_output_tab.pack(fill="both", expand=True)
            else:
                self.production_history_tab = ProductionHistoryTab(
                    tab,
                    database,
                    self.workspace_root,
                    reprint_callback=self.template_output_tab.reprint_details,
                )
                self.production_history_tab.pack(fill="both", expand=True)
        self._build_photo_tab(photo_tab)
        self.after(120, self._poll_events)

    def _build_photo_tab(self, parent: Any) -> None:
        self.photo_content = ctk.CTkFrame(parent, fg_color=COLORS["background"], corner_radius=0)
        self.photo_content.pack(fill="both", expand=True)
        content = self.photo_content

        source = ctk.CTkFrame(content, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        source.pack(fill="x", pady=(2, 3))
        source.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(source, text="SOURCE FOLDER", font=(FONT_FAMILY, 9, "bold"), text_color=COLORS["muted"]).grid(row=0, column=0, padx=(8, 5), pady=4)
        ctk.CTkEntry(source, textvariable=self.source_var).grid(row=0, column=1, sticky="ew", pady=6)
        secondary_button(source, "PILIH", self.choose_folder, width=65, height=26, font=(FONT_FAMILY, 9, "bold")).grid(row=0, column=2, padx=5)
        primary_button(source, "SCAN FOLDER", self.scan_folder, width=105, height=26, font=(FONT_FAMILY, 9, "bold")).grid(row=0, column=3, padx=(0, 6))
        ctk.CTkCheckBox(
            source,
            text="REMEMBER SOURCE FOLDER",
            variable=self.remember_source_var,
            command=self._save_source_folder_preference,
            width=180,
            height=22,
            checkbox_width=18,
            checkbox_height=18,
            font=(FONT_FAMILY, 8, "bold"),
            fg_color=COLORS["blue"],
            hover_color=COLORS["blue_hover"],
        ).grid(row=1, column=1, sticky="w", padx=(0, 6), pady=(0, 4))

        cards = ctk.CTkFrame(content, fg_color="transparent")
        cards.pack(fill="x", pady=(0, 3))
        self.cards: dict[str, StatCard] = {}
        for index, (label, accent) in enumerate((
            ("TOTAL", COLORS["blue"]), ("READY", COLORS["success"]),
            ("REVIEW", COLORS["yellow"]), ("ERROR", COLORS["danger"]),
        )):
            cards.grid_columnconfigure(index, weight=1)
            self.cards[label] = StatCard(cards, label, accent, compact=True, dense=True)
            self.cards[label].grid(row=0, column=index, sticky="ew", padx=3)

        filters = ctk.CTkFrame(content, fg_color="transparent")
        filters.pack(fill="x", pady=(0, 3))
        self.search_var = ctk.StringVar()
        self.search_var.trace_add("write", lambda *_args: self._refresh_table())
        ctk.CTkEntry(filters, textvariable=self.search_var, placeholder_text="Cari EMPLID, nama, cabang...", width=245, height=26).pack(side="left")
        self.filter_var = ctk.StringVar(value="ALL")
        ctk.CTkOptionMenu(filters, variable=self.filter_var, values=["ALL", "READY", "REVIEW", "ERROR"], command=lambda _value: self._refresh_table(), width=100, height=26, fg_color=COLORS["blue"], button_color=COLORS["blue_hover"]).pack(side="left", padx=4)
        secondary_button(filters, "SELECT ALL", self.select_all, width=90, height=26, font=(FONT_FAMILY, 9, "bold")).pack(side="left")
        secondary_button(filters, "DESELECT ALL", self.deselect_all, width=100, height=26, font=(FONT_FAMILY, 9, "bold")).pack(side="left", padx=(4, 0))
        secondary_button(filters, "COPY TABLE", self.copy_table, width=90, height=26, font=(FONT_FAMILY, 9, "bold")).pack(side="left", padx=4)
        self.progress = ctk.CTkProgressBar(filters, width=135, height=8)
        self.progress.set(0)
        self.progress.pack(side="right", padx=(6, 0))
        self.progress_text = ctk.StringVar(value="Siap")
        ctk.CTkLabel(filters, textvariable=self.progress_text, text_color=COLORS["muted"], font=(FONT_FAMILY, 10)).pack(side="right")

        self.photo_body = ctk.CTkFrame(content, fg_color="transparent")
        body = self.photo_body
        body.grid_columnconfigure(0, weight=3)
        body.grid_columnconfigure(1, weight=2)
        body.grid_rowconfigure(0, weight=1)
        self.table = DataTable(body, [
            ("selected", "✓", 42), ("emplid", "EMPLID", 90), ("name", "NAMA", 170),
            ("branch", "CABANG", 110), ("status", "STATUS", 75), ("notes", "NOTES", 260),
        ])
        self.table.tree.configure(selectmode="extended")
        self.table.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.table.tree.bind("<Button-1>", self._table_click, add="+")
        self.table.tree.bind("<ButtonRelease-1>", self._table_release, add="+")
        self.table.tree.bind("<<TreeviewSelect>>", lambda _event: self._show_preview())
        self.table.tree.bind("<Double-1>", lambda _event: self.manual_edit())

        preview = ctk.CTkFrame(body, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        preview.grid(row=0, column=1, sticky="nsew")
        preview.grid_columnconfigure((0, 1), weight=1)
        preview.grid_rowconfigure(1, weight=1)
        for column, text in enumerate((
            "ORIGINAL",
            f"PROCESSED · {ID_PHOTO_WIDTH_MM:g} × {ID_PHOTO_HEIGHT_MM:g} MM",
        )):
            ctk.CTkLabel(preview, text=text, font=(FONT_FAMILY, 9, "bold"), text_color=COLORS["navy"]).grid(row=0, column=column, pady=3)
        self.original_preview = ctk.CTkLabel(preview, text="Pilih foto", fg_color=COLORS["surface_alt"])
        self.processed_preview = ctk.CTkLabel(preview, text="Belum diproses", fg_color=COLORS["surface_alt"])
        self.original_preview.grid(row=1, column=0, sticky="nsew", padx=(4, 2), pady=(0, 4))
        self.processed_preview.grid(row=1, column=1, sticky="nsew", padx=(2, 4), pady=(0, 4))
        self.save_photo_button = secondary_button(
            preview, "SAVE FOTO", self.save_processed_photo, width=110, height=28,
            state="disabled",
        )
        self.save_photo_button.grid(row=2, column=1, sticky="e", padx=(2, 4), pady=(0, 4))

        config = ctk.CTkFrame(content, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        self.width_mm_var = ctk.StringVar(value=f"{ID_PHOTO_WIDTH_MM:g}")
        self.height_mm_var = ctk.StringVar(value=f"{ID_PHOTO_HEIGHT_MM:g}")
        self.head_margin_var = ctk.StringVar(value="10")
        self.background_preset_var = ctk.StringVar(value="Biru")
        self.custom_hex_var = ctk.StringVar(value="#6486BF")
        self.smart_face_var = ctk.BooleanVar(value=True)
        self.auto_align_var = ctk.BooleanVar(value=True)
        self.face_size_var = ctk.StringVar(value="42")
        for column, (label, variable, width, state) in enumerate((
            ("WIDTH MM", self.width_mm_var, 65, "disabled"),
            ("HEIGHT MM", self.height_mm_var, 65, "disabled"),
            ("HEADROOM %", self.head_margin_var, 70, "normal"),
        )):
            ctk.CTkLabel(config, text=label, font=(FONT_FAMILY, 8, "bold"), text_color=COLORS["muted"]).grid(row=0, column=column * 2, padx=(6, 2), pady=4)
            ctk.CTkEntry(config, textvariable=variable, width=width, height=24, state=state).grid(row=0, column=column * 2 + 1, pady=4)
        ctk.CTkLabel(config, text="BACKGROUND", font=(FONT_FAMILY, 8, "bold"), text_color=COLORS["muted"]).grid(row=0, column=6, padx=(8, 2))
        ctk.CTkOptionMenu(config, variable=self.background_preset_var, values=list(BACKGROUND_PRESETS), width=115, height=24, fg_color=COLORS["blue"], button_color=COLORS["blue_hover"]).grid(row=0, column=7)
        ctk.CTkEntry(config, textvariable=self.custom_hex_var, width=85, height=24).grid(row=0, column=8, padx=4)
        ctk.CTkCheckBox(
            config, text="SMART FACE CROP", variable=self.smart_face_var,
            width=122, height=22, checkbox_width=18, checkbox_height=18,
            font=(FONT_FAMILY, 8, "bold"), fg_color=COLORS["blue"],
            hover_color=COLORS["blue_hover"],
        ).grid(row=0, column=9, padx=(5, 2))
        ctk.CTkCheckBox(
            config, text="AUTO ALIGN", variable=self.auto_align_var,
            width=100, height=22, checkbox_width=18, checkbox_height=18,
            font=(FONT_FAMILY, 8, "bold"), fg_color=COLORS["blue"],
            hover_color=COLORS["blue_hover"],
        ).grid(row=0, column=10, padx=2)
        ctk.CTkLabel(config, text="FACE SIZE %", font=(FONT_FAMILY, 8, "bold"), text_color=COLORS["muted"]).grid(row=0, column=11, padx=(5, 2))
        ctk.CTkEntry(config, textvariable=self.face_size_var, width=50, height=24).grid(row=0, column=12, padx=(0, 5))

        actions = ctk.CTkFrame(
            content,
            height=42,
            fg_color=COLORS["surface"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=RADIUS["md"],
        )
        self.action_bar = actions
        actions.pack_propagate(False)
        main_actions = ctk.CTkFrame(actions, fg_color="transparent", height=42)
        main_actions.pack(fill="x", side="top")
        button_font = (FONT_FAMILY, 9, "bold")
        primary_button(main_actions, "PROCESS SELECTED", lambda: self.process(False), width=138, height=28, font=button_font).pack(side="left", padx=(6, 2), pady=6)
        primary_button(
            main_actions, "PRINT TO", self.export_selected_pdf, width=90, height=28, font=button_font,
            fg_color=COLORS["success"], hover_color="#0F5F3A", text_color=COLORS["surface"],
        ).pack(side="left", padx=2, pady=6)
        secondary_button(
            main_actions, "MANUAL EDIT", self.manual_edit, width=100, height=28, font=button_font,
        ).pack(side="left", padx=2, pady=6)
        self.view_output_button = secondary_button(
            main_actions, "VIEW OUTPUT", self.open_last_output, width=105, height=28,
            font=button_font, state="disabled",
        )
        self.view_output_button.pack(side="left", padx=2, pady=6)
        self.more_actions_button = secondary_button(
            main_actions, "MORE >", self.toggle_more_actions, width=82, height=28, font=button_font,
        )
        self.more_actions_button.pack(side="left", padx=2, pady=6)
        self.more_actions = ctk.CTkFrame(actions, fg_color="transparent")
        secondary_button(self.more_actions, "PROCESS ALL", lambda: self.process(True), width=105, height=28, font=button_font).pack(side="left", padx=2, pady=6)
        secondary_button(self.more_actions, "REPLACE PHOTO", self.replace_photo, width=110, height=28, font=button_font).pack(side="left", padx=2, pady=6)
        secondary_button(self.more_actions, "REAPPLY AUTO CROP", self.reapply_auto_crop, width=135, height=28, font=button_font).pack(side="left", padx=2, pady=6)
        secondary_button(self.more_actions, "RETRY", self.retry, width=70, height=28, font=button_font).pack(side="left", padx=2, pady=6)
        secondary_button(self.more_actions, "PRINT ALL", self.export_all_pdf, width=100, height=28, font=button_font).pack(side="left", padx=2, pady=6)
        secondary_button(self.more_actions, "PRINT LABEL", self.template_output_tab.open_label_print, width=105, height=28, font=button_font).pack(side="left", padx=2, pady=6)
        self.delete_error_button = secondary_button(
            self.more_actions, "DELETE ERROR", self.delete_selected_errors, width=110, height=28,
            fg_color=COLORS["danger"], font=button_font,
        )
        self.delete_error_button.pack(side="left", padx=2, pady=6)
        self.cancel_button = secondary_button(main_actions, "CANCEL", self.cancel, width=75, height=28, fg_color=COLORS["danger"], state="disabled")
        self.cancel_button.configure(font=button_font)
        self.cancel_button.pack(side="right", padx=6, pady=6)

        actions.pack(fill="x", side="bottom", pady=(2, 3))
        config.pack(fill="x", side="bottom", pady=(2, 1))
        body.pack(fill="both", expand=True)

    def _set_photo_export_status(self, message: str) -> None:
        if hasattr(self, "progress_text"):
            self.progress_text.set(message)
        if message.startswith("Export selesai") and hasattr(self, "production_history_tab"):
            self.production_history_tab.refresh()
            output_tab = getattr(self, "template_output_tab", None)
            output = getattr(output_tab, "last_output_path", None)
            if hasattr(self, "view_output_button") and output and output.is_dir():
                self.view_output_button.configure(state="normal")

    def toggle_more_actions(self) -> None:
        if self.more_actions.winfo_manager():
            self.more_actions.pack_forget()
            self.action_bar.configure(height=42)
            self.more_actions_button.configure(text="MORE >")
        else:
            self.more_actions.pack(side="top", fill="x", padx=4)
            self.action_bar.configure(height=82)
            self.more_actions_button.configure(text="HIDE <")

    def open_last_output(self) -> None:
        output = getattr(self.template_output_tab, "last_output_path", None)
        if not output or not output.is_dir():
            messagebox.showinfo("Output", "Belum ada folder output hasil export.", parent=self)
            return
        if hasattr(os, "startfile"):
            os.startfile(output)  # type: ignore[attr-defined]
        else:
            messagebox.showinfo("Output", str(output), parent=self)

    def delete_selected_errors(self) -> None:
        errors = [
            record for record in self.records
            if record.id in self.selected_ids and record.status is PhotoStatus.ERROR
        ]
        if not errors:
            messagebox.showinfo("Delete Error", "Centang minimal satu record ERROR terlebih dahulu.", parent=self)
            return
        if not messagebox.askyesno(
            "Delete Error",
            f"Hapus {len(errors)} record ERROR dari histori foto? File sumber tidak dihapus.",
            parent=self,
        ):
            return
        deleted = self.service.repository.delete_records(record.id for record in errors)
        self.selected_ids.difference_update(record.id for record in errors)
        self._load_records()
        self.progress_text.set(f"{deleted} record ERROR dihapus")

    def export_selected_pdf(self) -> None:
        """Export checked rows or the active table row from Photo Processing."""
        table_selection = self.table.tree.selection()
        if table_selection:
            self.selected_ids.update(int(item) for item in table_selection)
        self.template_output_tab.generate(False)

    def export_all_pdf(self) -> None:
        self.template_output_tab.generate(True)

    def _build_template_tab(self, parent: Any) -> None:
        content = ctk.CTkFrame(parent, fg_color=COLORS["background"])
        content.pack(fill="both", expand=True, padx=SPACING["lg"], pady=SPACING["md"])

        PageHeader(
            content,
            "GENERATE & PRINT ID CARD",
            "Gunakan template PDF PSA; isi foto hasil proses, NIK, dan nama karyawan.",
            compact=True,
        ).pack(fill="x", pady=(0, SPACING["md"]))

        form = ctk.CTkFrame(
            content,
            fg_color=COLORS["surface"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=RADIUS["md"],
        )
        form.pack(fill="x", pady=(0, SPACING["md"]))
        form.grid_columnconfigure(1, weight=1)

        self.template_path_var = ctk.StringVar(value=str(DEFAULT_ID_CARD_TEMPLATE))
        self.template_output_var = ctk.StringVar(
            value=str(self.workspace_root / "output" / "id_cards")
        )
        for row, (label, variable, button_label, command) in enumerate((
            ("TEMPLATE PDF", self.template_path_var, "BROWSE", self._browse_template),
            ("OUTPUT FOLDER", self.template_output_var, "BROWSE", self._browse_template_output),
        )):
            ctk.CTkLabel(
                form, text=label, font=(FONT_FAMILY, 9, "bold"), text_color=COLORS["muted"],
            ).grid(row=row, column=0, padx=(12, 8), pady=9, sticky="w")
            ctk.CTkEntry(form, textvariable=variable).grid(row=row, column=1, padx=4, pady=9, sticky="ew")
            secondary_button(form, button_label, command, width=82, height=28).grid(
                row=row, column=2, padx=(4, 12), pady=9,
            )

        ctk.CTkLabel(
            content,
            text="Output menggunakan ukuran halaman template (154.20 x 243.78 pt / 54.4 x 85.9 mm). "
            "Pastikan foto sudah berstatus READY sebelum generate.",
            text_color=COLORS["muted"], justify="left", anchor="w",
        ).pack(fill="x", pady=(0, SPACING["md"]))

        actions = ctk.CTkFrame(content, fg_color="transparent")
        actions.pack(fill="x")
        primary_button(
            actions, "GENERATE SELECTED", lambda: self.generate_cards(False), width=155, height=32,
        ).pack(side="left", padx=(0, 6))
        secondary_button(
            actions, "GENERATE ALL", lambda: self.generate_cards(True), width=120, height=32,
        ).pack(side="left")
        self.template_status_var = ctk.StringVar(value="Belum ada output")
        ctk.CTkLabel(
            actions, textvariable=self.template_status_var, text_color=COLORS["muted"],
        ).pack(side="left", padx=12)

    def _browse_template(self) -> None:
        selected = filedialog.askopenfilename(
            parent=self,
            title="Pilih template ID card",
            filetypes=[("PDF", "*.pdf")],
        )
        if selected:
            self.template_path_var.set(selected)

    def _browse_template_output(self) -> None:
        selected = filedialog.askdirectory(parent=self, title="Pilih folder output ID card")
        if selected:
            self.template_output_var.set(selected)

    def generate_cards(self, all_records: bool) -> None:
        if self.task_runner.running:
            return
        template_path = Path(self.template_path_var.get().strip())
        output_dir = Path(self.template_output_var.get().strip())
        records = [
            record for record in self.records
            if all_records or record.id in self.selected_ids
        ]
        if not records:
            messagebox.showinfo("Generate ID Card", "Pilih minimal satu foto.", parent=self)
            return
        missing = [record.employee_name for record in records if not record.processed_path]
        if missing:
            messagebox.showinfo(
                "Generate ID Card",
                "Foto berikut belum diproses:\n" + "\n".join(missing[:12]),
                parent=self,
            )
            return
        self.task_kind = "template"
        self.template_status_var.set("Membuat PDF...")
        self._start_task(
            lambda progress, cancel: self.template_service.generate_many(
                records, template_path, output_dir, progress, cancel,
            )
        )

    def _config(self) -> PhotoProcessingConfig:
        background = BACKGROUND_PRESETS[self.background_preset_var.get()]
        if background == "CUSTOM":
            background = self.custom_hex_var.get().strip()
        config = PhotoProcessingConfig(
            output_width=ID_PHOTO_WIDTH_PX, output_height=ID_PHOTO_HEIGHT_PX,
            head_margin=float(self.head_margin_var.get()) / 100, background=background,
            smart_face_crop=bool(self.smart_face_var.get()),
            auto_alignment=bool(self.auto_align_var.get()),
            face_size=float(self.face_size_var.get()) / 100,
        )
        config.validate()
        return config

    def _load_source_folder_preference(self) -> None:
        try:
            payload = json.loads(self.source_folder_preference_path.read_text(encoding="utf-8"))
            remember = bool(payload.get("remember", False))
            folder = str(payload.get("folder", "")).strip()
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            return
        self.remember_source_var.set(remember)
        if remember and folder and Path(folder).is_dir():
            self.source_var.set(folder)

    def _save_source_folder_preference(self) -> None:
        remember = bool(self.remember_source_var.get())
        folder = self.source_var.get().strip() if remember else ""
        if folder and not Path(folder).is_dir():
            folder = ""
        payload = {"remember": remember, "folder": folder}
        try:
            self.source_folder_preference_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.source_folder_preference_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            temporary.replace(self.source_folder_preference_path)
        except OSError:
            pass

    def choose_folder(self) -> None:
        selected = filedialog.askdirectory(parent=self)
        if selected:
            self.source_var.set(selected)
            if self.remember_source_var.get():
                self._save_source_folder_preference()

    def scan_folder(self) -> None:
        if self.task_runner.running:
            return
        root = Path(self.source_var.get().strip())
        if self.remember_source_var.get():
            self._save_source_folder_preference()
        self.task_kind = "scan"
        self._start_task(lambda progress, cancel: self.service.scan(root, progress, cancel))

    def process(self, all_records: bool) -> None:
        if self.task_runner.running:
            return
        try:
            config = self._config()
        except (ValueError, KeyError) as exc:
            messagebox.showerror("Photo Processing", str(exc), parent=self)
            return
        ids = [record.id for record in self.records if all_records or record.id in self.selected_ids]
        if not ids:
            messagebox.showinfo("Photo Processing", "Pilih minimal satu foto.", parent=self)
            return
        self.task_kind = "process"
        self._start_task(lambda progress, cancel: self.service.process(ids, config, progress, cancel))

    def reapply_auto_crop(self) -> None:
        if self.task_runner.running:
            return
        ids = [record.id for record in self.records if record.id in self.selected_ids]
        if not ids:
            messagebox.showinfo("Reapply Auto Crop", "Pilih minimal satu foto.", parent=self)
            return
        if not messagebox.askyesno(
            "Reapply Auto Crop",
            "Adjustment manual pada foto terpilih akan direset dan Smart Face Crop diterapkan ulang. Lanjutkan?",
            parent=self,
        ):
            return
        try:
            config = self._config()
        except (ValueError, KeyError) as exc:
            messagebox.showerror("Reapply Auto Crop", str(exc), parent=self)
            return
        self.task_kind = "process"
        self._start_task(
            lambda progress, cancel: self.service.reapply_auto_crop(
                ids, config, progress, cancel
            )
        )

    def _start_task(self, target: Any) -> None:
        self.progress.set(0)
        self.cancel_button.configure(state="normal")
        try:
            self.task_runner.start(target)
        except RuntimeError as exc:
            messagebox.showwarning("Photo Processing", str(exc), parent=self)

    def cancel(self) -> None:
        self.task_runner.token.cancel()
        self.progress_text.set("Membatalkan setelah foto aktif selesai...")

    def _poll_events(self) -> None:
        try:
            while True:
                event = self.task_runner.events.get_nowait()
                if event.kind == "progress":
                    percent, message = event.payload
                    self.progress.set(percent / 100)
                    self.progress_text.set(message)
                elif event.kind == "success":
                    if self.task_kind == "scan":
                        self.current_root = event.payload.root
                    self._load_records()
                    cancelled = getattr(event.payload, "cancelled", False)
                    self.progress_text.set("Dibatalkan" if cancelled else "Selesai")
                    if self.task_kind == "template":
                        count = len(event.payload)
                        self.template_status_var.set(
                            "Dibatalkan" if cancelled else f"Selesai: {count} PDF"
                        )
                    self.cancel_button.configure(state="disabled")
                elif event.kind == "error":
                    exc, _traceback = event.payload
                    self.progress_text.set("Gagal")
                    if self.task_kind == "template":
                        self.template_status_var.set(f"Gagal: {exc}")
                    self.cancel_button.configure(state="disabled")
                    messagebox.showerror("IDCraft Studio", str(exc), parent=self)
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(120, self._poll_events)

    def _load_records(self) -> None:
        self.records = self.service.repository.list_records(self.current_root)
        valid_ids = {record.id for record in self.records}
        self.selected_ids.intersection_update(valid_ids)
        self._refresh_table()
        counts = {status.value: 0 for status in PhotoStatus}
        for record in self.records:
            counts[record.status.value] += 1
        self.cards["TOTAL"].set(len(self.records))
        for status in PhotoStatus:
            self.cards[status.value].set(counts[status.value])

    def _filtered_records(self) -> list[PhotoRecord]:
        query = self.search_var.get().strip().casefold()
        status = self.filter_var.get()
        return [record for record in self.records if
            (status == "ALL" or record.status.value == status) and
            (not query or query in " ".join((record.emplid, record.employee_name, record.branch, record.notes)).casefold())]

    def _refresh_table(self) -> None:
        selection = tuple(self.table.tree.selection())
        self.table.tree.delete(*self.table.tree.get_children())
        for index, record in enumerate(self._filtered_records()):
            self.table.tree.insert(
                "", "end", iid=str(record.id),
            values=("[x]" if record.id in self.selected_ids else "[ ]", record.emplid, record.employee_name, record.branch, record.status.value, record.notes),
                tags=("even" if index % 2 == 0 else "odd",),
            )
        self.table.tree.tag_configure("even", background=COLORS["surface"])
        self.table.tree.tag_configure("odd", background=COLORS["surface_alt"])
        restored = [item for item in selection if self.table.tree.exists(item)]
        if restored:
            self.table.tree.selection_set(restored)
            self.table.tree.focus(restored[0])
            self.table.tree.see(restored[0])
        self._show_preview()

    def _table_click(self, event: Any) -> str | None:
        tree = self.table.tree
        if tree.identify_region(event.x, event.y) != "cell":
            return None
        item = tree.identify_row(event.y)
        if not item:
            return None
        if tree.identify_column(event.x) != "#1":
            return None

        # Keep the clicked row as the active preview row while rebuilding the
        # table. Without this, checkbox clicks clear Treeview selection before
        # _refresh_table() can restore it, so the review panel goes blank.
        tree.selection_set(item)
        record_id = int(item)
        if record_id in self.selected_ids:
            self.selected_ids.remove(record_id)
        else:
            self.selected_ids.add(record_id)
        self._refresh_table()
        return "break"

    def _table_release(self, event: Any) -> None:
        tree = self.table.tree
        if tree.identify_region(event.x, event.y) == "cell" and tree.identify_row(event.y):
            # Treeview's native selection binding runs after ButtonPress. Run
            # once the event queue is idle so clicking an already-selected row
            # also refreshes the review preview.
            self.after_idle(self._show_preview)

    def select_all(self) -> None:
        visible = {record.id for record in self._filtered_records()}
        self.selected_ids.update(visible)
        self._refresh_table()

    def deselect_all(self) -> None:
        self.selected_ids.clear()
        self._refresh_table()

    def copy_table(self) -> None:
        lines = ["EMPLID\tNama\tCabang\tStatus\tNotes"]
        lines.extend("\t".join((r.emplid, r.employee_name, r.branch, r.status.value, r.notes)) for r in self._filtered_records())
        self.clipboard_clear(); self.clipboard_append("\n".join(lines))
        self.progress_text.set("Tabel disalin")

    def _active_record(self) -> PhotoRecord | None:
        selected = self.table.tree.selection()
        if not selected:
            return None
        record_id = int(selected[0])
        return next((record for record in self.records if record.id == record_id), None)

    def _show_preview(self) -> None:
        if hasattr(self, "delete_error_button"):
            has_error = any(
                record.id in self.selected_ids and record.status is PhotoStatus.ERROR
                for record in self.records
            )
            self.delete_error_button.configure(state="normal" if has_error else "disabled")
        record = self._active_record()
        if not record:
            self._preview_images.clear()
            self.original_preview.configure(text="Pilih foto", image=None)
            self.processed_preview.configure(text="Belum diproses", image=None)
            self.save_photo_button.configure(state="disabled")
            return
        self._preview_images.clear()
        self._set_preview(self.original_preview, record.source_path, "Foto tidak tersedia")
        self._set_preview(self.processed_preview, record.processed_path, "Belum diproses")
        self.save_photo_button.configure(
            state="normal" if record.processed_path and Path(record.processed_path).is_file() else "disabled"
        )

    def _set_preview(self, label: Any, path: Path | None, fallback: str) -> None:
        try:
            if not path:
                raise OSError
            with Image.open(path) as image:
                preview = ImageOps.contain(image.convert("RGBA"), (230, 280))
            ctk_image = ctk.CTkImage(preview, size=preview.size)
            self._preview_images.append(ctk_image)
            label.configure(text="", image=ctk_image)
        except OSError:
            label.configure(text=fallback, image=None)

    def save_processed_photo(self) -> None:
        record = self._active_record()
        if not record or not record.processed_path:
            messagebox.showinfo("Save Foto", "Pilih foto yang sudah diproses terlebih dahulu.", parent=self)
            return
        source = Path(record.processed_path)
        if not source.is_file():
            messagebox.showinfo("Save Foto", "File foto hasil proses tidak ditemukan.", parent=self)
            return
        selected = filedialog.asksaveasfilename(
            parent=self,
            title="Simpan Foto Hasil Proses",
            defaultextension=".png",
            filetypes=[("PNG", "*.png")],
            initialfile=source.name,
        )
        if not selected:
            return
        target = Path(selected)
        if target.suffix.lower() != ".png":
            target = target.with_suffix(".png")
        if target.exists() and not messagebox.askyesno(
            "Timpa Foto", f"File sudah ada:\n{target.name}\n\nTimpa file ini?", parent=self
        ):
            return
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(source) as image:
                image.save(
                    target,
                    format="PNG",
                    optimize=True,
                    dpi=image.info.get("dpi", (ID_PHOTO_DPI, ID_PHOTO_DPI)),
                )
            messagebox.showinfo("Save Foto", f"Foto hasil proses tersimpan di:\n{target}", parent=self)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Save Foto", str(exc), parent=self)

    def manual_edit(self) -> None:
        record = self._active_record()
        if not record:
            messagebox.showinfo("Manual Edit", "Pilih satu foto pada tabel.", parent=self)
        elif not record.alpha_cache_key:
            messagebox.showinfo("Manual Edit", "Proses foto terlebih dahulu agar alpha mask tersedia.", parent=self)
        else:
            ManualPhotoEditor(self, self.service, record.id, self._load_records)

    def replace_photo(self) -> None:
        record = self._active_record()
        if not record:
            messagebox.showinfo("Replace Photo", "Pilih satu foto pada tabel.", parent=self); return
        selected = filedialog.askopenfilename(parent=self, filetypes=[("Foto", "*.jpg *.jpeg *.png")])
        if selected:
            try:
                self.service.replace_photo(record.id, Path(selected)); self._load_records()
            except Exception as exc:
                messagebox.showerror("Replace Photo", str(exc), parent=self)

    def retry(self) -> None:
        error_ids = [r.id for r in self.records if r.status is PhotoStatus.ERROR and (not self.selected_ids or r.id in self.selected_ids)]
        if not error_ids:
            messagebox.showinfo("Retry", "Tidak ada foto ERROR yang dipilih.", parent=self); return
        self.selected_ids = set(error_ids)
        self.process(False)

    def refresh(self) -> None:
        if self.current_root:
            self._load_records()

    def shutdown(self) -> None:
        if self.task_runner.running:
            self.task_runner.token.cancel()
        if hasattr(self, "template_output_tab"):
            self.template_output_tab.shutdown()
