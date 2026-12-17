"""Build and validate a reproducible PSA Automation PyInstaller Onedir package."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as metadata
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
REQUIRED_PACKAGE_PATHS = (
    "PSA_Automation.exe",
    "PSA_Updater.exe",
    "version.json",
    "assets/branding",
    "assets/icons",
    "assets/create_nik",
    "models/model_registry.json",
    "models/id_card/modnet.onnx",
    "models/id_card/yunet.onnx",
    "models/id_card/model_info.json",
    "models/id_card/yunet_model_info.json",
    "models/id_card/LICENSE.apache-2.0.txt",
    "models/id_card/YUNET_LICENSE.txt",
    "models/id_card/NOTICE.txt",
    "_internal/rapidocr/models/ch_ppocr_mobile_v2.0_cls_mobile.onnx",
    "_internal/rapidocr/models/PP-OCRv6_det_small.onnx",
    "_internal/rapidocr/models/PP-OCRv6_rec_small.onnx",
    "templates",
)
ALLOWED_ONNX_PATHS = {
    "models/id_card/modnet.onnx",
    "models/id_card/yunet.onnx",
    "_internal/rapidocr/models/ch_ppocr_mobile_v2.0_cls_mobile.onnx",
    "_internal/rapidocr/models/PP-OCRv6_det_small.onnx",
    "_internal/rapidocr/models/PP-OCRv6_rec_small.onnx",
}
FORBIDDEN_FILE_SUFFIXES = {".db", ".sqlite", ".sqlite3", ".log"}
FORBIDDEN_PATH_PARTS = {
    ".git",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    "browser_profile",
    "user data",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def directory_size(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def package_manifest(package: Path) -> list[dict[str, Any]]:
    return [
        {
            "path": str(item.relative_to(package)).replace(os.sep, "/"),
            "size_bytes": item.stat().st_size,
            "sha256": sha256(item),
        }
        for item in sorted(package.rglob("*"))
        if item.is_file()
    ]


def validate_package(package: Path) -> dict[str, Any]:
    missing = [path for path in REQUIRED_PACKAGE_PATHS if not (package / path).exists()]
    unexpected_onnx = [
        str(path.relative_to(package)).replace(os.sep, "/")
        for path in package.rglob("*.onnx")
        if str(path.relative_to(package)).replace(os.sep, "/")
        not in ALLOWED_ONNX_PATHS
    ]
    forbidden_files = []
    for path in package.rglob("*"):
        if not path.is_file():
            continue
        relative = str(path.relative_to(package)).replace(os.sep, "/")
        parts = {part.lower() for part in Path(relative).parts}
        if path.suffix.lower() in FORBIDDEN_FILE_SUFFIXES or parts & FORBIDDEN_PATH_PARTS:
            forbidden_files.append(relative)
    result = {
        "missing_required_paths": missing,
        "unexpected_onnx": unexpected_onnx,
        "forbidden_user_or_development_files": sorted(forbidden_files),
    }
    result["status"] = "PASS" if not any(result.values()) else "FAIL"
    return result


def environment_snapshot() -> dict[str, Any]:
    versions: dict[str, str] = {}
    for name in (
        "customtkinter",
        "tkcalendar",
        "openpyxl",
        "Pillow",
        "pytest",
        "playwright",
        "keyring",
        "PyMuPDF",
        "numpy",
        "opencv-python-headless",
        "onnxruntime",
        "rapidocr",
        "winrt-runtime",
        "winrt-Windows.Media.Ocr",
        "winrt-Windows.Graphics.Imaging",
        "winrt-Windows.Storage",
        "pyinstaller",
    ):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = "NOT_FOUND"
    return {
        "python": sys.version,
        "python_executable": str(Path(sys.executable).resolve()),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "packages": versions,
    }


def run(command: list[str]) -> None:
    print("+", subprocess.list2cmdline(command))
    subprocess.run(command, cwd=ROOT, check=True)


def build(stage: Path, updater_executable: Path) -> dict[str, Any]:
    stage = stage.resolve()
    if stage.exists():
        raise FileExistsError(f"Refusing to reuse existing staging directory: {stage}")
    stage.mkdir(parents=True)
    pyinstaller_dist = stage / "pyinstaller-dist"
    pyinstaller_work = stage / "pyinstaller-work"
    package = stage / "PSA_Automation"

    write_json(stage / "build-environment.json", environment_snapshot())
    freeze = subprocess.run(
        [sys.executable, "-m", "pip", "freeze"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    (stage / "pip-freeze.txt").write_text(freeze.stdout, encoding="utf-8")

    run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--clean",
            "--noconfirm",
            "--distpath",
            str(pyinstaller_dist),
            "--workpath",
            str(pyinstaller_work),
            str(ROOT / "PSA_Automation.spec"),
        ]
    )
    run(
        [
            sys.executable,
            str(ROOT / "tools" / "prepare_portable_distribution.py"),
            "--distribution",
            str(pyinstaller_dist / "PSA_Automation"),
            "--destination",
            str(package),
            "--report",
            str(stage / "package-report.json"),
        ]
    )
    updater_executable = updater_executable.resolve()
    if not updater_executable.is_file():
        raise FileNotFoundError(f"PSA_Updater.exe not found: {updater_executable}")
    shutil.copy2(updater_executable, package / "PSA_Updater.exe")

    validation = validate_package(package)
    write_json(stage / "package-validation.json", validation)
    manifest = package_manifest(package)
    write_json(stage / "package-manifest.json", {"files": manifest})
    if validation["status"] != "PASS":
        raise RuntimeError(f"Package validation failed: {validation}")

    result = {
        "status": "PASS",
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "stage": str(stage),
        "package": str(package),
        "package_size_bytes": directory_size(package),
        "executable_size_bytes": (package / "PSA_Automation.exe").stat().st_size,
        "updater_executable_size_bytes": (package / "PSA_Updater.exe").stat().st_size,
        "external_model_size_bytes": sum(
            (package / path).stat().st_size
            for path in (
                "models/id_card/modnet.onnx",
                "models/id_card/yunet.onnx",
            )
        ),
        "file_count": len(manifest),
        "validation": validation,
    }
    write_json(stage / "build-report.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--updater-executable", type=Path, required=True)
    args = parser.parse_args()
    result = build(args.stage, args.updater_executable)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
