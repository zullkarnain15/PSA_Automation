"""Create a signed offline PSA update ZIP from two application directories."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from psa_automation.update_manifest import MANIFEST_NAME, canonical_manifest_bytes, file_manifest, sign_manifest  # noqa: E402


SKIP_TOP_LEVEL = {"config", "data", "logs", "reports", "screenshots", "upload_staging", "output", "cache", ".git", ".venv", "build", "tmp"}


def _metadata(root: Path) -> dict:
    payload = json.loads((root / "version.json").read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("version.json must contain an object")
    return payload


def _files(root: Path) -> list[dict]:
    entries = file_manifest(root)
    for item in entries:
        if item["path"].split("/", 1)[0].casefold() in SKIP_TOP_LEVEL:
            raise ValueError(f"Application source contains a protected or development path: {item['path']}")
    return entries


def build_package(source: Path, baseline: Path | None, destination: Path, private_key: Path, package_type: str, notes: str) -> dict:
    source = source.resolve()
    baseline = baseline.resolve() if baseline else None
    source_metadata = _metadata(source)
    baseline_metadata = _metadata(baseline) if baseline else source_metadata
    source_files = _files(source)
    source_by_path = {entry["path"]: entry for entry in source_files}
    baseline_by_path = {entry["path"]: entry for entry in (_files(baseline) if baseline else [])}
    if package_type == "Full Release":
        selected = source_files
    else:
        selected = [entry for entry in source_files if entry not in (baseline_by_path.get(entry["path"]),)]
        selected = [entry for entry in selected if entry["path"] != "version.json"] + [source_by_path["version.json"]]
        if package_type == "Component Update":
            if any(not p["path"].startswith("models/") and p["path"] != "version.json" for p in selected):
                raise ValueError("Component update contains non-model changes")
            if len(selected) == 1:
                # Offline pilot can reinstall the exact approved model set.
                selected.extend(item for item in source_files if item["path"].startswith("models/"))
    obsolete = sorted(set(baseline_by_path) - set(source_by_path)) if baseline else []
    if package_type == "Component Update" and any(not p.startswith("models/") for p in obsolete):
        raise ValueError("Component update would remove application files")
    manifest = {
        "manifest_schema_version": 1,
        "package_type": package_type,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": {
            "application_version": str(baseline_metadata.get("application_version", "")),
            "build_version": str(baseline_metadata.get("build_version", "")),
        },
        "target": {
            "application_version": str(source_metadata.get("application_version", "")),
            "build_version": str(source_metadata.get("build_version", "")),
        },
        "component_versions": source_metadata.get("model_components", {}),
        "database_schema_compatibility": {
            "min": int(source_metadata.get("database_schema_version", 0)),
            "max": int(source_metadata.get("database_schema_version", 0)),
        },
        "files": selected,
        "obsolete_files": obsolete,
        "release_notes": notes,
    }
    manifest["signature"] = sign_manifest(manifest, private_key)
    destination = destination.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="psa-package-") as temp_name:
        manifest_path = Path(temp_name) / MANIFEST_NAME
        manifest_path.write_bytes(json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
            for item in selected:
                archive.write(source / item["path"], item["path"])
            archive.write(manifest_path, MANIFEST_NAME)
    return {"package": str(destination), "package_type": package_type, "files": len(selected), "obsolete_files": len(obsolete), "target_version": manifest["target"]["application_version"]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--destination", required=True, type=Path)
    parser.add_argument("--private-key", required=True, type=Path)
    parser.add_argument("--package-type", choices=("Full Release", "Application Update", "Component Update"), required=True)
    parser.add_argument("--release-notes", default="")
    args = parser.parse_args()
    result = build_package(args.source, args.baseline, args.destination, args.private_key, args.package_type, args.release_notes)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
