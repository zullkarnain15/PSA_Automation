from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import replace
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from psa_automation.id_card.models import PhotoScanItem, PhotoStatus, ScanResult


SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png"}
EMPLID_PATTERN = re.compile(r"^[0-9]+$")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def parse_photo_filename(path: Path) -> tuple[str, str, str]:
    parts = [part.strip() for part in path.stem.split("_")]
    if len(parts) < 3 or any(not part for part in parts):
        raise ValueError("Format nama file harus EMPLID_NAMA_CABANG.ext.")
    emplid, branch = parts[0], parts[-1]
    name = " ".join(parts[1:-1]).strip()
    if not EMPLID_PATTERN.fullmatch(emplid):
        raise ValueError("EMPLID harus berupa angka dan boleh memiliki leading zero.")
    if not name or not branch:
        raise ValueError("Nama dan cabang wajib tersedia pada nama file.")
    return emplid, re.sub(r"\s+", " ", name), re.sub(r"\s+", " ", branch)


class PhotoFolderScanner:
    def inspect_file(self, path: Path) -> PhotoScanItem:
        stat = path.stat()
        try:
            emplid, employee_name, branch = parse_photo_filename(path)
        except ValueError as exc:
            return PhotoScanItem(
                path, sha256_file(path), stat.st_size, stat.st_mtime_ns,
                "", "", "", 0, 0, PhotoStatus.ERROR, str(exc),
            )
        try:
            with Image.open(path) as image:
                image.verify()
            with Image.open(path) as image:
                transposed = ImageOps.exif_transpose(image)
                width, height = transposed.size
                if width < 32 or height < 32:
                    raise ValueError("Resolusi foto terlalu kecil.")
        except (OSError, ValueError, UnidentifiedImageError) as exc:
            return PhotoScanItem(
                path, sha256_file(path), stat.st_size, stat.st_mtime_ns,
                emplid, employee_name, branch, 0, 0, PhotoStatus.ERROR,
                f"Foto rusak atau tidak dapat dibaca: {exc}",
            )
        return PhotoScanItem(
            path, sha256_file(path), stat.st_size, stat.st_mtime_ns,
            emplid, employee_name, branch, width, height,
            PhotoStatus.REVIEW, "Belum diproses.",
        )

    def scan(self, root: Path) -> ScanResult:
        root = root.expanduser().resolve()
        if not root.is_dir():
            raise ValueError(f"Folder foto tidak ditemukan: {root}")
        paths = sorted(
            (path for path in root.rglob("*") if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS),
            key=lambda value: value.as_posix().casefold(),
        )
        items = [self.inspect_file(path) for path in paths]
        emplid_counts = Counter(item.emplid for item in items if item.emplid)
        hash_counts = Counter(item.source_hash for item in items)
        normalized: list[PhotoScanItem] = []
        for item in items:
            reasons: list[str] = []
            if item.emplid and emplid_counts[item.emplid] > 1:
                reasons.append(f"Duplikat EMPLID {item.emplid} ditemukan dalam folder.")
            if hash_counts[item.source_hash] > 1:
                reasons.append("Konten foto duplikat ditemukan.")
            if reasons:
                existing = "" if item.status is PhotoStatus.REVIEW else item.notes + " "
                item = replace(item, status=PhotoStatus.ERROR, notes=existing + " ".join(reasons))
            normalized.append(item)
        return ScanResult(root=root, items=tuple(normalized))
