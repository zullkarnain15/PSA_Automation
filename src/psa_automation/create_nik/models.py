from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .hires_validation import HIRE_REVIEW_FIELDS


EXTRACTION_VERSION = "2.2"

IGNORED_FOLDERS = {
    "_processing",
    "_ocr",
    "_output",
    "_review",
    "_archive",
    "_result",
    ".git",
    "__pycache__",
}

IDENTITY_FIELDS = {
    "nik_ktp",
    "nomor_kk",
    "npwp",
    "nomor_sim",
    "nomor_rekening",
    "nomor_telepon",
    "telepon_kontak_darurat",
}

FIELD_ORDER = (
    "nama_lengkap",
    "nik_ktp",
    "tempat_lahir",
    "tanggal_lahir",
    "provinsi_lahir",
    "provinsi_lahir_code",
    "jenis_kelamin",
    "alamat_ktp",
    "kode_pos",
    "agama",
    "agama_code",
    "status_perkawinan",
    "nomor_kk",
    "nama_ibu",
    "pendidikan",
    "nomor_sim",
    "jenis_sim",
    "sim_berlaku_dari",
    "sim_berlaku_sampai",
    "nama_bank",
    "nomor_rekening",
    "nama_pemilik_rekening",
    "jabatan",
    "cabang",
    "joint_date",
    "masa_kontrak",
    "masa_kontrak_code",
    "compensation_rate",
    "salary_admin_plan",
    "nomor_telepon",
    "email",
    "npwp",
    "tax_status",
    "nama_kontak_darurat",
    "hubungan_kontak_darurat",
    "telepon_kontak_darurat",
    "alamat_kontak_darurat",
    *HIRE_REVIEW_FIELDS,
)

DEFAULT_REQUIRED_FIELDS = ("nama_lengkap", "nik_ktp", "jabatan", "cabang")


@dataclass(frozen=True, slots=True)
class DiscoveredFile:
    path: Path
    name: str
    sha256: str
    size: int
    modified_time: str
    document_type: str
    status: str = "NEW"
    last_processed: str = ""


@dataclass(frozen=True, slots=True)
class CandidatePackage:
    folder: Path
    name: str
    files: tuple[DiscoveredFile, ...]
    status: str
    last_processed: str = ""
    issues: tuple[str, ...] = ()

    @property
    def pdf_count(self) -> int:
        return sum(item.document_type == "PDF" for item in self.files)

    @property
    def excel_count(self) -> int:
        return sum(item.document_type == "EXCEL" for item in self.files)


@dataclass(frozen=True, slots=True)
class ScanSummary:
    root: Path
    candidates: tuple[CandidatePackage, ...]

    @property
    def new_count(self) -> int:
        return sum(item.status == "NEW" for item in self.candidates)

    @property
    def processed_count(self) -> int:
        return sum(item.status == "ALREADY PROCESSED" for item in self.candidates)

    @property
    def changed_count(self) -> int:
        return sum(item.status == "CHANGED" for item in self.candidates)

    @property
    def issue_count(self) -> int:
        return sum(item.status in {"MISSING PDF", "MISSING EXCEL", "INVALID PACKAGE"} for item in self.candidates)


@dataclass(slots=True)
class PageExtraction:
    page_number: int
    document_type: str
    raw_text: str
    confidence: float
    extraction_method: str
    fields: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class FieldValue:
    field_name: str
    raw_value: str = ""
    final_value: str = ""
    source_type: str = ""
    source_file: str = ""
    source_page: int | None = None
    confidence: float | None = None
    fallback_reason: str = ""
    conflict_flag: bool = False
    valid: bool = True
    validation_message: str = ""


@dataclass(frozen=True, slots=True)
class ExtractionRunSummary:
    batch_id: int
    processed: int
    ready: int
    review: int
    blocked: int
    errors: int
    report_path: Path


def row_dict(row: Any) -> dict[str, Any]:
    return dict(row) if row is not None else {}
