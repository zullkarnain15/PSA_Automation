from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from psa_automation.ai.registry import AIModelRegistry
from psa_automation.database import Database
from psa_automation.id_card.engine import IdCardPhotoService, PhotoRenderer
from psa_automation.id_card.crop import coerce_fixed_crop, largest_fixed_crop
from psa_automation.id_card.models import (
    FaceDetection,
    FaceDetectionResult,
    ID_PHOTO_PIXEL_SIZE,
    PhotoAdjustment,
    PhotoProcessingConfig,
    PhotoStatus,
)
from psa_automation.id_card.yunet import MODEL_SIZE, YuNetRuntime


class _Spec:
    def __init__(self, model_id: str, version: str, sha256: str) -> None:
        self.model_id, self.version, self.sha256 = model_id, version, sha256


class _Registry:
    def __init__(self, spec: _Spec) -> None:
        self.spec = spec

    def get(self, _model_id: str) -> _Spec:
        return self.spec


class _MattingRuntime:
    model_id = "modnet.test"

    def __init__(self) -> None:
        self.registry = _Registry(_Spec(self.model_id, "1", "a" * 64))
        self.calls = 0

    def infer_alpha(self, image: Image.Image) -> tuple[Image.Image, float]:
        self.calls += 1
        alpha = Image.new("L", image.size, 0)
        draw = ImageDraw.Draw(alpha)
        draw.ellipse((image.width * .34, image.height * .05, image.width * .66, image.height * .30), fill=255)
        draw.rounded_rectangle((image.width * .18, image.height * .25, image.width * .82, image.height), radius=30, fill=255)
        return alpha, .01


class _FaceRuntime:
    model_id = "yunet.test"

    def __init__(self, faces: tuple[FaceDetection, ...] | None = None) -> None:
        self.registry = _Registry(_Spec(self.model_id, "1", "b" * 64))
        self.calls = 0
        self.faces = faces or (_face(),)

    def detect(self, _image: Image.Image) -> FaceDetectionResult:
        self.calls += 1
        return FaceDetectionResult(self.faces, .003, False)


def _face(confidence: float = .95, x: float = 90, eye_drop: float = 0) -> FaceDetection:
    return FaceDetection(
        box=(x, 28, 80, 100),
        landmarks=((108, 67), (150, 67 + eye_drop), (130, 88), (112, 108), (148, 108)),
        confidence=confidence,
    )


def _portrait(path: Path) -> None:
    image = Image.new("RGB", (260, 520), "#DFE8F2")
    draw = ImageDraw.Draw(image)
    draw.ellipse((90, 28, 170, 128), fill="#C98F6B")
    draw.rounded_rectangle((45, 115, 215, 520), radius=50, fill="#234B72")
    image.save(path)


def _service(tmp_path: Path, faces: tuple[FaceDetection, ...] | None = None):
    database = Database(tmp_path / "data" / "psa.db")
    database.migrate()
    matting, face = _MattingRuntime(), _FaceRuntime(faces)
    service = IdCardPhotoService(
        database, tmp_path,
        runtime_provider=lambda: matting,
        face_runtime_provider=lambda: face,
    )
    return service, matting, face


def test_yunet_registry_integrity_license_and_contract() -> None:
    registry = AIModelRegistry()
    spec = registry.get("yunet.fp32")
    path = registry.verify("yunet.fp32")

    assert spec.precision == "FP32"
    assert spec.license == "MIT"
    assert path.stat().st_size == 232_589
    assert hashlib.sha256(path.read_bytes()).hexdigest() == spec.sha256
    assert "MIT License" in (path.parent / "YUNET_LICENSE.txt").read_text(encoding="utf-8")
    runtime = YuNetRuntime()
    session = runtime.load()
    assert session.get_providers() == ["CPUExecutionProvider"]


def test_yunet_preprocess_is_bgr_float32_nchw_with_padding() -> None:
    tensor, scale = YuNetRuntime.preprocess(Image.new("RGB", (320, 160), (255, 0, 0)))

    assert tensor.shape == (1, 3, MODEL_SIZE, MODEL_SIZE)
    assert tensor.dtype == np.float32
    assert scale == 2.0
    assert tuple(tensor[0, :, 10, 10]) == (0, 0, 255)
    assert tuple(tensor[0, :, 500, 10]) == (0, 0, 0)


def test_yunet_numpy_decoder_and_nms_without_opencv() -> None:
    runtime = YuNetRuntime(base_score_threshold=.3)
    outputs: dict[str, np.ndarray] = {}
    for stride in (8, 16, 32):
        cells = (MODEL_SIZE // stride) ** 2
        outputs[f"cls_{stride}"] = np.zeros((1, cells, 1), dtype=np.float32)
        outputs[f"obj_{stride}"] = np.zeros((1, cells, 1), dtype=np.float32)
        outputs[f"bbox_{stride}"] = np.zeros((1, cells, 4), dtype=np.float32)
        outputs[f"kps_{stride}"] = np.zeros((1, cells, 10), dtype=np.float32)
    stride, row, column = 8, 20, 25
    index = row * (MODEL_SIZE // stride) + column
    outputs["cls_8"][0, index, 0] = .9
    outputs["obj_8"][0, index, 0] = .9
    outputs["bbox_8"][0, index] = (.5, .5, np.log(10), np.log(12))
    outputs["kps_8"][0, index] = (.3, .4, .7, .4, .5, .6, .35, .8, .65, .8)
    overlapping = index + 1
    outputs["cls_8"][0, overlapping, 0] = .8
    outputs["obj_8"][0, overlapping, 0] = .8
    outputs["bbox_8"][0, overlapping] = (-.5, .5, np.log(10), np.log(12))
    outputs["kps_8"][0, overlapping] = (-.7, .4, -.3, .4, -.5, .6, -.65, .8, -.35, .8)

    faces = runtime._decode(outputs, scale=1.0, image_size=(640, 640))

    assert len(faces) == 1
    assert faces[0].confidence == np.float32(.9)
    assert len(faces[0].landmarks) == 5
    assert faces[0].box[2] > 70 and faces[0].box[3] > 90


def test_smart_crop_is_tighter_than_legacy_and_aligns_headroom() -> None:
    source = Image.new("RGB", (260, 520), "white")
    alpha = _MattingRuntime().infer_alpha(source)[0]
    renderer = PhotoRenderer()
    config = PhotoProcessingConfig(background="TRANSPARENT", face_size=.42, head_margin=.10)

    legacy, _, _ = renderer.render(
        source, alpha, PhotoProcessingConfig(background="TRANSPARENT", smart_face_crop=False),
        PhotoAdjustment(),
    )
    smart, status, notes = renderer.render(
        source, alpha, config, PhotoAdjustment(), (_face(),)
    )
    legacy_box = legacy.getchannel("A").getbbox()
    smart_box = smart.getchannel("A").getbbox()

    assert legacy_box and smart_box
    assert smart_box[2] - smart_box[0] > legacy_box[2] - legacy_box[0]
    assert abs(smart_box[1] - config.output_height * config.head_margin) <= 10
    assert status is PhotoStatus.READY
    assert notes == "Foto siap digunakan."


def test_face_warnings_and_modnet_fallback() -> None:
    source = Image.new("RGB", (260, 520), "white")
    alpha = _MattingRuntime().infer_alpha(source)[0]
    renderer = PhotoRenderer()
    config = PhotoProcessingConfig(background="TRANSPARENT")

    _, no_face_status, no_face_notes = renderer.render(source, alpha, config, PhotoAdjustment())
    _, multiple_status, multiple_notes = renderer.render(
        source, alpha, config, PhotoAdjustment(), (_face(), _face(x=20))
    )
    _, low_status, low_notes = renderer.render(
        source, alpha, config, PhotoAdjustment(), (_face(confidence=.65),)
    )

    assert no_face_status is PhotoStatus.REVIEW and "fallback crop MODNet" in no_face_notes
    assert multiple_status is PhotoStatus.REVIEW and "2 wajah" in multiple_notes
    assert low_status is PhotoStatus.REVIEW and "Confidence wajah rendah" in low_notes


def test_face_cache_reuse_manual_preservation_and_explicit_reapply(tmp_path: Path) -> None:
    service, matting, face = _service(tmp_path)
    photos = tmp_path / "photos"
    photos.mkdir()
    photo = photos / "0001_Ani_JKT.jpg"
    _portrait(photo)
    record_id = service.scan(photos).record_ids[0]
    config = PhotoProcessingConfig()

    first = service.process((record_id,), config)
    second = service.process((record_id,), PhotoProcessingConfig(background="#2563EB"))
    service.rerender(
        record_id, config, PhotoAdjustment(zoom=1.25), save_adjustment=True
    )
    service.process((record_id,), PhotoProcessingConfig(face_size=.50))
    manual_record = service.repository.get(record_id)
    reapplied = service.reapply_auto_crop((record_id,), config)

    assert matting.calls == 1 and face.calls == 1
    assert first.items[0].face_inference_reused is False
    assert second.items[0].face_inference_reused is True
    assert manual_record.adjustment.manual_override is True
    assert reapplied.items[0].face_inference_reused is True
    assert service.repository.get(record_id).adjustment.manual_override is False


def test_interactive_crop_helpers_keep_output_photo_ratio() -> None:
    for width, height in ((1200, 800), (800, 1200), (640, 640)):
        crop = largest_fixed_crop(width, height)
        left, top, right, bottom = crop
        assert 0 <= left < right <= 1 and 0 <= top < bottom <= 1
        assert abs(((right - left) * width) / ((bottom - top) * height) - ID_PHOTO_PIXEL_SIZE[0] / ID_PHOTO_PIXEL_SIZE[1]) < 1e-9

    coerced = coerce_fixed_crop((-.2, .1, .9, 1.2), 1200, 800)
    left, top, right, bottom = coerced
    assert 0 <= left < right <= 1 and 0 <= top < bottom <= 1
    assert abs(((right - left) * 1200) / ((bottom - top) * 800) - ID_PHOTO_PIXEL_SIZE[0] / ID_PHOTO_PIXEL_SIZE[1]) < 1e-9


def test_manual_crop_uses_selected_source_area_directly() -> None:
    source = Image.new("RGB", (400, 400), "#4A90E2")
    alpha = Image.new("L", source.size, 255)
    adjustment = PhotoAdjustment(
        crop_box=(.125, 0, .875, 1),
        manual_override=True,
    )

    rendered, status, _notes = PhotoRenderer().render(
        source,
        alpha,
        PhotoProcessingConfig(background="TRANSPARENT"),
        adjustment,
        (_face(),),
    )

    assert rendered.size == ID_PHOTO_PIXEL_SIZE
    alpha_box = rendered.getchannel("A").getbbox()
    assert alpha_box is not None
    assert alpha_box[0] == 0 and alpha_box[2] == ID_PHOTO_PIXEL_SIZE[0]
    assert alpha_box[1] < 10 and alpha_box[3] > ID_PHOTO_PIXEL_SIZE[1] - 10
    assert status is PhotoStatus.READY


def test_manual_crop_does_not_trim_edges_of_selected_area() -> None:
    source = Image.new("RGB", (1000, 1000), "#102030")
    ImageDraw.Draw(source).rectangle((855, 200, 870, 800), fill="#F0F0F0")
    alpha = Image.new("L", source.size, 255)
    adjustment = PhotoAdjustment(
        crop_box=(.125, 0, .875, 1),
        manual_override=True,
    )

    rendered, _status, _notes = PhotoRenderer().render(
        source,
        alpha,
        PhotoProcessingConfig(background="TRANSPARENT"),
        adjustment,
    )

    # The bright stripe is inside the selected photo area. It must remain
    # visible instead of being removed by a second cover-crop.
    red, green, blue, _alpha = rendered.getpixel((250, 176))
    assert red > 200 and green > 200 and blue > 200


def test_manual_crop_fills_output_canvas_without_vertical_padding() -> None:
    source = Image.new("RGB", (400, 400), "#4A90E2")
    alpha = Image.new("L", source.size, 255)
    adjustment = PhotoAdjustment(
        crop_box=largest_fixed_crop(*source.size),
        manual_override=True,
    )

    rendered, _status, _notes = PhotoRenderer().render(
        source,
        alpha,
        PhotoProcessingConfig(background="TRANSPARENT"),
        adjustment,
    )

    alpha_box = rendered.getchannel("A").getbbox()
    assert alpha_box is not None
    assert alpha_box[1] == 0 and alpha_box[3] == ID_PHOTO_PIXEL_SIZE[1]


def test_auto_crop_removes_background_strip_below_subject() -> None:
    source = Image.new("RGB", (100, 200), "#6486BF")
    ImageDraw.Draw(source).rectangle((20, 10, 80, 180), fill="#202020")
    alpha = Image.new("L", source.size, 0)
    ImageDraw.Draw(alpha).rectangle((20, 10, 80, 180), fill=255)

    rendered, _status, _notes = PhotoRenderer().render(
        source,
        alpha,
        PhotoProcessingConfig(background="#6486BF", smart_face_crop=False),
        PhotoAdjustment(),
    )

    assert rendered.getpixel((ID_PHOTO_PIXEL_SIZE[0] // 2, ID_PHOTO_PIXEL_SIZE[1] - 1))[3] == 0


def test_manual_crop_preview_and_save_do_not_repeat_ai_inference(tmp_path: Path) -> None:
    service, matting, face = _service(tmp_path)
    photos = tmp_path / "photos"
    photos.mkdir()
    photo = photos / "0001_Ani_JKT.jpg"
    _portrait(photo)
    record_id = service.scan(photos).record_ids[0]
    config = PhotoProcessingConfig()
    service.process((record_id,), config)
    adjustment = PhotoAdjustment(
        crop_box=largest_fixed_crop(260, 520),
        manual_override=True,
    )

    preview = service.render_preview(record_id, config, adjustment)
    service.rerender(record_id, config, adjustment, save_adjustment=True)

    assert preview.size == ID_PHOTO_PIXEL_SIZE
    assert matting.calls == 1
    assert face.calls == 1
    assert service.repository.get(record_id).adjustment.crop_box == adjustment.crop_box


def test_pre_upgrade_manual_adjustment_is_inferred_as_override() -> None:
    adjustment = PhotoAdjustment.from_json(
        '{"zoom":1.2,"offset_x":0.1,"offset_y":0.0,"rotation":0.0,"crop_box":null}'
    )

    assert adjustment.manual_override is True


def test_missing_yunet_uses_modnet_fallback_and_review(tmp_path: Path) -> None:
    database = Database(tmp_path / "data" / "psa.db")
    database.migrate()
    matting = _MattingRuntime()

    def missing_face() -> _FaceRuntime:
        raise FileNotFoundError("YuNet FP32 tidak tersedia")

    service = IdCardPhotoService(
        database, tmp_path,
        runtime_provider=lambda: matting,
        face_runtime_provider=missing_face,
    )
    photos = tmp_path / "photos"
    photos.mkdir()
    photo = photos / "0001_Ani_JKT.jpg"
    _portrait(photo)
    record_id = service.scan(photos).record_ids[0]

    result = service.process((record_id,), PhotoProcessingConfig())

    assert result.items[0].status is PhotoStatus.REVIEW
    assert "YuNet tidak tersedia" in result.items[0].notes
    assert result.items[0].processed_path and result.items[0].processed_path.is_file()
