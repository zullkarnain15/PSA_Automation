"""Run the Sprint 1 MODNet CPU smoke test and print a JSON benchmark."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import sys
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from psa_automation.ai.registry import get_ai_model_registry  # noqa: E402
from psa_automation.ai.runtime import dependency_versions  # noqa: E402
from psa_automation.id_card.modnet import ModNetRuntime  # noqa: E402


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def peak_working_set_bytes() -> int | None:
    if sys.platform != "win32":
        return None
    counters = _ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    get_current_process = ctypes.windll.kernel32.GetCurrentProcess
    get_current_process.restype = wintypes.HANDLE
    get_memory_info = ctypes.windll.psapi.GetProcessMemoryInfo
    get_memory_info.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_ProcessMemoryCounters),
        wintypes.DWORD,
    ]
    get_memory_info.restype = wintypes.BOOL
    success = get_memory_info(get_current_process(), ctypes.byref(counters), counters.cb)
    return int(counters.PeakWorkingSetSize) if success else None


def synthetic_portrait() -> Image.Image:
    image = Image.new("RGB", (384, 512), "#d9e7f5")
    draw = ImageDraw.Draw(image)
    draw.ellipse((122, 70, 262, 210), fill="#c88f6b")
    draw.ellipse((105, 48, 279, 160), fill="#3b2a27")
    draw.rounded_rectangle((78, 190, 306, 520), radius=80, fill="#1f4f78")
    return image


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run(output: Path, model_id: str | None = None) -> dict[str, object]:
    import numpy

    registry = get_ai_model_registry()
    selected_model_id = model_id or registry.default_model_id("portrait_matting")
    spec = registry.get(selected_model_id)
    runtime = ModNetRuntime(model_id=selected_model_id)
    before_load = peak_working_set_bytes()
    session = runtime.load()
    after_load = peak_working_set_bytes()
    image = synthetic_portrait()
    transparent, inference_seconds = runtime.remove_background(image)
    output.parent.mkdir(parents=True, exist_ok=True)
    transparent.save(output, format="PNG")

    alpha = numpy.asarray(transparent.getchannel("A"))
    transparent_fraction = float((alpha < 16).mean())
    opaque_fraction = float((alpha > 239).mean())
    if transparent_fraction == 0.0 or opaque_fraction == 0.0:
        raise RuntimeError("MODNet smoke output did not contain both background and foreground.")
    model_input = session.get_inputs()[0]
    model_output = session.get_outputs()[0]
    return {
        "status": "PASS",
        "dependencies": dependency_versions(),
        "model_id": spec.model_id,
        "model_variant": spec.precision,
        "session_providers": session.get_providers(),
        "model_path": str(runtime.model_path),
        "model_size_bytes": runtime.model_path.stat().st_size,
        "model_sha256": sha256(runtime.model_path),
        "model_integrity_verified": sha256(runtime.model_path) == spec.sha256,
        "model_load_seconds": runtime.load_seconds,
        "inference_seconds": inference_seconds,
        "input": {"name": model_input.name, "shape": model_input.shape, "type": model_input.type},
        "output": {
            "name": model_output.name,
            "shape": model_output.shape,
            "type": model_output.type,
        },
        "alpha": {
            "shape": list(alpha.shape),
            "dtype": str(alpha.dtype),
            "minimum": int(alpha.min()),
            "maximum": int(alpha.max()),
            "transparent_fraction_below_16": transparent_fraction,
            "opaque_fraction_above_239": opaque_fraction,
        },
        "transparent_png": str(output.resolve()),
        "peak_working_set_before_load_bytes": before_load,
        "peak_working_set_after_inference_bytes": peak_working_set_bytes(),
        "peak_working_set_load_delta_bytes": (
            after_load - before_load
            if after_load is not None and before_load is not None
            else None
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "tmp" / "id_card_smoke" / "transparent.png",
    )
    parser.add_argument("--model-id", default=None)
    args = parser.parse_args()
    print(json.dumps(run(args.output, args.model_id), indent=2))


if __name__ == "__main__":
    main()
