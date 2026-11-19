from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf as fitz


NIK_PATTERN = re.compile(r"^[0-9]{1,11}$")


class FolderNameError(ValueError):
    """Raised when a folder does not follow NIK_EMPLOYEE NAME."""


@dataclass(frozen=True, slots=True)
class EmployeeFolder:
    nik: str
    employee_name: str
    path: Path


@dataclass(frozen=True, slots=True)
class SourcePdf:
    nik: str
    employee_name: str
    employee_folder: Path
    source_path: Path
    relative_path: Path
    size_bytes: int
    sha256: str


@dataclass(frozen=True, slots=True)
class ScanIssue:
    code: str
    path: Path
    message: str


@dataclass(frozen=True, slots=True)
class ScanResult:
    root: Path
    employees: tuple[EmployeeFolder, ...]
    documents: tuple[SourcePdf, ...]
    issues: tuple[ScanIssue, ...]

    @property
    def employee_count(self) -> int:
        return len(self.employees)

    @property
    def pdf_count(self) -> int:
        return len(self.documents)


def parse_employee_folder_name(folder_name: str) -> tuple[str, str]:
    value = str(folder_name).strip()
    nik, separator, employee_name = value.partition("_")
    nik = nik.strip()
    employee_name = employee_name.strip()

    if not separator:
        raise FolderNameError("Nama folder harus menggunakan format NIK_NAMA KARYAWAN.")
    if not NIK_PATTERN.fullmatch(nik):
        raise FolderNameError("NIK folder wajib berupa 1-11 digit ASCII.")
    if not employee_name:
        raise FolderNameError("Nama karyawan setelah underscore wajib diisi.")
    return nik, employee_name


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


class EmployeeDocumentScanner:
    """Read-only deterministic scanner for NIK-named employee folders."""

    @staticmethod
    def _path_sort_key(path: Path) -> tuple[str, str]:
        text = path.as_posix()
        return text.casefold(), text

    def scan(self, root: Path) -> ScanResult:
        scan_root = Path(root).expanduser().resolve()
        if not scan_root.is_dir():
            raise ValueError("Source folder tidak tersedia atau bukan folder.")

        employees: list[EmployeeFolder] = []
        documents: list[SourcePdf] = []
        issues: list[ScanIssue] = []
        folders_by_nik: dict[str, Path] = {}
        hashes_by_nik: dict[str, dict[str, Path]] = {}

        employee_folders = sorted(
            (path for path in scan_root.iterdir() if path.is_dir()),
            key=self._path_sort_key,
        )
        for folder in employee_folders:
            try:
                nik, employee_name = parse_employee_folder_name(folder.name)
            except FolderNameError as exc:
                issues.append(ScanIssue("INVALID_FOLDER", folder, str(exc)))
                continue

            previous_folder = folders_by_nik.get(nik)
            if previous_folder is not None:
                issues.append(ScanIssue(
                    "DUPLICATE_NIK",
                    folder,
                    f"NIK {nik} juga digunakan oleh folder {previous_folder.name}.",
                ))
            else:
                folders_by_nik[nik] = folder

            employees.append(EmployeeFolder(nik, employee_name, folder))
            pdf_paths = sorted(
                (
                    path for path in folder.rglob("*")
                    if path.is_file() and path.suffix.casefold() == ".pdf"
                ),
                key=lambda path: self._path_sort_key(path.relative_to(folder)),
            )
            if not pdf_paths:
                issues.append(ScanIssue(
                    "NO_PDF",
                    folder,
                    "Folder karyawan tidak memiliki file PDF.",
                ))
                continue

            for pdf_path in pdf_paths:
                try:
                    size_bytes = pdf_path.stat().st_size
                    fingerprint = sha256_file(pdf_path)
                    with fitz.open(pdf_path) as document:
                        if document.needs_pass or document.page_count < 1:
                            raise ValueError("PDF dilindungi password atau tidak memiliki halaman.")
                except OSError as exc:
                    issues.append(ScanIssue(
                        "PDF_UNREADABLE",
                        pdf_path,
                        f"PDF tidak dapat dibaca: {exc}",
                    ))
                    continue
                except Exception as exc:
                    issues.append(ScanIssue(
                        "PDF_CORRUPT",
                        pdf_path,
                        f"PDF corrupt/tidak dapat dibuka: {exc}",
                    ))
                    continue
                previous_pdf = hashes_by_nik.setdefault(nik, {}).get(fingerprint)
                if previous_pdf is not None:
                    issues.append(ScanIssue(
                        "DUPLICATE_FILE",
                        pdf_path,
                        f"Isi PDF sama dengan {previous_pdf.name}; file duplikat diabaikan.",
                    ))
                    continue
                hashes_by_nik[nik][fingerprint] = pdf_path
                documents.append(SourcePdf(
                    nik=nik,
                    employee_name=employee_name,
                    employee_folder=folder,
                    source_path=pdf_path,
                    relative_path=pdf_path.relative_to(folder),
                    size_bytes=size_bytes,
                    sha256=fingerprint,
                ))

        employees.sort(key=lambda item: (item.nik, item.employee_name.casefold(), item.path.as_posix()))
        documents.sort(key=lambda item: (
            item.nik,
            item.employee_name.casefold(),
            item.relative_path.as_posix().casefold(),
            item.relative_path.as_posix(),
        ))
        issues.sort(key=lambda item: (item.path.as_posix().casefold(), item.code, item.message))
        return ScanResult(scan_root, tuple(employees), tuple(documents), tuple(issues))
