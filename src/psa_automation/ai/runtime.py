"""Shared, lazily imported dependencies for local AI inference."""

from __future__ import annotations

from pathlib import Path
from typing import Any


CPU_PROVIDER = "CPUExecutionProvider"


def numpy_module() -> Any:
    import numpy

    return numpy


def create_cpu_session(model_path: Path) -> Any:
    import onnxruntime as ort

    session = ort.InferenceSession(str(model_path), providers=[CPU_PROVIDER])
    if session.get_providers() != [CPU_PROVIDER]:
        raise RuntimeError(f"AI inference must use only {CPU_PROVIDER}.")
    return session


def dependency_versions() -> dict[str, str]:
    import onnxruntime

    numpy = numpy_module()
    return {"numpy": numpy.__version__, "onnxruntime": onnxruntime.__version__}
