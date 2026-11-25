from __future__ import annotations

import os
import re
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from threading import Event
from typing import Callable

import pymupdf as fitz
from openpyxl import Workbook, load_workbook

from .pdf_engine import MAX_UPLOAD_BYTES, PdfPreparationEngine


FIXED_PAGES = "FIXED_PAGES"
EXCEL_MAPPING = "EXCEL_MAPPING"
SPLIT_MODE_LABELS = {
    "Split by Fixed Pages": FIXED_PAGES,
    "Split by Excel Mapping": EXCEL_MAPPING,
}
WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}
INVALID_WINDOWS_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class PdfSplitError(ValueError):
    pass


class PdfSplitCancelled(PdfSplitError):
    pass


@dataclass(frozen=True, slots=True)
class PdfSplitConfig:
    mode: str
    source_pdf: Path
    output_root: Path
    pages_per_file: int = 1
    mapping_file: Path | None = None
    use_employee_mapping: bool = False
    auto_compress: bool = True
    allow_unmapped_pages: bool = False


@dataclass(frozen=True, slots=True)
class PdfSplitItem:
    number: int
    page_from: int
    page_to: int
    nik: str = ""
    employee_name: str = ""
    status: str = "VALID"
    notes: str = ""


@dataclass(frozen=True, slots=True)
class PdfSplitPlan:
    config: PdfSplitConfig
    items: tuple[PdfSplitItem, ...]
    total_pages: int
    mapped_pages: int
    unmapped_pages: tuple[int, ...]
    errors: tuple[str, ...]
    warnings: tuple[str, ...]
    source_size: int
    source_mtime_ns: int
    mapping_size: int = 0
    mapping_mtime_ns: int = 0

    @property
    def valid(self) -> bool:
        return not self.errors and bool(self.items)


@dataclass(frozen=True, slots=True)
class PdfSplitOutput:
    item_number: int
    nik: str
    employee_name: str
    page_from: int
    page_to: int
    path: Path
    size_bytes: int
    processing_status: str
    upload_readiness: str
    notes: str = ""


@dataclass(frozen=True, slots=True)
class PdfSplitResult:
    batch_folder: Path
    outputs: tuple[PdfSplitOutput, ...]
    status: str

    @property
    def ready_count(self) -> int:
        return sum(item.upload_readiness == "READY" for item in self.outputs)

    @property
    def review_count(self) -> int:
        return sum(item.upload_readiness != "READY" for item in self.outputs)


def size_to_bytes(value: str, unit: str) -> int:
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise PdfSplitError("Maximum File Size harus berupa angka.") from exc
    if not number.is_finite() or number <= 0:
        raise PdfSplitError("Maximum File Size harus lebih besar dari nol.")
    factors = {"KB": Decimal(1000), "MB": Decimal(1_000_000)}
    if unit not in factors:
        raise PdfSplitError("Size Unit harus KB atau MB.")
    result = int(number * factors[unit])
    if result < 1:
        raise PdfSplitError("Maximum File Size terlalu kecil.")
    return result


def validate_employee_folder_value(nik: str, employee_name: str) -> str | None:
    if not re.fullmatch(r"[0-9]{1,11}", nik):
        return "NIK wajib berupa 1-11 digit dan disimpan sebagai Text di Excel."
    if not employee_name:
        return "NAMA wajib diisi."
    folder_name = f"{nik}_{employee_name}"
    if INVALID_WINDOWS_NAME.search(folder_name):
        return "NAMA mengandung karakter yang tidak valid untuk folder Windows."
    if folder_name.endswith((" ", ".")):
        return "NAMA tidak boleh berakhir dengan spasi atau titik."
    if employee_name.split(".", 1)[0].upper() in WINDOWS_RESERVED_NAMES:
        return "NAMA menggunakan nama khusus Windows yang tidak diperbolehkan."
    return None


class PdfSplitService:
    def validate(self, config: PdfSplitConfig) -> PdfSplitPlan:
        source = Path(config.source_pdf).expanduser().resolve()
        output_root = Path(config.output_root).expanduser().resolve()
        errors: list[str] = []
        warnings: list[str] = []
        items: list[PdfSplitItem] = []
        unmapped: tuple[int, ...] = ()
        source_size = source_mtime_ns = 0
        mapping_size = mapping_mtime_ns = 0

        if config.mode not in {FIXED_PAGES, EXCEL_MAPPING}:
            errors.append("Split Mode tidak dikenal.")
        if not source.is_file() or source.suffix.casefold() != ".pdf":
            errors.append("Source PDF tidak tersedia atau bukan file PDF.")
        if not output_root.is_dir():
            errors.append("Output Directory tidak tersedia.")
        if errors:
            return PdfSplitPlan(config, (), 0, 0, (), tuple(errors), (), 0, 0)

        try:
            source_stat = source.stat()
            source_size, source_mtime_ns = source_stat.st_size, source_stat.st_mtime_ns
            with fitz.open(source) as document:
                if document.needs_pass:
                    errors.append("Source PDF dilindungi password dan tidak dapat diproses.")
                    total_pages = 0
                else:
                    total_pages = document.page_count
                    if total_pages < 1:
                        errors.append("Source PDF tidak memiliki halaman.")
                    for page in document:
                        _ = page.rect
        except Exception as exc:
            errors.append(f"Source PDF corrupt/tidak dapat dibuka: {exc}")
            total_pages = 0

        if errors:
            return PdfSplitPlan(
                config, (), total_pages, 0, (), tuple(errors), tuple(warnings),
                source_size, source_mtime_ns,
            )

        mapping_required = config.mode == EXCEL_MAPPING or config.use_employee_mapping
        mapping_rows: list[tuple[str, str, int | None, int | None, int]] = []
        if mapping_required:
            mapping_path = Path(config.mapping_file or "").expanduser().resolve()
            try:
                mapping_stat = mapping_path.stat()
                mapping_size, mapping_mtime_ns = mapping_stat.st_size, mapping_stat.st_mtime_ns
            except OSError:
                errors.append("Employee Excel Mapping File tidak tersedia.")
            else:
                mapping_rows, mapping_errors = self._read_mapping(
                    mapping_path, require_ranges=config.mode == EXCEL_MAPPING,
                )
                errors.extend(mapping_errors)

        if config.mode == FIXED_PAGES:
            if not isinstance(config.pages_per_file, int) or config.pages_per_file < 1:
                errors.append("Pages per File harus berupa integer minimal 1.")
            elif not errors:
                ranges = [
                    (start, min(start + config.pages_per_file - 1, total_pages))
                    for start in range(1, total_pages + 1, config.pages_per_file)
                ]
                if total_pages % config.pages_per_file:
                    warnings.append(
                        f"Kelompok terakhir hanya berisi {total_pages % config.pages_per_file} halaman."
                    )
                if config.use_employee_mapping and len(mapping_rows) != len(ranges):
                    errors.append(
                        f"Jumlah kelompok halaman ({len(ranges)}) tidak sama dengan "
                        f"jumlah employee mapping ({len(mapping_rows)})."
                    )
                if not errors:
                    for index, (page_from, page_to) in enumerate(ranges, start=1):
                        nik = employee_name = ""
                        if config.use_employee_mapping:
                            nik, employee_name = mapping_rows[index - 1][0:2]
                        items.append(PdfSplitItem(index, page_from, page_to, nik, employee_name))

        elif config.mode == EXCEL_MAPPING and not errors:
            covered: set[int] = set()
            seen_nik: dict[str, int] = {}
            for index, (nik, name, page_from, page_to, excel_row) in enumerate(mapping_rows, start=1):
                row_errors: list[str] = []
                if page_from is None or page_to is None:
                    row_errors.append("START_PAGE dan END_PAGE wajib berupa integer positif.")
                elif page_from > page_to:
                    row_errors.append("START_PAGE tidak boleh lebih besar dari END_PAGE.")
                elif page_to > total_pages:
                    row_errors.append(f"Page range melebihi total {total_pages} halaman.")
                else:
                    overlap = sorted(set(range(page_from, page_to + 1)) & covered)
                    if overlap:
                        row_errors.append(f"Page range overlap pada halaman {self._page_list(overlap)}.")
                    else:
                        covered.update(range(page_from, page_to + 1))
                if nik in seen_nik:
                    row_errors.append(f"NIK duplikat; pertama ditemukan pada baris {seen_nik[nik]}.")
                else:
                    seen_nik[nik] = excel_row
                if row_errors:
                    errors.append(f"Baris Excel {excel_row}: {' '.join(row_errors)}")
                items.append(PdfSplitItem(
                    index, page_from or 0, page_to or 0, nik, name,
                    "INVALID" if row_errors else "VALID", " ".join(row_errors),
                ))
            unmapped = tuple(sorted(set(range(1, total_pages + 1)) - covered))
            if unmapped:
                message = f"Halaman belum dipetakan: {self._page_list(unmapped)}."
                if config.allow_unmapped_pages:
                    warnings.append(message)
                else:
                    errors.append(message + " Aktifkan persetujuan pengecualian untuk melanjutkan.")

        mapped_pages = sum(
            max(0, item.page_to - item.page_from + 1)
            for item in items if item.status == "VALID"
        )
        return PdfSplitPlan(
            config, tuple(items), total_pages, mapped_pages, unmapped,
            tuple(errors), tuple(warnings), source_size, source_mtime_ns,
            mapping_size, mapping_mtime_ns,
        )

    def process(
        self,
        plan: PdfSplitPlan,
        progress: Callable[[int, str], None] | None = None,
        cancel_event: Event | None = None,
    ) -> PdfSplitResult:
        if not plan.valid:
            raise PdfSplitError("Validasi belum berhasil; perbaiki error sebelum Start Split.")
        self._validate_unchanged(plan)
        config = plan.config
        category = "Fixed_Pages" if config.mode == FIXED_PAGES else "Excel_Mapping"
        category_root = config.output_root / category
        category_root.mkdir(parents=True, exist_ok=True)
        batch_name = f"Batch_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6].upper()}"
        working = category_root / f".{batch_name}.working"
        final = category_root / batch_name
        working.mkdir(parents=False, exist_ok=False)
        outputs: list[PdfSplitOutput] = []

        try:
            with fitz.open(config.source_pdf) as source_document:
                total = max(1, len(plan.items))
                for index, item in enumerate(plan.items, start=1):
                    if cancel_event and cancel_event.is_set():
                        raise PdfSplitCancelled("PDF Split dibatalkan pengguna.")
                    if progress:
                        progress(
                            int((index - 1) / total * 100),
                            f"Memproses halaman {item.page_from}-{item.page_to}",
                        )
                    with tempfile.TemporaryDirectory(prefix="psa-split-") as temporary:
                        temporary_root = Path(temporary)
                        extracted = temporary_root / "source-range.pdf"
                        self._write_range(source_document, item.page_from, item.page_to, extracted)
                        prepared_paths: list[Path]
                        processing_status = "SUCCESS"
                        notes = ""
                        if config.auto_compress and extracted.stat().st_size > MAX_UPLOAD_BYTES:
                            prepared = PdfPreparationEngine(MAX_UPLOAD_BYTES).prepare(
                                extracted, temporary_root / "prepared",
                            )
                            prepared_paths = [part.path for part in prepared.parts]
                            if prepared.status != "READY":
                                processing_status = "NEED REVIEW"
                                notes = prepared.error
                                # Keep the complete extracted range for manual review. Partial
                                # optimized parts must never replace pages that failed preparation.
                                prepared_paths = [extracted]
                        else:
                            prepared_paths = [extracted]

                        if item.nik:
                            target_folder = working / f"{item.nik}_{item.employee_name}"
                        else:
                            target_folder = working
                        target_folder.mkdir(parents=True, exist_ok=True)
                        for part_index, prepared_path in enumerate(prepared_paths, start=1):
                            if item.nik:
                                filename = f"{item.nik}_{part_index:03d}.pdf"
                            elif item.page_from == item.page_to:
                                suffix = f"_Part_{part_index:03d}" if len(prepared_paths) > 1 else ""
                                filename = f"Page_{item.page_from:03d}{suffix}.pdf"
                            else:
                                suffix = f"_Part_{part_index:03d}" if len(prepared_paths) > 1 else ""
                                filename = f"Pages_{item.page_from:03d}-{item.page_to:03d}{suffix}.pdf"
                            target = target_folder / filename
                            shutil.copyfile(prepared_path, target)
                            size_bytes = target.stat().st_size
                            upload_readiness = (
                                "READY"
                                if item.nik and processing_status == "SUCCESS"
                                and size_bytes <= MAX_UPLOAD_BYTES
                                else "NOT READY"
                            )
                            outputs.append(PdfSplitOutput(
                                item.number, item.nik, item.employee_name,
                                item.page_from, item.page_to, target, size_bytes,
                                processing_status, upload_readiness,
                                notes or ("Employee mapping belum tersedia." if not item.nik else ""),
                            ))
            os.replace(working, final)
            final_outputs = tuple(
                PdfSplitOutput(
                    item.item_number, item.nik, item.employee_name,
                    item.page_from, item.page_to,
                    final / item.path.relative_to(working), item.size_bytes,
                    item.processing_status, item.upload_readiness, item.notes,
                )
                for item in outputs
            )
            if progress:
                progress(100, "PDF Split selesai.")
            return PdfSplitResult(final, final_outputs, "SUCCESS")
        except Exception:
            if working.is_dir():
                shutil.rmtree(working)
            raise

    @staticmethod
    def create_template(path: Path, include_ranges: bool) -> Path:
        output = Path(path)
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Employee Mapping"
        headers = ["NIK", "NAMA"]
        if include_ranges:
            headers.extend(["START_PAGE", "END_PAGE"])
        sheet.append(headers)
        sheet.append(["00100001", "CONTOH KARYAWAN", 1, 1] if include_ranges else ["00100001", "CONTOH KARYAWAN"])
        sheet.column_dimensions["A"].width = 18
        sheet.column_dimensions["B"].width = 32
        sheet["A2"].number_format = "@"
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        workbook.save(output)
        return output

    @staticmethod
    def _write_range(document: fitz.Document, page_from: int, page_to: int, output: Path) -> None:
        temporary = output.with_suffix(".tmp")
        with fitz.open() as result:
            result.insert_pdf(document, from_page=page_from - 1, to_page=page_to - 1)
            result.save(temporary, garbage=4, deflate=True, clean=True)
        os.replace(temporary, output)

    @staticmethod
    def _read_mapping(
        path: Path, *, require_ranges: bool,
    ) -> tuple[list[tuple[str, str, int | None, int | None, int]], list[str]]:
        errors: list[str] = []
        rows: list[tuple[str, str, int | None, int | None, int]] = []
        if not path.is_file() or path.suffix.casefold() not in {".xlsx", ".xlsm"}:
            return rows, ["Mapping harus berupa file Excel .xlsx atau .xlsm."]
        workbook = load_workbook(path, read_only=True, data_only=False)
        try:
            sheet = workbook.active
            seen_nik: dict[str, int] = {}
            header_cells = next(sheet.iter_rows(min_row=1, max_row=1), ())
            headers: dict[str, int] = {}
            for index, cell in enumerate(header_cells):
                header = str(cell.value or "").strip().upper().replace(" ", "_")
                if header:
                    if header in headers:
                        errors.append(f"Header duplikat: {header}.")
                    headers[header] = index
            required = {"NIK", "NAMA"}
            if require_ranges:
                required.update({"START_PAGE", "END_PAGE"})
            missing = sorted(required - set(headers))
            if missing:
                errors.append(f"Header wajib tidak ditemukan: {', '.join(missing)}.")
                return rows, errors
            for excel_row, cells in enumerate(sheet.iter_rows(min_row=2), start=2):
                values = [cell.value for cell in cells]
                if not any(value is not None and str(value).strip() for value in values):
                    continue
                required_cells = [cells[headers[name]] for name in required]
                if any(cell.data_type == "f" for cell in required_cells):
                    errors.append(f"Baris Excel {excel_row}: formula tidak diperbolehkan pada field mapping.")
                    continue
                nik_value = cells[headers["NIK"]].value
                name_value = cells[headers["NAMA"]].value
                if not isinstance(nik_value, str):
                    errors.append(
                        f"Baris Excel {excel_row}: NIK wajib disimpan sebagai Text agar leading zero terjaga."
                    )
                    continue
                nik = nik_value.strip()
                name = "" if name_value is None else str(name_value).strip()
                identity_error = validate_employee_folder_value(nik, name)
                if identity_error:
                    errors.append(f"Baris Excel {excel_row}: {identity_error}")
                    continue
                if nik in seen_nik:
                    errors.append(
                        f"Baris Excel {excel_row}: NIK duplikat; pertama ditemukan "
                        f"pada baris {seen_nik[nik]}."
                    )
                    continue
                seen_nik[nik] = excel_row
                start = end = None
                if require_ranges:
                    start = PdfSplitService._positive_integer(cells[headers["START_PAGE"]].value)
                    end = PdfSplitService._positive_integer(cells[headers["END_PAGE"]].value)
                rows.append((nik, name, start, end, excel_row))
        except Exception as exc:
            errors.append(f"Mapping Excel tidak dapat dibaca: {exc}")
        finally:
            workbook.close()
        return rows, errors

    @staticmethod
    def _positive_integer(value: object) -> int | None:
        if isinstance(value, bool):
            return None
        if isinstance(value, int) and value > 0:
            return value
        if isinstance(value, float) and value.is_integer() and value > 0:
            return int(value)
        return None

    @staticmethod
    def _page_list(pages: tuple[int, ...] | list[int]) -> str:
        if not pages:
            return "-"
        ranges: list[str] = []
        start = previous = pages[0]
        for page in pages[1:]:
            if page == previous + 1:
                previous = page
                continue
            ranges.append(str(start) if start == previous else f"{start}-{previous}")
            start = previous = page
        ranges.append(str(start) if start == previous else f"{start}-{previous}")
        return ", ".join(ranges)

    @staticmethod
    def _validate_unchanged(plan: PdfSplitPlan) -> None:
        source_stat = plan.config.source_pdf.stat()
        if source_stat.st_size != plan.source_size or source_stat.st_mtime_ns != plan.source_mtime_ns:
            raise PdfSplitError("Source PDF berubah setelah preview; jalankan Validate & Preview kembali.")
        if plan.config.mapping_file:
            mapping_stat = plan.config.mapping_file.stat()
            if (
                mapping_stat.st_size != plan.mapping_size
                or mapping_stat.st_mtime_ns != plan.mapping_mtime_ns
            ):
                raise PdfSplitError("Excel Mapping berubah setelah preview; jalankan validasi kembali.")
