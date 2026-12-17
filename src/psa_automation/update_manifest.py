"""Offline update manifest, signature, and package validation primitives."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Iterable


MANIFEST_NAME = "update_manifest.json"
MANIFEST_SCHEMA_VERSION = 1
PACKAGE_TYPES = {"Full Release", "Application Update", "Component Update"}
TRUSTED_PUBLIC_KEY_PATH = Path(__file__).with_name("trusted_update_public_key.pem")
PROTECTED_TOP_LEVEL = {
    "config",
    "data",
    "logs",
    "reports",
    "screenshots",
    "upload_staging",
    "output",
    "cache",
}


class UpdateValidationError(ValueError):
    """Raised when an offline update package is malformed or unsafe."""


def canonical_manifest_bytes(manifest: dict[str, Any]) -> bytes:
    payload = {key: value for key, value in manifest.items() if key != "signature"}
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def file_manifest(root: Path, *, include: Iterable[str] | None = None) -> list[dict[str, Any]]:
    root = root.resolve()
    allowed = {str(item).replace("\\", "/") for item in include} if include is not None else None
    result = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(root).as_posix()
        if allowed is not None and relative not in allowed:
            continue
        result.append(
            {
                "path": relative,
                "size_bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    return result


def _safe_relative_path(value: str) -> str:
    normalized = str(value).replace("\\", "/")
    if not normalized or normalized.startswith("/") or ":" in normalized:
        raise UpdateValidationError(f"Unsafe update path: {value!r}")
    path = PurePosixPath(normalized)
    if any(part in {"", ".", ".."} for part in path.parts):
        raise UpdateValidationError(f"Unsafe update path: {value!r}")
    return path.as_posix()


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0xFFFF
    return stat.S_ISLNK(mode)


def _load_public_key(public_key_path: Path | None = None) -> Any:
    from cryptography.hazmat.primitives import serialization

    path = public_key_path or TRUSTED_PUBLIC_KEY_PATH
    return serialization.load_pem_public_key(path.read_bytes())


def sign_manifest(manifest: dict[str, Any], private_key_path: Path) -> dict[str, str]:
    from cryptography.hazmat.primitives import serialization

    private_key = serialization.load_pem_private_key(private_key_path.read_bytes(), password=None)
    signature = private_key.sign(canonical_manifest_bytes(manifest))
    return {
        "algorithm": "Ed25519",
        "encoding": "base64",
        "value": base64.b64encode(signature).decode("ascii"),
    }


def verify_manifest_signature(manifest: dict[str, Any], public_key_path: Path | None = None) -> None:
    signature = manifest.get("signature")
    if not isinstance(signature, dict) or signature.get("algorithm") != "Ed25519":
        raise UpdateValidationError("Manifest signature algorithm is missing or unsupported.")
    if signature.get("encoding") != "base64" or not isinstance(signature.get("value"), str):
        raise UpdateValidationError("Manifest signature encoding is invalid.")
    try:
        signature_bytes = base64.b64decode(signature["value"], validate=True)
        _load_public_key(public_key_path).verify(signature_bytes, canonical_manifest_bytes(manifest))
    except Exception as exc:
        raise UpdateValidationError("Manifest digital signature is invalid.") from exc


def _version(value: Any) -> Any:
    from packaging.version import Version

    try:
        return Version(str(value))
    except Exception as exc:
        raise UpdateValidationError(f"Invalid application version: {value!r}") from exc


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UpdateValidationError(f"Cannot read JSON metadata: {path}") from exc
    if not isinstance(payload, dict):
        raise UpdateValidationError(f"JSON metadata must be an object: {path}")
    return payload


def _validate_manifest_shape(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    if manifest.get("manifest_schema_version") != MANIFEST_SCHEMA_VERSION:
        raise UpdateValidationError("Unsupported update manifest schema.")
    if manifest.get("package_type") not in PACKAGE_TYPES:
        raise UpdateValidationError("Unsupported update package type.")
    for section in ("source", "target", "database_schema_compatibility"):
        if not isinstance(manifest.get(section), dict):
            raise UpdateValidationError(f"Manifest section is missing: {section}")
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise UpdateValidationError("Manifest file list is empty.")
    seen: set[str] = set()
    normalized_files = []
    for item in files:
        if not isinstance(item, dict):
            raise UpdateValidationError("Manifest file entry is invalid.")
        relative = _safe_relative_path(str(item.get("path", "")))
        if relative in seen or relative == MANIFEST_NAME:
            raise UpdateValidationError(f"Duplicate or reserved manifest path: {relative}")
        seen.add(relative)
        if not isinstance(item.get("size_bytes"), int) or item["size_bytes"] < 0:
            raise UpdateValidationError(f"Invalid size for manifest path: {relative}")
        digest = item.get("sha256")
        if not isinstance(digest, str) or len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest.lower()):
            raise UpdateValidationError(f"Invalid SHA-256 for manifest path: {relative}")
        if relative.split("/", 1)[0].casefold() in PROTECTED_TOP_LEVEL:
            raise UpdateValidationError(f"Update package may not modify User Workspace path: {relative}")
        normalized_files.append({"path": relative, "size_bytes": item["size_bytes"], "sha256": digest.lower()})
    obsolete = manifest.get("obsolete_files", [])
    if not isinstance(obsolete, list):
        raise UpdateValidationError("Manifest obsolete_files must be a list.")
    for path in obsolete:
        relative = _safe_relative_path(str(path))
        if relative.split("/", 1)[0].casefold() in PROTECTED_TOP_LEVEL:
            raise UpdateValidationError(f"Obsolete path may not touch User Workspace: {relative}")
    return normalized_files


def _zip_entries(package_path: Path) -> tuple[dict[str, zipfile.ZipInfo], dict[str, Any]]:
    try:
        archive = zipfile.ZipFile(package_path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise UpdateValidationError("Update package ZIP is unreadable or corrupt.") from exc
    with archive:
        entries: dict[str, zipfile.ZipInfo] = {}
        for info in archive.infolist():
            if info.is_dir():
                continue
            if _is_symlink(info):
                raise UpdateValidationError(f"Symbolic links are not allowed in update packages: {info.filename}")
            relative = _safe_relative_path(info.filename)
            if relative in entries:
                raise UpdateValidationError(f"Duplicate ZIP entry: {relative}")
            entries[relative] = info
        if MANIFEST_NAME not in entries:
            raise UpdateValidationError("Update package manifest is missing.")
        try:
            manifest = json.loads(archive.read(entries[MANIFEST_NAME]).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise UpdateValidationError("Update package manifest is invalid JSON.") from exc
    if not isinstance(manifest, dict):
        raise UpdateValidationError("Update package manifest must be an object.")
    return entries, manifest


@dataclass(slots=True)
class PackageValidation:
    ok: bool
    status: str
    message: str
    manifest: dict[str, Any] | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def target_version(self) -> str:
        return str((self.manifest or {}).get("target", {}).get("application_version", ""))

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "status": self.status,
            "message": self.message,
            "target_version": self.target_version,
            "package_type": (self.manifest or {}).get("package_type", ""),
            "release_notes": (self.manifest or {}).get("release_notes", ""),
            "errors": list(self.errors),
        }


def validate_update_package(
    package_path: Path,
    application_dir: Path,
    workspace_root: Path | None = None,
    *,
    public_key_path: Path | None = None,
) -> PackageValidation:
    errors: list[str] = []
    try:
        package_path = package_path.resolve()
        application_dir = application_dir.resolve()
        entries, manifest = _zip_entries(package_path)
        files = _validate_manifest_shape(manifest)
        verify_manifest_signature(manifest, public_key_path)
        manifest_paths = {item["path"] for item in files}
        zip_paths = set(entries) - {MANIFEST_NAME}
        if zip_paths != manifest_paths:
            missing = sorted(manifest_paths - zip_paths)
            extra = sorted(zip_paths - manifest_paths)
            raise UpdateValidationError(f"ZIP contents do not match manifest; missing={missing}, extra={extra}")
        # Verify the archive payload before any staging or filesystem mutation.
        # Signature authenticates the manifest; these checks bind every ZIP
        # member to the signed manifest entry.
        with zipfile.ZipFile(package_path, "r") as archive:
            for item in files:
                info = entries[item["path"]]
                payload = archive.read(info)
                if len(payload) != int(item["size_bytes"]) or hashlib.sha256(payload).hexdigest() != item["sha256"]:
                    raise UpdateValidationError(f"ZIP payload hash mismatch: {item['path']}")
        installed = _read_json(application_dir / "version.json")
        installed_app = str(installed.get("application_version", ""))
        installed_build = str(installed.get("build_version", ""))
        source = manifest["source"]
        target = manifest["target"]
        if str(source.get("application_version")) != installed_app or str(source.get("build_version")) != installed_build:
            raise UpdateValidationError("Package base version is not compatible with the installed application.")
        target_app = str(target.get("application_version", ""))
        package_type = manifest["package_type"]
        if package_type == "Component Update":
            if _version(target_app) != _version(installed_app):
                raise UpdateValidationError("Component Update may not change application version.")
        else:
            if _version(target_app) <= _version(installed_app):
                raise UpdateValidationError("Downgrade or duplicate application version is not allowed.")
        schema = int(installed.get("database_schema_version", 0))
        compatibility = manifest["database_schema_compatibility"]
        if not int(compatibility.get("min", 0)) <= schema <= int(compatibility.get("max", 0)):
            raise UpdateValidationError("Installed database schema is outside package compatibility range.")
        if not application_dir.is_dir() or not os.access(application_dir, os.W_OK):
            raise UpdateValidationError("Application Directory is not writable.")
        if workspace_root and application_dir == workspace_root.resolve():
            raise UpdateValidationError("Application Directory and User Workspace must be separate.")
        package_size = package_path.stat().st_size
        current_size = sum(path.stat().st_size for path in application_dir.rglob("*") if path.is_file())
        if shutil.disk_usage(application_dir.parent).free < package_size + current_size:
            raise UpdateValidationError("Insufficient disk space for staging and backup.")
        with tempfile.NamedTemporaryFile(prefix="psa-update-write-test-", dir=application_dir.parent, delete=True):
            pass
        return PackageValidation(True, "VALID", "Update package is valid.", manifest=manifest)
    except (OSError, TypeError, ValueError, UpdateValidationError) as exc:
        errors.append(str(exc))
        return PackageValidation(False, "INVALID", str(exc), errors=errors)


def verify_extracted_package(extracted_dir: Path, manifest: dict[str, Any]) -> None:
    files = _validate_manifest_shape(manifest)
    for item in files:
        path = extracted_dir / item["path"]
        if not path.is_file() or path.is_symlink():
            raise UpdateValidationError(f"Installed package file is missing: {item['path']}")
        if path.stat().st_size != item["size_bytes"] or sha256_file(path) != item["sha256"]:
            raise UpdateValidationError(f"Installed package hash mismatch: {item['path']}")
    version = _read_json(extracted_dir / "version.json")
    target = manifest["target"]
    if str(version.get("application_version")) != str(target.get("application_version")):
        raise UpdateValidationError("Installed package version does not match the signed manifest.")
