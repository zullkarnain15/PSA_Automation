"""Central resolver for bundled and portable external PSA resources."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


class ResourcePathError(ValueError):
    """Raised when a resource path escapes its configured root."""


def _resolve_within(root: Path, relative_path: str | Path, *, require_exists: bool) -> Path:
    relative = Path(relative_path)
    if relative.is_absolute():
        raise ResourcePathError("Resource paths must be relative.")
    candidate = (root / relative).resolve()
    try:
        within_root = os.path.commonpath((str(root), str(candidate))) == str(root)
    except ValueError as exc:
        raise ResourcePathError("Resource path is outside its configured root.") from exc
    if not within_root:
        raise ResourcePathError("Resource path is outside its configured root.")
    if require_exists and not candidate.exists():
        raise FileNotFoundError(f"Resource not found: {candidate}")
    return candidate


@dataclass(frozen=True, slots=True)
class ResourcePathResolver:
    """Keep PyInstaller internals separate from portable external resources."""

    bundled_root: Path
    external_root: Path

    @classmethod
    def for_runtime(cls, source_root: Path | None = None) -> "ResourcePathResolver":
        if source_root is None:
            source_root = Path(__file__).resolve().parents[2]
        source_root = source_root.resolve()
        if getattr(sys, "frozen", False):
            bundled_root = Path(getattr(sys, "_MEIPASS")).resolve()
            external_root = Path(sys.executable).resolve().parent
        else:
            bundled_root = source_root
            external_root = source_root
        return cls(bundled_root=bundled_root, external_root=external_root)

    @property
    def bundled_assets_dir(self) -> Path:
        return self.resolve_bundled("assets")

    @property
    def models_dir(self) -> Path:
        return self.resolve_external("models")

    @property
    def templates_dir(self) -> Path:
        return self.resolve_external("templates")

    @property
    def cache_dir(self) -> Path:
        return self.resolve_external("cache")

    @property
    def output_dir(self) -> Path:
        return self.resolve_external("output")

    def resolve_bundled(
        self, relative_path: str | Path, *, require_exists: bool = False
    ) -> Path:
        return _resolve_within(self.bundled_root, relative_path, require_exists=require_exists)

    def resolve_external(
        self, relative_path: str | Path, *, require_exists: bool = False
    ) -> Path:
        return _resolve_within(self.external_root, relative_path, require_exists=require_exists)
