from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Callable

from psa_automation.database import Database

from .pdf_engine import MAX_UPLOAD_BYTES, PdfPreparationEngine
from .scanner import EmployeeDocumentScanner, ScanResult, SourcePdf


@dataclass(frozen=True, slots=True)
class PreparationSummary:
    batch_id: int
    employees: int
    sources: int
    ready_parts: int
    reused_sources: int
    needs_review: int
    scan_issues: int


@dataclass(frozen=True, slots=True)
class EmployeePdfBundle:
    nik: str
    employee_name: str
    employee_folder: Path
    source_path: Path
    sha256: str
    size_bytes: int
    source_count: int
    source_manifest_json: str
    documents: tuple[SourcePdf, ...]


class DocumentPreparationService:
    def __init__(
        self,
        database: Database,
        scanner: EmployeeDocumentScanner | None = None,
        engine: PdfPreparationEngine | None = None,
    ) -> None:
        self.database = database
        self.scanner = scanner or EmployeeDocumentScanner()
        self.engine = engine or PdfPreparationEngine()

    def scan(self, source_root: Path) -> ScanResult:
        return self.scanner.scan(source_root)

    @staticmethod
    def _bundle_documents(result: ScanResult) -> tuple[EmployeePdfBundle, ...]:
        grouped: dict[Path, list[SourcePdf]] = {}
        for document in result.documents:
            grouped.setdefault(document.employee_folder, []).append(document)

        bundles: list[EmployeePdfBundle] = []
        for documents in grouped.values():
            first = documents[0]
            manifest = [
                {
                    "relative_path": item.relative_path.as_posix(),
                    "sha256": item.sha256,
                    "size_bytes": item.size_bytes,
                }
                for item in documents
            ]
            manifest_json = json.dumps(
                manifest, ensure_ascii=False, separators=(",", ":"), sort_keys=True
            )
            if len(documents) == 1:
                source_path = first.source_path
                fingerprint = first.sha256
            else:
                source_path = first.employee_folder
                fingerprint = hashlib.sha256(manifest_json.encode("utf-8")).hexdigest()
            bundles.append(EmployeePdfBundle(
                nik=first.nik,
                employee_name=first.employee_name,
                employee_folder=first.employee_folder,
                source_path=source_path,
                sha256=fingerprint,
                size_bytes=sum(item.size_bytes for item in documents),
                source_count=len(documents),
                source_manifest_json=manifest_json,
                documents=tuple(documents),
            ))
        return tuple(bundles)

    def prepare(
        self,
        source_root: Path,
        archive_root: Path,
        mode: str,
        progress: Callable[[int, str], None] | None = None,
        cancel_event: Event | None = None,
        protect_pdf: bool = False,
        custom_password: str | None = None,
        attachment_description: str = "",
        split_max_bytes: int | None = None,
    ) -> PreparationSummary:
        if custom_password is not None and not protect_pdf:
            raise ValueError("Custom password requires PDF protection.")
        if custom_password == "":
            raise ValueError("Custom PDF password is required.")
        attachment_description = attachment_description.strip()
        if len(attachment_description) > 200:
            raise ValueError("Attachment description maksimal 200 karakter.")
        if split_max_bytes is not None and split_max_bytes < 1:
            raise ValueError("Maximum File Size harus lebih besar dari nol.")
        password_mode = (
            "CUSTOM" if custom_password is not None
            else "NIK" if protect_pdf
            else "NONE"
        )
        source_root = Path(source_root).resolve()
        archive_root = Path(archive_root).resolve()
        archive_root.mkdir(parents=True, exist_ok=True)
        result = self.scanner.scan(source_root)
        bundles = self._bundle_documents(result)
        batch_id = self.database.create_upload_batch(
            source_root,
            archive_root,
            mode,
            protect_pdf=protect_pdf,
            password_mode=password_mode,
            attachment_description=attachment_description,
        )
        self.database.save_upload_scan_issues(batch_id, result.issues)
        reused = needs_review = ready_parts = 0
        total = max(1, len(bundles))
        engine = (
            self.engine
            if split_max_bytes is None or split_max_bytes == self.engine.max_bytes
            else PdfPreparationEngine(split_max_bytes)
        )

        for index, source in enumerate(bundles, start=1):
            if cancel_event and cancel_event.is_set():
                self.database.finish_upload_preparation(batch_id, "PAUSED")
                break
            if progress:
                progress(
                    int((index - 1) / total * 100),
                    f"Menyiapkan {source.employee_folder.name} ({source.source_count} PDF)",
                )
            reusable = None
            if password_mode != "CUSTOM":
                reusable = self.database.find_reusable_upload_document(
                    source.source_path,
                    source.sha256,
                    protect_pdf=protect_pdf,
                    password_mode=password_mode,
                )
            if reusable:
                self.database.clone_reusable_upload_document(batch_id, source, reusable)
                reused += source.source_count
                ready_parts += len(reusable["parts"])
                continue
            with tempfile.TemporaryDirectory(prefix="psa-upload-") as temporary:
                prepared = engine.prepare_many(
                    tuple(item.source_path for item in source.documents),
                    Path(temporary),
                    password=(
                        custom_password if password_mode == "CUSTOM"
                        else source.nik if password_mode == "NIK"
                        else None
                    ),
                )
                if prepared.status != "READY":
                    self.database.add_upload_document_issue(
                        batch_id, source, "NEEDS_REVIEW", "PDF_PREPARATION_FAILED", prepared.error
                    )
                    needs_review += 1
                    continue
                employee_archive = archive_root / source_root.name / source.employee_folder.name
                upload_ready = all(part.size_bytes <= MAX_UPLOAD_BYTES for part in prepared.parts)
                part_status = "READY" if upload_ready else "NEEDS_REVIEW"
                error_code = None if upload_ready else "UPLOAD_LIMIT_EXCEEDED"
                error_message = None if upload_ready else (
                    f"Hasil split memenuhi batas pilihan user, tetapi melebihi batas upload "
                    f"PeopleSoft {MAX_UPLOAD_BYTES:,} byte."
                )
                self.database.archive_prepared_upload_document(
                    batch_id, source, prepared.parts, employee_archive,
                    part_status=part_status,
                    error_code=error_code,
                    error_message=error_message,
                )
                if upload_ready:
                    ready_parts += len(prepared.parts)
                else:
                    needs_review += 1
        else:
            self.database.finish_upload_preparation(batch_id, "READY")

        if progress:
            progress(100, "Persiapan dokumen selesai.")
        return PreparationSummary(
            batch_id=batch_id,
            employees=result.employee_count,
            sources=result.pdf_count,
            ready_parts=ready_parts,
            reused_sources=reused,
            needs_review=needs_review,
            scan_issues=len(result.issues),
        )
