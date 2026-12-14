from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
from collections.abc import Callable, Iterable
from dataclasses import replace
from pathlib import Path
from threading import Event
from time import perf_counter
from typing import Protocol

from PIL import Image, ImageColor, ImageOps

from psa_automation.database import Database
from psa_automation.id_card.models import (
    BatchProcessResult,
    ID_PHOTO_DPI,
    PhotoAdjustment,
    PhotoProcessingConfig,
    PhotoRecord,
    PhotoStatus,
    ProcessItemResult,
    ScanResult,
    PhotoScanItem,
    FaceDetection,
    FaceDetectionResult,
)
from psa_automation.id_card.modnet import ModNetRuntime, get_modnet_runtime
from psa_automation.id_card.repository import IdCardPhotoRepository
from psa_automation.id_card.scanner import PhotoFolderScanner
from psa_automation.id_card.yunet import YuNetRuntime, get_yunet_runtime


ProgressCallback = Callable[[int, str], None]


class RuntimeProvider(Protocol):
    def __call__(self) -> ModNetRuntime: ...


class FaceRuntimeProvider(Protocol):
    def __call__(self) -> YuNetRuntime: ...


def _safe_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())
    return cleaned.strip("._") or "photo"


class PhotoRenderer:
    """Render cached portrait mattes without invoking the AI model."""

    @staticmethod
    def _background(config: PhotoProcessingConfig) -> Image.Image:
        size = (config.output_width, config.output_height)
        if config.background == "TRANSPARENT":
            return Image.new("RGBA", size, (0, 0, 0, 0))
        red, green, blue = ImageColor.getrgb(config.background)
        return Image.new("RGBA", size, (red, green, blue, 255))

    def render(
        self,
        source: Image.Image,
        alpha: Image.Image,
        config: PhotoProcessingConfig,
        adjustment: PhotoAdjustment,
        faces: tuple[FaceDetection, ...] = (),
        face_warning: str = "",
    ) -> tuple[Image.Image, PhotoStatus, str]:
        config.validate()
        adjustment.validate()
        source = ImageOps.exif_transpose(source).convert("RGBA")
        alpha = alpha.convert("L").resize(source.size, Image.Resampling.BILINEAR)

        if adjustment.crop_box:
            left, top, right, bottom = adjustment.crop_box
            crop = (
                round(left * source.width), round(top * source.height),
                round(right * source.width), round(bottom * source.height),
            )
            source, alpha = source.crop(crop), alpha.crop(crop)
        manual_crop = adjustment.crop_box is not None
        smart_face = bool(config.smart_face_crop and faces and not manual_crop)
        primary_face = max(faces, key=lambda face: face.box[2] * face.box[3]) if smart_face else None
        auto_rotation = 0.0
        if primary_face and config.auto_alignment and len(primary_face.landmarks) >= 2:
            right_eye, left_eye = primary_face.landmarks[:2]
            eye_angle = math.degrees(
                math.atan2(left_eye[1] - right_eye[1], left_eye[0] - right_eye[0])
            )
            if abs(eye_angle) <= 30:
                auto_rotation = eye_angle
        rotation = adjustment.rotation + auto_rotation
        if rotation:
            old_size = source.size
            source = source.rotate(
                rotation, resample=Image.Resampling.BICUBIC,
                expand=True, fillcolor=(0, 0, 0, 0),
            )
            alpha = alpha.rotate(
                rotation, resample=Image.Resampling.BILINEAR,
                expand=True, fillcolor=0,
            )
            if primary_face:
                primary_face = self._rotate_face(primary_face, old_size, source.size, rotation)

        threshold = alpha.point(lambda value: 255 if value >= config.alpha_threshold else 0)
        bbox = threshold.getbbox()
        if bbox is None:
            raise ValueError("MODNet tidak menemukan subjek pada foto.")

        subject_width = max(1, bbox[2] - bbox[0])
        subject_height = max(1, bbox[3] - bbox[1])
        if manual_crop:
            # The interactive selection uses the same aspect ratio as the
            # 25.4:35.2 print canvas, so the selected area fills the output
            # without leaving a background strip above or below it.
            scale = min(
                config.output_width / max(1, source.width),
                config.output_height / max(1, source.height),
            ) * adjustment.zoom
            paste_x = round(
                (config.output_width - source.width * scale) / 2
                + adjustment.offset_x * config.output_width / 2
            )
            paste_y = round(
                (config.output_height - source.height * scale) / 2
                + adjustment.offset_y * config.output_height / 2
            )
        elif primary_face:
            face_x, face_y, face_width, face_height = primary_face.box
            head_top = self._head_top(threshold, primary_face)
            scale = config.output_height * config.face_size / max(1.0, face_height)
            scale *= adjustment.zoom
            target_center_x = (
                config.output_width / 2
                + adjustment.offset_x * config.output_width / 2
            )
            target_top = (
                config.head_margin * config.output_height
                + adjustment.offset_y * config.output_height / 2
            )
            source_center_x = face_x + face_width / 2
            paste_x = round(target_center_x - source_center_x * scale)
            paste_y = round(target_top - head_top * scale)
        else:
            usable_width = config.output_width * (1 - 2 * config.side_margin)
            usable_height = config.output_height * (1 - config.head_margin - 0.03)
            scale = min(usable_width / subject_width, usable_height / subject_height)
            scale *= adjustment.zoom
            subject_center_x = (bbox[0] + bbox[2]) * scale / 2
            target_center_x = config.output_width / 2 + adjustment.offset_x * config.output_width / 2
            target_top = config.head_margin * config.output_height + adjustment.offset_y * config.output_height / 2
            paste_x = round(target_center_x - subject_center_x)
            paste_y = round(target_top - bbox[1] * scale)

        resized_size = (
            max(1, round(source.width * scale)),
            max(1, round(source.height * scale)),
        )
        source = source.resize(resized_size, Image.Resampling.LANCZOS)
        alpha = alpha.resize(resized_size, Image.Resampling.LANCZOS)
        source_alpha = alpha
        if not manual_crop:
            # Do not carry the solid photo background below the subject into
            # the card template. This removes the visible bottom strip while
            # preserving the configured background around the upper body.
            subject_bottom = min(source.height, max(0, round(bbox[3] * scale)))
            if subject_bottom < source.height:
                source_alpha = source_alpha.copy()
                source_alpha.paste(0, (0, subject_bottom, source.width, source.height))
        source.putalpha(source_alpha)

        canvas = self._background(config)
        if not manual_crop:
            output_subject_bottom = paste_y + subject_bottom
            if 0 <= output_subject_bottom < canvas.height:
                canvas_alpha = canvas.getchannel("A")
                canvas_alpha.paste(
                    0,
                    (0, output_subject_bottom, canvas.width, canvas.height),
                )
                canvas.putalpha(canvas_alpha)
        canvas.alpha_composite(source, (paste_x, paste_y))

        notes: list[str] = []
        if face_warning:
            notes.append(face_warning)
        if config.smart_face_crop and not faces and not adjustment.manual_override:
            notes.append("Wajah tidak terdeteksi; menggunakan fallback crop MODNet.")
        elif len(faces) > 1:
            notes.append(f"Terdeteksi {len(faces)} wajah; crop menggunakan wajah utama.")
        if primary_face and primary_face.confidence < config.low_confidence_threshold:
            notes.append(
                f"Confidence wajah rendah ({primary_face.confidence:.2f}); review hasil."
            )
        scaled_subject_width = subject_width * scale
        scaled_subject_height = subject_height * scale
        if not primary_face and not manual_crop and scaled_subject_width < config.output_width * 0.35:
            notes.append("Subjek tampak terlalu kecil; periksa crop manual.")
        if not primary_face and not manual_crop and (
            paste_x + bbox[0] * scale < 0
            or paste_x + bbox[2] * scale > config.output_width
        ):
            notes.append("Subjek terpotong di sisi foto.")
        if not primary_face and not manual_crop and (
            paste_y + bbox[1] * scale < 0
            or paste_y + bbox[3] * scale > config.output_height
        ):
            notes.append("Subjek terpotong di atas/bawah foto.")
        if not primary_face and not manual_crop and scaled_subject_height < config.output_height * 0.45:
            notes.append("Area subjek rendah; review hasil disarankan.")
        if notes:
            return canvas, PhotoStatus.REVIEW, " ".join(notes)
        return canvas, PhotoStatus.READY, "Foto siap digunakan."

    @staticmethod
    def _rotate_point(
        point: tuple[float, float],
        old_size: tuple[int, int],
        new_size: tuple[int, int],
        angle: float,
    ) -> tuple[float, float]:
        radians = math.radians(angle)
        cosine, sine = math.cos(radians), math.sin(radians)
        x = point[0] - old_size[0] / 2
        y = point[1] - old_size[1] / 2
        return (
            cosine * x + sine * y + new_size[0] / 2,
            -sine * x + cosine * y + new_size[1] / 2,
        )

    @classmethod
    def _rotate_face(
        cls,
        face: FaceDetection,
        old_size: tuple[int, int],
        new_size: tuple[int, int],
        angle: float,
    ) -> FaceDetection:
        x, y, width, height = face.box
        corners = tuple(
            cls._rotate_point(point, old_size, new_size, angle)
            for point in ((x, y), (x + width, y), (x, y + height), (x + width, y + height))
        )
        left = min(point[0] for point in corners)
        top = min(point[1] for point in corners)
        right = max(point[0] for point in corners)
        bottom = max(point[1] for point in corners)
        return FaceDetection(
            box=(left, top, right - left, bottom - top),
            landmarks=tuple(
                cls._rotate_point(point, old_size, new_size, angle)
                for point in face.landmarks
            ),
            confidence=face.confidence,
        )

    @staticmethod
    def _head_top(mask: Image.Image, face: FaceDetection) -> float:
        x, y, width, height = face.box
        left = max(0, round(x - width * 0.45))
        right = min(mask.width, round(x + width * 1.45))
        band = mask.crop((left, 0, right, mask.height)).getbbox()
        estimated = max(0.0, y - height * 0.25)
        if band:
            silhouette = float(band[1])
            if y - height * 0.80 <= silhouette <= y + height * 0.20:
                return max(0.0, silhouette)
        return estimated


class IdCardPhotoService:
    def __init__(
        self,
        database: Database,
        workspace_root: Path,
        *,
        runtime_provider: RuntimeProvider = get_modnet_runtime,
        face_runtime_provider: FaceRuntimeProvider = get_yunet_runtime,
    ) -> None:
        self.database = database
        self.workspace_root = workspace_root.resolve()
        self.repository = IdCardPhotoRepository(database)
        self.scanner = PhotoFolderScanner()
        self.renderer = PhotoRenderer()
        self.runtime_provider = runtime_provider
        self.face_runtime_provider = face_runtime_provider
        self.cache_dir = self.workspace_root / "cache" / "id_card" / "alpha"
        self.output_dir = self.workspace_root / "output" / "id_card"
        self.replacement_dir = self.workspace_root / "data" / "id_card" / "replacements"

    def scan(
        self,
        root: Path,
        progress: ProgressCallback | None = None,
        cancel: Event | None = None,
    ) -> ScanResult:
        result = self.scanner.scan(root)
        ids: list[int] = []
        total = max(1, len(result.items))
        for index, item in enumerate(result.items, 1):
            if cancel and cancel.is_set():
                break
            ids.append(self.repository.upsert_scan_item(result.root, item))
            if progress:
                progress(round(index * 100 / total), f"Memindai {index}/{len(result.items)} foto")
        return ScanResult(root=result.root, items=result.items[:len(ids)], record_ids=tuple(ids))

    @staticmethod
    def _model_identity(runtime: ModNetRuntime) -> tuple[str, str, str]:
        spec = runtime.registry.get(runtime.model_id)
        return spec.model_id, spec.version, spec.sha256

    def _cache_key(self, record: PhotoRecord, config: PhotoProcessingConfig, runtime: ModNetRuntime) -> str:
        model_id, version, model_sha = self._model_identity(runtime)
        payload = "|".join(
            (record.source_hash, model_id, version, model_sha, config.preprocessing_signature)
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _alpha_for(
        self,
        record: PhotoRecord,
        config: PhotoProcessingConfig,
        runtime: ModNetRuntime,
    ) -> tuple[Image.Image, str, bool, float]:
        key = self._cache_key(record, config, runtime)
        cached = self.repository.find_alpha_cache(key)
        if cached:
            alpha_path = Path(cached["alpha_path"])
            try:
                with Image.open(alpha_path) as image:
                    alpha = image.convert("L").copy()
                self.repository.touch_alpha_cache(key)
                return alpha, key, True, 0.0
            except OSError:
                pass

        with Image.open(record.source_path) as raw:
            source = ImageOps.exif_transpose(raw).convert("RGB")
        alpha, seconds = runtime.infer_alpha(source)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        alpha_path = self.cache_dir / f"{key}.png"
        alpha.save(alpha_path, format="PNG", optimize=True)
        model_id, version, _ = self._model_identity(runtime)
        self.repository.save_alpha_cache(
            cache_key=key,
            source_hash=record.source_hash,
            model_id=model_id,
            model_version=version,
            preprocessing_signature=config.preprocessing_signature,
            alpha_path=alpha_path,
            width=alpha.width,
            height=alpha.height,
        )
        return alpha, key, False, seconds

    def _face_cache_key(
        self,
        record: PhotoRecord,
        config: PhotoProcessingConfig,
        runtime: YuNetRuntime,
    ) -> str:
        model_id, version, model_sha = self._model_identity(runtime)
        payload = "|".join(
            (
                record.source_hash,
                model_id,
                version,
                model_sha,
                config.face_preprocessing_signature,
            )
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _faces_for(
        self,
        record: PhotoRecord,
        config: PhotoProcessingConfig,
        runtime: YuNetRuntime,
        *,
        allow_inference: bool = True,
    ) -> FaceDetectionResult:
        key = self._face_cache_key(record, config, runtime)
        cached = self.repository.find_face_cache(key)
        if cached:
            self.repository.touch_face_cache(key)
            faces = tuple(
                FaceDetection.from_dict(item)
                for item in json.loads(cached["detections_json"])
            )
            return FaceDetectionResult(faces=faces, inference_seconds=0.0, reused=True)
        if not allow_inference:
            return FaceDetectionResult(faces=(), inference_seconds=0.0, reused=False)
        with Image.open(record.source_path) as raw:
            source = ImageOps.exif_transpose(raw).convert("RGB")
        result = runtime.detect(source)
        model_id, version, _ = self._model_identity(runtime)
        self.repository.save_face_cache(
            cache_key=key,
            source_hash=record.source_hash,
            model_id=model_id,
            model_version=version,
            preprocessing_signature=config.face_preprocessing_signature,
            detections=[face.to_dict() for face in result.faces],
            inference_seconds=result.inference_seconds,
        )
        return result

    @staticmethod
    def _filtered_faces(
        result: FaceDetectionResult,
        config: PhotoProcessingConfig,
    ) -> tuple[FaceDetection, ...]:
        return tuple(
            face for face in result.faces if face.confidence >= config.face_confidence
        )

    def _output_path(self, record: PhotoRecord) -> Path:
        filename = "_".join(
            (_safe_name(record.emplid), _safe_name(record.employee_name), _safe_name(record.branch))
        ) + ".png"
        return self.output_dir / filename

    def _render_and_save(
        self,
        record: PhotoRecord,
        alpha: Image.Image,
        config: PhotoProcessingConfig,
        adjustment: PhotoAdjustment,
        faces: tuple[FaceDetection, ...] = (),
        face_warning: str = "",
    ) -> tuple[Path, PhotoStatus, str]:
        with Image.open(record.source_path) as image:
            rendered, status, notes = self.renderer.render(
                image, alpha, config, adjustment, faces, face_warning
            )
        self.output_dir.mkdir(parents=True, exist_ok=True)
        output_path = self._output_path(record)
        rendered.save(
            output_path,
            format="PNG",
            optimize=True,
            dpi=(ID_PHOTO_DPI, ID_PHOTO_DPI),
        )
        return output_path, status, notes

    def process(
        self,
        record_ids: Iterable[int],
        config: PhotoProcessingConfig,
        progress: ProgressCallback | None = None,
        cancel: Event | None = None,
    ) -> BatchProcessResult:
        config.validate()
        ids = tuple(record_ids)
        results: list[ProcessItemResult] = []
        runtime: ModNetRuntime | None = None
        face_runtime: YuNetRuntime | None = None
        for index, record_id in enumerate(ids, 1):
            if cancel and cancel.is_set():
                return BatchProcessResult(tuple(results), cancelled=True)
            record = self.repository.get(record_id)
            started = perf_counter()
            try:
                if record.status is PhotoStatus.ERROR and (
                    record.original_width == 0 or "duplikat" in record.notes.casefold()
                ):
                    raise ValueError(record.notes or "File tidak valid.")
                runtime = runtime or self.runtime_provider()
                alpha, cache_key, reused, inference_seconds = self._alpha_for(record, config, runtime)
                face_result = FaceDetectionResult((), 0.0, False)
                face_warning = ""
                if config.smart_face_crop:
                    try:
                        face_runtime = face_runtime or self.face_runtime_provider()
                        face_result = self._faces_for(
                            record,
                            config,
                            face_runtime,
                            allow_inference=not record.adjustment.manual_override,
                        )
                    except Exception as exc:
                        face_warning = (
                            f"YuNet tidak tersedia ({exc}); menggunakan fallback crop MODNet."
                        )
                faces = self._filtered_faces(face_result, config)
                output_path, status, notes = self._render_and_save(
                    record, alpha, config, record.adjustment, faces, face_warning
                )
                self.repository.update_result(
                    record.id,
                    status=status,
                    notes=notes,
                    config=config,
                    adjustment=record.adjustment,
                    alpha_cache_key=cache_key,
                    processed_path=output_path,
                )
                result = ProcessItemResult(
                    record.id, status, notes, output_path, reused, inference_seconds,
                    face_result.reused, face_result.inference_seconds,
                )
            except Exception as exc:
                notes = f"Gagal memproses foto: {exc}"
                self.repository.update_result(
                    record.id,
                    status=PhotoStatus.ERROR,
                    notes=notes,
                    config=config,
                    adjustment=record.adjustment,
                    alpha_cache_key=record.alpha_cache_key,
                    processed_path=record.processed_path,
                )
                result = ProcessItemResult(
                    record.id, PhotoStatus.ERROR, notes, record.processed_path, False,
                    perf_counter() - started,
                )
            results.append(result)
            if progress:
                progress(round(index * 100 / max(1, len(ids))), f"Memproses {index}/{len(ids)} foto")
        return BatchProcessResult(tuple(results), cancelled=False)

    def rerender(
        self,
        record_id: int,
        config: PhotoProcessingConfig,
        adjustment: PhotoAdjustment | None = None,
        *,
        save_adjustment: bool = False,
    ) -> ProcessItemResult:
        record = self.repository.get(record_id)
        adjustment = adjustment or record.adjustment
        if save_adjustment and not adjustment.manual_override:
            adjustment = replace(adjustment, manual_override=True)
        config.validate()
        adjustment.validate()
        if not record.alpha_cache_key:
            raise RuntimeError("Foto belum memiliki alpha mask. Jalankan processing terlebih dahulu.")
        cached = self.repository.find_alpha_cache(record.alpha_cache_key)
        if not cached:
            raise RuntimeError("Cache alpha tidak tersedia. Jalankan retry processing.")
        alpha_path = Path(cached["alpha_path"])
        with Image.open(alpha_path) as image:
            alpha = image.convert("L").copy()
        faces: tuple[FaceDetection, ...] = ()
        face_warning = ""
        if config.smart_face_crop:
            try:
                face_runtime = self.face_runtime_provider()
                face_result = self._faces_for(
                    record, config, face_runtime, allow_inference=False
                )
                faces = self._filtered_faces(face_result, config)
                if not face_result.reused:
                    face_warning = "Cache YuNet belum tersedia; menggunakan fallback crop MODNet."
            except Exception as exc:
                face_warning = f"YuNet tidak tersedia ({exc}); menggunakan fallback crop MODNet."
        output_path, status, notes = self._render_and_save(
            record, alpha, config, adjustment, faces, face_warning
        )
        self.repository.update_result(
            record.id,
            status=status,
            notes=notes,
            config=config,
            adjustment=adjustment if save_adjustment else record.adjustment,
            alpha_cache_key=record.alpha_cache_key,
            processed_path=output_path,
        )
        return ProcessItemResult(record.id, status, notes, output_path, True, 0.0)

    def render_preview(
        self,
        record_id: int,
        config: PhotoProcessingConfig,
        adjustment: PhotoAdjustment,
    ) -> Image.Image:
        """Render in memory from the cached matte without changing database/output."""
        record = self.repository.get(record_id)
        if not record.alpha_cache_key:
            raise RuntimeError("Foto belum memiliki alpha mask. Jalankan processing terlebih dahulu.")
        cached = self.repository.find_alpha_cache(record.alpha_cache_key)
        if not cached:
            raise RuntimeError("Cache alpha tidak tersedia. Jalankan retry processing.")
        with Image.open(Path(cached["alpha_path"])) as image:
            alpha = image.convert("L").copy()
        faces: tuple[FaceDetection, ...] = ()
        if config.smart_face_crop:
            try:
                face_result = self._faces_for(
                    record, config, self.face_runtime_provider(), allow_inference=False
                )
                faces = self._filtered_faces(face_result, config)
            except Exception:
                faces = ()
        with Image.open(record.source_path) as source:
            rendered, _status, _notes = self.renderer.render(
                source, alpha, config, adjustment, faces
            )
        return rendered

    def reapply_auto_crop(
        self,
        record_ids: Iterable[int],
        config: PhotoProcessingConfig,
        progress: ProgressCallback | None = None,
        cancel: Event | None = None,
    ) -> BatchProcessResult:
        """Explicitly discard saved manual framing and reapply smart crop."""
        ids = tuple(record_ids)
        results: list[ProcessItemResult] = []
        for index, record_id in enumerate(ids, 1):
            if cancel and cancel.is_set():
                return BatchProcessResult(tuple(results), cancelled=True)
            record = self.repository.get(record_id)
            self.repository.update_result(
                record.id,
                status=PhotoStatus.REVIEW,
                notes="Auto crop akan diterapkan ulang atas permintaan pengguna.",
                config=config,
                adjustment=PhotoAdjustment(),
                alpha_cache_key=record.alpha_cache_key,
                processed_path=record.processed_path,
            )
            processed = self.process((record_id,), config, cancel=cancel)
            results.extend(processed.items)
            if progress:
                progress(
                    round(index * 100 / max(1, len(ids))),
                    f"Menerapkan auto crop {index}/{len(ids)} foto",
                )
            if processed.cancelled:
                return BatchProcessResult(tuple(results), cancelled=True)
        return BatchProcessResult(tuple(results), cancelled=False)

    def replace_photo(self, record_id: int, replacement: Path) -> PhotoRecord:
        replacement = replacement.resolve()
        record = self.repository.get(record_id)
        try:
            with Image.open(replacement) as image:
                image.verify()
            with Image.open(replacement) as image:
                width, height = ImageOps.exif_transpose(image).size
        except OSError as exc:
            raise ValueError(f"Foto pengganti rusak atau tidak dapat dibaca: {exc}") from exc
        from psa_automation.id_card.scanner import sha256_file
        source_hash = sha256_file(replacement)
        self.replacement_dir.mkdir(parents=True, exist_ok=True)
        suffix = replacement.suffix.lower()
        destination_dir = self.replacement_dir / str(record.id)
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = destination_dir / (
            f"{_safe_name(record.emplid)}_{_safe_name(record.employee_name)}_"
            f"{_safe_name(record.branch)}{suffix}"
        )
        if replacement != destination:
            shutil.copy2(replacement, destination)
        stat = destination.stat()
        saved = PhotoScanItem(
            source_path=destination,
            source_hash=source_hash,
            source_size=stat.st_size,
            modified_ns=stat.st_mtime_ns,
            emplid=record.emplid,
            employee_name=record.employee_name,
            branch=record.branch,
            width=width,
            height=height,
            status=PhotoStatus.REVIEW,
            notes="Foto pengganti siap diproses.",
        )
        self.repository.replace_source(record_id, saved)
        return self.repository.get(record_id)
