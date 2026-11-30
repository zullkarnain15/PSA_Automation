from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any


ID_PHOTO_WIDTH_MM = 25.4
ID_PHOTO_HEIGHT_MM = 35.2
ID_PHOTO_DPI = 254
ID_PHOTO_WIDTH_PX = 254
ID_PHOTO_HEIGHT_PX = 352
ID_PHOTO_PRINT_SIZE_MM = (ID_PHOTO_WIDTH_MM, ID_PHOTO_HEIGHT_MM)
ID_PHOTO_PIXEL_SIZE = (ID_PHOTO_WIDTH_PX, ID_PHOTO_HEIGHT_PX)


class PhotoStatus(StrEnum):
    READY = "READY"
    REVIEW = "REVIEW"
    ERROR = "ERROR"


@dataclass(frozen=True, slots=True)
class PhotoScanItem:
    source_path: Path
    source_hash: str
    source_size: int
    modified_ns: int
    emplid: str
    employee_name: str
    branch: str
    width: int
    height: int
    status: PhotoStatus
    notes: str


@dataclass(frozen=True, slots=True)
class ScanResult:
    root: Path
    items: tuple[PhotoScanItem, ...]
    record_ids: tuple[int, ...] = ()

    @property
    def counts(self) -> dict[str, int]:
        values = {status.value: 0 for status in PhotoStatus}
        for item in self.items:
            values[item.status.value] += 1
        return values


@dataclass(slots=True)
class PhotoAdjustment:
    zoom: float = 1.0
    offset_x: float = 0.0
    offset_y: float = 0.0
    rotation: float = 0.0
    crop_box: tuple[float, float, float, float] | None = None
    manual_override: bool = False

    def validate(self) -> None:
        if not 0.5 <= self.zoom <= 3.0:
            raise ValueError("Zoom harus berada antara 0.5 dan 3.0.")
        if not -1.0 <= self.offset_x <= 1.0 or not -1.0 <= self.offset_y <= 1.0:
            raise ValueError("Offset foto harus berada antara -1 dan 1.")
        if not -180.0 <= self.rotation <= 180.0:
            raise ValueError("Rotasi harus berada antara -180 dan 180 derajat.")
        if self.crop_box is not None:
            left, top, right, bottom = self.crop_box
            if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
                raise ValueError("Crop box harus menggunakan koordinat normal 0..1.")

    def to_json(self) -> str:
        return json.dumps(asdict(self), separators=(",", ":"))

    @classmethod
    def from_json(cls, payload: str | None) -> "PhotoAdjustment":
        if not payload:
            return cls()
        values = json.loads(payload)
        crop = values.get("crop_box")
        values["crop_box"] = tuple(crop) if crop else None
        if "manual_override" not in values:
            values["manual_override"] = bool(
                values.get("zoom", 1.0) != 1.0
                or values.get("offset_x", 0.0) != 0.0
                or values.get("offset_y", 0.0) != 0.0
                or values.get("rotation", 0.0) != 0.0
                or values.get("crop_box") is not None
            )
        return cls(**values)


@dataclass(slots=True)
class PhotoProcessingConfig:
    output_width: int = ID_PHOTO_WIDTH_PX
    output_height: int = ID_PHOTO_HEIGHT_PX
    head_margin: float = 0.10
    side_margin: float = 0.05
    background: str = "#6486BF"
    alpha_threshold: int = 12
    smart_face_crop: bool = True
    auto_alignment: bool = True
    face_size: float = 0.42
    face_confidence: float = 0.60
    low_confidence_threshold: float = 0.78

    def validate(self) -> None:
        if not 120 <= self.output_width <= 4000 or not 120 <= self.output_height <= 4000:
            raise ValueError("Resolusi output harus berada antara 120 dan 4000 pixel.")
        if not 0.02 <= self.head_margin <= 0.40:
            raise ValueError("Margin kepala harus berada antara 2% dan 40%.")
        if not 0 <= self.side_margin <= 0.30:
            raise ValueError("Margin samping harus berada antara 0% dan 30%.")
        if self.background != "TRANSPARENT":
            value = self.background.upper()
            if len(value) != 7 or not value.startswith("#"):
                raise ValueError("Warna background harus TRANSPARENT atau HEX #RRGGBB.")
            try:
                int(value[1:], 16)
            except ValueError as exc:
                raise ValueError("Warna background HEX tidak valid.") from exc
            self.background = value
        if not 1 <= self.alpha_threshold <= 254:
            raise ValueError("Alpha threshold tidak valid.")
        if not 0.25 <= self.face_size <= 0.60:
            raise ValueError("Face Size harus berada antara 25% dan 60%.")
        if not 0.30 <= self.face_confidence <= 0.95:
            raise ValueError("Face confidence harus berada antara 0.30 dan 0.95.")
        if not self.face_confidence <= self.low_confidence_threshold <= 0.99:
            raise ValueError("Low confidence threshold harus sama atau lebih tinggi dari face confidence.")

    @property
    def aspect_ratio(self) -> float:
        return self.output_width / self.output_height

    @property
    def preprocessing_signature(self) -> str:
        return "modnet-rgb-normalized-v1:reference-512:stride-32"

    @property
    def face_preprocessing_signature(self) -> str:
        return "yunet-bgr-fp32-v1:fit-640:pad-bottom-right:stride-8-16-32"

    def to_json(self) -> str:
        return json.dumps(asdict(self), separators=(",", ":"), sort_keys=True)

    @classmethod
    def from_json(cls, payload: str | None) -> "PhotoProcessingConfig":
        return cls(**json.loads(payload)) if payload else cls()


@dataclass(frozen=True, slots=True)
class PhotoRecord:
    id: int
    scan_root: Path
    source_path: Path
    source_hash: str
    source_size: int
    modified_ns: int
    emplid: str
    employee_name: str
    branch: str
    original_width: int
    original_height: int
    status: PhotoStatus
    notes: str
    adjustment: PhotoAdjustment
    processing_config: PhotoProcessingConfig
    alpha_cache_key: str | None
    processed_path: Path | None

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "PhotoRecord":
        return cls(
            id=int(row["id"]),
            scan_root=Path(row["scan_root"]),
            source_path=Path(row["source_path"]),
            source_hash=str(row["source_sha256"]),
            source_size=int(row["source_size"]),
            modified_ns=int(row["modified_ns"]),
            emplid=str(row["emplid"]),
            employee_name=str(row["employee_name"]),
            branch=str(row["branch"]),
            original_width=int(row["original_width"]),
            original_height=int(row["original_height"]),
            status=PhotoStatus(row["status"]),
            notes=str(row["notes"] or ""),
            adjustment=PhotoAdjustment.from_json(row.get("adjustment_json")),
            processing_config=PhotoProcessingConfig.from_json(row.get("processing_config_json")),
            alpha_cache_key=row.get("alpha_cache_key"),
            processed_path=Path(row["processed_path"]) if row.get("processed_path") else None,
        )


@dataclass(frozen=True, slots=True)
class ProcessItemResult:
    record_id: int
    status: PhotoStatus
    notes: str
    processed_path: Path | None
    inference_reused: bool
    inference_seconds: float
    face_inference_reused: bool = False
    face_inference_seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class FaceDetection:
    box: tuple[float, float, float, float]
    landmarks: tuple[tuple[float, float], ...]
    confidence: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "box": list(self.box),
            "landmarks": [list(point) for point in self.landmarks],
            "confidence": self.confidence,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "FaceDetection":
        return cls(
            box=tuple(float(value) for value in payload["box"]),
            landmarks=tuple(
                (float(point[0]), float(point[1])) for point in payload["landmarks"]
            ),
            confidence=float(payload["confidence"]),
        )


@dataclass(frozen=True, slots=True)
class FaceDetectionResult:
    faces: tuple[FaceDetection, ...]
    inference_seconds: float
    reused: bool = False


@dataclass(frozen=True, slots=True)
class BatchProcessResult:
    items: tuple[ProcessItemResult, ...]
    cancelled: bool

    @property
    def counts(self) -> dict[str, int]:
        values = {status.value: 0 for status in PhotoStatus}
        for item in self.items:
            values[item.status.value] += 1
        return values
