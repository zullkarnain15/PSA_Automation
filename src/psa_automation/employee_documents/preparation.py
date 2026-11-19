from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Callable

from psa_automation.database import Database

from .pdf_engine import PdfPreparationEngine
from .scanner import EmployeeDocumentScanner, ScanResult


@dataclass(frozen=True, slots=True)
class PreparationSummary:
    batch_id: int
    employees: int
    sources: int
    ready_parts: int
    reused_sources: int
    needs_review: int
    scan_issues: int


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

    def prepare(
        self,
        source_root: Path,
        archive_root: Path,
        mode: str,
        progress: Callable[[int, str], None] | None = None,
        cancel_event: Event | None = None,
    ) -> PreparationSummary:
        source_root = Path(source_root).resolve()
        archive_root = Path(archive_root).resolve()
        archive_root.mkdir(parents=True, exist_ok=True)
        result = self.scanner.scan(source_root)
        batch_id = self.database.create_upload_batch(source_root, archive_root, mode)
        self.database.save_upload_scan_issues(batch_id, result.issues)
        reused = needs_review = ready_parts = 0
        total = max(1, len(result.documents))

        for index, source in enumerate(result.documents, start=1):
            if cancel_event and cancel_event.is_set():
                self.database.finish_upload_preparation(batch_id, "PAUSED")
                break
            if progress:
                progress(int((index - 1) / total * 100), f"Menyiapkan {source.source_path.name}")
            reusable = self.database.find_reusable_upload_document(source.source_path, source.sha256)
            if reusable:
                self.database.clone_reusable_upload_document(batch_id, source, reusable)
                reused += 1
                ready_parts += len(reusable["parts"])
                continue
            with tempfile.TemporaryDirectory(prefix="psa-upload-") as temporary:
                prepared = self.engine.prepare(source.source_path, Path(temporary))
                if prepared.status != "READY":
                    self.database.add_upload_document_issue(
                        batch_id, source, "NEEDS_REVIEW", "PDF_PREPARATION_FAILED", prepared.error
                    )
                    needs_review += 1
                    continue
                employee_archive = archive_root / source_root.name / source.employee_folder.name
                self.database.archive_prepared_upload_document(
                    batch_id, source, prepared.parts, employee_archive
                )
                ready_parts += len(prepared.parts)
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
