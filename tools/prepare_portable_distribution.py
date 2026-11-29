"""Assemble the onefile EXE with external portable resources."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def copy_resource(source: Path, destination: Path, *, replace: bool) -> str:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and not replace:
        return "preserved"
    shutil.copy2(source, destination)
    return "copied"


def directory_size(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def assemble(executable: Path, destination: Path, *, replace_resources: bool) -> dict:
    executable = executable.resolve()
    destination = destination.resolve()
    if not executable.is_file():
        raise FileNotFoundError(f"Built executable not found: {executable}")
    destination.mkdir(parents=True, exist_ok=True)
    target_executable = destination / "PSA_Automation.exe"
    shutil.copy2(executable, target_executable)

    registry_source = ROOT / "models" / "model_registry.json"
    registry = json.loads(registry_source.read_text(encoding="utf-8"))
    resources: list[tuple[Path, Path]] = [
        (registry_source, destination / "models" / "model_registry.json"),
        (ROOT / "models" / "id_card" / "model_info.json", destination / "models" / "id_card" / "model_info.json"),
        (ROOT / "models" / "id_card" / "NOTICE.txt", destination / "models" / "id_card" / "NOTICE.txt"),
        (ROOT / "models" / "id_card" / "LICENSE.apache-2.0.txt", destination / "models" / "id_card" / "LICENSE.apache-2.0.txt"),
    ]
    for model in registry["models"]:
        source = ROOT / "models" / model["relative_model_path"]
        if source.stat().st_size != model["file_size_bytes"] or sha256(source) != model["sha256"]:
            raise RuntimeError(f"Source model failed registry verification: {source}")
        resources.append((source, destination / "models" / model["relative_model_path"]))

    actions = {
        str(target.relative_to(destination)): copy_resource(
            source, target, replace=replace_resources
        )
        for source, target in resources
    }
    template_source = ROOT / "templates"
    if template_source.is_dir():
        shutil.copytree(
            template_source,
            destination / "templates",
            dirs_exist_ok=True,
            copy_function=shutil.copy2,
        )
    (destination / "cache").mkdir(exist_ok=True)
    (destination / "output").mkdir(exist_ok=True)

    executable_bytes = target_executable.stat().st_size
    model_bytes = sum(
        (destination / "models" / model["relative_model_path"]).stat().st_size
        for model in registry["models"]
    )
    total_bytes = directory_size(destination)
    return {
        "status": "PASS",
        "destination": str(destination),
        "executable_bytes": executable_bytes,
        "external_model_bytes": model_bytes,
        "external_resource_bytes": total_bytes - executable_bytes - model_bytes,
        "total_distribution_bytes": total_bytes,
        "resource_actions": actions,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--executable", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--replace-resources", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    result = assemble(
        args.executable,
        args.destination,
        replace_resources=args.replace_resources,
    )
    rendered = json.dumps(result, indent=2)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
