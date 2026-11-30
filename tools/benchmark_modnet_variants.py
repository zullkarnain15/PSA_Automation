"""Benchmark registered MODNet variants in isolated worker processes."""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import platform
import statistics
import subprocess
import sys
import tempfile
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from psa_automation.ai.registry import AIModelRegistry  # noqa: E402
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
    current_process = ctypes.windll.kernel32.GetCurrentProcess
    current_process.restype = wintypes.HANDLE
    memory_info = ctypes.windll.psapi.GetProcessMemoryInfo
    memory_info.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_ProcessMemoryCounters),
        wintypes.DWORD,
    ]
    memory_info.restype = wintypes.BOOL
    if not memory_info(current_process(), ctypes.byref(counters), counters.cb):
        return None
    return int(counters.PeakWorkingSetSize)


def create_synthetic_images(directory: Path) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    outputs: list[Path] = []
    for index, (size, background, shirt) in enumerate(
        [
            ((384, 512), "#d9e7f5", "#1f4f78"),
            ((512, 512), "#eeeeee", "#7a2e3a"),
            ((640, 480), "#b8d8c0", "#303f5b"),
        ],
        start=1,
    ):
        width, height = size
        image = Image.new("RGB", size, background)
        draw = ImageDraw.Draw(image)
        cx = width // 2
        head_radius = max(45, min(width, height) // 7)
        draw.ellipse(
            (cx - head_radius, 40, cx + head_radius, 40 + head_radius * 2),
            fill="#c88f6b",
        )
        draw.ellipse(
            (cx - head_radius - 12, 25, cx + head_radius + 12, 55 + head_radius),
            fill="#3b2a27",
        )
        draw.rounded_rectangle(
            (width // 5, 40 + head_radius * 2, width * 4 // 5, height + 30),
            radius=max(30, width // 7),
            fill=shirt,
        )
        output = directory / f"synthetic_{index}.png"
        image.save(output)
        outputs.append(output)
    return outputs


def worker(
    model_id: str,
    images: list[Path],
    output_dir: Path,
    runs: int,
    registry_path: Path,
) -> dict[str, object]:
    registry = AIModelRegistry(registry_path=registry_path)
    spec = registry.get(model_id)
    runtime = ModNetRuntime(model_id=model_id, registry=registry)
    memory_before = peak_working_set_bytes()
    runtime.load()
    memory_after_load = peak_working_set_bytes()
    samples: list[dict[str, object]] = []
    output_dir.mkdir(parents=True, exist_ok=True)
    for image_path in images:
        image = Image.open(image_path).convert("RGB")
        timings: list[float] = []
        alpha = None
        for _ in range(runs):
            alpha, elapsed = runtime.infer_alpha(image)
            timings.append(elapsed)
        assert alpha is not None
        alpha_path = output_dir / f"{image_path.stem}.png"
        alpha.save(alpha_path)
        samples.append(
            {
                "image": image_path.name,
                "size": list(image.size),
                "median_inference_seconds": statistics.median(timings),
                "all_inference_seconds": timings,
            }
        )
    memory_after_inference = peak_working_set_bytes()
    return {
        "model_id": model_id,
        "variant": spec.precision,
        "model_size_bytes": spec.file_size_bytes,
        "load_seconds": runtime.load_seconds,
        "peak_working_set_before_load_bytes": memory_before,
        "peak_working_set_after_load_bytes": memory_after_load,
        "peak_working_set_after_inference_bytes": memory_after_inference,
        "samples": samples,
    }


def compare_masks(reference_path: Path, candidate_path: Path) -> dict[str, float]:
    import numpy as np

    reference = np.asarray(Image.open(reference_path), dtype=np.float32) / 255.0
    candidate = np.asarray(Image.open(candidate_path), dtype=np.float32) / 255.0
    difference = candidate - reference
    mae = float(np.mean(np.abs(difference)))
    rmse = float(np.sqrt(np.mean(np.square(difference))))
    reference_binary = reference >= 0.5
    candidate_binary = candidate >= 0.5
    union = np.logical_or(reference_binary, candidate_binary).sum()
    intersection = np.logical_and(reference_binary, candidate_binary).sum()
    return {
        "mae": mae,
        "rmse": rmse,
        "psnr_db": math.inf if rmse == 0 else float(20 * math.log10(1.0 / rmse)),
        "binary_iou_at_0_5": float(intersection / union) if union else 1.0,
        "max_absolute_error": float(np.max(np.abs(difference))),
    }


def aggregate_quality(items: list[dict[str, object]]) -> dict[str, float]:
    return {
        metric: statistics.mean(float(item[metric]) for item in items)
        for metric in (
            "mae",
            "rmse",
            "psnr_db",
            "binary_iou_at_0_5",
            "max_absolute_error",
        )
    }


def run_parent(images: list[Path], runs: int, registry_path: Path) -> dict[str, object]:
    model_ids = ("modnet.fp32", "modnet.int8")
    with tempfile.TemporaryDirectory(prefix="psa-modnet-benchmark-") as temporary:
        temporary_path = Path(temporary)
        worker_results: dict[str, dict[str, object]] = {}
        for model_id in model_ids:
            command = [
                sys.executable,
                str(Path(__file__).resolve()),
                "--worker",
                "--model-id",
                model_id,
                "--output-dir",
                str(temporary_path / model_id),
                "--runs",
                str(runs),
                "--registry",
                str(registry_path),
            ]
            for image in images:
                command.extend(("--image", str(image)))
            completed = subprocess.run(command, check=True, capture_output=True, text=True)
            worker_results[model_id] = json.loads(completed.stdout)

        comparisons: list[dict[str, object]] = []
        for image in images:
            metrics = compare_masks(
                temporary_path / "modnet.fp32" / f"{image.stem}.png",
                temporary_path / "modnet.int8" / f"{image.stem}.png",
            )
            comparisons.append({"image": image.name, **metrics})
        synthetic = [item for item in comparisons if str(item["image"]).startswith("synthetic_")]
        non_synthetic = [item for item in comparisons if item not in synthetic]
        return {
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "dependencies": dependency_versions(),
            "runs_per_image": runs,
            "models": worker_results,
            "quality_reference": "modnet.fp32",
            "quality_candidate": "modnet.int8",
            "quality_comparisons": comparisons,
            "quality_aggregate": aggregate_quality(comparisons),
            "quality_synthetic_aggregate": aggregate_quality(synthetic),
            "quality_non_synthetic_aggregate": (
                aggregate_quality(non_synthetic) if non_synthetic else None
            ),
        }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--model-id")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--image", type=Path, action="append", default=[])
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--report", type=Path)
    parser.add_argument(
        "--registry",
        type=Path,
        default=ROOT / "models" / "benchmarks" / "benchmark_registry.json",
    )
    args = parser.parse_args()
    if args.worker:
        if not args.model_id or not args.output_dir or not args.image:
            parser.error("worker mode requires --model-id, --output-dir, and --image")
        print(
            json.dumps(
                worker(args.model_id, args.image, args.output_dir, args.runs, args.registry)
            )
        )
        return

    with tempfile.TemporaryDirectory(prefix="psa-modnet-inputs-") as temporary:
        images = create_synthetic_images(Path(temporary))
        images.extend(args.image)
        report = run_parent(images, args.runs, args.registry)
    rendered = json.dumps(report, indent=2)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
