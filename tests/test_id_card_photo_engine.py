from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw

from psa_automation.database import Database
from psa_automation.id_card.engine import IdCardPhotoService
from psa_automation.id_card.models import (
    FaceDetection,
    FaceDetectionResult,
    ID_PHOTO_DPI,
    ID_PHOTO_PIXEL_SIZE,
    PhotoAdjustment,
    PhotoProcessingConfig,
    PhotoStatus,
)
from psa_automation.id_card.scanner import PhotoFolderScanner, parse_photo_filename
from psa_automation.workers import TaskRunner


@dataclass(frozen=True)
class FakeSpec:
    model_id: str = "modnet.test.fp32"
    version: str = "1"
    sha256: str = "a" * 64


class FakeRegistry:
    def __init__(self, spec: FakeSpec | None = None) -> None:
        self.spec = spec or FakeSpec()

    def get(self, _model_id: str) -> FakeSpec:
        return self.spec


class FakeRuntime:
    model_id = "modnet.test.fp32"

    def __init__(self, spec: FakeSpec | None = None) -> None:
        self.registry = FakeRegistry(spec)
        self.calls = 0

    def infer_alpha(self, image: Image.Image) -> tuple[Image.Image, float]:
        self.calls += 1
        alpha = Image.new("L", image.size, 0)
        draw = ImageDraw.Draw(alpha)
        draw.ellipse((image.width * .28, image.height * .08, image.width * .72, image.height * .48), fill=255)
        draw.rounded_rectangle((image.width * .16, image.height * .38, image.width * .84, image.height * .98), radius=20, fill=255)
        return alpha, 0.012


class FakeFaceRuntime:
    model_id = "yunet.test.fp32"

    def __init__(self, spec: FakeSpec | None = None) -> None:
        self.registry = FakeRegistry(
            spec or FakeSpec(model_id=self.model_id, sha256="f" * 64)
        )
        self.calls = 0

    def detect(self, image: Image.Image) -> FaceDetectionResult:
        self.calls += 1
        width, height = image.size
        face = FaceDetection(
            box=(width * .31, height * .08, width * .38, height * .30),
            landmarks=(
                (width * .40, height * .17), (width * .59, height * .17),
                (width * .50, height * .23), (width * .42, height * .30),
                (width * .58, height * .30),
            ),
            confidence=.96,
        )
        return FaceDetectionResult((face,), .004, False)


def make_photo(path: Path, color: str = "#88AACC") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (240, 320), "white")
    draw = ImageDraw.Draw(image)
    draw.ellipse((75, 25, 165, 115), fill="#C98F6B")
    draw.rounded_rectangle((45, 100, 195, 315), radius=40, fill=color)
    image.save(path)


def make_service(
    tmp_path: Path,
    runtime: FakeRuntime | None = None,
    face_runtime: FakeFaceRuntime | None = None,
) -> tuple[IdCardPhotoService, FakeRuntime]:
    database = Database(tmp_path / "data" / "psa.db")
    database.migrate()
    runtime = runtime or FakeRuntime()
    face_runtime = face_runtime or FakeFaceRuntime()
    return IdCardPhotoService(
        database, tmp_path,
        runtime_provider=lambda: runtime,
        face_runtime_provider=lambda: face_runtime,
    ), runtime


def test_filename_parser_preserves_leading_zero_and_name_parts() -> None:
    assert parse_photo_filename(Path("00001234_Siti_Nurhaliza_JKT.jpg")) == (
        "00001234", "Siti Nurhaliza", "JKT"
    )


def test_scanner_reports_duplicates_bad_names_and_corrupt_images(tmp_path: Path) -> None:
    make_photo(tmp_path / "0001_Ani_JKT.jpg")
    make_photo(tmp_path / "0001_Budi_SBY.png", "#223355")
    (tmp_path / "bad-name.jpg").write_bytes(b"not an image")
    make_photo(tmp_path / "0002_Cici_BDG.jpg")
    (tmp_path / "0003_Dedi_MDN.jpg").write_bytes(b"broken")

    result = PhotoFolderScanner().scan(tmp_path)

    by_name = {item.source_path.name: item for item in result.items}
    assert by_name["0001_Ani_JKT.jpg"].status is PhotoStatus.ERROR
    assert "Duplikat EMPLID" in by_name["0001_Ani_JKT.jpg"].notes
    assert by_name["bad-name.jpg"].status is PhotoStatus.ERROR
    assert "Format nama file" in by_name["bad-name.jpg"].notes
    assert by_name["0003_Dedi_MDN.jpg"].status is PhotoStatus.ERROR
    assert "Foto rusak" in by_name["0003_Dedi_MDN.jpg"].notes


def test_repository_deletes_selected_error_records_without_touching_source(tmp_path: Path) -> None:
    service, _runtime = make_service(tmp_path)
    source = tmp_path / "photos"
    source.mkdir()
    bad = source / "bad-name.jpg"
    bad.write_bytes(b"not an image")

    record_id = service.scan(source).record_ids[0]

    assert service.repository.delete_records([record_id]) == 1
    assert not service.repository.list_records(source)
    assert bad.is_file()


def test_processing_reuses_alpha_for_background_and_manual_adjustment(tmp_path: Path) -> None:
    service, runtime = make_service(tmp_path)
    source = tmp_path / "photos"
    make_photo(source / "00001234_Siti_Nurhaliza_JKT.jpg")
    scanned = service.scan(source)
    record_id = scanned.record_ids[0]

    first = service.process([record_id], PhotoProcessingConfig(background="#FFFFFF"))
    second = service.process([record_id], PhotoProcessingConfig(background="#2563EB"))
    manual = service.rerender(
        record_id,
        PhotoProcessingConfig(background="TRANSPARENT"),
        PhotoAdjustment(zoom=1.2, offset_x=.1, offset_y=-.05, rotation=3),
        save_adjustment=True,
    )

    assert runtime.calls == 1
    assert first.items[0].inference_reused is False
    assert second.items[0].inference_reused is True
    assert manual.inference_reused is True
    record = service.repository.get(record_id)
    assert record.adjustment.zoom == 1.2
    assert record.processing_config.background == "TRANSPARENT"
    with Image.open(record.processed_path) as image:
        assert image.mode == "RGBA"
        assert image.size == ID_PHOTO_PIXEL_SIZE
        assert image.info["dpi"] == (ID_PHOTO_DPI, ID_PHOTO_DPI)


def test_source_change_and_model_version_invalidate_cache(tmp_path: Path) -> None:
    service, runtime = make_service(tmp_path)
    source = tmp_path / "photos"
    make_photo(source / "0001_Ani_JKT.jpg")
    record_id = service.scan(source).record_ids[0]
    config = PhotoProcessingConfig()
    service.process([record_id], config)

    replacement = tmp_path / "replacement.jpg"
    make_photo(replacement, "#884422")
    service.replace_photo(record_id, replacement)
    service.process([record_id], config)
    assert runtime.calls == 2

    changed_runtime = FakeRuntime(FakeSpec(version="2", sha256="b" * 64))
    changed_face_runtime = FakeFaceRuntime()
    changed_service = IdCardPhotoService(
        service.database, tmp_path,
        runtime_provider=lambda: changed_runtime,
        face_runtime_provider=lambda: changed_face_runtime,
    )
    changed_service.process([record_id], config)
    assert changed_runtime.calls == 1


def test_cancellation_stops_before_next_photo(tmp_path: Path) -> None:
    service, runtime = make_service(tmp_path)
    source = tmp_path / "photos"
    make_photo(source / "0001_Ani_JKT.jpg")
    make_photo(source / "0002_Budi_SBY.jpg", "#225588")
    ids = service.scan(source).record_ids
    cancel = threading.Event()
    cancel.set()

    result = service.process(ids, PhotoProcessingConfig(), cancel=cancel)

    assert result.cancelled is True
    assert result.items == ()
    assert runtime.calls == 0


def test_batch_progress_and_rescan_preserve_manual_adjustment(tmp_path: Path) -> None:
    service, runtime = make_service(tmp_path)
    source = tmp_path / "photos"
    make_photo(source / "0001_Ani_JKT.jpg")
    make_photo(source / "0002_Budi_SBY.jpg", "#225588")
    ids = service.scan(source).record_ids
    progress: list[tuple[int, str]] = []

    result = service.process(
        ids, PhotoProcessingConfig(),
        progress=lambda percent, message: progress.append((percent, message)),
    )
    service.rerender(
        ids[0], PhotoProcessingConfig(), PhotoAdjustment(zoom=1.35),
        save_adjustment=True,
    )
    rescanned_ids = service.scan(source).record_ids

    assert len(result.items) == 2
    assert runtime.calls == 2
    assert progress[-1][0] == 100
    assert rescanned_ids == ids
    assert service.repository.get(ids[0]).adjustment.zoom == 1.35


def test_missing_model_becomes_clear_record_error(tmp_path: Path) -> None:
    database = Database(tmp_path / "psa.db")
    database.migrate()

    def missing_runtime() -> FakeRuntime:
        raise FileNotFoundError("MODNet FP32 tidak tersedia")

    service = IdCardPhotoService(database, tmp_path, runtime_provider=missing_runtime)
    source = tmp_path / "photos"
    make_photo(source / "0001_Ani_JKT.jpg")
    record_id = service.scan(source).record_ids[0]

    result = service.process([record_id], PhotoProcessingConfig())

    assert result.items[0].status is PhotoStatus.ERROR
    assert "MODNet FP32 tidak tersedia" in result.items[0].notes


def test_task_runner_returns_immediately_and_can_cancel() -> None:
    runner = TaskRunner()

    def work(_progress: object, cancel: threading.Event) -> str:
        cancel.wait(1)
        return "cancelled"

    started = time.perf_counter()
    runner.start(work)
    elapsed = time.perf_counter() - started
    runner.token.cancel()

    assert elapsed < .1
