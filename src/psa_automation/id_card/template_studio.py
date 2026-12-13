from __future__ import annotations

import io
import json
import re
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import pymupdf as fitz
from PIL import Image, ImageDraw, ImageOps

from psa_automation.database import Database
from psa_automation.database.repository import utc_now


DEFAULT_CARD_WIDTH_MM = 85.60
DEFAULT_CARD_HEIGHT_MM = 53.98
PT_PER_MM = 72.0 / 25.4
SUPPORTED_ASSET_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg"}


def mm_to_pt(value: float) -> float:
    return float(value) * PT_PER_MM


def pt_to_mm(value: float) -> float:
    return float(value) / PT_PER_MM


def _safe_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._ -]+", "", str(value)).strip(" .")
    return cleaned or "template"


def _now() -> str:
    return utc_now()


def suggested_elements(width_mm: float, height_mm: float, orientation: str) -> list[dict[str, Any]]:
    """Return editable starter elements; all coordinates remain in millimetres."""
    if orientation == "portrait":
        photo_width, photo_height = min(25.4, width_mm - 8), min(35.2, height_mm * 0.42)
        photo_x = (width_mm - photo_width) / 2
        photo_y = height_mm * 0.27
        return [
            {
                "id": "photo",
                "type": "photo",
                "x": photo_x,
                "y": photo_y,
                "width": photo_width,
                "height": photo_height,
                "z": 10,
                "visible": True,
                "locked": False,
                "binding": "photo_path",
                "shape": "rectangle",
                "fit_mode": "cover",
                "radius": 0,
            },
            {
                "id": "employee_name",
                "type": "text",
                "x": 3,
                "y": photo_y + photo_height + 4,
                "width": width_mm - 6,
                "height": 7,
                "z": 20,
                "visible": True,
                "locked": False,
                "binding": "nama",
                "text": "Nama Karyawan",
                "font_family": "Gill Sans",
                "font_size": 11,
                "bold": True,
                "italic": False,
                "underline": False,
                "color": "#000000",
                "align": "center",
                "letter_spacing": 0,
                "case": "uppercase",
                "auto_shrink": True,
                "min_font_size": 7,
            },
            {
                "id": "employee_nik",
                "type": "text",
                "x": 5,
                "y": photo_y + photo_height + 11,
                "width": width_mm - 10,
                "height": 7,
                "z": 21,
                "visible": True,
                "locked": False,
                "binding": "nik",
                "text": "00000000000",
                "font_family": "Lato",
                "font_size": 10,
                "bold": False,
                "italic": False,
                "underline": False,
                "color": "#000000",
                "align": "center",
                "letter_spacing": 0,
                "case": "normal",
                "auto_shrink": True,
                "min_font_size": 7,
            },
            {
                "id": "employee_job",
                "type": "text",
                "x": 5,
                "y": photo_y + photo_height + 18,
                "width": width_mm - 10,
                "height": 5,
                "z": 22,
                "visible": True,
                "locked": False,
                "binding": "jabatan",
                "text": "Jabatan",
                "font_family": "Lato",
                "font_size": 7,
                "bold": False,
                "italic": True,
                "underline": False,
                "color": "#10223E",
                "align": "center",
                "letter_spacing": 0,
                "case": "title",
                "auto_shrink": True,
                "min_font_size": 5,
            },
        ]
    photo_width, photo_height = min(25.4, width_mm * 0.34), min(35.2, height_mm - 16)
    return [
        {
            "id": "photo",
            "type": "photo",
            "x": 6,
            "y": (height_mm - photo_height) / 2,
            "width": photo_width,
            "height": photo_height,
            "z": 10,
            "visible": True,
            "locked": False,
            "binding": "photo_path",
            "shape": "rectangle",
            "fit_mode": "cover",
            "radius": 0,
        },
        {
            "id": "employee_name",
            "type": "text",
            "x": photo_width + 10,
            "y": 15,
            "width": width_mm - photo_width - 16,
            "height": 8,
            "z": 20,
            "visible": True,
            "locked": False,
            "binding": "nama",
            "text": "Nama Karyawan",
            "font_family": "Gill Sans",
            "font_size": 11,
            "bold": True,
            "italic": False,
            "underline": False,
            "color": "#000000",
            "align": "left",
            "letter_spacing": 0,
            "case": "uppercase",
            "auto_shrink": True,
            "min_font_size": 7,
        },
        {
            "id": "employee_nik",
            "type": "text",
            "x": photo_width + 10,
            "y": 24,
            "width": width_mm - photo_width - 16,
            "height": 7,
            "z": 21,
            "visible": True,
            "locked": False,
            "binding": "nik",
            "text": "00000000000",
            "font_family": "Lato",
            "font_size": 10,
            "bold": False,
            "italic": False,
            "underline": False,
            "color": "#000000",
            "align": "left",
            "letter_spacing": 0,
            "case": "normal",
            "auto_shrink": True,
            "min_font_size": 7,
        },
    ]


def psa_template_elements(width_mm: float, height_mm: float) -> list[dict[str, Any]]:
    """Measured dynamic fields for the supplied PSA portrait background."""
    photo_x, photo_y = 14.78, 23.25
    photo_width, photo_height = 24.84, 35.20
    return [
        {
            "id": "photo",
            "type": "photo",
            "x": photo_x,
            "y": photo_y,
            "width": photo_width,
            "height": photo_height,
            "z": 10,
            "visible": True,
            "locked": False,
            "binding": "photo_path",
            "shape": "rectangle",
            "fit_mode": "cover",
            "radius": 0,
        },
        {
            "id": "employee_name",
            "type": "text",
            "x": 3.0,
            "y": 63.4,
            "width": width_mm - 6.0,
            "height": 7.0,
            "z": 20,
            "visible": True,
            "locked": False,
            "binding": "nama",
            "text": "Nama Karyawan",
            "font_family": "Lato",
            "font_size": 11,
            "bold": True,
            "italic": False,
            "underline": False,
            "color": "#000000",
            "align": "center",
            "letter_spacing": 0,
            "case": "uppercase",
            "auto_shrink": True,
            "min_font_size": 7,
        },
        {
            "id": "employee_nik",
            "type": "text",
            "x": 5.0,
            "y": 68.8,
            "width": width_mm - 10.0,
            "height": 7.0,
            "z": 21,
            "visible": True,
            "locked": False,
            "binding": "nik",
            "text": "00000000000",
            "font_family": "Lato",
            "font_size": 10,
            "bold": False,
            "italic": False,
            "underline": False,
            "color": "#000000",
            "align": "center",
            "letter_spacing": 0,
            "case": "normal",
            "auto_shrink": True,
            "min_font_size": 7,
        },
    ]


@dataclass(frozen=True, slots=True)
class TemplateRecord:
    id: int
    name: str
    source_path: Path | None
    asset_path: Path
    thumbnail_path: Path | None
    width_mm: float
    height_mm: float
    orientation: str
    front_elements: tuple[dict[str, Any], ...]
    back_elements: tuple[dict[str, Any], ...]
    is_default: bool

    @property
    def page_size_pt(self) -> tuple[float, float]:
        return mm_to_pt(self.width_mm), mm_to_pt(self.height_mm)

    def elements(self, side: str = "front") -> list[dict[str, Any]]:
        source = self.front_elements if side == "front" else self.back_elements
        return [dict(item) for item in source]


class TemplateRepository:
    def __init__(self, database: Database, workspace_root: Path) -> None:
        self.database = database
        self.workspace_root = Path(workspace_root).resolve()
        self.asset_root = self.workspace_root / "data" / "id_card" / "templates"
        self.asset_root.mkdir(parents=True, exist_ok=True)
        self.database.migrate()

    @staticmethod
    def _from_row(row: dict[str, Any]) -> TemplateRecord:
        return TemplateRecord(
            id=int(row["id"]),
            name=str(row["name"]),
            source_path=Path(row["source_path"]) if row.get("source_path") else None,
            asset_path=Path(row["asset_path"]),
            thumbnail_path=Path(row["thumbnail_path"]) if row.get("thumbnail_path") else None,
            width_mm=float(row["width_mm"]),
            height_mm=float(row["height_mm"]),
            orientation=str(row["orientation"]),
            front_elements=tuple(json.loads(row["front_json"] or "[]")),
            back_elements=tuple(json.loads(row["back_json"] or "[]")),
            is_default=bool(row["is_default"]),
        )

    def list(self) -> list[TemplateRecord]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM id_card_templates ORDER BY is_default DESC, name COLLATE NOCASE"
            ).fetchall()
        return [self._from_row(dict(row)) for row in rows]

    def get(self, template_id: int) -> TemplateRecord:
        with self.database.connect() as connection:
            row = connection.execute("SELECT * FROM id_card_templates WHERE id=?", (template_id,)).fetchone()
        if row is None:
            raise KeyError(f"Template tidak ditemukan: {template_id}")
        return self._from_row(dict(row))

    def _thumbnail(self, asset: Path, target: Path) -> None:
        if asset.suffix.lower() == ".pdf":
            with fitz.open(asset) as document:
                pixmap = document[0].get_pixmap(matrix=fitz.Matrix(1.1, 1.1), alpha=False)
                pixmap.save(target)
            return
        with Image.open(asset) as image:
            preview = ImageOps.contain(image.convert("RGB"), (360, 230))
            preview.save(target, format="PNG", optimize=True)

    def _copy_asset(self, source: Path) -> tuple[Path, Path]:
        suffix = source.suffix.lower()
        if suffix not in SUPPORTED_ASSET_SUFFIXES:
            raise ValueError("Template harus berupa PDF, PNG, JPG, atau JPEG.")
        if not source.is_file():
            raise ValueError(f"File template tidak ditemukan: {source}")
        bundle = self.asset_root / uuid.uuid4().hex
        bundle.mkdir(parents=True, exist_ok=False)
        asset = bundle / f"background{suffix}"
        shutil.copy2(source, asset)
        thumbnail = bundle / "thumbnail.png"
        try:
            self._thumbnail(asset, thumbnail)
        except Exception:
            thumbnail.unlink(missing_ok=True)
        return asset, thumbnail

    @staticmethod
    def _asset_dimensions(source: Path) -> tuple[float, float]:
        if source.suffix.lower() == ".pdf":
            with fitz.open(source) as document:
                if document.page_count < 1:
                    raise ValueError("PDF template tidak memiliki halaman.")
                page = document[0]
                return pt_to_mm(page.rect.width), pt_to_mm(page.rect.height)
        with Image.open(source) as image:
            return DEFAULT_CARD_WIDTH_MM, DEFAULT_CARD_HEIGHT_MM

    def import_template(
        self,
        source: Path,
        name: str,
        *,
        width_mm: float | None = None,
        height_mm: float | None = None,
        orientation: str | None = None,
        front_elements: Iterable[dict[str, Any]] | None = None,
        back_elements: Iterable[dict[str, Any]] | None = None,
        set_default: bool = False,
    ) -> TemplateRecord:
        source = Path(source).expanduser().resolve()
        detected_width, detected_height = self._asset_dimensions(source)
        width = float(width_mm or detected_width)
        height = float(height_mm or detected_height)
        if width <= 0 or height <= 0:
            raise ValueError("Ukuran template harus lebih besar dari nol.")
        orientation = orientation or ("landscape" if width >= height else "portrait")
        if orientation not in {"portrait", "landscape"}:
            raise ValueError("Orientation harus portrait atau landscape.")
        asset, thumbnail = self._copy_asset(source)
        front = list(front_elements) if front_elements is not None else suggested_elements(width, height, orientation)
        back = list(back_elements or [])
        now = _now()
        with self.database.transaction() as connection:
            cursor = connection.execute(
                """INSERT INTO id_card_templates(
                    name, source_path, asset_path, thumbnail_path, width_mm, height_mm,
                    orientation, front_json, back_json, is_default, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    name.strip() or "Untitled template", str(source), str(asset), str(thumbnail),
                    width, height, orientation, json.dumps(front), json.dumps(back), int(set_default), now, now,
                ),
            )
            template_id = int(cursor.lastrowid)
            if set_default:
                connection.execute("UPDATE id_card_templates SET is_default=0 WHERE id!=?", (template_id,))
        return self.get(template_id)

    def create_blank(self, name: str, width_mm: float, height_mm: float, orientation: str) -> TemplateRecord:
        now = _now()
        with self.database.transaction() as connection:
            cursor = connection.execute(
                """INSERT INTO id_card_templates(
                    name, source_path, asset_path, thumbnail_path, width_mm, height_mm,
                    orientation, front_json, back_json, is_default, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    name.strip() or "Untitled template", "", "", "", width_mm, height_mm,
                    orientation, json.dumps(suggested_elements(width_mm, height_mm, orientation)), "[]", 0, now, now,
                ),
            )
        return self.get(int(cursor.lastrowid))

    def update(self, template_id: int, **changes: Any) -> TemplateRecord:
        allowed = {
            "name", "width_mm", "height_mm", "orientation", "front_json", "back_json",
            "asset_path", "thumbnail_path", "source_path",
        }
        payload = {key: value for key, value in changes.items() if key in allowed}
        if "front_elements" in changes:
            payload["front_json"] = json.dumps(changes.pop("front_elements"))
        if "back_elements" in changes:
            payload["back_json"] = json.dumps(changes.pop("back_elements"))
        if not payload:
            return self.get(template_id)
        payload["updated_at"] = _now()
        assignments = ", ".join(f"{key}=?" for key in payload)
        with self.database.transaction() as connection:
            connection.execute(
                f"UPDATE id_card_templates SET {assignments} WHERE id=?",
                (*payload.values(), template_id),
            )
        return self.get(template_id)

    def rename(self, template_id: int, name: str) -> TemplateRecord:
        return self.update(template_id, name=name.strip() or "Untitled template")

    def duplicate(self, template_id: int, name: str) -> TemplateRecord:
        template = self.get(template_id)
        source = template.asset_path
        if source.is_file():
            return self.import_template(
                source, name, width_mm=template.width_mm, height_mm=template.height_mm,
                orientation=template.orientation, front_elements=template.front_elements,
                back_elements=template.back_elements,
            )
        duplicate = self.create_blank(name, template.width_mm, template.height_mm, template.orientation)
        return self.update(
            duplicate.id,
            front_elements=template.front_elements,
            back_elements=template.back_elements,
        )

    def set_default(self, template_id: int) -> TemplateRecord:
        with self.database.transaction() as connection:
            connection.execute("UPDATE id_card_templates SET is_default=0")
            connection.execute("UPDATE id_card_templates SET is_default=1, updated_at=? WHERE id=?", (_now(), template_id))
        return self.get(template_id)

    def delete(self, template_id: int) -> None:
        template = self.get(template_id)
        with self.database.transaction() as connection:
            connection.execute("DELETE FROM id_card_templates WHERE id=?", (template_id,))
            if template.is_default:
                replacement = connection.execute("SELECT id FROM id_card_templates ORDER BY name COLLATE NOCASE LIMIT 1").fetchone()
                if replacement:
                    connection.execute("UPDATE id_card_templates SET is_default=1 WHERE id=?", (replacement[0],))
        for path in (template.asset_path, template.thumbnail_path):
            if path and path.is_file() and self.asset_root in path.parents:
                path.unlink(missing_ok=True)
        if template.asset_path and self.asset_root in template.asset_path.parents:
            try:
                template.asset_path.parent.rmdir()
            except OSError:
                pass

    def ensure_seed_template(self, source: Path) -> TemplateRecord | None:
        source = Path(source).expanduser().resolve()
        if not source.is_file():
            return None
        with self.database.connect() as connection:
            row = connection.execute("SELECT * FROM id_card_templates WHERE source_path=? LIMIT 1", (str(source),)).fetchone()
        if row:
            return self._from_row(dict(row))
        width, height = self._asset_dimensions(source)
        elements = psa_template_elements(width, height) if source.name.casefold() == "tmpl_id_card_psa.pdf" else None
        return self.import_template(source, "PSA ID Card", front_elements=elements, set_default=not bool(self.list()))


@dataclass(frozen=True, slots=True)
class EmployeeMasterRecord:
    record_id: str
    values: dict[str, Any]

    @property
    def display_name(self) -> str:
        return str(self.values.get("nama") or self.values.get("employee_name") or self.record_id)


class EmployeeMasterRepository:
    """Adapter over existing imported rows and processed ID card photos."""

    _CARD_FIELD_TOKENS = {
        "nik", "nama", "name", "employee", "jabatan", "position", "job",
        "branch", "cabang", "divisi", "division", "department", "departemen",
        "company", "perusahaan", "photo", "foto", "image", "picture",
    }
    _NON_CARD_FIELD_TOKENS = {
        "status", "effective", "bpjs", "kelas", "rawat", "kk", "ktp",
        "nomor", "number", "registration", "registrasi", "hubungan", "keluarga",
        "salary", "compensation", "rate", "plan", "validation", "audit",
    }

    def __init__(self, database: Database) -> None:
        self.database = database

    def list(self, limit: int = 500) -> list[EmployeeMasterRecord]:
        records: dict[str, EmployeeMasterRecord] = {}
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT id, nik_value, raw_data_json, normalized_data_json FROM import_rows ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            photo_rows = connection.execute(
                "SELECT emplid, employee_name, branch, processed_path, source_path FROM id_card_photos ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        photos = {str(row["emplid"]): dict(row) for row in photo_rows if row["emplid"]}
        for row in rows:
            try:
                raw = json.loads(row["raw_data_json"] or "{}")
                normalized = json.loads(row["normalized_data_json"] or "{}")
            except json.JSONDecodeError:
                continue
            values = {str(key): value for key, value in raw.items() if not str(key).startswith("__")}
            values.update({str(key): value for key, value in normalized.items()})
            nik = str(row["nik_value"] or values.get("nik") or "").strip()
            name = str(values.get("nama") or values.get("employee_name") or "").strip()
            if not nik:
                continue
            values["nik"], values["nama"], values["record_id"] = nik, name, nik
            photo = photos.get(nik)
            if photo:
                values["photo_path"] = photo.get("processed_path") or photo.get("source_path") or ""
                values.setdefault("branch", photo.get("branch") or "")
            records.setdefault(nik, EmployeeMasterRecord(nik, values))
        for nik, photo in photos.items():
            records.setdefault(
                nik,
                EmployeeMasterRecord(
                    nik,
                    {
                        "nik": nik,
                        "nama": photo.get("employee_name") or nik,
                        "record_id": nik,
                        "branch": photo.get("branch") or "",
                        "photo_path": photo.get("processed_path") or photo.get("source_path") or "",
                    },
                ),
            )
        return sorted(records.values(), key=lambda item: (item.display_name.casefold(), item.record_id))[:limit]

    def fields(self, limit: int = 500) -> list[str]:
        fields: set[str] = set()
        for record in self.list(limit):
            fields.update(key for key in record.values if not key.startswith("__"))
        return sorted(fields, key=lambda value: (value.casefold() not in {"nik", "nama", "employee_name"}, value.casefold()))

    def card_fields(self, limit: int = 500) -> list[str]:
        """Return master fields suitable for an ID card binding picker.

        The master data remains fully available to rendering and export. This
        view only removes operational fields (BPJS/IDN status, effective dates,
        validation metadata, and similar columns) from the visual editor.
        """
        selected: list[str] = []
        for field in self.fields(limit):
            normalized = re.sub(r"[^a-z0-9]+", "_", field.casefold()).strip("_")
            tokens = set(normalized.split("_"))
            if tokens & self._NON_CARD_FIELD_TOKENS:
                continue
            if normalized in {"nik", "nama", "employee_name", "photo_path"} or tokens & self._CARD_FIELD_TOKENS:
                selected.append(field)
        return selected


def resolve_dynamic_value(data: dict[str, Any], binding: str | None, fallback: str = "") -> str:
    if not binding:
        return fallback
    key = str(binding).strip().strip("{}").strip()
    value = data.get(key, fallback)
    if value is None:
        return fallback
    return str(value)


def _font_path(family: str, bold: bool, italic: bool) -> Path | None:
    needle = str(family).replace(" ", "").casefold()
    project_fonts = Path(__file__).resolve().parents[3] / "assets" / "fonts"
    roots = [project_fonts, Path(r"C:\Windows\Fonts")]
    for root in roots:
        if not root.is_dir():
            continue
        candidates = sorted(root.rglob("*.ttf")) + sorted(root.rglob("*.otf"))
        ranked = []
        for path in candidates:
            stem = path.stem.replace(" ", "").replace("-", "").casefold()
            if needle not in stem and stem not in needle:
                continue
            lower = stem
            score = 0
            if bold == ("bold" in lower or "semibold" in lower or "heavy" in lower or "black" in lower): score += 3
            if italic == ("italic" in lower or "oblique" in lower): score += 3
            if "regular" in lower or lower.endswith("gillsans") or lower.endswith("lato"): score += 1
            ranked.append((score, path))
        if ranked:
            return max(ranked, key=lambda item: item[0])[1]
    return None


class TemplateRenderer:
    """Single renderer used by editor previews and PNG/PDF exports."""

    @staticmethod
    def _hex(value: str, fallback: tuple[float, float, float] = (0, 0, 0)) -> tuple[float, float, float]:
        text = str(value or "").strip().lstrip("#")
        if len(text) != 6:
            return fallback
        try:
            return tuple(int(text[index:index + 2], 16) / 255 for index in (0, 2, 4))  # type: ignore[return-value]
        except ValueError:
            return fallback

    @staticmethod
    def _image_bytes(path: Path, width_px: int, height_px: int, fit_mode: str, shape: str, radius: float) -> bytes:
        with Image.open(path) as source:
            source = ImageOps.exif_transpose(source).convert("RGBA")
            if fit_mode == "contain":
                image = Image.new("RGBA", (width_px, height_px), (0, 0, 0, 0))
                contained = ImageOps.contain(source, (width_px, height_px), Image.Resampling.LANCZOS)
                image.alpha_composite(contained, ((width_px - contained.width) // 2, (height_px - contained.height) // 2))
            else:
                image = ImageOps.fit(source, (width_px, height_px), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
            if shape in {"circle", "rounded"}:
                mask = Image.new("L", image.size, 0)
                drawer = ImageDraw.Draw(mask)
                if shape == "circle":
                    drawer.ellipse((0, 0, image.width - 1, image.height - 1), fill=255)
                else:
                    drawer.rounded_rectangle((0, 0, image.width - 1, image.height - 1), radius=max(1, round(radius * width_px / 100)), fill=255)
                image.putalpha(mask)
            stream = io.BytesIO()
            image.save(stream, format="PNG", optimize=True)
            return stream.getvalue()

    @staticmethod
    def _apply_case(text: str, mode: str) -> str:
        if mode == "uppercase": return text.upper()
        if mode == "lowercase": return text.lower()
        if mode == "title": return text.title()
        return text

    @staticmethod
    def _font_size(fontfile: Path | None, fontname: str, text: str, maximum: float, minimum: float, width_pt: float) -> float:
        font = fitz.Font(fontfile=str(fontfile)) if fontfile else fitz.Font(fontname=fontname)
        size = maximum
        while size > minimum and font.text_length(text, fontsize=size) > width_pt:
            size -= 0.25
        return max(minimum, size)

    @staticmethod
    def _insert_textbox(
        page: fitz.Page,
        rect: fitz.Rect,
        text: str,
        *,
        fontfile: Path | None,
        fontname: str,
        size: float,
        minimum: float,
        align: int,
        color: tuple[float, float, float],
        auto_shrink: bool,
    ) -> tuple[float, float]:
        """Insert text and retry when the actual PDF font metrics reject it.

        ``Font.text_length`` is useful for a first estimate, but it does not
        always match the vertical fitting performed by ``insert_textbox`` for
        embedded fonts.  A long name can therefore look short enough by width
        while the PDF engine still returns a negative fit result.  Retrying on
        the real page makes preview and export use the same reliable result.
        """
        candidate = float(size)
        while True:
            result = page.insert_textbox(
                rect,
                text,
                fontfile=str(fontfile) if fontfile else None,
                fontname=fontname,
                fontsize=candidate,
                align=align,
                color=color,
                overlay=True,
            )
            if result >= 0 or not auto_shrink or candidate <= minimum:
                return candidate, result
            candidate = max(float(minimum), round(candidate - 0.25, 2))

    @classmethod
    def _probe_fitted_size(
        cls,
        rect: fitz.Rect,
        text: str,
        *,
        fontfile: Path | None,
        fontname: str,
        maximum: float,
        minimum: float,
        align: int,
        color: tuple[float, float, float],
        auto_shrink: bool,
    ) -> tuple[float, float]:
        document = fitz.open()
        try:
            page = document.new_page(width=max(rect.width + 2, 4), height=max(rect.height + 2, 4))
            probe = fitz.Rect(1, 1, 1 + rect.width, 1 + rect.height)
            return cls._insert_textbox(
                page,
                probe,
                text,
                fontfile=fontfile,
                fontname=fontname,
                size=maximum,
                minimum=minimum,
                align=align,
                color=color,
                auto_shrink=auto_shrink,
            )
        finally:
            document.close()

    def _draw_elements(self, page: fitz.Page, elements: Iterable[dict[str, Any]], data: dict[str, Any]) -> None:
        for element in sorted(elements, key=lambda item: int(item.get("z", 0))):
            if not element.get("visible", True):
                continue
            rect = fitz.Rect(
                mm_to_pt(float(element.get("x", 0))),
                mm_to_pt(float(element.get("y", 0))),
                mm_to_pt(float(element.get("x", 0) + element.get("width", 0))),
                mm_to_pt(float(element.get("y", 0) + element.get("height", 0))),
            )
            kind = element.get("type", "text")
            if kind == "photo":
                raw_path = data.get(element.get("binding", "photo_path"), data.get("photo_path", ""))
                path = Path(str(raw_path)) if raw_path else None
                if path and path.is_file() and rect.width > 0 and rect.height > 0:
                    stream = self._image_bytes(
                        path,
                        max(1, round(rect.width * 300 / 72)),
                        max(1, round(rect.height * 300 / 72)),
                        str(element.get("fit_mode", "cover")),
                        str(element.get("shape", "rectangle")),
                        float(element.get("radius", 8)),
                    )
                    page.insert_image(rect, stream=stream, keep_proportion=False, overlay=True)
                continue
            if kind == "shape":
                color = self._hex(str(element.get("fill", "#FFFFFF")), (1, 1, 1))
                if element.get("shape", "rectangle") == "circle":
                    page.draw_circle((rect.x0 + rect.width / 2, rect.y0 + rect.height / 2), min(rect.width, rect.height) / 2, color=color, fill=color, overlay=True)
                else:
                    page.draw_rect(rect, color=color, fill=color, overlay=True)
                continue
            text = resolve_dynamic_value(data, element.get("binding"), str(element.get("text", "")))
            text = self._apply_case(text, str(element.get("case", "normal")))
            fontfile = _font_path(str(element.get("font_family", "Gill Sans")), bool(element.get("bold")), bool(element.get("italic")))
            fontname = "hebo" if element.get("bold") else ("heit" if element.get("italic") else "helv")
            size = float(element.get("font_size", 10))
            minimum = float(element.get("min_font_size", 6))
            if element.get("auto_shrink", True):
                size = self._font_size(fontfile, fontname, text, size, minimum, rect.width - 2)
            align = {"left": fitz.TEXT_ALIGN_LEFT, "right": fitz.TEXT_ALIGN_RIGHT, "center": fitz.TEXT_ALIGN_CENTER}.get(element.get("align", "left"), fitz.TEXT_ALIGN_LEFT)
            self._insert_textbox(
                page,
                rect,
                text,
                fontfile=fontfile,
                fontname=fontname,
                size=size,
                minimum=minimum,
                align=align,
                color=self._hex(str(element.get("color", "#000000"))),
                auto_shrink=bool(element.get("auto_shrink", True)),
            )
            if element.get("underline"):
                page.draw_line(
                    (rect.x0, rect.y1 - 1),
                    (rect.x1, rect.y1 - 1),
                    color=self._hex(str(element.get("color", "#000000"))),
                    width=0.5,
                    overlay=True,
                )

    def overflow_warnings(self, template: TemplateRecord, data: dict[str, Any], side: str = "front") -> list[str]:
        warnings: list[str] = []
        for element in template.elements(side):
            if element.get("type") != "text" or not element.get("visible", True):
                continue
            raw_text = resolve_dynamic_value(data, element.get("binding"), str(element.get("text", "")))
            text = self._apply_case(raw_text, str(element.get("case", "normal")))
            fontfile = _font_path(str(element.get("font_family", "Gill Sans")), bool(element.get("bold")), bool(element.get("italic")))
            fontname = "hebo" if element.get("bold") else ("heit" if element.get("italic") else "helv")
            maximum = float(element.get("font_size", 10))
            minimum = float(element.get("min_font_size", 6))
            width_pt = mm_to_pt(float(element.get("width", 0))) - 2
            size = self._font_size(fontfile, fontname, text, maximum, minimum, width_pt) if element.get("auto_shrink", True) else maximum
            color = self._hex(str(element.get("color", "#000000")))
            fitted_size, fit_result = self._probe_fitted_size(
                fitz.Rect(0, 0, width_pt, mm_to_pt(float(element.get("height", 0)))),
                text,
                fontfile=fontfile,
                fontname=fontname,
                maximum=maximum,
                minimum=minimum,
                align={"left": fitz.TEXT_ALIGN_LEFT, "right": fitz.TEXT_ALIGN_RIGHT, "center": fitz.TEXT_ALIGN_CENTER}.get(element.get("align", "left"), fitz.TEXT_ALIGN_LEFT),
                color=color,
                auto_shrink=bool(element.get("auto_shrink", True)),
            )
            if fit_result < 0 or fitted_size * 1.25 > mm_to_pt(float(element.get("height", 0))):
                warnings.append(f"{element.get('id', 'text')}: teks overflow")
        return warnings

    def _new_document(self, template: TemplateRecord) -> fitz.Document:
        width_pt, height_pt = template.page_size_pt
        output = fitz.open()
        page = output.new_page(width=width_pt, height=height_pt)
        if template.asset_path and template.asset_path.is_file():
            if template.asset_path.suffix.lower() == ".pdf":
                with fitz.open(template.asset_path) as background:
                    # Rasterize the fixed background into the output document so
                    # the same page survives both file export and in-memory PNG
                    # preview after the source document is closed.
                    pixmap = background[0].get_pixmap(matrix=fitz.Matrix(300 / 72, 300 / 72), alpha=False)
                    page.insert_image(page.rect, stream=pixmap.tobytes("png"), keep_proportion=False)
            else:
                page.insert_image(page.rect, filename=str(template.asset_path), keep_proportion=False)
        return output

    def render_pdf(
        self,
        template: TemplateRecord,
        data: dict[str, Any],
        output_path: Path | None = None,
        *,
        include_back: bool = False,
    ) -> bytes | Path:
        document = self._new_document(template)
        self._draw_elements(document[0], template.front_elements, data)
        if include_back and template.back_elements:
            back = document.new_page(width=mm_to_pt(template.width_mm), height=mm_to_pt(template.height_mm))
            self._draw_elements(back, template.back_elements, data)
        if output_path:
            output_path = Path(output_path)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            document.save(output_path, garbage=4, deflate=True)
            document.close()
            return output_path
        payload = document.tobytes(garbage=4, deflate=True)
        document.close()
        return payload

    def render_png(self, template: TemplateRecord, data: dict[str, Any], output_path: Path | None = None, *, dpi: int = 300) -> bytes | Path:
        payload = self.render_pdf(template, data)
        with fitz.open(stream=payload, filetype="pdf") as document:
            pixmap = document[0].get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72), alpha=True)
            image = pixmap.tobytes("png")
        if output_path:
            output_path = Path(output_path)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(image)
            return output_path
        return image
