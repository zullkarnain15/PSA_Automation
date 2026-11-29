"""Headless diagnostics used to validate a frozen standalone build."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from time import perf_counter
from typing import Any

from psa_automation.resources import ResourcePathResolver


RUNTIME_MODULES = {
    "customtkinter": ("customtkinter", "__version__"),
    "Pillow": ("PIL", "__version__"),
    "PyMuPDF": ("pymupdf", "VersionBind"),
    "numpy": ("numpy", "__version__"),
    "onnxruntime": ("onnxruntime", "__version__"),
    "openpyxl": ("openpyxl", "__version__"),
    "playwright": ("playwright.sync_api", None),
    "keyring": ("keyring", None),
}


def _runtime_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for package, (module_name, version_attribute) in RUNTIME_MODULES.items():
        module = importlib.import_module(module_name)
        versions[package] = (
            str(getattr(module, version_attribute)) if version_attribute else "imported"
        )
    return versions


def standalone_self_test(*, include_model: bool) -> dict[str, Any]:
    import sqlite3

    import keyring

    started = perf_counter()
    resolver = ResourcePathResolver.for_runtime()
    result: dict[str, Any] = {
        "status": "PASS",
        "frozen": bool(getattr(sys, "frozen", False)),
        "executable": str(Path(sys.executable).resolve()),
        "bundled_root": str(resolver.bundled_root),
        "external_root": str(resolver.external_root),
        "models_dir": str(resolver.models_dir),
        "templates_dir": str(resolver.templates_dir),
        "dependencies": _runtime_versions(),
        "runtime_checks": {
            "sqlite_version": sqlite3.sqlite_version,
            "keyring_backend": type(keyring.get_keyring()).__name__,
            "keyring_backend_module": type(keyring.get_keyring()).__module__,
        },
    }
    if include_model:
        import numpy as np
        from PIL import Image, ImageDraw

        from psa_automation.id_card.modnet import ModNetRuntime

        image = Image.new("RGB", (192, 256), "#d9e7f5")
        draw = ImageDraw.Draw(image)
        draw.ellipse((61, 35, 131, 105), fill="#c88f6b")
        draw.rounded_rectangle((39, 95, 153, 260), radius=40, fill="#1f4f78")
        runtime = ModNetRuntime()
        transparent, inference_seconds = runtime.remove_background(image)
        alpha = np.asarray(transparent.getchannel("A"))
        result["model"] = {
            "model_id": runtime.model_id,
            "path": str(runtime.model_path),
            "size_bytes": runtime.model_path.stat().st_size,
            "session_providers": runtime.load().get_providers(),
            "load_seconds": runtime.load_seconds,
            "inference_seconds": inference_seconds,
            "alpha_minimum": int(alpha.min()),
            "alpha_maximum": int(alpha.max()),
        }
    result["elapsed_seconds"] = perf_counter() - started
    return result


def write_self_test_report(report_path: Path, *, include_model: bool) -> int:
    try:
        payload = standalone_self_test(include_model=include_model)
        exit_code = 0
    except Exception as exc:  # diagnostic boundary must persist the error
        payload = {
            "status": "FAIL",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "frozen": bool(getattr(sys, "frozen", False)),
        }
        exit_code = 1
    report_path = report_path.resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return exit_code
