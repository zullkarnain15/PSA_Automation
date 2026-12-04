from __future__ import annotations

import asyncio
import io
import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from statistics import median
from typing import Any

import pymupdf as fitz
from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from .models import IDENTITY_FIELDS, PageExtraction


LOW_CONFIDENCE = 0.65


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return " ".join(str(value).replace("\u00a0", " ").split()).strip()


def normalized_label(value: Any) -> str:
    text = unicodedata.normalize("NFKD", clean_text(value)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "_", text.casefold()).strip("_")


ALIASES = {
    "nama": "nama_lengkap",
    "nama_lengkap": "nama_lengkap",
    "full_name": "nama_lengkap",
    "tempat_tanggal_lahir": "tempat_tanggal_lahir",
    "tempat_tgl_lahir": "tempat_tanggal_lahir",
    "provinsi_lahir": "provinsi_lahir",
    "jenis_kelamin": "jenis_kelamin",
    "gender": "jenis_kelamin",
    "alamat": "alamat_ktp",
    "alamat_ktp": "alamat_ktp",
    "agama": "agama",
    "pendidikan": "pendidikan",
    "status_perkawinan": "status_perkawinan",
    "status_kawin": "status_perkawinan",
    "nik": "nik_ktp",
    "nik_ktp": "nik_ktp",
    "no_ktp": "nik_ktp",
    "nomor_ktp": "nik_ktp",
    "nomor_sim": "nomor_sim",
    "no_sim": "nomor_sim",
    "masa_berlaku_sim": "sim_berlaku_sampai",
    "berlaku_sim": "sim_berlaku_sampai",
    "sim_berlaku_dari": "sim_berlaku_dari",
    "sim_berlaku_sampai": "sim_berlaku_sampai",
    "jabatan": "jabatan",
    "position": "jabatan",
    "posisi": "jabatan",
    "salary_admin_plan": "salary_admin_plan",
    "cabang": "cabang",
    "location": "cabang",
    "lokasi": "cabang",
    "compensation_rate": "compensation_rate",
    "joint_date": "joint_date",
    "join_date": "joint_date",
    "tanggal_masuk": "joint_date",
    "masa_kontrak": "masa_kontrak",
    "nomor_telepon": "nomor_telepon",
    "no_telepon": "nomor_telepon",
    "telepon": "nomor_telepon",
    "phone": "nomor_telepon",
    "email": "email",
    "nomor_rekening": "nomor_rekening",
    "no_rekening": "nomor_rekening",
    "rekening": "nomor_rekening",
    "nama_bank": "nama_bank",
    "bank": "nama_bank",
    "nama_pemilik_rekening": "nama_pemilik_rekening",
    "nama_rekening": "nama_pemilik_rekening",
    "npwp": "npwp",
    "tax_status": "tax_status",
    "nama_ibu": "nama_ibu",
    "nama_ibu_kandung": "nama_ibu",
    "nama_kontak_darurat": "nama_kontak_darurat",
    "hubungan_kontak_darurat": "hubungan_kontak_darurat",
    "telepon_kontak_darurat": "telepon_kontak_darurat",
    "alamat_kontak_darurat": "alamat_kontak_darurat",
    "nomor_kk": "nomor_kk",
    "no_kk": "nomor_kk",
}

FIXED_EXCEL_CELLS = {
    "C4": "nama_lengkap",
    "C5": "tanggal_lahir",
    "C6": "tempat_lahir",
    "C7": "provinsi_lahir",
    "C8": "alamat_ktp",
    "C9": "jenis_kelamin",
    "C10": "agama",
    "C11": "pendidikan",
    "C12": "status_perkawinan",
    "C13": "nik_ktp",
    "C14": "nomor_sim",
    "C15": "sim_berlaku_dari",
    "C17": "sim_berlaku_sampai",
    "C18": "jabatan",
    "C19": "salary_admin_plan",
    "C20": "cabang",
    "C21": "compensation_rate",
    "C22": "joint_date",
    "C23": "masa_kontrak",
    "C25": "nomor_telepon",
    "C26": "email",
    "C27": "nomor_rekening",
    "C28": "nama_bank",
    "C29": "nama_pemilik_rekening",
    "C30": "npwp",
    "C31": "tax_status",
    "C32": "nama_ibu",
    "C33": "nama_kontak_darurat",
    "C34": "hubungan_kontak_darurat",
    "C35": "telepon_kontak_darurat",
    "C36": "alamat_kontak_darurat",
}

EXCEL_DATE_FIELDS = {
    "tanggal_lahir",
    "sim_berlaku_dari",
    "sim_berlaku_sampai",
    "joint_date",
}

VLOOKUP_EXACT_PATTERN = re.compile(
    r"^\s*=\s*VLOOKUP\(\s*"
    r"(?P<lookup>\$?[A-Z]{1,3}\$?\d+)\s*[,;]\s*"
    r"(?:(?:'(?P<quoted_sheet>[^']+)'|(?P<plain_sheet>[A-Za-z0-9_ ]+))!)?"
    r"(?P<start>\$?[A-Z]{1,3}\$?\d+)\s*:\s*(?P<end>\$?[A-Z]{1,3}\$?\d+)\s*[,;]\s*"
    r"(?P<column>\d+)\s*[,;]\s*(?:0|FALSE)\s*\)\s*$",
    re.I,
)


def _cell_text(cell: Any) -> str:
    value = cell.value
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        fmt = str(cell.number_format or "")
        zero_format = re.fullmatch(r"0+", fmt)
        if zero_format and float(value).is_integer():
            return str(int(value)).zfill(len(fmt))
    return clean_text(value)


def _formula_value(
    value_sheet: Any,
    formula_sheet: Any,
    value_workbook: Any,
    formula_workbook: Any,
    address: str,
) -> str:
    cached = _cell_text(value_sheet[address])
    if cached:
        return cached
    formula = formula_sheet[address].value
    if not isinstance(formula, str):
        return ""
    direct_reference = re.fullmatch(r"\s*=\s*(\$?[A-Z]{1,3}\$?\d+)\s*", formula, re.I)
    if direct_reference:
        reference = direct_reference.group(1).replace("$", "")
        return _cell_text(value_sheet[reference]) or _cell_text(formula_sheet[reference])
    match = VLOOKUP_EXACT_PATTERN.fullmatch(formula)
    if not match:
        return ""
    table_sheet_name = match.group("quoted_sheet") or match.group("plain_sheet") or formula_sheet.title
    if table_sheet_name not in formula_workbook.sheetnames:
        return ""
    formula_table = formula_workbook[table_sheet_name]
    value_table = value_workbook[table_sheet_name]
    lookup_ref = match.group("lookup").replace("$", "")
    lookup_value = formula_sheet[lookup_ref].value
    if lookup_value is None:
        return ""
    min_column, min_row, max_column, max_row = range_boundaries(
        f"{match.group('start').replace('$', '')}:{match.group('end').replace('$', '')}"
    )
    result_column = min_column + int(match.group("column")) - 1
    if result_column > max_column:
        return ""
    expected = clean_text(lookup_value).casefold()
    for row_number in range(min_row, max_row + 1):
        candidate = formula_table.cell(row=row_number, column=min_column).value
        if clean_text(candidate).casefold() != expected:
            continue
        cached_result = value_table.cell(row=row_number, column=result_column)
        result = _cell_text(cached_result)
        if result:
            return result
        formula_result = formula_table.cell(row=row_number, column=result_column).value
        if isinstance(formula_result, str) and formula_result.startswith("="):
            return ""
        return clean_text(formula_result)
    return ""


class ExcelExtractor:
    """Extracts both key/value forms and header/value tables without numeric coercion."""

    def extract(self, path: Path) -> PageExtraction:
        # data_only=True is required for formula cells such as C19: use the
        # value last calculated and saved by Excel, never expose the formula.
        workbook = load_workbook(path, read_only=True, data_only=True)
        formula_workbook = load_workbook(path, read_only=True, data_only=False)
        fields: dict[str, str] = {}
        raw_lines: list[str] = []
        try:
            for sheet in workbook.worksheets:
                formula_sheet = formula_workbook[sheet.title]
                rows = list(sheet.iter_rows())
                for address, field_name in FIXED_EXCEL_CELLS.items():
                    cell_value = sheet[address].value
                    formula_value = formula_sheet[address].value
                    if field_name in EXCEL_DATE_FIELDS and isinstance(cell_value, (date, datetime)):
                        value = cell_value.strftime("%d/%m/%Y")
                    elif isinstance(formula_value, str) and formula_value.startswith("="):
                        value = _formula_value(sheet, formula_sheet, workbook, formula_workbook, address)
                    else:
                        value = _cell_text(sheet[address])
                    if value:
                        fields[field_name] = value
                for row in rows:
                    values = [_cell_text(cell) for cell in row]
                    if any(values):
                        raw_lines.append(" | ".join(values))
                    for index, cell in enumerate(row[:-1]):
                        field_name = ALIASES.get(normalized_label(cell.value))
                        if field_name:
                            value = _cell_text(row[index + 1])
                            if value and field_name not in fields:
                                fields[field_name] = value
                for index, row in enumerate(rows[:-1]):
                    mapped = [ALIASES.get(normalized_label(cell.value)) for cell in row]
                    if sum(name is not None for name in mapped) < 2:
                        continue
                    value_row = rows[index + 1]
                    for column, field_name in enumerate(mapped):
                        if field_name and column < len(value_row):
                            value = _cell_text(value_row[column])
                            if value:
                                fields.setdefault(field_name, value)
        finally:
            workbook.close()
            formula_workbook.close()
        self._split_birth(fields)
        for name in IDENTITY_FIELDS:
            if name in fields:
                fields[name] = str(fields[name])
        return PageExtraction(1, "EXCEL", "\n".join(raw_lines), 1.0, "EXCEL", fields)

    @staticmethod
    def _split_birth(fields: dict[str, str]) -> None:
        value = fields.pop("tempat_tanggal_lahir", "")
        if not value:
            return
        match = re.match(r"\s*(.+?)\s*[,/]\s*(\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})\s*$", value)
        if match:
            fields.setdefault("tempat_lahir", match.group(1).strip())
            fields.setdefault("tanggal_lahir", match.group(2).strip())
        else:
            fields.setdefault("tempat_lahir", value)


@dataclass(slots=True)
class OcrResult:
    text: str
    confidence: float


class PaddleOcrAdapter:
    """Lazy, offline PaddleOCR adapter. Absence of the optional package is non-fatal."""

    def __init__(self) -> None:
        self._engine: Any = None
        self._available: bool | None = None

    @property
    def available(self) -> bool:
        if self._available is None:
            try:
                from paddleocr import PaddleOCR

                try:
                    self._engine = PaddleOCR(use_angle_cls=True, lang="id", show_log=False)
                except TypeError:
                    self._engine = PaddleOCR(use_doc_orientation_classify=True, lang="id")
                self._available = True
            except Exception:
                self._available = False
        return bool(self._available)

    def read(self, image: Image.Image) -> OcrResult:
        if not self.available:
            return OcrResult("", 0.0)
        import numpy as np

        array = np.asarray(image.convert("RGB"))
        try:
            result = self._engine.ocr(array, cls=True)
            lines = result[0] if result and isinstance(result[0], list) else result
            texts: list[str] = []
            scores: list[float] = []
            for line in lines or []:
                if isinstance(line, (list, tuple)) and len(line) > 1:
                    content = line[1]
                    if isinstance(content, (list, tuple)) and len(content) > 1:
                        texts.append(str(content[0]))
                        scores.append(float(content[1]))
            return OcrResult("\n".join(texts), sum(scores) / len(scores) if scores else 0.0)
        except Exception:
            return OcrResult("", 0.0)


class RapidOcrAdapter:
    """Offline ONNX OCR with orientation selection for photographed identity cards."""

    def __init__(self) -> None:
        self._engine: Any = None
        self._available: bool | None = None

    @property
    def available(self) -> bool:
        if self._available is None:
            try:
                logging.getLogger("RapidOCR").setLevel(logging.WARNING)
                from rapidocr import RapidOCR

                self._engine = RapidOCR()
                self._available = True
            except Exception:
                self._available = False
        return bool(self._available)

    @staticmethod
    def _score(text: str) -> int:
        normalized = normalized_label(text)
        identity_bonus = 5000 if re.search(r"(?<!\d)\d{16}(?!\d)", text) else 0
        label_bonus = 500 * sum(
            label in normalized
            for label in ("nik", "alamat", "lahir", "rt_rw", "kel_desa", "kecamatan", "provinsi")
        )
        return identity_bonus + label_bonus + len(text)

    @staticmethod
    def _restore_spaces(text: str, characters: Any) -> str:
        """Restore word gaps that the compact recognition model omits."""
        if not characters or len(characters) < 2:
            return clean_text(text)
        try:
            widths = [
                max(item[2][1][0], item[2][2][0]) - min(item[2][0][0], item[2][3][0])
                for item in characters
            ]
            typical_width = float(median(width for width in widths if width > 0))
            rebuilt = [str(characters[0][0])]
            for previous, current in zip(characters, characters[1:]):
                previous_right = max(previous[2][1][0], previous[2][2][0])
                current_left = min(current[2][0][0], current[2][3][0])
                gap = current_left - previous_right
                if gap > typical_width * 0.30 and rebuilt[-1][-1:].isalnum() and str(current[0])[:1].isalnum():
                    rebuilt.append(" ")
                rebuilt.append(str(current[0]))
            restored = "".join(rebuilt)
            return clean_text(restored) if restored else clean_text(text)
        except (IndexError, TypeError, ValueError):
            return clean_text(text)

    def read(self, image: Image.Image) -> OcrResult:
        if not self.available:
            return OcrResult("", 0.0)
        import numpy as np

        best = OcrResult("", 0.0)
        best_score = -1
        for angle in (0, 90, 270, 180):
            prepared = image if angle == 0 else image.rotate(angle, expand=True)
            try:
                result = self._engine(
                    np.asarray(prepared.convert("RGB")),
                    return_word_box=True,
                    return_single_char_box=True,
                )
                character_lines = result.word_results or ()
                texts = [clean_text(item) for item in (result.txts or [])]
                number_index = next(
                    (
                        index
                        for index, item in enumerate(texts)
                        if re.fullmatch(r"[:;]?\s*[0-9 .-]{16,24}", item)
                        and len(re.sub(r"[^0-9]", "", item)) == 16
                    ),
                    None,
                )
                # The compact recognizer drops spaces inside a person's name.
                # Reconstruct only the line immediately following the KTP NIK;
                # doing this globally can split tightly kerned Indonesian words.
                if number_index is not None and number_index + 1 < len(texts):
                    name_index = number_index + 1
                    characters = character_lines[name_index] if name_index < len(character_lines) else ()
                    texts[name_index] = self._restore_spaces(texts[name_index], characters)
                texts = [item for item in texts if item]
                text = "\n".join(texts)
                scores = [float(item) for item in (result.scores or [])]
                confidence = sum(scores) / len(scores) if scores else 0.0
            except Exception:
                continue
            score = self._score(text)
            if score > best_score:
                best = OcrResult(text, confidence)
                best_score = score
            normalized = normalized_label(text)
            if (
                re.search(r"(?<!\d)\d{16}(?!\d)", text)
                and all(label in normalized for label in ("alamat", "lahir", "rt_rw"))
            ):
                break
        return best


class WindowsOcrAdapter:
    """Offline fallback backed by the Windows OCR language packs."""

    def __init__(self) -> None:
        self._available: bool | None = None

    @property
    def available(self) -> bool:
        if self._available is None:
            try:
                from winrt.windows.media.ocr import OcrEngine

                self._available = OcrEngine.try_create_from_user_profile_languages() is not None
            except Exception:
                self._available = False
        return bool(self._available)

    def read(self, image: Image.Image) -> OcrResult:
        if not self.available:
            return OcrResult("", 0.0)
        try:
            return asyncio.run(self._read_with_orientation(image))
        except Exception:
            return OcrResult("", 0.0)

    async def _read_with_orientation(self, image: Image.Image) -> OcrResult:
        best = await self._read_async(image)
        if len(best.text) >= 120:
            return best
        for angle in (90, 270, 180):
            candidate = await self._read_async(image.rotate(angle, expand=True))
            if len(candidate.text) > len(best.text):
                best = candidate
        return best

    @staticmethod
    async def _read_async(image: Image.Image) -> OcrResult:
        from winrt.windows.graphics.imaging import BitmapDecoder
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

        prepared = image.convert("RGB")
        maximum = int(OcrEngine.max_image_dimension)
        prepared.thumbnail((maximum, maximum), Image.Resampling.LANCZOS)
        payload = io.BytesIO()
        prepared.save(payload, format="PNG")
        stream = InMemoryRandomAccessStream()
        writer = DataWriter(stream)
        try:
            writer.write_bytes(payload.getvalue())
            await writer.store_async()
            await writer.flush_async()
            writer.detach_stream()
            stream.seek(0)
            decoder = await BitmapDecoder.create_async(stream)
            bitmap = await decoder.get_software_bitmap_async()
            engine = OcrEngine.try_create_from_user_profile_languages()
            if engine is None:
                return OcrResult("", 0.0)
            result = await engine.recognize_async(bitmap)
            text = str(result.text or "").strip()
            # Windows OCR does not expose word confidence. Use a conservative
            # page confidence above the review threshold and retain source type.
            return OcrResult(text, 0.80 if text else 0.0)
        finally:
            stream.close()


def preprocess_image(image: Image.Image) -> Image.Image:
    """Offline OCR preprocessing with Pillow and optional OpenCV deskew/denoise."""
    grayscale = ImageOps.grayscale(image)
    grayscale = ImageOps.autocontrast(grayscale, cutoff=1)
    grayscale = grayscale.filter(ImageFilter.MedianFilter(size=3))
    grayscale = ImageEnhance.Contrast(grayscale).enhance(1.35)
    grayscale = ImageEnhance.Sharpness(grayscale).enhance(1.4)
    try:
        import cv2
        import numpy as np

        array = np.asarray(grayscale)
        denoised = cv2.fastNlMeansDenoising(array, None, 10, 7, 21)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(denoised)
        threshold = cv2.adaptiveThreshold(
            clahe, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15
        )
        contours, _hierarchy = cv2.findContours(
            255 - threshold, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        if contours:
            largest = max(contours, key=cv2.contourArea)
            perimeter = cv2.arcLength(largest, True)
            corners = cv2.approxPolyDP(largest, 0.02 * perimeter, True)
            page_area = threshold.shape[0] * threshold.shape[1]
            if len(corners) == 4 and cv2.contourArea(largest) > page_area * 0.45:
                points = corners.reshape(4, 2).astype("float32")
                sums = points.sum(axis=1)
                differences = np.diff(points, axis=1).reshape(-1)
                ordered = np.array([
                    points[np.argmin(sums)],
                    points[np.argmin(differences)],
                    points[np.argmax(sums)],
                    points[np.argmax(differences)],
                ], dtype="float32")
                top_left, top_right, bottom_right, bottom_left = ordered
                width = int(max(
                    np.linalg.norm(bottom_right - bottom_left),
                    np.linalg.norm(top_right - top_left),
                ))
                height = int(max(
                    np.linalg.norm(top_right - bottom_right),
                    np.linalg.norm(top_left - bottom_left),
                ))
                if width > 100 and height > 100:
                    destination = np.array(
                        [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]],
                        dtype="float32",
                    )
                    transform = cv2.getPerspectiveTransform(ordered, destination)
                    threshold = cv2.warpPerspective(threshold, transform, (width, height))
        coordinates = np.column_stack(np.where(threshold < 250))
        if len(coordinates) > 20:
            angle = cv2.minAreaRect(coordinates[:, ::-1].astype("float32"))[-1]
            angle = -(90 + angle) if angle < -45 else -angle
            if 0.2 < abs(angle) < 15:
                height, width = threshold.shape
                matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
                threshold = cv2.warpAffine(
                    threshold, matrix, (width, height), flags=cv2.INTER_CUBIC,
                    borderMode=cv2.BORDER_REPLICATE,
                )
        return Image.fromarray(threshold)
    except (ImportError, ModuleNotFoundError, OSError, ValueError):
        return grayscale


def classify_document(text: str) -> str:
    normalized = normalized_label(text)
    if not normalized or len(re.sub(r"\W", "", normalized)) < 3:
        return "BLANK"
    if "kartu_keluarga" in normalized or "no_kk" in normalized or "nomor_kk" in normalized:
        return "KK"
    if (
        "kartu_tanda_penduduk" in normalized
        or ("nik" in normalized and "provinsi" in normalized)
        or "provinsi" in normalized
    ):
        return "KTP"
    if "surat_izin_mengemudi" in normalized or re.search(r"\bSIM\s*[ABC]", text, re.I):
        return "SIM"
    if any(term in normalized for term in (
        "nomor_rekening", "no_rekening", "account_number", "account_no", "bukti_transfer"
    )):
        return "REKENING"
    if any(term in normalized for term in ("pkwtt", "perjanjian_kerja_waktu_tidak_tertentu", "perjanjian_kerja")):
        return "PKWTT"
    if re.search(r"(?<!\d)\d{16}(?!\d)", text) and ("nik" in normalized or "nama" in normalized):
        return "KTP"
    return "UNKNOWN"


def _capture(text: str, patterns: tuple[str, ...]) -> str:
    for pattern in patterns:
        match = re.search(pattern, text, re.I | re.M)
        if match:
            return clean_text(match.group(1)).strip(" :;,-")
    return ""


def _normalize_identity_date(value: str) -> str:
    match = re.fullmatch(r"\s*(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})\s*", value)
    if not match:
        return clean_text(value)
    day, month, year = match.groups()
    if len(year) == 2:
        year = f"19{year}" if int(year) > 30 else f"20{year}"
    return f"{int(day):02d}/{int(month):02d}/{year}"


def _next_value(lines: list[str], index: int) -> str:
    return lines[index + 1] if index + 1 < len(lines) else ""


def _normalize_street(value: str) -> str:
    street = clean_text(value).upper().replace("_", " ")
    street = re.sub(r"^JL\s*\.?\s*", "JL. ", street)
    street = re.sub(r"(?<=[A-Z0-9])(KAV|BLOK)", r" \1", street)
    street = re.sub(r"(KAV)\s*(DKI)", r"\1 \2", street)
    street = re.sub(r"(DKI)\s*(BLOK)", r"\1 \2", street)
    street = re.sub(r"(BLOK)\s*([A-Z])\b", r"\1 \2", street)
    return " ".join(street.split())


def _extract_ktp_address(text: str) -> str:
    lines = [clean_text(line) for line in text.splitlines() if clean_text(line)]
    normalized = [normalized_label(line) for line in lines]
    try:
        address_index = next(index for index, label in enumerate(normalized) if label == "alamat")
    except StopIteration:
        return ""
    street = _normalize_street(_next_value(lines, address_index))
    if not street:
        return ""

    number = ""
    rt_rw = ""
    village = ""
    district = ""
    for index in range(address_index + 1, min(len(lines), address_index + 12)):
        line = lines[index].upper()
        label = normalized[index]
        if not number:
            number_match = re.search(r"(?:\bNO\.?\s*)(\d{1,4})\b|\b(\d{1,4})\s*(?:ON|NO)\b", line)
            if number_match:
                number = next(group for group in number_match.groups() if group)
        if label == "rt_rw":
            rt_rw = _next_value(lines, index)
        elif label.startswith("rt_rw_"):
            rt_rw = line.split("RT/RW", 1)[-1].strip(" :_")
        if label == "kel_desa":
            village = _next_value(lines, index)
        elif label.startswith("kel_desa"):
            village = re.sub(r"^KEL\s*/?\s*DESA", "", line).strip(" :_")
        if label == "kecamatan":
            district = _next_value(lines, index)
        elif label.startswith("kecamatan"):
            district = re.sub(r"^KECAMATAN", "", line).strip(" :_")

    rt_match = re.search(r"\b\d{1,3}/\d{1,3}\b", rt_rw)
    rt_rw = rt_match.group(0) if rt_match else ""
    province = "DKI JAKARTA" if re.search(r"DKI\s*JAKARTA", text, re.I) else ""
    parts = [street]
    if number:
        parts.append(f"NO. {int(number)}")
    if rt_rw:
        left, right = rt_rw.split("/", 1)
        parts.append(f"RT/RW {int(left):03d}/{int(right):03d}")
    if village:
        parts.append(f"KEL. {clean_text(village).upper()}")
    if district:
        parts.append(f"KEC. {clean_text(district).upper()}")
    if province:
        parts.append(province)
    return " ".join(parts)


def _extract_ktp_address_parts(text: str) -> dict[str, str]:
    """Split the KTP address and read city from the KTP header.

    The address printed after ``Alamat`` does not reliably contain the
    kabupaten/kota.  On KTPs that value is printed in the identity header,
    directly below the province, so both regions are inspected together.
    """
    lines = [clean_text(line) for line in text.replace("\r", "").splitlines() if clean_text(line)]
    labels = [normalized_label(line) for line in lines]
    try:
        address_index = next(i for i, label in enumerate(labels) if label == "alamat" or label.startswith("alamat_"))
    except StopIteration:
        return {}
    source = lines[address_index].split(":", 1)[1] if ":" in lines[address_index] else _next_value(lines, address_index)
    if not source:
        match = re.search(r"(?:^|\n)\s*Alamat\s*[:;]\s*([^\n]+)", text, re.I)
        source = match.group(1) if match else ""
    source = clean_text(source).upper()
    result: dict[str, str] = {}

    rt = re.search(r"\bRT\s*/?\s*RW\s*[:.]?\s*(\d{1,3})\s*/\s*(\d{1,3})\b", source, re.I)
    if not rt:
        for i in range(address_index + 1, min(len(lines), address_index + 12)):
            if labels[i] == "rt_rw" or labels[i].startswith("rt_rw_"):
                rt = re.search(r"(\d{1,3})\s*/\s*(\d{1,3})", _next_value(lines, i) or lines[i])
                if rt:
                    break
    if rt:
        result["rt_rw_ktp"] = f"{int(rt.group(1)):03d}/{int(rt.group(2)):03d}"

    village = re.search(r"\bKEL(?:\.\s*|/DESA\s+|\s+)([A-Z][A-Z .'-]+?)(?=\s+KEC(?:\.|AMATAN\b|\s)|\s+RT\s*/?\s*RW|$)", source, re.I)
    district = re.search(r"\bKEC(?:\.\s*|AMATAN\s+|\s+)([A-Z][A-Z .'-]+?)(?=\s+DKI\s+JAKARTA|$)", source, re.I)
    if not village or not district:
        for i in range(address_index + 1, min(len(lines), address_index + 16)):
            label = labels[i]
            if not village and (label in {"kel_desa", "kelurahan", "desa"} or label.startswith("kelurahan") or label.startswith("kel_desa")):
                candidate = _next_value(lines, i)
                if not candidate:
                    candidate = re.sub(r"^KEL(?:URAHAN)?\s*(?:/\s*DESA)?\s*", "", lines[i], flags=re.I)
                if candidate:
                    village = re.match(r"(.+)", candidate)
            if not district and (label in {"kecamatan", "kec"} or label.startswith("kecamatan")):
                candidate = _next_value(lines, i)
                if not candidate:
                    candidate = re.sub(r"^KECAMATAN\s*", "", lines[i], flags=re.I)
                if candidate:
                    district = re.match(r"(.+)", candidate)
    if village:
        result["kelurahan_ktp"] = clean_text(village.group(1)).upper()
    if district:
        result["kecamatan_ktp"] = clean_text(district.group(1)).upper()

    province_match = re.search(r"\b(?:PROVINSI\s*)?DKI\s*JAKARTA\b", text, re.I)
    if province_match:
        result["provinsi_ktp"] = "DKI Jakarta"

    # Header city is normally the line after the province. Prefer explicit
    # KOTA/KABUPATEN labels, then Jakarta's standard municipality names.
    header = lines[:address_index]
    for i, line in enumerate(header):
        upper = line.upper().replace("PROVINSI", "").strip()
        if re.fullmatch(r"(?:KOTA|KABUPATEN)\s+[A-Z .'-]+", upper):
            result["kabupaten_kota_ktp"] = re.sub(r"^(?:KOTA|KABUPATEN)\s+", "", upper).strip()
            break
        if re.fullmatch(r"JAKARTA\s+(?:SELATAN|PUSAT|BARAT|TIMUR|UTARA|KEPULAUAN SERIBU)", upper):
            result["kabupaten_kota_ktp"] = upper
            break
    if not result.get("kabupaten_kota_ktp"):
        # OCR can concatenate the labels and value on one line.
        match = re.search(r"\b(JAKARTA\s+(?:SELATAN|PUSAT|BARAT|TIMUR|UTARA|KEPULAUAN SERIBU))\b", " ".join(header), re.I)
        if match:
            result["kabupaten_kota_ktp"] = match.group(1).upper()

    # Remove the labelled components from the street value. Keep the exact
    # street/house text and never invent a postal code.
    street = source
    street = re.sub(r"\s+RT\s*/?\s*RW\s*[:.]?\s*\d{1,3}\s*/\s*\d{1,3}", "", street, flags=re.I)
    street = re.sub(r"\s+KEL(?:\.|/DESA)?\s*[A-Z .'-]+?(?=\s+KEC(?:\.|\s)|$)", "", street, flags=re.I)
    street = re.sub(r"\s+KEC(?:\.|AMATAN)?\s*[A-Z .'-]+?(?=\s+DKI\s+JAKARTA|$)", "", street, flags=re.I)
    street = re.sub(r"\s+DKI\s+JAKARTA\b", "", street, flags=re.I)
    street = _normalize_street(street).strip(" ,")
    if street:
        result["alamat_jalan_ktp"] = street
    return result


def split_person_name(value: str) -> dict[str, str]:
    """Apply the agreed PeopleSoft name split without guessing a surname."""
    words = clean_text(value).upper().split()
    if not words:
        return {"first_name": "", "middle_name": "", "last_name": ""}
    if len(words) == 1:
        return {"first_name": words[0], "middle_name": "", "last_name": "."}
    return {
        "first_name": words[0],
        "middle_name": " ".join(words[1:-1]),
        "last_name": words[-1],
    }


def _extract_ktp_name(text: str) -> str:
    labeled = _capture(
        text,
        (
            r"^\s*Nama(?:\s+Lengkap)?\s*[:;]\s*([^\n]+)",
            r"^\s*Nama(?:\s+Lengkap)?\s*$\n\s*([^\n]+)",
        ),
    )
    if labeled:
        return labeled.upper()

    lines = [clean_text(line) for line in text.splitlines() if clean_text(line)]
    number_index = next(
        (
            index
            for index, line in enumerate(lines)
            if re.fullmatch(r"[:;]?\s*[0-9OIl| .-]{16,24}", line)
            and len(re.sub(r"[^0-9]", "", line.replace("O", "0").replace("I", "1").replace("l", "1"))) == 16
        ),
        None,
    )
    if number_index is None or number_index + 1 >= len(lines):
        return ""
    candidate = lines[number_index + 1].strip(" :;,-")
    candidate_label = normalized_label(candidate)
    forbidden = ("lahir", "alamat", "agama", "kelamin", "darah", "status", "pekerjaan")
    if (
        len(candidate) >= 3
        and re.search(r"[A-Za-z]", candidate)
        and not any(label in candidate_label for label in forbidden)
    ):
        return candidate.upper()
    return ""


def extract_fields(text: str, document_type: str) -> dict[str, str]:
    value = text.replace("\r", "")
    fields: dict[str, str] = {}
    common = {
        "nama_lengkap": (r"^\s*Nama(?:\s+Lengkap)?\s*[:;]\s*([^\n]+)",),
        "alamat_ktp": (r"^\s*Alamat\s*[:;]\s*([^\n]+(?:\n(?!\s*RT|\s*Agama|\s*Status)[^\n]+)?)",),
        "agama": (r"^\s*Agama\s*[:;]\s*([^\n]+)",),
        "status_perkawinan": (r"^\s*Status\s+Perkawinan\s*[:;]\s*([^\n]+)",),
    }
    specific: dict[str, tuple[str, ...]] = {}
    if document_type == "KTP":
        specific = {
            "nik_ktp": (r"\bNIK\s*[:;]?\s*([0-9OIl| .-]{16,24})",),
            "tempat_lahir": (
                r"(?:Tempat\s*/?\s*Tgl|[^\n:]{0,20}\bgl)\s*Lahir\s*[:;]\s*([^,\n]+)",
            ),
            "tanggal_lahir": (
                r"(?:Tempat\s*/?\s*Tgl|[^\n:]{0,20}\bgl)\s*Lahir\s*[:;]\s*[^,\n]+[, ]+([0-9]{1,2}[-/.][0-9]{1,2}[-/.][0-9]{2,4})",
            ),
        }
    elif document_type == "KK":
        specific = {
            "nomor_kk": (r"(?:No\.?|Nomor)\s*(?:KK)?\s*[:;]?\s*([0-9OIl| .-]{16,24})",),
            "kode_pos": (r"Kode\s*Pos\s*[:;]?\s*([0-9OIl|]{5})(?!\d)",),
            "nama_ibu": (r"Nama\s+Ibu(?:\s+Kandung)?\s*[:;]\s*([^\n]+)",),
            "pendidikan": (r"Pendidikan\s*[:;]\s*([^\n]+)",),
        }
    elif document_type == "SIM":
        specific = {
            "nomor_sim": (r"(?:No\.?|Nomor)?\s*SIM\s*[:;]?\s*([A-Z0-9 .-]{6,24})",),
            "jenis_sim": (r"\bSIM\s*([ABC][0-9]?)\b",),
            "sim_berlaku_dari": (r"(?:Berlaku\s+dari|Valid\s+From)\s*[:;]?\s*([0-9]{1,2}[-/.][0-9]{1,2}[-/.][0-9]{2,4})",),
            "sim_berlaku_sampai": (r"(?:Berlaku\s+(?:sampai|hingga)|Valid\s+Until)\s*[:;]?\s*([0-9]{1,2}[-/.][0-9]{1,2}[-/.][0-9]{2,4})",),
        }
    elif document_type == "REKENING":
        specific = {
            "nama_bank": (r"(?:Nama\s+)?Bank\s*[:;]\s*([^\n]+)", r"\b(BCA|MANDIRI|BRI|BNI|CIMB\s+NIAGA|DANAMON|PERMATA)\b"),
            "nomor_rekening": (
                r"(?:No\.?|Nomor)\s*Rek(?:ening)?\s*[:;]?\s*([0-9 .-]{6,30})",
                r"Account\s*(?:No\.?|Number)\s*[:;]?\s*([0-9 .-]{6,30})",
            ),
            "nama_pemilik_rekening": (r"(?:Nama\s+(?:Pemilik\s+)?Rekening|Account\s+Name)\s*[:;]\s*([^\n]+)",),
        }
    elif document_type == "PKWTT":
        specific = {
            "jabatan": (r"(?:Jabatan|Position)\s*[:;]\s*([^\n]+)",),
            "cabang": (r"(?:Cabang|Lokasi|Location)\s*[:;]\s*([^\n]+)",),
            "joint_date": (r"(?:Join(?:t)?\s+Date|Tanggal\s+Masuk)\s*[:;]\s*([^\n]+)",),
            "masa_kontrak": (r"Masa\s+Kontrak\s*[:;]\s*([^\n]+)",),
            "compensation_rate": (r"(?:Compensation\s+Rate|Kompensasi)\s*[:;]\s*([^\n]+)",),
        }
    for field_name, patterns in {**common, **specific}.items():
        result = _capture(value, patterns)
        if field_name in {"nik_ktp", "nomor_kk", "nomor_rekening", "kode_pos"}:
            result = re.sub(r"[^0-9]", "", result.replace("O", "0").replace("I", "1").replace("l", "1"))
        if result:
            fields[field_name] = result
    if fields.get("tanggal_lahir"):
        fields["tanggal_lahir"] = _normalize_identity_date(fields["tanggal_lahir"])
    digit_groups = re.findall(r"(?<!\d)\d{16}(?!\d)", value)
    if document_type == "KTP" and digit_groups:
        fields.setdefault("nik_ktp", digit_groups[0])
    if document_type == "KK" and digit_groups:
        # Keep the explicitly labelled KK number when available. The first
        # generic 16-digit group can instead be a family member's NIK.
        fields.setdefault("nomor_kk", digit_groups[0])
    if document_type == "KK" and "kode_pos" in normalized_label(value):
        # OCR reading order on landscape KK scans can place the postal-code
        # value before its label. Use a unique standalone five-digit value as
        # the spatial-order-independent fallback.
        postal_candidates = [
            re.sub(r"[^0-9]", "", candidate.replace("O", "0").replace("I", "1").replace("l", "1"))
            for candidate in re.findall(r"(?<![0-9OIl|])([0-9OIl|]{5})(?![0-9OIl|])", value)
        ]
        postal_candidates = [candidate for candidate in postal_candidates if len(candidate) == 5]
        if len(set(postal_candidates)) == 1:
            fields.setdefault("kode_pos", postal_candidates[0])
    if document_type == "REKENING" and not fields.get("nomor_rekening"):
        account_numbers = re.findall(r"(?<!\d)\d{6,30}(?!\d)", value)
        if account_numbers:
            fields["nomor_rekening"] = max(account_numbers, key=len)
    if document_type == "KTP":
        name = _extract_ktp_name(value)
        if name:
            fields["nama_lengkap"] = name
        address = _extract_ktp_address(value)
        if address:
            fields["alamat_ktp"] = address
        fields.update(_extract_ktp_address_parts(value))
    return fields


class PdfExtractor:
    def __init__(
        self,
        ocr: PaddleOcrAdapter | None = None,
        rapid_ocr: RapidOcrAdapter | None = None,
        windows_ocr: WindowsOcrAdapter | None = None,
    ) -> None:
        self.ocr = ocr or PaddleOcrAdapter()
        self.rapid_ocr = rapid_ocr or RapidOcrAdapter()
        self.windows_ocr = windows_ocr or WindowsOcrAdapter()

    def extract(self, path: Path) -> list[PageExtraction]:
        pages: list[PageExtraction] = []
        with fitz.open(path) as document:
            if document.needs_pass:
                raise ValueError("PDF dilindungi password dan tidak dapat diekstrak.")
            for page_number, page in enumerate(document, start=1):
                text = page.get_text("text").strip()
                method = "TEXT_LAYER"
                confidence = 1.0
                if len(re.sub(r"\W", "", text)) < 20:
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(300 / 72, 300 / 72), alpha=False)
                    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                    result = self.ocr.read(preprocess_image(image))
                    method = "PADDLE_OCR"
                    if not result.text.strip() and self.rapid_ocr.available:
                        result = self.rapid_ocr.read(image)
                        method = "RAPID_OCR"
                    if not result.text.strip() and self.windows_ocr.available:
                        result = self.windows_ocr.read(image)
                        method = "WINDOWS_OCR"
                    if (
                        not result.text.strip()
                        and not self.ocr.available
                        and not self.rapid_ocr.available
                        and not self.windows_ocr.available
                    ):
                        raise RuntimeError(
                            "Engine OCR lokal tidak tersedia. Install RapidOCR, PaddleOCR, atau dependency Windows OCR."
                        )
                    text, confidence = result.text.strip(), result.confidence
                document_type = classify_document(text)
                if document_type == "BLANK":
                    continue
                pages.append(PageExtraction(
                    page_number=page_number,
                    document_type=document_type,
                    raw_text=text,
                    confidence=confidence,
                    extraction_method=method,
                    fields=extract_fields(text, document_type),
                ))
        return pages
