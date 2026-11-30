from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from psa_automation.ai.registry import (
    AIModelRegistry,
    ModelIntegrityError,
    ModelUnavailableError,
)
from psa_automation.diagnostics import write_self_test_report
from psa_automation.id_card.modnet import ModNetRuntime, get_modnet_runtime
from psa_automation.resources import ResourcePathError, ResourcePathResolver


def test_production_registry_contains_external_fp32_models() -> None:
    registry = AIModelRegistry()
    assert registry.default_model_id("portrait_matting") == "modnet.fp32"
    assert registry.default_model_id("face_detection") == "yunet.fp32"
    assert {spec.model_id for spec in registry.list_models()} == {
        "modnet.fp32", "yunet.fp32"
    }
    spec = registry.get("modnet.fp32")
    model_path = registry.verify(spec.model_id)
    assert spec.module_owner == "id_card_generator"
    assert spec.runtime == "onnxruntime-cpu"
    assert spec.lazy_load is True
    assert spec.relative_model_path == Path("id_card/modnet.onnx")
    assert model_path.stat().st_size == spec.file_size_bytes
    assert hashlib.sha256(model_path.read_bytes()).hexdigest() == spec.sha256
    assert spec.license == "Apache-2.0"


def test_resource_resolver_separates_bundled_and_external_paths(tmp_path: Path) -> None:
    bundled = tmp_path / "temporary extraction"
    external = tmp_path / "PSA Automation Portable"
    resolver = ResourcePathResolver(bundled, external)
    assert resolver.resolve_bundled("assets/icons") == bundled / "assets" / "icons"
    assert resolver.models_dir == external / "models"
    assert resolver.templates_dir == external / "templates"
    with pytest.raises(ResourcePathError):
        resolver.resolve_external("../outside")


def test_frozen_resolver_uses_executable_directory_for_external_resources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extraction = tmp_path / "_MEI temporary"
    executable = tmp_path / "Portable Folder With Spaces" / "PSA_Automation.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(extraction), raising=False)
    monkeypatch.setattr(sys, "executable", str(executable))
    resolver = ResourcePathResolver.for_runtime(tmp_path / "source")
    assert resolver.bundled_root == extraction.resolve()
    assert resolver.external_root == executable.resolve().parent
    assert resolver.models_dir == executable.resolve().parent / "models"


def _copy_registry_without_model(tmp_path: Path) -> AIModelRegistry:
    resolver = ResourcePathResolver(tmp_path / "bundle", tmp_path / "portable")
    target_registry = resolver.resolve_external("models/model_registry.json")
    target_registry.parent.mkdir(parents=True)
    shutil.copy2(AIModelRegistry().registry_path, target_registry)
    return AIModelRegistry(resolver)


def test_missing_model_is_lazy_and_reports_expected_location(tmp_path: Path) -> None:
    registry = _copy_registry_without_model(tmp_path)
    runtime = ModNetRuntime(registry=registry)
    assert not runtime.is_loaded
    with pytest.raises(ModelUnavailableError, match="Expected location") as error:
        runtime.load()
    assert "portable" in str(error.value)
    assert "automatic download" in str(error.value)


def test_model_integrity_rejects_tampered_external_file(tmp_path: Path) -> None:
    source_registry = AIModelRegistry()
    source_model = source_registry.model_path("modnet.fp32", verify=False)
    registry = _copy_registry_without_model(tmp_path)
    target_model = registry.model_path("modnet.fp32", verify=False)
    target_model.parent.mkdir(parents=True)
    shutil.copy2(source_model, target_model)
    with target_model.open("r+b") as stream:
        stream.seek(32)
        byte = stream.read(1)
        stream.seek(32)
        stream.write(bytes([byte[0] ^ 0xFF]))
    with pytest.raises(ModelIntegrityError, match="SHA-256 verification"):
        registry.verify("modnet.fp32")


def test_runtime_is_lazy_and_process_wide() -> None:
    get_modnet_runtime.cache_clear()
    first = get_modnet_runtime()
    second = get_modnet_runtime()
    assert first is second
    assert not first.is_loaded


def test_cpu_inference_produces_transparent_png(tmp_path: Path) -> None:
    runtime = ModNetRuntime()
    image = Image.new("RGB", (192, 256), "#d9e7f5")
    draw = ImageDraw.Draw(image)
    draw.ellipse((61, 35, 131, 105), fill="#c88f6b")
    draw.rounded_rectangle((39, 95, 153, 260), radius=40, fill="#1f4f78")
    output, elapsed = runtime.remove_background(image)
    output_path = tmp_path / "transparent.png"
    output.save(output_path)

    values = np.asarray(output.getchannel("A"))
    assert runtime.is_loaded
    assert runtime.load().get_providers() == ["CPUExecutionProvider"]
    assert values.shape == (256, 192)
    assert np.isfinite(values).all()
    assert (values < 16).any()
    assert (values > 239).any()
    assert elapsed > 0
    assert output.mode == "RGBA"
    assert output_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_runtime_only_diagnostic_does_not_require_model(tmp_path: Path) -> None:
    report = tmp_path / "runtime report.json"
    assert write_self_test_report(report, include_model=False) == 0
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert payload["status"] == "PASS"
    assert "model" not in payload
    assert payload["dependencies"]["onnxruntime"]


def test_pyinstaller_spec_is_onefile_and_excludes_external_models() -> None:
    spec = (Path(__file__).parents[1] / "PSA_Automation.spec").read_text(encoding="utf-8")
    assert "a.binaries" in spec
    assert "a.datas" in spec
    assert "exclude_binaries=True" not in spec
    assert "COLLECT(" not in spec
    assert ".onnx" not in spec
    assert "assets/models" not in spec
