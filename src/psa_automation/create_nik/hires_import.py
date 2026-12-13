"""Strict, five-business-field Manage Hires import (no source PII beyond these fields)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
import re

from openpyxl import load_workbook


def name_key(value: str) -> str:
    return " ".join(value.split()).casefold()


def normalize_date(value: object, *, day_first: bool | None = None) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return date.fromisoformat(text).isoformat()
    match = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", text)
    if not match:
        raise ValueError("Tanggal harus tanggal Excel atau YYYY-MM-DD; format tidak dikenali.")
    first, second, year = map(int, match.groups())
    if day_first is None:
        if first <= 12 and second <= 12 and first != second:
            raise ValueError("Tanggal ambigu; gunakan tanggal Excel atau YYYY-MM-DD.")
        day_first = first > 12 or first == second
    day, month = (first, second) if day_first else (second, first)
    return date(year, month, day).isoformat()


@dataclass(frozen=True)
class HireImportRow:
    name: str
    start_date: str
    job: str
    location: str
    company: str
    row_number: int

    @property
    def key(self) -> tuple[str, str]:
        return name_key(self.name), self.start_date

    @property
    def business_key(self) -> tuple[str, ...]:
        return tuple(name_key(value) for value in (self.job, self.location, self.company))


@dataclass
class ImportResult:
    rows: list[HireImportRow] = field(default_factory=list)
    skipped_emplid: int = 0
    invalid: list[str] = field(default_factory=list)
    new: int = 0
    existing: int = 0
    conflicts: int = 0
    new_candidate_ids: list[int] = field(default_factory=list)

    def summary(self) -> str:
        return (f"Baru: {self.new} | Sudah ada: {self.existing} | "
                f"Dilewati (EmplID): {self.skipped_emplid} | Konflik: {self.conflicts} | "
                f"Tidak valid: {len(self.invalid)}")


HEADERS = ("name", "start date", "job code descr", "location descr", "company", "emplid")


def read_manage_hires(path: Path) -> ImportResult:
    result = ImportResult()
    workbook = load_workbook(path, read_only=True, data_only=False)
    try:
        found = []
        for sheet in workbook:
            for row in sheet.iter_rows(min_row=1, max_row=min(sheet.max_row, 50)):
                labels = [name_key(str(cell.value or "")) for cell in row]
                if all(label in labels for label in HEADERS):
                    if any(labels.count(label) != 1 for label in HEADERS):
                        raise ValueError("Header Manage Hires ganda; perbaiki file sumber.")
                    found.append((sheet, row[0].row, {label: labels.index(label) for label in HEADERS}))
        if len(found) != 1:
            raise ValueError("Harus ada tepat satu tabel dengan header Name, Start Date, Job Code Descr, Location Descr, Company, EmplID.")
        sheet, header_row, columns = found[0]
        for cells in sheet.iter_rows(min_row=header_row + 1):
            values = [cell.value for cell in cells]
            if all(value is None or isinstance(value, str) and not value.strip() for value in values):
                continue
            employee_id = values[columns["emplid"]]
            if employee_id is not None and not (isinstance(employee_id, str) and not employee_id.strip()):
                result.skipped_emplid += 1
                continue
            number = cells[0].row
            try:
                if any(cells[columns[label]].data_type == "f" for label in HEADERS[:-1]):
                    raise ValueError("Field import berupa formula; gunakan nilai hasilnya.")
                name = values[columns["name"]]
                if not isinstance(name, str) or not name.strip():
                    raise ValueError("Name kosong atau bukan teks.")
                start = normalize_date(values[columns["start date"]])
                business = []
                for label in HEADERS[2:5]:
                    value = values[columns[label]]
                    business.append("" if value is None else str(value).strip())
                result.rows.append(HireImportRow(name.strip(), start, *business, number))
            except (ValueError, TypeError) as exc:
                result.invalid.append(f"Baris {number}: {exc}")
    finally:
        workbook.close()
    return result
