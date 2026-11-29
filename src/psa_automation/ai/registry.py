"""Central registry and integrity verification for external AI models."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from psa_automation.resources import ResourcePathResolver


REGISTRY_RELATIVE_PATH = Path("models/model_registry.json")


class ModelRegistryError(RuntimeError):
    """Raised when the external model registry cannot be read or is invalid."""


class ModelUnavailableError(RuntimeError):
    """Raised when an external model file is missing."""


class ModelIntegrityError(RuntimeError):
    """Raised when a model does not match its registered size or SHA-256."""


@dataclass(frozen=True, slots=True)
class ModelSpec:
    model_id: str
    module_owner: str
    family: str
    task: str
    relative_model_path: Path
    version: str
    runtime: str
    precision: str
    file_size_bytes: int
    sha256: str
    license: str
    license_file: str
    source_url: str
    lazy_load: bool
    input_spec: dict[str, Any]
    output_spec: dict[str, Any]
    metadata: dict[str, Any]


class AIModelRegistry:
    """Resolve and verify portable external model artifacts on demand."""

    def __init__(
        self,
        resolver: ResourcePathResolver | None = None,
        registry_path: Path | None = None,
    ) -> None:
        self.resolver = resolver or ResourcePathResolver.for_runtime()
        self.registry_path = registry_path or self.resolver.resolve_external(
            REGISTRY_RELATIVE_PATH
        )
        self._payload: dict[str, Any] | None = None
        self._models: dict[str, ModelSpec] | None = None
        self._verified: dict[str, tuple[int, int]] = {}

    def _load(self) -> None:
        if self._payload is not None:
            return
        try:
            payload = json.loads(self.registry_path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ModelRegistryError(
                "AI model registry was not found. Expected location: "
                f"{self.registry_path}. Restore the external models folder; "
                "PSA Automation will not download it automatically."
            ) from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise ModelRegistryError(
                f"AI model registry is unreadable or invalid: {self.registry_path}"
            ) from exc
        if payload.get("schema_version") != 1:
            raise ModelRegistryError("Unsupported AI model registry schema.")

        models: dict[str, ModelSpec] = {}
        try:
            for item in payload.get("models", []):
                model_id = str(item["id"])
                if model_id in models:
                    raise ModelRegistryError(f"Duplicate AI model id: {model_id}")
                models[model_id] = ModelSpec(
                    model_id=model_id,
                    module_owner=str(item["module_owner"]),
                    family=str(item["family"]),
                    task=str(item["task"]),
                    relative_model_path=Path(item["relative_model_path"]),
                    version=str(item["version"]),
                    runtime=str(item["runtime"]),
                    precision=str(item["precision"]),
                    file_size_bytes=int(item["file_size_bytes"]),
                    sha256=str(item["sha256"]).lower(),
                    license=str(item["license"]),
                    license_file=str(item["license_file"]),
                    source_url=str(item["source_url"]),
                    lazy_load=bool(item["lazy_load"]),
                    input_spec=dict(item["input"]),
                    output_spec=dict(item["output"]),
                    metadata=dict(item.get("metadata", {})),
                )
        except (KeyError, TypeError, ValueError) as exc:
            raise ModelRegistryError(
                f"AI model registry has an invalid entry: {self.registry_path}"
            ) from exc
        self._payload = payload
        self._models = models

    def list_models(self, *, task: str | None = None) -> tuple[ModelSpec, ...]:
        self._load()
        assert self._models is not None
        return tuple(
            spec for spec in self._models.values() if task is None or spec.task == task
        )

    def get(self, model_id: str) -> ModelSpec:
        self._load()
        assert self._models is not None
        try:
            return self._models[model_id]
        except KeyError as exc:
            raise ModelRegistryError(f"Unknown AI model id: {model_id}") from exc

    def default_model_id(self, task: str) -> str:
        self._load()
        assert self._payload is not None
        try:
            return str(self._payload["defaults"][task])
        except KeyError as exc:
            raise ModelRegistryError(
                f"No default AI model registered for task: {task}"
            ) from exc

    def model_path(self, model_id: str, *, verify: bool = True) -> Path:
        spec = self.get(model_id)
        path = self.resolver.resolve_external(
            Path("models") / spec.relative_model_path
        )
        if verify:
            self.verify(model_id, path=path)
        return path

    def verify(self, model_id: str, *, path: Path | None = None) -> Path:
        spec = self.get(model_id)
        model_path = path or self.model_path(model_id, verify=False)
        if not model_path.is_file():
            raise ModelUnavailableError(
                f"AI model '{model_id}' was not found. Expected location: {model_path}. "
                "Restore the external models folder; no automatic download will be attempted."
            )
        stat = model_path.stat()
        stamp = (stat.st_size, stat.st_mtime_ns)
        if self._verified.get(model_id) == stamp:
            return model_path
        if stat.st_size != spec.file_size_bytes:
            raise ModelIntegrityError(
                f"AI model '{model_id}' is damaged or incompatible at {model_path}: "
                f"expected {spec.file_size_bytes} bytes, got {stat.st_size}."
            )
        digest = hashlib.sha256()
        with model_path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        actual_hash = digest.hexdigest()
        if actual_hash != spec.sha256:
            raise ModelIntegrityError(
                f"AI model '{model_id}' failed SHA-256 verification at {model_path}. "
                "Restore the official external model file."
            )
        self._verified[model_id] = stamp
        return model_path


@lru_cache(maxsize=1)
def get_ai_model_registry() -> AIModelRegistry:
    """Return the process-wide registry without loading any model session."""

    return AIModelRegistry()
