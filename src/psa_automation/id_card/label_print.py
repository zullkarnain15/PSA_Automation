from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import pymupdf as fitz

from psa_automation.database import Database
from psa_automation.id_card.production_history import ProductionHistoryRepository
from psa_automation.id_card.scanner import parse_photo_filename
from psa_automation.id_card.template_studio import _font_path, mm_to_pt


@dataclass(frozen=True, slots=True)
class LabelPreset:
    name: str
    page_width_mm: float
    page_height_mm: float
    label_width_mm: float
    label_height_mm: float
    columns: int
    rows: int
    margin_left_mm: float
    margin_top_mm: float
    horizontal_pitch_mm: float
    vertical_pitch_mm: float

    @property
    def capacity(self) -> int:
        return self.columns * self.rows


LABEL_PRESETS: dict[str, LabelPreset] = {
    "Tom & Jerry 103": LabelPreset("Tom & Jerry 103", 204, 165, 64, 32, 3, 4, 2, 9, 68, 38),
    "Tom & Jerry 121": LabelPreset("Tom & Jerry 121", 165, 210, 75, 38, 2, 5, 6, 6, 78, 40),
}


@dataclass(frozen=True, slots=True)
class LabelEmployee:
    nik: str
    employee_name: str
    first_name: str


@dataclass(frozen=True, slots=True)
class LabelBranchGroup:
    key: str
    branch_name: str
    employees: tuple[LabelEmployee, ...]


@dataclass(frozen=True, slots=True)
class LabelPlacement:
    page_index: int
    position_index: int
    x_mm: float
    y_mm: float
    branch_name: str
    names: tuple[str, ...]
    label_index: int
    label_total: int


@dataclass(frozen=True, slots=True)
class LabelLayout:
    preset: LabelPreset
    placements: tuple[LabelPlacement, ...]
    review_rows: tuple[dict[str, Any], ...]
    selected_branch_count: int
    selected_employee_count: int
    up_text: str
    hal_text: str
    offset_x_mm: float
    offset_y_mm: float
    start_position: int

    @property
    def label_count(self) -> int:
        return len(self.placements)

    @property
    def sheet_count(self) -> int:
        return max((item.page_index for item in self.placements), default=-1) + 1


def normalize_branch(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).upper()


def first_name(value: str) -> str:
    normalized = re.sub(r"\s+", " ", str(value or "").strip())
    return normalized.split(" ", 1)[0].title() if normalized else ""


class LabelCalibrationStore:
    def __init__(self, workspace_root: Path) -> None:
        self.path = Path(workspace_root).resolve() / "config" / "id_card_label_calibration.json"

    def _load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            return {}

    @staticmethod
    def _key(preset_name: str, printer_name: str) -> str:
        return f"{preset_name}|{printer_name.strip() or 'Default Printer'}"

    def get(self, preset_name: str, printer_name: str) -> tuple[float, float]:
        value = self._load().get(self._key(preset_name, printer_name), {})
        try:
            return float(value.get("x", 0)), float(value.get("y", 0))
        except (AttributeError, TypeError, ValueError):
            return 0.0, 0.0

    def save(self, preset_name: str, printer_name: str, offset_x_mm: float, offset_y_mm: float) -> None:
        payload = self._load()
        payload[self._key(preset_name, printer_name)] = {"x": round(float(offset_x_mm), 1), "y": round(float(offset_y_mm), 1)}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def reset(self, preset_name: str, printer_name: str) -> None:
        payload = self._load()
        payload.pop(self._key(preset_name, printer_name), None)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


class LabelPrintService:
    """Builds, previews, exports, and prints labels from immutable production details."""

    def __init__(self, database: Database, workspace_root: Path) -> None:
        self.database = database
        self.workspace_root = Path(workspace_root).resolve()
        self.history = ProductionHistoryRepository(database, self.workspace_root)
        self.calibration = LabelCalibrationStore(self.workspace_root)

    def batches(self) -> list[dict[str, Any]]:
        return self.history.list_batches(limit=500)

    def groups_for_batch(self, batch_id: int) -> tuple[list[LabelBranchGroup], list[dict[str, Any]]]:
        groups: dict[str, list[LabelEmployee]] = {}
        review: list[dict[str, Any]] = []
        seen_nik: set[str] = set()
        for detail in self.history.list_details(batch_id):
            nik = str(detail.get("nik") or "").strip()
            name = re.sub(r"\s+", " ", str(detail.get("employee_name") or "").strip())
            if detail.get("status") != "SUCCESS":
                review.append({"nik": nik, "employee_name": name, "reason": f"Status produksi {detail.get('status', '')}."})
                continue
            if not nik or not name:
                review.append({"nik": nik, "employee_name": name, "reason": "NIK atau nama tidak tersedia."})
                continue
            if nik in seen_nik:
                continue
            seen_nik.add(nik)
            branch = normalize_branch(detail.get("branch"))
            snapshot_data: dict[str, Any] = {}
            try:
                snapshot = json.loads(detail.get("snapshot_json") or "{}")
                snapshot_data = dict(snapshot.get("data") or {})
            except (TypeError, ValueError, json.JSONDecodeError):
                snapshot_data = {}
            if not branch:
                branch = normalize_branch(snapshot_data.get("branch") or snapshot_data.get("cabang"))
            if not branch:
                try:
                    photo_reference = detail.get("photo_reference") or snapshot_data.get("photo_path") or ""
                    _, parsed_name, parsed_branch = parse_photo_filename(Path(str(photo_reference)))
                    name = name or parsed_name
                    branch = normalize_branch(parsed_branch)
                except (OSError, ValueError):
                    branch = ""
            if not branch:
                review.append({"nik": nik, "employee_name": name, "reason": "Cabang tidak tersedia atau format foto tidak valid."})
                continue
            employee = LabelEmployee(nik, name, first_name(name))
            groups.setdefault(branch, []).append(employee)
        result = [
            LabelBranchGroup(key, key, tuple(sorted(items, key=lambda item: (item.employee_name.casefold(), item.nik))))
            for key, items in sorted(groups.items())
        ]
        return result, review

    @staticmethod
    def _font(bold: bool) -> tuple[Path | None, str]:
        path = _font_path("Gill Sans", bold, False)
        return path, "hebo" if bold else "helv"

    @classmethod
    def _fits(cls, text: str, width_pt: float, height_pt: float, size: float, bold: bool) -> bool:
        fontfile, fontname = cls._font(bold)
        document = fitz.open()
        try:
            page = document.new_page(width=max(width_pt + 2, 8), height=max(height_pt + 2, 8))
            result = page.insert_textbox(
                fitz.Rect(1, 1, width_pt + 1, height_pt + 1),
                text,
                fontfile=str(fontfile) if fontfile else None,
                fontname=fontname,
                fontsize=size,
                align=fitz.TEXT_ALIGN_LEFT,
                color=(0, 0, 0),
            )
            return result >= 0
        finally:
            document.close()

    @classmethod
    def _fit_size(cls, text: str, width_mm: float, height_mm: float, maximum: float, minimum: float, bold: bool) -> float:
        width_pt, height_pt = mm_to_pt(width_mm), mm_to_pt(height_mm)
        size = float(maximum)
        while size > minimum and not cls._fits(text, width_pt, height_pt, size, bold):
            size = max(float(minimum), round(size - 0.25, 2))
        return size

    @classmethod
    def _pack_names(cls, names: list[str], preset: LabelPreset) -> list[tuple[str, ...]]:
        body_width = preset.label_width_mm - 4
        body_height = preset.label_height_mm - 19
        chunks: list[tuple[str, ...]] = []
        current: list[str] = []
        for name in names:
            candidate = ", ".join([*current, name])
            if current and not cls._fits(candidate, mm_to_pt(body_width), mm_to_pt(body_height), 8.5, False):
                chunks.append(tuple(current))
                current = [name]
            else:
                current.append(name)
        if current:
            chunks.append(tuple(current))
        return chunks

    def build_layout(
        self,
        batch_id: int,
        *,
        preset_name: str,
        selected_branches: Iterable[str] | None = None,
        up_text: str = "AH",
        hal_text: str = "ID CARD",
        offset_x_mm: float = 0.0,
        offset_y_mm: float = 0.0,
        start_position: int = 0,
    ) -> LabelLayout:
        preset = LABEL_PRESETS[preset_name]
        groups, review = self.groups_for_batch(batch_id)
        selected = None if selected_branches is None else {normalize_branch(item) for item in selected_branches if normalize_branch(item)}
        if selected is not None:
            groups = [group for group in groups if group.key in selected]
        if not 0 <= int(start_position) < preset.capacity:
            raise ValueError(f"Posisi awal harus 1 sampai {preset.capacity}.")
        chunks_by_group: list[tuple[LabelBranchGroup, list[tuple[str, ...]]]] = []
        for group in groups:
            names = [employee.first_name for employee in group.employees]
            chunks_by_group.append((group, self._pack_names(names, preset)))
        placements: list[LabelPlacement] = []
        page_index, position_index = 0, int(start_position)
        for group, chunks in chunks_by_group:
            total = len(chunks)
            for chunk_index, names in enumerate(chunks, 1):
                if position_index >= preset.capacity:
                    page_index += 1
                    position_index = 0
                column = position_index % preset.columns
                row = position_index // preset.columns
                placements.append(
                    LabelPlacement(
                        page_index,
                        position_index,
                        preset.margin_left_mm + column * preset.horizontal_pitch_mm + float(offset_x_mm),
                        preset.margin_top_mm + row * preset.vertical_pitch_mm + float(offset_y_mm),
                        group.branch_name,
                        names,
                        chunk_index,
                        total,
                    )
                )
                position_index += 1
        return LabelLayout(
            preset,
            tuple(placements),
            tuple(review),
            len(groups),
            sum(len(group.employees) for group in groups),
            str(up_text).strip() or "AH",
            str(hal_text).strip() or "ID CARD",
            float(offset_x_mm),
            float(offset_y_mm),
            int(start_position),
        )

    @staticmethod
    def _insert(page: fitz.Page, rect: fitz.Rect, text: str, *, size: float, bold: bool, align: int = fitz.TEXT_ALIGN_LEFT) -> float:
        fontfile, fontname = LabelPrintService._font(bold)
        return page.insert_textbox(
            rect,
            text,
            fontfile=str(fontfile) if fontfile else None,
            fontname=fontname,
            fontsize=size,
            align=align,
            color=(0.04, 0.10, 0.20),
            overlay=True,
        )

    def _draw_label(self, page: fitz.Page, layout: LabelLayout, item: LabelPlacement, *, borders: bool) -> None:
        preset = layout.preset
        x, y = mm_to_pt(item.x_mm), mm_to_pt(item.y_mm)
        width, height = mm_to_pt(preset.label_width_mm), mm_to_pt(preset.label_height_mm)
        if borders:
            page.draw_rect(fitz.Rect(x, y, x + width, y + height), color=(0.35, 0.45, 0.60), width=0.4, overlay=True)
            page.insert_text((x + 2, y + 8), str(item.position_index + 1), fontfile=None, fontname="helv", fontsize=6, color=(0.35, 0.45, 0.60), overlay=True)
        padding = mm_to_pt(2)
        key_width = mm_to_pt(9)
        value_x = x + padding + key_width + mm_to_pt(1)
        value_width = x + width - padding - value_x
        line_heights = (mm_to_pt(5.0), mm_to_pt(5.0), mm_to_pt(5.0))
        labels = (("TO  :", item.branch_name, True), ("UP  :", layout.up_text, False), ("HAL :", layout.hal_text, False))
        for row, (label, value, bold) in enumerate(labels):
            top = y + padding + sum(line_heights[:row])
            line_height = line_heights[row]
            key_rect = fitz.Rect(x + padding, top, x + padding + key_width, top + line_height)
            self._insert(page, key_rect, label, size=7.2, bold=False)
            if row == 0 and item.label_total > 1:
                self._insert(page, key_rect, f"{item.label_index}/{item.label_total}", size=5.8, bold=False, align=fitz.TEXT_ALIGN_RIGHT)
            size = self._fit_size(value, preset.label_width_mm - 13, 5.0, 7.8 if bold else 7.2, 7.0, bold)
            self._insert(page, fitz.Rect(value_x, top, x + width - padding, top + line_height), value, size=size, bold=bold)
        body = ", ".join(item.names)
        body_top = y + mm_to_pt(17)
        body_rect = fitz.Rect(x + padding, body_top, x + width - padding, y + height - padding)
        size = self._fit_size(body, preset.label_width_mm - 4, preset.label_height_mm - 19, 8.5, 7.0, False)
        self._insert(page, body_rect, body, size=size, bold=False)

    def render_pdf(self, layout: LabelLayout, output_path: Path, *, borders: bool = False) -> Path:
        if not layout.placements:
            raise ValueError("Tidak ada label valid untuk diekspor.")
        document = fitz.open()
        for _ in range(layout.sheet_count):
            document.new_page(width=mm_to_pt(layout.preset.page_width_mm), height=mm_to_pt(layout.preset.page_height_mm))
        for item in layout.placements:
            self._draw_label(document[item.page_index], layout, item, borders=borders)
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        document.save(output_path, garbage=4, deflate=True)
        document.close()
        return output_path

    def preview_png(self, layout: LabelLayout, *, page_index: int = 0, borders: bool = False) -> bytes:
        import io
        output = io.BytesIO()
        temp = self.workspace_root / "tmp" / "pdfs" / "label_preview.pdf"
        temp.parent.mkdir(parents=True, exist_ok=True)
        self.render_pdf(layout, temp, borders=borders)
        with fitz.open(temp) as document:
            pixmap = document[min(page_index, document.page_count - 1)].get_pixmap(matrix=fitz.Matrix(1.45, 1.45), alpha=False)
            output.write(pixmap.tobytes("png"))
        temp.unlink(missing_ok=True)
        return output.getvalue()

    def export_pdf(self, batch_id: int, layout: LabelLayout, output_path: Path, *, printer_name: str = "") -> Path:
        result = self.render_pdf(layout, output_path)
        self.history.record_label_export(
            batch_id,
            preset_name=layout.preset.name,
            output_path=result,
            printer_name=printer_name,
            offset_x_mm=layout.offset_x_mm,
            offset_y_mm=layout.offset_y_mm,
            start_position=layout.start_position,
            label_count=layout.label_count,
            sheet_count=layout.sheet_count,
        )
        return result

    def test_print_pdf(self, layout: LabelLayout, output_path: Path) -> Path:
        return self.render_pdf(layout, output_path, borders=True)

    @staticmethod
    def print_pdf(path: Path) -> None:
        if hasattr(os, "startfile"):
            os.startfile(path, "print")  # type: ignore[attr-defined]
        else:
            raise OSError("Print langsung hanya tersedia pada Windows.")
