"""Lazy, CPU-only YuNet face detection without an OpenCV dependency."""

from __future__ import annotations

from functools import lru_cache
from time import perf_counter
from typing import TYPE_CHECKING, Any

from psa_automation.ai.registry import AIModelRegistry, get_ai_model_registry
from psa_automation.ai.runtime import create_cpu_session, numpy_module
from psa_automation.id_card.models import FaceDetection, FaceDetectionResult

if TYPE_CHECKING:
    from PIL import Image


MODEL_TASK = "face_detection"
MODEL_SIZE = 640
MODEL_STRIDES = (8, 16, 32)
OUTPUT_NAMES = tuple(
    f"{prefix}_{stride}"
    for prefix in ("cls", "obj", "bbox", "kps")
    for stride in MODEL_STRIDES
)


class YuNetCompatibilityError(RuntimeError):
    """Raised when the registered YuNet artifact has an unsupported contract."""


def _nms(boxes: Any, scores: Any, threshold: float, top_k: int) -> list[int]:
    np = numpy_module()
    if len(boxes) == 0:
        return []
    order = np.argsort(scores)[::-1][:top_k]
    x1, y1 = boxes[:, 0], boxes[:, 1]
    x2, y2 = x1 + boxes[:, 2], y1 + boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    keep: list[int] = []
    while order.size:
        current = int(order[0])
        keep.append(current)
        if order.size == 1:
            break
        remaining = order[1:]
        intersection_x1 = np.maximum(x1[current], x1[remaining])
        intersection_y1 = np.maximum(y1[current], y1[remaining])
        intersection_x2 = np.minimum(x2[current], x2[remaining])
        intersection_y2 = np.minimum(y2[current], y2[remaining])
        intersection = np.maximum(0.0, intersection_x2 - intersection_x1) * np.maximum(
            0.0, intersection_y2 - intersection_y1
        )
        union = areas[current] + areas[remaining] - intersection
        iou = np.divide(intersection, union, out=np.zeros_like(intersection), where=union > 0)
        order = remaining[iou < threshold]
    return keep


class YuNetRuntime:
    """Reusable YuNet ONNX Runtime session with NumPy decoding and NMS."""

    def __init__(
        self,
        model_id: str | None = None,
        *,
        registry: AIModelRegistry | None = None,
        base_score_threshold: float = 0.30,
        nms_threshold: float = 0.30,
        top_k: int = 5000,
    ) -> None:
        self.registry = registry or get_ai_model_registry()
        self.model_id = model_id or self.registry.default_model_id(MODEL_TASK)
        self.base_score_threshold = base_score_threshold
        self.nms_threshold = nms_threshold
        self.top_k = top_k
        self._session: Any | None = None
        self.load_seconds: float | None = None

    @property
    def model_path(self):
        return self.registry.model_path(self.model_id, verify=False)

    @property
    def is_loaded(self) -> bool:
        return self._session is not None

    def load(self) -> Any:
        if self._session is not None:
            return self._session
        model_path = self.registry.model_path(self.model_id, verify=True)
        started = perf_counter()
        try:
            session = create_cpu_session(model_path)
            self._validate_contract(session)
        except Exception as exc:
            raise YuNetCompatibilityError(
                f"AI model '{self.model_id}' at {model_path} is not compatible with "
                "the YuNet FP32 ONNX Runtime CPU contract."
            ) from exc
        self._session = session
        self.load_seconds = perf_counter() - started
        return session

    @staticmethod
    def _validate_contract(session: Any) -> None:
        inputs = session.get_inputs()
        outputs = session.get_outputs()
        if len(inputs) != 1 or inputs[0].name != "input":
            raise RuntimeError("YuNet must expose one input named 'input'.")
        if inputs[0].type != "tensor(float)" or list(inputs[0].shape) != [1, 3, 640, 640]:
            raise RuntimeError("YuNet input must be float32 NCHW [1,3,640,640].")
        actual = tuple(output.name for output in outputs)
        if set(actual) != set(OUTPUT_NAMES) or any(output.type != "tensor(float)" for output in outputs):
            raise RuntimeError("YuNet output names or types do not match the registered contract.")

    @staticmethod
    def preprocess(image: Image.Image) -> tuple[Any, float]:
        from PIL import Image

        np = numpy_module()
        rgb = image.convert("RGB")
        scale = min(MODEL_SIZE / rgb.width, MODEL_SIZE / rgb.height)
        resized_size = (
            max(1, min(MODEL_SIZE, round(rgb.width * scale))),
            max(1, min(MODEL_SIZE, round(rgb.height * scale))),
        )
        resized = rgb.resize(resized_size, Image.Resampling.BILINEAR)
        canvas = Image.new("RGB", (MODEL_SIZE, MODEL_SIZE), (0, 0, 0))
        canvas.paste(resized, (0, 0))
        array = np.asarray(canvas, dtype=np.float32)
        bgr = array[:, :, ::-1]
        return np.transpose(bgr, (2, 0, 1))[None, ...], scale

    def _decode(self, outputs: dict[str, Any], scale: float, image_size: tuple[int, int]) -> tuple[FaceDetection, ...]:
        np = numpy_module()
        decoded: list[Any] = []
        for stride in MODEL_STRIDES:
            cols = MODEL_SIZE // stride
            rows = MODEL_SIZE // stride
            cls = outputs[f"cls_{stride}"][0, :, 0]
            obj = outputs[f"obj_{stride}"][0, :, 0]
            bbox = outputs[f"bbox_{stride}"][0]
            keypoints = outputs[f"kps_{stride}"][0]
            scores = np.sqrt(np.clip(cls, 0.0, 1.0) * np.clip(obj, 0.0, 1.0))
            selected = np.flatnonzero(scores >= self.base_score_threshold)
            if selected.size == 0:
                continue
            row = selected // cols
            column = selected % cols
            selected_bbox = bbox[selected]
            center_x = (column + selected_bbox[:, 0]) * stride
            center_y = (row + selected_bbox[:, 1]) * stride
            width = np.exp(selected_bbox[:, 2]) * stride
            height = np.exp(selected_bbox[:, 3]) * stride
            boxes = np.column_stack((center_x - width / 2, center_y - height / 2, width, height))
            points = keypoints[selected].reshape(-1, 5, 2).copy()
            points[:, :, 0] = (points[:, :, 0] + column[:, None]) * stride
            points[:, :, 1] = (points[:, :, 1] + row[:, None]) * stride
            decoded.append((boxes, points, scores[selected]))
        if not decoded:
            return ()

        boxes = np.concatenate([item[0] for item in decoded], axis=0)
        points = np.concatenate([item[1] for item in decoded], axis=0)
        scores = np.concatenate([item[2] for item in decoded], axis=0)
        keep = _nms(boxes, scores, self.nms_threshold, self.top_k)
        image_width, image_height = image_size
        faces: list[FaceDetection] = []
        for index in keep:
            x, y, width, height = (float(value / scale) for value in boxes[index])
            x2 = min(float(image_width), max(0.0, x + width))
            y2 = min(float(image_height), max(0.0, y + height))
            x = min(float(image_width), max(0.0, x))
            y = min(float(image_height), max(0.0, y))
            if x2 <= x or y2 <= y:
                continue
            landmarks = tuple(
                (
                    min(float(image_width), max(0.0, float(point[0] / scale))),
                    min(float(image_height), max(0.0, float(point[1] / scale))),
                )
                for point in points[index]
            )
            faces.append(
                FaceDetection(
                    box=(x, y, x2 - x, y2 - y),
                    landmarks=landmarks,
                    confidence=float(scores[index]),
                )
            )
        faces.sort(key=lambda face: face.confidence, reverse=True)
        return tuple(faces)

    def detect(self, image: Image.Image) -> FaceDetectionResult:
        session = self.load()
        tensor, scale = self.preprocess(image)
        started = perf_counter()
        values = session.run(list(OUTPUT_NAMES), {"input": tensor})
        seconds = perf_counter() - started
        outputs = dict(zip(OUTPUT_NAMES, values))
        return FaceDetectionResult(
            faces=self._decode(outputs, scale, image.size),
            inference_seconds=seconds,
            reused=False,
        )


@lru_cache(maxsize=None)
def get_yunet_runtime(model_id: str | None = None) -> YuNetRuntime:
    return YuNetRuntime(model_id=model_id)
