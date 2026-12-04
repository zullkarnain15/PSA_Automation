from __future__ import annotations

import hashlib
import os
from pathlib import Path
from io import BytesIO

from PIL import Image, UnidentifiedImageError

from psa_automation.resources import ResourcePathResolver


MAX_PHOTO_BYTES = 300_000


def validate_photo(path: Path) -> Path:
    path = Path(path)
    if not path.is_file() or path.suffix.lower() not in {".jpg", ".jpeg"}:
        raise ValueError("Foto default harus file JPG yang tersedia.")
    if not 0 < path.stat().st_size <= MAX_PHOTO_BYTES:
        raise ValueError("Ukuran foto default harus maksimal 300.000 byte.")
    try:
        with Image.open(path) as image:
            if image.format != "JPEG" or image.width * image.height > 20_000_000:
                raise ValueError("Foto bukan JPEG yang valid atau dimensinya terlalu besar.")
            image.verify()
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError("Foto JPG rusak atau tidak dapat dibaca.") from exc
    return path


def default_photo(settings) -> Path:
    path = Path(settings.create_nik_default_photo) if settings.create_nik_default_photo else (
        ResourcePathResolver.for_runtime().resolve_bundled("assets/create_nik/default-person.jpg", require_exists=True)
    )
    return validate_photo(path)


def copy_photo(source: Path, data_dir: Path | None = None) -> Path:
    validate_photo(source)
    # Decode and re-encode to remove EXIF and ensure the owned copy is a valid JPEG.
    with Image.open(source) as image:
        buffer = BytesIO()
        image.convert("RGB").save(buffer, format="JPEG", quality=90, optimize=True)
    payload = buffer.getvalue()
    if len(payload) > MAX_PHOTO_BYTES:
        raise ValueError("Salinan JPG melebihi 300.000 byte; pilih foto yang lebih kecil.")
    if data_dir is None:
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        data_dir = base / "PSA Automation" / "data" / "create_nik"
    data_dir.mkdir(parents=True, exist_ok=True)
    target = data_dir / f"default-person-{hashlib.sha256(payload).hexdigest()[:16]}.jpg"
    temporary = target.with_suffix(".tmp")
    temporary.write_bytes(payload)
    temporary.replace(target)
    return validate_photo(target)
