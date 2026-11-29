from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .models import (
    EXTRACTION_VERSION,
    IGNORED_FOLDERS,
    CandidatePackage,
    DiscoveredFile,
    ScanSummary,
)


ManifestLookup = Callable[[Path, str, str], dict[str, object] | None]


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


class CreateNikScanner:
    """Read-only recursive scanner for employee candidate packages."""

    SUPPORTED = {".pdf": "PDF", ".xlsx": "EXCEL", ".xlsm": "EXCEL"}

    def __init__(self, manifest_lookup: ManifestLookup | None = None) -> None:
        self.manifest_lookup = manifest_lookup

    def scan(self, root: Path) -> ScanSummary:
        scan_root = Path(root).expanduser().resolve()
        if not scan_root.is_dir():
            raise ValueError("Root folder tidak tersedia atau bukan folder.")

        candidates: list[CandidatePackage] = []
        for current, dir_names, file_names in os.walk(scan_root, topdown=True):
            dir_names[:] = sorted(
                (name for name in dir_names if name.casefold() not in IGNORED_FOLDERS),
                key=str.casefold,
            )
            folder = Path(current)
            paths = [
                folder / name
                for name in sorted(file_names, key=str.casefold)
                if (folder / name).suffix.casefold() in self.SUPPORTED
            ]
            if not paths:
                relative_depth = len(folder.relative_to(scan_root).parts)
                looks_like_empty_candidate = (
                    not dir_names
                    and folder != scan_root
                    and (folder.parent.name.casefold().startswith("batch") or relative_depth >= 3)
                )
                if looks_like_empty_candidate:
                    candidates.append(CandidatePackage(
                        folder=folder,
                        name=folder.name.strip(),
                        files=(),
                        status="INVALID PACKAGE",
                        issues=("Folder kandidat tidak memiliki PDF atau Excel.",),
                    ))
                continue
            files = tuple(self._discover(path) for path in paths)
            candidates.append(self._package(folder, files))

        candidates.sort(key=lambda item: (item.folder.as_posix().casefold(), item.folder.as_posix()))
        return ScanSummary(scan_root, tuple(candidates))

    def _discover(self, path: Path) -> DiscoveredFile:
        stat = path.stat()
        fingerprint = sha256_file(path)
        document_type = self.SUPPORTED[path.suffix.casefold()]
        modified = datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(timespec="seconds")
        status, last_processed = "NEW", ""
        if self.manifest_lookup:
            match = self.manifest_lookup(path, fingerprint, EXTRACTION_VERSION)
            if match:
                same_hash = str(match.get("file_hash_sha256", "")) == fingerprint
                same_version = str(match.get("extraction_version", "")) == EXTRACTION_VERSION
                if same_hash and same_version and str(match.get("processing_status", "")) == "PROCESSED":
                    status = "ALREADY PROCESSED"
                elif str(match.get("file_path", "")) == str(path) and not same_hash:
                    status = "CHANGED"
                last_processed = str(match.get("processed_at") or "")
        return DiscoveredFile(
            path=path,
            name=path.name,
            sha256=fingerprint,
            size=stat.st_size,
            modified_time=modified,
            document_type=document_type,
            status=status,
            last_processed=last_processed,
        )

    @staticmethod
    def _package(folder: Path, files: tuple[DiscoveredFile, ...]) -> CandidatePackage:
        pdf_count = sum(item.document_type == "PDF" for item in files)
        excel_count = sum(item.document_type == "EXCEL" for item in files)
        issues: list[str] = []
        if not pdf_count:
            status = "MISSING PDF"
            issues.append("Paket tidak memiliki PDF.")
        elif not excel_count:
            status = "MISSING EXCEL"
            issues.append("Paket tidak memiliki Excel.")
        elif any(item.status == "CHANGED" for item in files):
            status = "CHANGED"
        elif any(item.status == "NEW" for item in files):
            status = "NEW"
        elif all(item.status == "ALREADY PROCESSED" for item in files):
            status = "ALREADY PROCESSED"
        else:
            status = "INVALID PACKAGE"
            issues.append("Status file dalam paket tidak konsisten.")
        processed = sorted((item.last_processed for item in files if item.last_processed), reverse=True)
        return CandidatePackage(
            folder=folder,
            name=folder.name.strip(),
            files=files,
            status=status,
            last_processed=processed[0] if processed else "",
            issues=tuple(issues),
        )
